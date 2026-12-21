#!/usr/bin/env node
/**
 * extract_showdown_dex.mjs — 上游資料抽取出稿（M1）
 *
 * 唯一上游真理來源：smogon/pokemon-showdown（data/vendor/pokemon-showdown）
 *   - data/{pokedex,moves,abilities,items,natures,typechart,formats-data}.ts   → gen9 全國圖鑑基準
 *   - data/mods/champions/*.ts                                                → VGC 2026 Reg M-D 權威覆寫
 *   - config/formats.ts                                                       → Reg M-D 規則集（Flat Rules）
 *
 * 嚴禁手刻任何數值（AGENTS.md 鐵則）。本腳本只做「讀取 + 合併 + 正規化 + 落盤」。
 *
 * 型別剝離策略：
 *   上游 .ts 為「純資料物件 + inline import(...) 型別註解」，無 enum / namespace / 裝飾器。
 *   直接用 Node 內建 module.stripTypeScriptTypes() 剝除型別後寫入暫存 .mjs 動態 import，
 *   不需安裝 typescript 或執行 tsc 建置，避免 500MB+ 的 devDependency 與建置時間。
 *
 * Mod 合併語意（對齊 Showdown sim/dex.ts 的 modData()）：
 *   mod 條目若帶 inherit: true → 與 base 條目「淺合併」後覆寫；否則整條取代。
 *   champions/items.ts 以 `isNonstandard: null` 顯式重新解禁 Mega 石等 Past 道具，
 *   因此 Reg M-D 合法性必須以「合併後」的 isNonstandard 判定，不可用 base 值。
 *
 * 用法：
 *   node data/scripts/extract_showdown_dex.mjs [--vendor DIR] [--out FILE]
 */

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { stripTypeScriptTypes } from 'node:module';
import { execFileSync } from 'node:child_process';

// ---------------------------------------------------------------------------
// 常數與 CLI
// ---------------------------------------------------------------------------

const REPO_ROOT = path.resolve(import.meta.dirname, '..', '..');
const args = process.argv.slice(2);

function argOf(name, fallback) {
  const i = args.indexOf(name);
  return i !== -1 && args[i + 1] ? args[i + 1] : fallback;
}

const VENDOR_DIR = path.resolve(REPO_ROOT, argOf('--vendor', 'data/vendor/pokemon-showdown'));
const OUT_FILE = path.resolve(REPO_ROOT, argOf('--out', 'data/raw/showdown_dex.json'));
const TMP_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'sddex-'));

// Showdown damageTaken 編碼 → 語意（已用 dark/Psychic=3 免疫反向驗證）
const DAMAGE_TAKEN = { 0: 'neutral', 1: 'super', 2: 'resist', 3: 'immune' };

// 19 個屬性的權威順序：18 標準屬性（一般→妖精）+ Stellar。
// ids.h 的 TypeID 必須與此順序逐字對齊，否則相剋表位移會造成全表錯誤。
const TYPE_ORDER = [
  'Normal', 'Fire', 'Water', 'Electric', 'Grass', 'Ice', 'Fighting', 'Poison', 'Ground',
  'Flying', 'Psychic', 'Bug', 'Rock', 'Ghost', 'Dragon', 'Dark', 'Steel', 'Fairy', 'Stellar',
];

// Showdown typechart.ts 的 damageTaken 含非屬性鍵（如 dark 的 prankster: 3 = 特性標記），
// 必須以白名單過濾，不可用「首字母大寫」之類啟發式。
const TYPE_KEYS = new Set(TYPE_ORDER);

// Reg M-D 使用的 mod。formats.ts: mod: 'champions'
const VGC_MOD = 'champions';

// ---------------------------------------------------------------------------
// 上游 .ts 載入
// ---------------------------------------------------------------------------

const loadedCache = new Map();

/**
 * 讀取上游 .ts、剝除型別、落盤為暫存 .mjs 並動態 import。
 * @param {string} relToVendor 相對 vendor 根目錄之路徑（POSIX 分隔）
 */
async function loadTS(relToVendor) {
  if (loadedCache.has(relToVendor)) return loadedCache.get(relToVendor);

  const abs = path.join(VENDOR_DIR, ...relToVendor.split('/'));
  if (!fs.existsSync(abs)) {
    throw new Error(`上游檔案不存在：${abs}（請先 git clone smogon/pokemon-showdown 至 ${VENDOR_DIR}）`);
  }

  const src = fs.readFileSync(abs, 'utf8');
  let stripped;
  try {
    stripped = stripTypeScriptTypes(src, { mode: 'strip' });
  } catch (err) {
    throw new Error(`型別剝離失敗 ${relToVendor}：${err.message}`);
  }

  const flat = relToVendor.replace(/[^\w]+/g, '_');
  const tmpFile = path.join(TMP_DIR, `${flat}.mjs`);
  fs.writeFileSync(tmpFile, stripped, 'utf8');

  const url = 'file://' + tmpFile.split(path.sep).join('/');
  const mod = await import(url);
  loadedCache.set(relToVendor, mod);
  return mod;
}

// ---------------------------------------------------------------------------
// 工具：函式剝除 / 深拷貝 / 合併
// ---------------------------------------------------------------------------

/** 遞迴移除 function / Symbol / undefined，使結果可安全 JSON 序列化。 */
function jsonable(value) {
  if (value === null) return null;
  if (Array.isArray(value)) return value.map(jsonable);
  if (typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      if (typeof v === 'function' || typeof v === 'symbol' || v === undefined) continue;
      out[k] = jsonable(v);
    }
    return out;
  }
  return value;
}

/**
 * Showdown sim/dex.ts modData() 語意：inherit 為真則淺合併 base，否則整條取代。
 * @param {Record<string, any>} base
 * @param {Record<string, any>} mod
 */
function mergeModTable(base, mod) {
  const out = { ...base };
  for (const [id, entry] of Object.entries(mod || {})) {
    if (entry && typeof entry === 'object' && entry.inherit && out[id]) {
      out[id] = { ...out[id], ...entry };
    } else {
      out[id] = entry;
    }
  }
  return out;
}

/** genderRatio {M,F} → 單 byte：0=全雄, 254=全雌, 255=無性別, 其餘=round(M*254)。 */
function encodeGenderRatio(species) {
  const gr = species.genderRatio;
  if (!gr) {
    // Showdown 慣例：無 genderRatio 欄位時依 gender 欄位或預設 50/50
    if (species.gender === 'N') return 255;
    if (species.gender === 'M') return 0;
    if (species.gender === 'F') return 254;
    return 127; // 50/50
  }
  const m = typeof gr.M === 'number' ? gr.M : 0;
  const f = typeof gr.F === 'number' ? gr.F : 0;
  if (m === 0 && f === 0) return 255;
  if (m === 1) return 0;
  if (f === 1) return 254;
  const v = Math.round(m * 254);
  return Math.min(253, Math.max(1, v));
}

/** baseStats {hp,atk,def,spa,spd,spe} → [6]，對齊 ids.h 的 STAT_* 順序。 */
function encodeBaseStats(bs) {
  if (!bs) return null;
  return [bs.hp ?? 0, bs.atk ?? 0, bs.def ?? 0, bs.spa ?? 0, bs.spd ?? 0, bs.spe ?? 0];
}

/** abilities {0,1,H,S} → [3]（[0]=特性1, [1]=特性2, [2]=隱藏），缺失填 null。 */
function encodeAbilities(ab) {
  if (!ab) return [null, null, null];
  return [ab['0'] ?? null, ab['1'] ?? null, ab.H ?? null];
}

/**
 * extractHooks — 抽取 effect 物件頂層之 on* 事件 hook 名稱與 priority
 * （condition 子物件不在範圍；供 build_static_db.py 回填 event_mask）。
 */
function extractHooks(effect) {
  const hooks = {};
  for (const key of Object.keys(effect ?? {})) {
    if (!key.startsWith('on') || key.endsWith('Priority')) continue;
    if (typeof effect[key] !== 'function') continue;
    hooks[key] = effect[key + 'Priority'] ?? 0;
  }
  return hooks;
}

// ---------------------------------------------------------------------------
// Reg M-D 合法性解析（完全資料驅動，無手刻白名單）
// ---------------------------------------------------------------------------

/**
 * 解析某物種條目在 VGC 2026 Reg M-D 下是否合法。
 *
 * 依據 config/formats.ts：Reg M-D = mod 'champions' + ruleset ['Flat Rules', ...]，
 * 而 Flat Rules 的 banlist 為 ['Mythical', 'Restricted Legendary']。
 * champions/formats-data.ts 已把該 banlist 的結果反映為 tier: 'Illegal'
 * （實測 arceus / mewtwo / koraidon / terapagos / groudon 皆為 Illegal），
 * 故合法性可直接由 tier 導出，不需另外手刻神獸名單。
 *
 * 判定順序（對齊 sim/dex-species.ts 與 champions/rulesets.ts onValidateSet）：
 *   1. champions 條目存在且 isNonstandard 為真      → Illegal（Past/Unobtainable 等）
 *   2. champions 條目存在且有 tier                  → legal iff tier !== 'Illegal'
 *   3. champions 條目為空物件 {} 或不存在           → 遞迴繼承 baseSpecies 的判定結果
 *      （battle-only 型態如 castformsunny / cherrimsunshine 走此路徑）
 *   4. 無 baseSpecies 可繼承                        → 退回 base formats-data，仍無則視為 Illegal
 *
 * @param {string} speciesid
 * @param {Map<string, object>} resolved 型態繼承解析後的物種表
 * @param {Record<string, object>} modFd champions/formats-data
 * @param {Record<string, object>} baseFd data/formats-data
 * @returns {{legal: boolean, tier: string|null, reason: string}}
 */
function resolveRegMdLegality(speciesid, speciesById, nameToId, modFd, baseFd) {
  const seen = new Set();
  let cur = speciesid;

  while (cur && !seen.has(cur)) {
    seen.add(cur);

    const fdCh = modFd[cur];
    const fdBase = baseFd[cur];
    const species = speciesById.get(cur);

    // 規則 1 / 2：champions 有明確表態
    if (fdCh !== undefined) {
      if (fdCh.isNonstandard) {
        return { legal: false, tier: null, reason: `champions isNonstandard=${fdCh.isNonstandard}` };
      }
      if (fdCh.tier) {
        return {
          legal: fdCh.tier !== 'Illegal',
          tier: fdCh.tier,
          reason: `champions tier=${fdCh.tier}`,
        };
      }
      // 空物件 → 繼承 baseSpecies（規則 3）
    } else if (fdBase) {
      // 規則 4：champions 未收錄，退回 gen9 base formats-data
      if (fdBase.isNonstandard) {
        return { legal: false, tier: null, reason: `base isNonstandard=${fdBase.isNonstandard}` };
      }
      if (fdBase.tier) {
        return {
          legal: fdBase.tier !== 'Illegal',
          tier: fdBase.tier,
          reason: `base tier=${fdBase.tier}（champions 未收錄）`,
        };
      }
    }

    // 規則 3：向上繼承 baseSpecies
    const baseName = species && species.baseSpecies;
    if (!baseName) break;
    const baseId = findSpeciesIdByName(nameToId, baseName);
    if (!baseId) break;
    cur = baseId;
  }

  return { legal: false, tier: null, reason: '無法解析 tier（base 與 champions 皆無資料）' };
}

/** 由 name 反查 speciesid（使用預建索引，避免 O(n^2)）。 */
function findSpeciesIdByName(nameToId, name) {
  return nameToId.get(name) ?? null;
}

// ---------------------------------------------------------------------------
// 物種：型態繼承解析
// ---------------------------------------------------------------------------

/**
 * 解析 pokedex 的型態繼承鏈。
 * Showdown dex-species.ts：若條目帶 inherit，則以 baseSpecies 條目為基底淺合併覆寫。
 * 回傳 { resolved: Map<speciesid, species>, warnings: string[] }
 */
function resolveSpeciesInheritance(pokedex) {
  const byName = new Map();
  for (const [id, s] of Object.entries(pokedex)) {
    if (s && s.name) byName.set(s.name, s);
  }

  const resolved = new Map();
  const warnings = [];
  const resolve = (id, depth = 0) => {
    if (resolved.has(id)) return resolved.get(id);
    const raw = pokedex[id];
    if (!raw) return null;
    if (depth > 8) {
      warnings.push(`型態繼承鏈過深，疑似循環：${id}`);
      return jsonable(raw);
    }

    let merged = { ...raw };
    const baseName = raw.baseSpecies;
    if (raw.inherit && baseName) {
      const baseId = Object.keys(pokedex).find((k) => pokedex[k].name === baseName);
      if (baseId) {
        const base = resolve(baseId, depth + 1);
        if (base) merged = { ...base, ...raw };
      } else {
        warnings.push(`inherit 條目找不到 baseSpecies：${id} → ${baseName}`);
      }
    }
    const out = jsonable(merged);
    out._speciesid = id;
    resolved.set(id, out);
    return out;
  };

  for (const id of Object.keys(pokedex)) resolve(id);
  return { resolved, warnings };
}

// ---------------------------------------------------------------------------
// 主流程
// ---------------------------------------------------------------------------

async function main() {
  if (!fs.existsSync(VENDOR_DIR)) {
    console.error(`[FATAL] 找不到上游 repo：${VENDOR_DIR}`);
    console.error('        請先執行：git clone --depth 1 https://github.com/smogon/pokemon-showdown.git data/vendor/pokemon-showdown');
    process.exit(2);
  }

  let upstreamCommit = 'unknown';
  let upstreamBranch = 'unknown';
  try {
    upstreamCommit = execFileSync('git', ['-C', VENDOR_DIR, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
    upstreamBranch = execFileSync('git', ['-C', VENDOR_DIR, 'rev-parse', '--abbrev-ref', 'HEAD'], { encoding: 'utf8' }).trim();
  } catch {
    console.warn('[WARN] 無法取得上游 commit SHA（非 git checkout？）');
  }

  console.log(`[1/7] 載入 gen9 基準資料 …`);
  const basePokedex = (await loadTS('data/pokedex.ts')).Pokedex;
  const baseMoves = (await loadTS('data/moves.ts')).Moves;
  const baseAbilities = (await loadTS('data/abilities.ts')).Abilities;
  const baseItems = (await loadTS('data/items.ts')).Items;
  const natures = (await loadTS('data/natures.ts')).Natures;
  const typeChart = (await loadTS('data/typechart.ts')).TypeChart;
  const baseFormatsData = (await loadTS('data/formats-data.ts')).FormatsData;

  console.log(`[2/7] 載入 ${VGC_MOD} mod 覆寫資料 …`);
  const modDir = `data/mods/${VGC_MOD}`;
  const modMoves = (await loadTS(`${modDir}/moves.ts`)).Moves;
  const modAbilities = (await loadTS(`${modDir}/abilities.ts`)).Abilities;
  const modItems = (await loadTS(`${modDir}/items.ts`)).Items;
  const modFormatsData = (await loadTS(`${modDir}/formats-data.ts`)).FormatsData;
  // champions mod 無 pokedex.ts，物種數值直接沿用 gen9 基準

  console.log(`[3/7] 套用 mod 合併語意（inherit 淺合併）…`);
  const moves = mergeModTable(baseMoves, modMoves);
  const abilities = mergeModTable(baseAbilities, modAbilities);
  const items = mergeModTable(baseItems, modItems);

  console.log(`[4/7] 解析物種型態繼承 …`);
  const { resolved: speciesResolved, warnings: speciesWarnings } = resolveSpeciesInheritance(basePokedex);

  console.log(`[5/7] 正規化屬性相剋表 …`);
  const typeChartNorm = {};
  for (const defType of TYPE_ORDER) {
    const lc = defType.toLowerCase();
    const entry = typeChart[lc];
    if (!entry || !entry.damageTaken) {
      throw new Error(`typechart.ts 缺少屬性：${defType}`);
    }
    const row = {};
    for (const atkType of TYPE_ORDER) {
      const code = entry.damageTaken[atkType];
      // Stellar 在 typechart 中一律為 0（等倍）；未列出的屬性預設等倍
      row[atkType] = code === undefined ? 0 : code;
    }
    typeChartNorm[defType] = row;
  }
  // 完整性檢查：19x19 全填滿
  for (const defType of TYPE_ORDER) {
    for (const atkType of TYPE_ORDER) {
      const code = typeChartNorm[defType][atkType];
      if (!(code in DAMAGE_TAKEN)) throw new Error(`非法 damageTaken 碼：${defType}/${atkType} = ${code}`);
    }
  }

  console.log(`[6/7] 組裝輸出 …`);
  const speciesOut = [];
  const nonTypeKeysSeen = new Set();
  for (const defType of Object.keys(typeChart)) {
    for (const k of Object.keys(typeChart[defType].damageTaken || {})) {
      if (!TYPE_KEYS.has(k)) nonTypeKeysSeen.add(k);
    }
  }

  // name → speciesid 反查索引（供 baseSpecies 繼承解析）
  const nameToId = new Map();
  for (const [id, s] of speciesResolved) {
    if (s && s.name && !nameToId.has(s.name)) nameToId.set(s.name, id);
  }

  let skippedNoNum = 0;
  const legalityStats = new Map();
  for (const [speciesid, s] of speciesResolved) {
    const num = s.num;
    if (typeof num !== 'number' || !Number.isFinite(num)) {
      skippedNoNum++;
      continue;
    }

    const baseFd = baseFormatsData[speciesid] || {};
    const modFd = modFormatsData[speciesid] || {};
    const legality = resolveRegMdLegality(speciesid, speciesResolved, nameToId, modFormatsData, baseFormatsData);
    const reasonKey = legality.legal ? 'legal' : legality.reason.replace(/=[^ ]*/, '=*');
    legalityStats.set(reasonKey, (legalityStats.get(reasonKey) || 0) + 1);

    speciesOut.push({
      speciesid,
      num,
      name: s.name,
      baseSpecies: s.baseSpecies ?? null,
      forme: s.forme ?? null,
      formeLetter: s.formeLetter ?? null,
      baseForme: s.baseForme ?? null,
      isBaseForme: !s.baseSpecies && !s.forme,
      types: s.types ?? [],
      baseStats: encodeBaseStats(s.baseStats),
      abilities: encodeAbilities(s.abilities),
      heightm: s.heightm ?? null,
      weightkg: s.weightkg ?? null,
      maxHP: s.maxHP ?? null,   /* Shedinja maxHP=1 等固定 HP 覆寫（M3c-5） */
      genderRatio: encodeGenderRatio(s),
      tags: s.tags ?? [],
      isNonstandard: s.isNonstandard ?? null,
      // 與 DexSpecies 建構子一致：isMega/isPrimal 由 forme 推導，battleOnly 對 Mega/Primal 自動指向基礎型態
      isMega: Boolean((s.forme ?? '').includes('Mega')),
      isPrimal: (s.forme ?? '') === 'Primal',
      isGigantamax: (s.forme ?? '') === 'Gmax',
      battleOnly: s.battleOnly ?? (((s.forme ?? '').includes('Mega') || (s.forme ?? '') === 'Primal') ? s.baseSpecies : null),
      changesFrom: s.changesFrom ?? null,
      requiredItem: s.requiredItem ?? null,
      requiredAbility: s.requiredAbility ?? null,
      requiredMove: s.requiredMove ?? null,
      color: s.color ?? null,
      gen: s.gen ?? null,
      eggGroups: s.eggGroups ?? [],
      // 合法性判定輸入（原始欄位，供審計）
      tier_base: baseFd.tier ?? null,
      natDexTier_base: baseFd.natDexTier ?? null,
      doublesTier_base: baseFd.doublesTier ?? null,
      isNonstandard_formatsdata_base: baseFd.isNonstandard ?? null,
      tier_champions: modFd.tier ?? null,
      natDexTier_champions: modFd.natDexTier ?? null,
      doublesTier_champions: modFd.doublesTier ?? null,
      isNonstandard_formatsdata_champions: modFd.isNonstandard ?? null,
      // Reg M-D 合法性判定結果（RulesetMask 的直接輸入）
      regmd_legal: legality.legal,
      regmd_effective_tier: legality.tier,
      regmd_legality_reason: legality.reason,
    });
  }

  const movesOut = Object.entries(moves).map(([id, m]) => ({
    id,
    name: m.name,
    num: m.num ?? null,
    type: m.type ?? null,
    category: m.category ?? null,
    basePower: typeof m.basePower === 'number' ? m.basePower : (m.basePower === true ? null : (m.basePower ?? 0)),
    basePowerIsDynamic: typeof m.basePower !== 'number',
    accuracy: m.accuracy === true ? 0 : (typeof m.accuracy === 'number' ? m.accuracy : 0),
    pp: m.pp ?? 0,
    noPPBoosts: Boolean(m.noPPBoosts),
    priority: m.priority ?? 0,
    target: m.target ?? null,
    flags: m.flags ?? {},
    breaksProtect: Boolean(m.breaksProtect),
    drain: m.drain ?? null,
    recoil: m.recoil ?? null,
    hasCrashDamage: Boolean(m.hasCrashDamage),
    critRatio: m.critRatio ?? 1,
    willCrit: Boolean(m.willCrit),
    ignoreImmunity: m.ignoreImmunity ?? null,
    multihit: m.multihit ?? null,
    /* M3b：固定傷害路徑（getDamage 之 ohko / damage / damageCallback 分支） */
    damage: m.damage ?? null,
    hasDamageCallback: typeof m.damageCallback === 'function',
    secondary: jsonable(m.secondary) ?? null,
    secondaries: jsonable(m.secondaries) ?? null,
    self: jsonable(m.self) ?? null,
    ohko: m.ohko ?? null,
    forceSwitch: Boolean(m.forceSwitch),
    selfSwitch: m.selfSwitch ?? null,
    heal: m.heal ?? null,
    status: m.status ?? null,
    boosts: jsonable(m.boosts) ?? null,
    volatileStatus: m.volatileStatus ?? null,
    sideCondition: m.sideCondition ?? null,
    slotCondition: m.slotCondition ?? null,
    weather: m.weather ?? null,
    terrain: m.terrain ?? null,
    pseudoWeather: m.pseudoWeather ?? null,
    isZ: m.isZ ?? null,
    zMove: jsonable(m.zMove) ?? null,
    isMax: m.isMax ?? null,
    maxMove: jsonable(m.maxMove) ?? null,
    isNonstandard: m.isNonstandard ?? null,
    isNonstandard_base: baseMoves[id]?.isNonstandard ?? null,
    gen: m.gen ?? null,
    desc: m.desc ?? null,
    shortDesc: m.shortDesc ?? null,
    condition: m.condition ? jsonable(m.condition) : null,
    // 傷害/事件 Hook 清單（M2b-5 event_mask 回填；name → priority）
    hooks: extractHooks(m),
  }));

  const abilitiesOut = Object.entries(abilities).map(([id, a]) => ({
    id,
    name: a.name,
    num: a.num ?? null,
    rating: a.rating ?? null,
    flags: a.flags ?? {},
    isNonstandard: a.isNonstandard ?? null,
    isNonstandard_base: baseAbilities[id]?.isNonstandard ?? null,
    gen: a.gen ?? null,
    shortDesc: a.shortDesc ?? null,
    // 傷害/事件 Hook 清單（M2b-5 event_mask 回填；name → priority）
    hooks: extractHooks(a),
  }));

  const itemsOut = Object.entries(items).map(([id, it]) => ({
    id,
    name: it.name,
    num: it.num ?? null,
    flingPower: it.fling?.basePower ?? 0,
    megaStone: it.megaStone ?? null,
    megaEvolves: it.megaEvolves ?? null,
    itemUser: it.itemUser ?? null,
    forcedForme: it.forcedForme ?? null,
    changesForme: it.changesForme ?? null,
    isBerry: Boolean(it.isBerry),
    isChoice: Boolean(it.isChoice),
    isGem: Boolean(it.isGem),
    isPokeball: Boolean(it.isPokeball),
    isNonstandard: it.isNonstandard ?? null,
    isNonstandard_base: baseItems[id]?.isNonstandard ?? null,
    gen: it.gen ?? null,
    naturalGift: jsonable(it.naturalGift) ?? null,
    onPlate: it.onPlate ?? null,
    onDrive: it.onDrive ?? null,
    onMemory: it.onMemory ?? null,
    boosts: jsonable(it.boosts) ?? null,
    zMove: it.zMove ?? null,
    zMoveType: it.zMoveType ?? null,
    zMoveFrom: it.zMoveFrom ?? null,
    zMoveEffect: it.zMoveEffect ?? null,
    spritenum: it.spritenum ?? null,
    shortDesc: it.shortDesc ?? null,
    // 樹果觸發條件（M3 需要）
    berryHpThreshold: it.itemUser ? null : null,
    // 傷害/事件 Hook 清單（M2b-5 event_mask 回填；name → priority）
    hooks: extractHooks(it),
  }));

  const naturesOut = Object.entries(natures).map(([id, n]) => ({
    id,
    name: n.name,
    plus: n.plus ?? null,
    minus: n.minus ?? null,
  }));

  const out = {
    meta: {
      upstream_repo: 'smogon/pokemon-showdown',
      upstream_commit: upstreamCommit,
      upstream_branch: upstreamBranch,
      vgc_mod: VGC_MOD,
      vgc_format: '[Gen 9 Champions] VGC 2026 Reg M-D',
      vgc_ruleset: ['Flat Rules', 'VGC Timer', 'Open Team Sheets'],
      vgc_banlist_tags: ['Mythical', 'Restricted Legendary'],
      extracted_at: new Date().toISOString(),
      type_order: TYPE_ORDER,
      damage_taken_encoding: DAMAGE_TAKEN,
      non_type_damage_taken_keys_filtered: [...nonTypeKeysSeen].sort(),
      counts: {
        species_entries: speciesOut.length,
        species_skipped_no_num: skippedNoNum,
        species_regmd_legal: speciesOut.filter((s) => s.regmd_legal).length,
        moves: movesOut.length,
        moves_regmd_legal: movesOut.filter((m) => !m.isNonstandard).length,
        abilities: abilitiesOut.length,
        abilities_regmd_legal: abilitiesOut.filter((a) => !a.isNonstandard).length,
        items: itemsOut.length,
        items_regmd_legal: itemsOut.filter((i) => !i.isNonstandard).length,
        natures: naturesOut.length,
      },
      regmd_legality_reasons: Object.fromEntries([...legalityStats.entries()].sort((a, b) => b[1] - a[1])),
      warnings: speciesWarnings,
    },
    types: TYPE_ORDER.map((name, id) => ({ id, name, lowercase: name.toLowerCase() })),
    type_chart: typeChartNorm,
    natures: naturesOut,
    species: speciesOut,
    moves: movesOut,
    abilities: abilitiesOut,
    items: itemsOut,
  };

  console.log(`[7/7] 寫入 ${path.relative(REPO_ROOT, OUT_FILE)} …`);
  fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
  const text = JSON.stringify(out, null, 1);
  fs.writeFileSync(OUT_FILE, text, 'utf8');

  const sha = crypto.createHash('sha256').update(text).digest('hex');
  fs.writeFileSync(OUT_FILE + '.sha256', sha + '\n', 'utf8');

  console.log('');
  console.log('=== 抽取完成 ===');
  console.log(`  上游 commit   : ${upstreamCommit}`);
  console.log(`  物種條目      : ${out.meta.counts.species_entries}（略過無 num：${skippedNoNum}）`);
  console.log(`  Reg M-D 合法  : 物種 ${out.meta.counts.species_regmd_legal} / 招式 ${out.meta.counts.moves_regmd_legal} / 特性 ${out.meta.counts.abilities_regmd_legal} / 道具 ${out.meta.counts.items_regmd_legal}`);
  console.log(`  招式 / 特性   : ${out.meta.counts.moves} / ${out.meta.counts.abilities}`);
  console.log(`  道具 / 性格   : ${out.meta.counts.items} / ${out.meta.counts.natures}`);
  console.log(`  輸出大小      : ${(Buffer.byteLength(text) / 1048576).toFixed(2)} MB`);
  console.log(`  SHA-256       : ${sha.slice(0, 16)}…`);
  if (nonTypeKeysSeen.size) {
    console.log(`  已過濾非屬性 damageTaken 鍵：${[...nonTypeKeysSeen].sort().join(', ')}`);
  }
  if (speciesWarnings.length) {
    console.log(`  型態繼承警告 ${speciesWarnings.length} 筆：`);
    speciesWarnings.slice(0, 10).forEach((w) => console.log(`    - ${w}`));
  }

  fs.rmSync(TMP_DIR, { recursive: true, force: true });
}

main().catch((err) => {
  console.error(`[FATAL] ${err.stack || err.message}`);
  try { fs.rmSync(TMP_DIR, { recursive: true, force: true }); } catch { /* ignore */ }
  process.exit(1);
});
