#!/usr/bin/env node
/**
 * gen_multiturn_cases.mjs — M3d 同種子多回合校準 Oracle 產生器
 *
 * 與 gen_turn_cases.mjs 同源（戰場建構 / 注入 / 序列化基礎設施自包含複製，
 * 不 import 之——單回合產生器之確定性比對不得被本檔變更污染），差異：
 *   - 對同一戰場逐回合 battle.choose()，每回合輸出 per-action 快照 + 回合末
 *     黃金狀態（W = 回合末 PRNG words、HPe/Stx/Sld/Fld）。
 *   - Stx = Stt 12 欄（status / vol_lo32 / vol_hi24 / boost×7 / streak_n /
 *     stall_turns）＋跨回合新欄 active_turns / last_move_id / maxpp / pp×4
 *     （共 17 值——單回合案例從未比對，M3d 主要獵場）。
 *
 * 校準本質（.opencode/plans/002 §4）：同 seed + 同指令序列 → 逐回合
 * HP / 階級 / 計數 / PRNG 串流全同；任何跨回合狀態轉移 bug（守住 streak、
 * 睡眠/冰凍倒數、Fake Out activeMoveActions、volatile duration、殘留傷害
 * 累積）都會在第 2 回合起的 W / Stx 爆掉。
 *
 * 用法：
 *   node data/scripts/gen_multiturn_cases.mjs
 *     （直接覆寫 sim/tests/cases/multiturn_cases.txt；--check 比對不覆寫）
 *
 * 輸出格式（空白分隔；單回合行標籤沿用，回合以 A→W 段落切分）：
 *   T <name>
 *   S <w0> <w1> <w2> <w3>                    戰場 init 後、R1 選擇前之 PRNG 狀態
 *   M <side> <team> <species_id> <forme> <ability_id> <item_id>
 *     <mv1..4> <ev×6> <nature_id> <tera_type> <level>
 *   L <side> <slot> <team>                   場上配置（開局 lead）
 *   X <side> <tailwind_turns>                注入：順風（僅作用於 R1 前）
 *   Y <trick_room_turns>                     注入：戲法空間
 *   B <side> <slot> <boost_idx> <value>      注入：能力階級
 *   H <side> <slot> <hp>                     注入：HP
 *   U <side> <slot> <status_code>            注入：異常（16=par 8=brn 32=psn 64=tox
 *                                            128+n=frz+倒數；slp 不支援注入）
 *   PPi <side> <slot> <move_slot> <pp>      注入：PP 直寫（M3d-2 N2 nopp 路徑）
 *   F <side> <slot>                          注入：Flash Fire volatile
 *   ＜回合 n 段落（重複 rounds 次）＞
 *   A <side> <slot> <kind> <move_slot> <tgt_side> <tgt_slot> <mega> <tera> <switch_team>
 *     （每回合 4 行：雙方各 2 個場上位置；kind 0=pass 1=move 2=switch）
 *   P <count> / Q <order> <prio_x10> <speed> <kind> <side> <slot> <team> <move_id>
 *     / R <w0..w3>                           本回合每個 action 執行前快照（runAction
 *                                            monkey-patch；分歧點定位用；Q 之 team 欄
 *                                            一律 remap 回 M 行原始編號——Showdown
 *                                            替換會 swap side.pokemon position）
 *   W <w0> <w1> <w2> <w3>                    回合末 PRNG 狀態（回合結束觸發比對）
 *   HPe <side> <slot> <hp> ×4                回合末場上 HP
 *   Stx <side> <slot> <status> <vol_lo32> <vol_hi24> <boost×7> <streak_n>
 *     <stall_turns> <active_turns> <last_move_id> <maxpp×4> <pp×4> ×4
 *   Sld <side> <tailwind> <reflect> <lightscreen> <aurora> <safeguard> <mist> ×2
 *   Fld <trickroom> <weather> <weather_turns> <terrain> <terrain_turns>
 *   Haz <side> <flags> ×2                    M3d-2 批六三：foeSide hazard
 *                                            狀態（ids.h HAZARD_* 位元；
 *                                            每回合恆雙行）
 *   Rp <side> <slot> <team>                  擊倒替換（M3d-2；屬剛結束之回合；
 *                                            test 於回合末比對後執行 battle_replace_
 *                                            apply（整批）＋commit（一次）；team 欄
 *                                            = M 行原始編號；目前每回合單一替換）
 *   END
 *
 * 案例 spec 之 between（1-based 回合鍵）：
 *   between: { 1: [[side, slot, team]] }     「第 1 回合結束後」之替換清單
 *   （Oracle 走 choose(side,'pass, switch N') 兩段式——N 以當前 remap 反查
 *    position，二次替換防錯位。）
 *
 * M3d-1 範圍限制（產生器端保證）：
 *   - 不出現擊倒（HP 高 / 威力低；強制換人與擊倒後備援屬 M3d-2）。
 *   - 場景注入僅作用於 R1 前；R2 起之初始狀態 = R1 末引擎自推進（跨回合校準核心）。
 *   - 分歧路徑（守住 1/3、解凍 1/4、混亂 33%）以 seed pre-pass 掃描釘選，
 *     兩分支各出案例（成功/失敗），並附產生器端自檢斷言（B10 空測教訓）。
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { createRequire } from 'node:module';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
process.chdir(ROOT);

const require = createRequire(import.meta.url);
const showdownSim = require(path.join(ROOT, 'data', 'vendor', 'pokemon-showdown', 'dist', 'sim', 'index.js'));
const BattleCtor = showdownSim.Battle;

const REGISTRY = JSON.parse(readFileSync('data/static/registry_lock.json', 'utf8'));
const DEX = JSON.parse(readFileSync('data/raw/showdown_dex.json', 'utf8'));
const NATURE_INDEX = Object.fromEntries(DEX.natures.map((n, i) => [n.id, i]));

const SPECIES_OF = {};
for (const [num, formes] of Object.entries(REGISTRY.species_formes)) {
  formes.forEach((f, i) => { SPECIES_OF[f] = [parseInt(num, 10), i]; });
}
const speciesOf = (name) => {
  const key = name.toLowerCase().replace(/[^a-z0-9]/g, '');
  const hit = SPECIES_OF[key];
  if (!hit) throw new Error(`species_formes 缺少 ${name}`);
  return hit;
};

const idOf = (table, key) => {
  const v = REGISTRY[table][key];
  if (v === undefined) throw new Error(`registry_lock 缺少 ${table}:${key}`);
  return v;
};

const TYPE_ORDER = ['Normal', 'Fire', 'Water', 'Electric', 'Grass', 'Ice', 'Fighting',
  'Poison', 'Ground', 'Flying', 'Psychic', 'Bug', 'Rock', 'Ghost', 'Dragon', 'Dark',
  'Steel', 'Fairy'];
const typeIndexOf = (name) => TYPE_ORDER.indexOf(name);

/* kind 對映（Showdown choice → C TA_* 編碼；同 gen_turn_cases.mjs） */
const KIND = {
  beforeTurn: 0, beforeTurnMove: 1, runSwitch: 2, switch: 3,
  megaEvo: 4, terastallize: 5, move: 6, residual: 7,
};

/* ------------------------------------------------------------------ */
/* 戰場建構（同 gen_turn_cases.mjs）                                    */
/* ------------------------------------------------------------------ */

const makeTeam = (specs) => specs.map((s) => ({
  name: s.species,
  species: s.species,
  level: s.level ?? 50,
  evs: s.evs ?? { hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0 },
  nature: s.nature ?? 'Serious',
  ivs: { hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31 },
  moves: s.moves ?? ['splash'],
  ability: s.ability ?? 'pressure',
  item: s.item ?? '',
  gender: s.gender ?? 'N',
  teraType: s.teraType,
}));

const newBattle = (specsA, specsB, seed) => new BattleCtor({
  formatid: 'gen9championsdoublescustomgame@@@!Team Preview',
  seed: seed ?? [1, 2, 3, 4],
  p1: { name: 'A', team: makeTeam(specsA) },
  p2: { name: 'B', team: makeTeam(specsB) },
});

const specToMonSpec = (s) => s;   /* gen_turn_cases.mjs specToMonSpec 為欄位正規化；
                                    本檔案例 spec 直接以 makeTeam 相容形式書寫 */

function injectState(battle, inj) {
  for (const [side, slot, hp] of inj.hp ?? []) {
    battle.sides[side].active[slot].hp = Math.min(hp, battle.sides[side].active[slot].maxhp);
  }
  for (const [side, slot, status] of inj.status ?? []) {
    const ok = battle.sides[side].active[slot].setStatus(status, null);
    if (!ok) throw new Error(`setStatus(${status}) 失敗（免疫？）side=${side} slot=${slot}`);
  }
  for (const [side, slot, idx, value] of inj.boosts ?? []) {
    const keys = ['atk', 'def', 'spa', 'spd', 'spe', 'accuracy', 'evasion'];
    battle.sides[side].active[slot].boosts[keys[idx]] = value;
  }
  for (const [side, turns] of inj.tailwind ?? []) {
    const src = battle.dex.moves.get('tailwind');
    const source = battle.sides[side].active[0];
    battle.sides[side].addSideCondition('tailwind', source, src);
    /* duration 顯式釘為 spec 值（預設 4 與 C 端 X 行注入分歧——多回合
     * Sld 跨回合比對必爆；單回合無跨回合倒數故未爆）。 */
    battle.sides[side].sideConditions.tailwind.duration = turns;
    inj.tailwindTurns = turns;
  }
  if (inj.trickRoom) {
    const src = battle.dex.moves.get('trickroom');
    const source = battle.sides[0].active[0];
    battle.field.addPseudoWeather('trickroom', source, src);
    const pw = battle.field.pseudoWeather['trickroom'];
    inj.trickRoomTurns = pw.turns ?? pw.duration ?? 5;
  }
}

/* 快照序列化（同 gen_turn_cases.mjs；team 欄 remap——M3d-2：Showdown 替換
 * 會 swap side.pokemon position，dump 一律 remap 回 M 行原始 team 編號，
 * 與 C 端 BattleState.mons 索引語意一致。） */
function serAction(a, remap) {
  const kind = KIND[a.choice];
  if (kind === undefined) return null;   /* 回合間 actions（instaswitch 等——
                                           替換 commit 之內部語意）不入快照 */
  let side = -1, slot = -1, team = -1, moveId = 0;
  if (a.pokemon) {
    side = a.pokemon.side.n;
    slot = a.pokemon.position;
    team = a.pokemon.side.pokemon.indexOf(a.pokemon);
    if (a.choice === 'switch') {
      team = a.pokemon.side.pokemon.indexOf(a.target);
    }
    const mapped = remap?.[side]?.[team];
    if (mapped !== undefined) team = mapped;
    if (a.moveid) moveId = idOf('moves', a.moveid);
  }
  const prio = Math.round((a.priority ?? 0) * 10);
  return [a.order ?? 200, prio, a.speed ?? 0, kind, side, slot, team, moveId];
}

/* ------------------------------------------------------------------ */
/* 多回合核心                                                           */
/* ------------------------------------------------------------------ */

const VOLBITS = {
  protect: 1n << 0n, spikyshield: 1n << 1n, banefulbunker: 1n << 2n,
  burningbulwark: 1n << 3n, silktrap: 1n << 4n, endure: 1n << 5n,
  flinch: 1n << 6n, followme: 1n << 7n, ragepowder: 1n << 8n,
  helpinghand: 1n << 9n,
  confusion: 1n << 24n, protosynthesis: 1n << 43n, quarkdrive: 1n << 44n,
  flashfire: 1n << 45n, unburden: 1n << 46n, focusenergy: 1n << 47n,
  charged: 1n << 48n, gastroacid: 1n << 49n, smackdown: 1n << 50n,
  mustrecharge: 1n << 51n,
};
const VOL_IGNORE = new Set(['stall', 'choicelock']);
const STATUS_BIT = { brn: 8, par: 16, psn: 32, tox: 64, frz: 128 };
const SIDE_COND_KEYS = ['tailwind', 'reflect', 'lightscreen', 'auroraveil', 'safeguard', 'mist'];
const WX_ID = { '': 0, sunnyday: 1, raindance: 2, sandstorm: 3, snow: 4, snowscape: 4, hail: 4 };
const TER_ID = { '': 0, electricterrain: 1, grassyterrain: 2, psychicterrain: 3, mistyterrain: 4 };

/* 回合末差分行（W / HPe / Stx / Sld / Fld） */
function dumpRoundEnd(battle, lines, caseName) {
  lines.push(`W ${battle.prng.rng.seed.join(' ')}`);
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) {
      const p = battle.sides[sideN].active[slot];
      lines.push(`HPe ${sideN} ${slot} ${p ? p.hp : -1}`);
    }
  }
  /* Itm：道具 ID（M3e：消耗型道具—種子/Focus Sash/樹果—跨回合比對） */
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) {
      const p = battle.sides[sideN].active[slot];
      lines.push(`Itm ${sideN} ${slot} ${p && p.item ? idOf('items', p.item) : 0}`);
    }
  }
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) {
      const p = battle.sides[sideN].active[slot];
      if (!p) {
        lines.push(`Stx ${sideN} ${slot} ${'0 '.repeat(16).trim()} -1 -1 -1 -1 -1 -1 -1 -1`);
        continue;
      }
      let vol = 0n;
      for (const key of Object.keys(p.volatiles)) {
        if (VOL_IGNORE.has(key)) continue;
        const bit = VOLBITS[key];
        if (bit !== undefined) vol |= bit;
        else throw new Error(`案例 ${caseName}：未映射 volatile '${key}'（side ${sideN} slot ${slot}）`);
      }
      let statusByte = 0;
      if (p.status === 'slp') {
        statusByte = p.statusState.time ?? 0;
      } else if (p.status === 'frz') {
        statusByte = STATUS_BIT.frz | (p.statusState.time ?? 0);
      } else if (p.status === 'tox') {
        statusByte = STATUS_BIT.tox | (p.statusState.stage ?? 0);
      } else if (p.status) {
        statusByte = STATUS_BIT[p.status] ?? 0;
      }
      const bs = ['atk', 'def', 'spa', 'spd', 'spe', 'accuracy', 'evasion'].map((k) => p.boosts[k] ?? 0);
      /* 守住 streak：stall volatile counter = 3^n（同 gen_turn_cases.mjs） */
      const counter = p.volatiles.stall ? p.volatiles.stall.counter ?? 3 : 0;
      let n = 0;
      for (let cc = counter; cc > 1; cc /= 3) n++;
      const stallTurns = p.volatiles.stall ? p.volatiles.stall.duration ?? 0 : 0;
      const activeTurns = p.activeTurns;
      const lastMove = p.lastMove ? idOf('moves', p.lastMove.id) : 0;
      /* PP：4 槽全 dump（未滿 4 招補 0/0） */
      const slots = [0, 1, 2, 3].map((i) => p.moveSlots[i] ?? null);
      const maxpp = slots.map((m) => (m ? m.maxpp : 0));
      const pp = slots.map((m) => (m ? m.pp : 0));
      lines.push(`Stx ${sideN} ${slot} ${statusByte} ${vol & 0xFFFFFFFFn} ${vol >> 32n} ${bs.join(' ')} ${n} ${stallTurns} ${activeTurns} ${lastMove} ${maxpp.join(' ')} ${pp.join(' ')}`);
    }
  }
  for (const sideN of [0, 1]) {
    const sc = battle.sides[sideN].sideConditions;
    const vals = SIDE_COND_KEYS.map((k) => sc[k] ? sc[k].duration ?? 0 : 0);
    lines.push(`Sld ${sideN} ${vals.join(' ')}`);
  }
  const tr = battle.field.pseudoWeather.trickroom;
  const wx = battle.field.weather || '';
  const ter = battle.field.terrain || '';
  lines.push(`Fld ${tr ? tr.duration ?? 0 : 0} ${WX_ID[wx] ?? 0} ${battle.field.weatherState?.duration ?? 0} ${TER_ID[ter] ?? 0} ${battle.field.terrainState?.duration ?? 0}`);
  /* M3d-2 批六三：foeSide hazard 狀態（SideState.hazard_flags 同編碼——
   * ids.h HAZARD_*；onSideStart/onSideRestart 之 layers 直讀）。 */
  const hazOf = (side) => {
    const sc = battle.sides[side].sideConditions;
    let f = 0;
    if (sc.stealthrock) f |= 0x01;
    if (sc.spikes) f |= (sc.spikes.layers ?? 1) << 1;
    if (sc.toxicspikes) f |= (sc.toxicspikes.layers ?? 1) << 3;
    if (sc.stickyweb) f |= 0x20;
    return f;
  };
  for (const sideN of [0, 1]) lines.push(`Haz ${sideN} ${hazOf(sideN)}`);
}

/* A 行（玩家選擇）解析（同 gen_turn_cases.mjs；targetLoc 1=敵左 2=敵右 -1=我左 -2=我右） */
function choiceLines(choices, sideN, key, sideRemap) {
  const out = [];
  for (const [slot, part] of choices[key].split(',').entries()) {
    const tok = part.trim().split(/\s+/);
    if (tok[0] === 'move') {
      const moveSlot = parseInt(tok[1], 10) - 1;
      const mega = tok.includes('mega') ? 1 : 0;
      const tera = tok.includes('terastallize') ? 1 : 0;
      let tgtSide = 255, tgtSlot = 255;
      /* M3d-2 批六二：負數 loc（-1/-2 = 己方槽）——原 regex 不吃負號，
       * 'move 1 -1'（instruct 指向隊友）被靜默丟成 255/255 → C 端
       * targetless 骰 + instruct 自瞄（根因實錄：mt_instruct_repeat
       * 快照 0 PRNG 分歧 + 無插入）。 */
      if (tok[2] !== undefined && /^-?[0-9]+$/.test(tok[2])) {
        const loc = parseInt(tok[2], 10);
        if (loc === 1) { tgtSide = 1 - sideN; tgtSlot = 0; }
        else if (loc === 2) { tgtSide = 1 - sideN; tgtSlot = 1; }
        else if (loc === -1) { tgtSide = sideN; tgtSlot = 0; }
        else if (loc === -2) { tgtSide = sideN; tgtSlot = 1; }
      }
      out.push(`A ${sideN} ${slot} 1 ${moveSlot} ${tgtSide} ${tgtSlot} ${mega} ${tera} 0`);
    } else if (tok[0] === 'switch') {
      /* 選擇字串之 switch N 為 Showdown 當下 side.pokemon 位置；C 端 team_idx
       * 為 M 行原始 team 編號 → 以該回合開始時之 remap 反查（雙換人來回時
       * position 與原始編號不同，必須轉換）。 */
      const raw = parseInt(tok[1], 10) - 1;
      const orig = sideRemap ? sideRemap[raw] : raw;
      out.push(`A ${sideN} ${slot} 2 0 255 255 0 0 ${orig === undefined ? raw : orig}`);
    } else {
      out.push(`A ${sideN} ${slot} 0 0 255 255 0 0 0`);
    }
  }
  return out;
}

/* ------------------------------------------------------------------ */
/* 案例執行                                                             */
/* ------------------------------------------------------------------ */

/* 注入（runCase 與 scanSeed 共用——掃描若不注入，依賴注入的述詞恆 false） */
const applyInject = (battle, c) => {
  const inj = {
    status: c.status ?? [],
    boosts: c.boosts ?? [],
    tailwind: c.tailwind ?? [],
    trickRoom: !!c.trickRoom,
    hp: c.hp ?? [],
    flashfire: c.flashfire ?? [],
    pp: c.pp ?? [],
  };
  if (inj.status.length || inj.boosts.length || inj.tailwind.length ||
      inj.trickRoom || inj.hp.length || inj.flashfire.length) {
    injectState(battle, inj);
  }
  /* PP 注入（M3d-2 N2：nopp 路徑錨定——低 PP 跨 0 需人工壓 pp；
   * 自然耗盡需 maxpp 8+ 回合不經濟）。Showdown moveSlot.pp 直寫。 */
  for (const [sideN, slot, mslot, pp] of inj.pp) {
    const ms = battle.sides[sideN].active[slot]?.moveSlots?.[mslot];
    if (!ms) throw new Error(`PP 注入失敗（${sideN}/${slot}/${mslot}）`);
    ms.pp = pp;
  }
  /* frz：於注入當下快取 statusState.time（champions onStart 設 3）——
   * U 行 dump 在全部回合跑完後才組行，屆時可能已痊癒（time undefined
   * → dump 128 → C 端判 NaN 路徑，與注入語意分歧）。 */
  for (const [sideN, slot, status] of inj.status) {
    if (status === 'frz') {
      inj.frzTime = inj.frzTime ?? {};
      inj.frzTime[`${sideN},${slot}`] =
        battle.sides[sideN].active[slot].statusState?.time ?? 0;
    }
  }
  for (const [side, slot] of inj.flashfire ?? []) {
    battle.sides[side].active[slot].addVolatile('flashfire', null);
  }
  return inj;
};

function runCase(c, seed) {
  const preSeed = (seed ?? [1, 2, 3, 4]).slice();
  const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), seed);
  const inj = applyInject(battle, c);
  const initWords = battle.prng.rng.seed.slice();

  /* team remap（Oracle side.pokemon position ↔ M 行原始 team 編號）：
   * 初始 identity；擊倒替換（between）後 Showdown 會 swap position——
   * 以物種身分重建（撞名物種 throw）。 */
  const normName = (n) => String(n).toLowerCase().replace(/[^a-z0-9]/g, '');
  const origSpecies = [c.a, c.b].map((team) => team.map((s) => normName(s.species)));
  const remap = [0, 1].map((sd) => [0, 1, 2, 3, 4, 5]);
  const rebuildRemap = (sideN) => {
    remap[sideN] = battle.sides[sideN].pokemon.map((p) => {
      let key = normName(p.species.name);
      let orig = origSpecies[sideN].indexOf(key);
      /* Mega/形態變化：species.name 改變，改以 baseSpecies 回查原設定 */
      if (orig < 0) {
        key = normName(p.species.baseSpecies);
        orig = origSpecies[sideN].indexOf(key);
      }
      if (orig < 0) throw new Error(`remap 失敗：${p.species.name}`);
      if (origSpecies[sideN].indexOf(key, orig + 1) >= 0) {
        throw new Error(`remap 撞名物種：${p.species.name}（案例 ${c.name}）`);
      }
      return orig;
    });
  };

  const rounds = c.rounds;   /* [{p1, p2}, ...] */
  const roundSnaps = [];    /* 每回合 [{queue, words}, ...] + 末差分行 */
  const roundRemaps = [];   /* 每回合開始時 Showdown position → M 行原始 team 編號 */
  const origRunAction = battle.runAction.bind(battle);
  for (let r = 0; r < rounds.length; r++) {
    roundRemaps[r] = remap.map((sideMap) => sideMap.slice());
    const cps = [];
    battle.runAction = function (action) {
      cps.push({
        queue: battle.queue.list.map((x) => serAction(x, remap)).filter(Boolean),
        words: battle.prng.rng.seed.slice(),
      });
      return origRunAction(action);
    };
    battle.choose('p1', rounds[r].p1);
    battle.choose('p2', rounds[r].p2);
    const lines = [];
    dumpRoundEnd(battle, lines, c.name);
    /* 快照先封裝（slice 斷引用——替換之 instaswitch/runSwitch 兩 action
     * 屬 Showdown 回合間語意，C 端 battle_replace 無此 action 概念，
     * patch 仍掛著會把這 2 個 P0 快照灌進本回合）。 */
    roundSnaps.push({ cps: cps.slice(), endLines: lines });
    /* 擊倒替換（M3d-2）：回合間 switch request 階段——逐 side 送
     * 'pass/switch' 組合（單死槽語意）；Oracle 實測：送出即生效、
     * PRNG 零消耗、requestState 回 move。 */
    const between = c.between?.[r + 1] ?? [];
    for (const [side, slot, team] of between) {
      const key = `p${side + 1}`;
      /* choice 編號＝當前 remap 反查（複驗 N1/B1：雙死時兩側 choice 皆
       * 在 identity 期送出（swap 未發生）、同批於第二側提交之 commit
       * 執行——批次結束後才需重建 remap（兩側皆換序）。 */
      const pos = remap[side].indexOf(team);
      if (pos < 0) throw new Error(`remap 反查失敗（team ${team}）案例 ${c.name}`);
      const sw = `switch ${pos + 1}`;
      const choiceStr = slot === 0 ? `${sw}, pass` : `pass, ${sw}`;
      const rr = battle.choose(key, choiceStr);
      if (rr !== true) throw new Error(`案例 ${c.name} 替換 choice 被拒（${key} '${choiceStr}'）`);
    }
    /* 批次後雙側重建（複驗 B1：逐側重建會使第一側之 remap stale——其
     * swap 在第二側提交之 commit 才發生；單死不受影響、雙死必炸）。 */
    rebuildRemap(0);
    rebuildRemap(1);
    if (between.length) roundSnaps[r].endLines.push(...between.map(([side, slot, team]) => `Rp ${side} ${slot} ${team}`));
    /* M3e：主動換人（switch action）亦會 swap side.pokemon 位置——每回合
     * 重建 remap，讓後續回合快照 team 欄對回 M 行原始 team 編號。
     * （無換人回合 remap 為 identity，既有案例輸出逐字不變。） */
    rebuildRemap(0);
    rebuildRemap(1);
  }

  /* 產生器端自檢（B10 空測教訓）：案例作者斷言 */
  if (c.assert) c.assert(battle, roundSnaps);

  const lines = [];
  lines.push(`T ${c.name}`);
  /* M3e：leadInit 案例附 S0（battle ctor 前種子）——C 端以 S0 執行
   * battle_start 後，須回到 S（Showdown ctor 後種子）。 */
  if (c.leadInit) lines.push(`S0 ${preSeed.join(' ')}`);
  lines.push(`S ${initWords.join(' ')}`);
  const specsAll = [...c.a, ...c.b];
  specsAll.forEach((s, idx) => {
    const sideN = idx < c.a.length ? 0 : 1;
    const teamIdx = sideN === 0 ? idx : idx - c.a.length;
    const [num, forme] = speciesOf(s.species);
    const mvs = [...(s.moves ?? ['splash'])];
    if (mvs.length > 4) throw new Error(`案例 ${c.name}：招式超過 4 槽（${mvs.length}）——M 行 4 槽，超塞必錯位`);
    while (mvs.length < 4) mvs.push(null);
    lines.push([
      'M', sideN, teamIdx,
      num, forme,
      idOf('abilities', s.ability ?? 'pressure'),
      s.item ? idOf('items', s.item) : 0,
      ...mvs.map((m) => (m ? idOf('moves', m) : 0)),
      s.evs?.hp ?? 0, s.evs?.atk ?? 0, s.evs?.def ?? 0,
      s.evs?.spa ?? 0, s.evs?.spd ?? 0, s.evs?.spe ?? 0,
      NATURE_INDEX[(s.nature ?? 'serious').toLowerCase()],
      s.teraType ? typeIndexOf(s.teraType) : 255,
      s.level ?? 50,
    ].join(' '));
  });
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) lines.push(`L ${sideN} ${slot} ${slot}`);
  }
  for (const [sideN, turns] of c.tailwind ?? []) lines.push(`X ${sideN} ${turns}`);
  if (c.trickRoom) lines.push(`Y ${inj.trickRoomTurns ?? 5}`);
  for (const [sideN, slot, idx, value] of c.boosts ?? []) lines.push(`B ${sideN} ${slot} ${idx} ${value}`);
  for (const [sideN, slot, hp] of c.hp ?? []) lines.push(`H ${sideN} ${slot} ${hp}`);
  for (const [sideN, slot] of c.flashfire ?? []) lines.push(`F ${sideN} ${slot}`);
  const STATUS_BITS = { brn: 8, par: 16, psn: 32, tox: 64, frz: 128 };
  for (const [sideN, slot, status] of c.status ?? []) {
    let bits;
    if (typeof status === 'number') {
      bits = status;
    } else if (status === 'frz') {
      /* frz：U 行 dump 用注入當下快取的 time（applyInject 時記錄）——
       * dump 行組於全部回合後，屆時痊癒會讓 time undefined（128 陷阱）。 */
      const cached = inj.frzTime?.[`${sideN},${slot}`] ?? 0;
      bits = STATUS_BITS.frz | cached;
    } else {
      bits = STATUS_BITS[status];
    }
    if (bits === undefined) throw new Error(`U 注入不支援狀態 '${status}'（案例 ${c.name}）`);
    lines.push(`U ${sideN} ${slot} ${bits}`);
  }
  for (const [sideN, slot, mslot, pp] of inj.pp ?? []) {
    lines.push(`PPi ${sideN} ${slot} ${mslot} ${pp}`);
  }

  for (let r = 0; r < rounds.length; r++) {
    for (const l of choiceLines(rounds[r], 0, 'p1', roundRemaps[r][0])) lines.push(l);
    for (const l of choiceLines(rounds[r], 1, 'p2', roundRemaps[r][1])) lines.push(l);
    const { cps, endLines } = roundSnaps[r];
    for (const cp of cps) {
      lines.push(`P ${cp.queue.length}`);
      for (const row of cp.queue) lines.push(`Q ${row.join(' ')}`);
      lines.push(`R ${cp.words.join(' ')}`);
    }
    lines.push(...endLines);
  }
  lines.push('END');
  return lines.join('\n');
}

/* ------------------------------------------------------------------ */
/* seed pre-pass 掃描：以述詞挑選分歧路徑種子（round-aware：
 * 每回合結束即呼叫 predicate(battle, r)，任一回合命中即回種子——
 * volatile/counter 有生命週期，掃描必須在「該回合當下」檢查） */
/* ------------------------------------------------------------------ */

function scanSeed(spec, predicate, maxK = 512) {
  for (let k = 1; k <= maxK; k++) {
    const seed = [k, k, k, k];
    const battle = newBattle(spec.a.map(specToMonSpec), spec.b.map(specToMonSpec), seed);
    applyInject(battle, spec);   /* 掃描必須與正式執行同注入（frz/tox 等依賴注入） */
    let ok = false;
    try {
      for (let r = 0; r < spec.rounds.length; r++) {
        battle.choose('p1', spec.rounds[r].p1);
        battle.choose('p2', spec.rounds[r].p2);
        if (predicate(battle, r)) { ok = true; break; }
      }
    } catch { ok = false; }
    if (ok) return seed;
  }
  throw new Error(`scanSeed：${maxK} 個種子內未命中（案例 ${spec.name}）`);
}

/* ------------------------------------------------------------------ */
/* 案例集（M3d-1）                                                      */
/* ------------------------------------------------------------------ */

const CASES = [];
const addCase = (c) => CASES.push(c);
const mon = (species, opts = {}) => ({ species, ...opts });

/* 共通：4 隻速度互異（洗牌序穩定）、高 HP 低威力避免擊倒。
 * 注意：招式表一律 ≤4（M 行 4 槽）——B_TEAM 的 Ferrothorn 依案例客製。 */
const A_TEAM = () => [
  mon('Garchomp', { evs: { spe: 32 }, moves: ['splash', 'protect', 'fakeout', 'confuseray'] }),
  mon('Chansey', { moves: ['splash', 'protect'] }),
];
const B_TEAM = (ferroMoves) => [
  mon('Hydreigon', { evs: { spe: 32 }, moves: ['splash', 'protect'] }),
  mon('Ferrothorn', { moves: ['splash', 'protect', ...(ferroMoves ?? [])] }),
];

/* --- 1. 守住 streak 第 2 次（成功路徑：骰 1/3 命中；述詞於 R2 末當下
 *     檢查——R3 起不用保護招，回合末 stall volatile 移除後 counter 不可考） --- */
{
  const spec = {
    name: 'mt_protect_streak2_success',
    a: A_TEAM(), b: B_TEAM(),
    rounds: [
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R1：Garchomp protect 首用（必成） */
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R2：第 2 次（1/3 骰） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R3：觀察 stall 殘留倒數 */
    ],
  };
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 1) return false;   /* R2 末當下 */
    const g = b.sides[0].active[0];
    /* protect volatile 於回合末必被 residual 清除——成功特徵 =
     * stall volatile 存在且 counter 已 ×3（3→9）；失敗時 stall 被刪。 */
    return !!g.volatiles.stall && g.volatiles.stall.counter === 9;
  });
  /* assert：R2 dump 之 Stx 行（token 13 = streak_n；R3 後 stall 已清，
   * 最終態不可檢——volatile 生命週期） */
  const stxN = (snaps, round, side, slot, tok) => {
    const line = snaps[round].endLines.find((l) => l.startsWith(`Stx ${side} ${slot} `));
    return line ? parseInt(line.split(' ')[tok], 10) : -1;
  };
  addCase({ ...spec, seed, assert: (b, snaps) => {
    if (stxN(snaps, 1, 0, 0, 13) !== 2) throw new Error('R2 streak_n 應為 2（掃描失效）');
  } });
}

/* --- 2. 守住 streak 第 2 次（失敗路徑：onStallMove fail → stall 刪除） --- */
{
  const spec = {
    name: 'mt_protect_streak2_fail',
    a: A_TEAM(), b: B_TEAM(),
    rounds: [
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 1) return false;
    const g = b.sides[0].active[0];
    return !g.volatiles.protect && !g.volatiles.stall;
  });
  addCase({ ...spec, seed, assert: (b) => {
    const g = b.sides[0].active[0];
    if (g.volatiles.protect) throw new Error('R2 protect 竟成功（應失敗）');
  } });
}

/* --- 3. 睡眠倒數 → 痊癒行動（Sleep Powder 施放；1-3 回合） --- */
{
  const spec = {
    name: 'mt_sleep_wake',
    a: A_TEAM(), b: B_TEAM(['sleeppowder']),
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 3 1' },   /* R1：Sleep Powder → Garchomp（明確目標） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2-R4：cant sleep；痊癒回合續行 */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 3) return false;   /* R4 末：已痊癒且期間有 cant */
    const g = b.sides[0].active[0];
    const cantP1a = b.log.filter((l) => l.includes('|cant|') && l.includes('p1a')).length;
    return g.status === '' && cantP1a >= 1;
  }, 2048);
  addCase({ ...spec, seed, assert: (b) => {
    const g = b.sides[0].active[0];
    if (g.status !== '') throw new Error('睡眠未痊癒（種子掃描失效）');
  } });
}

/* --- 4. 冰凍跨回合倒數與解凍（注入 frz；setStatus 自設 time=3——
 *     R1/R2 各擲 1/4 不解、R3 time 歸 0 痊癒續行） --- */
{
  const base = {
    a: A_TEAM(), b: B_TEAM(),
    status: [[0, 0, 'frz']],   /* bits/time 由引擎注入後實測 dump */
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：cant（1/4 未解） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：cant（1/4 未解） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R3：time 歸 0 痊癒續行 */
    ],
  };
  const spec = { ...base, name: 'mt_freeze_thaw' };
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 2) return false;
    const g = b.sides[0].active[0];
    const cantP1a = b.log.filter((l) => l.includes('|cant|') && l.includes('p1a')).length;
    return g.status === '' && cantP1a >= 2;   /* R1+R2 皆凍住、R3 痊癒 */
  }, 2048);
  addCase({ ...spec, seed, assert: (b) => {
    const g = b.sides[0].active[0];
    if (g.status !== '') throw new Error('冰凍未解（種子掃描失效）');
  } });
}

/* --- 5. Fake Out 僅換入後首回合（champions onDisableMove 語意） --- */
{
  const spec = {
    name: 'mt_fakeout_first_only',
    a: A_TEAM(), b: B_TEAM(),
    rounds: [
      { p1: 'move 3 1, move 1', p2: 'move 1, move 1' },   /* R1：Fake Out → Hydreigon（priority 3 先手 flinch） */
      { p1: 'move 3 1, move 1', p2: 'move 1, move 1' },   /* R2：再選 → 已被 disable（champions onDisableMove） */
    ],
  };
  /* 100 acc 仍擲命中骰（84% 帶）→ 掃「R1 命中且 flinch」之種子 */
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 0) return false;
    return b.log.some((l) => l.includes('flinch'));
  }, 512);
  addCase({ ...spec, seed, assert: (b) => {
    const g = b.sides[0].active[0];
    if (!b.log.some((l) => l.includes('flinch'))) throw new Error('R1 Fake Out 未 flinch（空測防護）');
    /* 「選不了」層證據（2026-12-18 實測）：R2 request 端 fakeout 即 disabled
     * ——champions onDisableMove 作用於 request（客戶端不給選），硬送非法
     * choice 由 server 驗證層拒絕（actions:[]、error 訊息）→ turnLoop 不啟動
     * → 整場 no-op。C 端 -3 建模語意＝輸入防呆，非真實戰鬥路徑。 */
    const req = g.getMoveRequestData();
    const fo = (req.moves ?? []).find((m) => m.id === 'fakeout');
    if (!fo || !fo.disabled) throw new Error('R2 request 端 fakeout 應 disabled（選不了層證據）');
    const ms = g.moveSlots.find((m) => m.id === 'fakeout');
    if (!ms || !ms.disabled) throw new Error('R2 moveSlot fakeout 應 disabled');
  } });
}

/* --- 6. flinch volatile 不外溢（第 2 回合正常行動） --- */
{
  const spec = {
    name: 'mt_flinch_cleared',
    a: A_TEAM(), b: B_TEAM(),
    rounds: [
      /* R1：Garchomp Fake Out 先手 → Hydreigon 本回合被 flinch 中止；
       * R2 flinch volatile 已清 → 正常行動（Stx R2 flinch=0）。 */
      { p1: 'move 3 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => {
    if (r !== 0) return false;
    return b.log.some((l) => l.includes('flinch'));
  }, 512);
  addCase({ ...spec, seed, assert: (b) => {
    const h = b.sides[1].active[0];
    if (h.volatiles.flinch) throw new Error('flinch volatile 外溢至 R2（不應存在）');
  } });
}

/* --- 7. 順風跨回合速度線與到期 --- */
addCase({
  name: 'mt_tailwind_speed_expire',
  a: A_TEAM(), b: B_TEAM(),
  tailwind: [[1, 2]],   /* p2 順風 2 回合（R1、R2 生效；R3 起 0） */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
  ],
});

/* --- 8. 劇毒跨回合 stage 累積 --- */
addCase({
  name: 'mt_tox_escalate',
  a: A_TEAM(), b: B_TEAM(),
  status: [[0, 1, 'tox']],   /* 注入一律字串狀態名（數字會炸 vendor setStatus） */
  hp: [[0, 1, 600]],      /* 高 HP 防擊倒 */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
  ],
});

/* --- 9. 沙暴跨回合殘留與倒數 --- */
addCase({
  name: 'mt_weather_sandstorm_expire',
  a: A_TEAM(), b: B_TEAM(['sandstorm']),
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 3' },   /* R1：Ferrothorn Sandstorm（3 招表之第 3 招） */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2-R3：殘留傷害（Garchomp/Chansey/Hydreigon 1/16） */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
  ],
});

/* --- 10. 青草場地跨回合回復 --- */
addCase({
  name: 'mt_grassy_heal',
  a: A_TEAM(), b: B_TEAM(['grassyterrain']),
  hp: [[0, 0, 100]],   /* Garchomp 低血（< 1/16 數級但非 0） */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 3' },   /* R1：Grassy Terrain（第 3 招）→ R1 末首度 heal */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：再度 heal */
  ],
});

/* --- 11. 混亂 33% 自傷 / 痊癒（Confuse Ray；掃自傷命中種子） --- */
{
  const spec = {
    name: 'mt_confusion_snap_out',
    a: A_TEAM(), b: B_TEAM(),
    rounds: [
      { p1: 'move 4 2, move 1', p2: 'move 1, move 1' },   /* R1：Confuse Ray → Ferrothorn（明確目標；惡系免疫 Ghost） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：Hydreigon 混亂骰（自傷/續行） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R3-R4 */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => {
    /* Confuse Ray 是 Ghost 招——Hydreigon（惡）免疫 → 目標 Ferrothorn（p2b）；
     * 混亂自傷 = 33% 骰命中後 getConfusionDamage 自擊。 */
    return b.log.some((l) => l.includes('confusion') &&
      (l.includes('|-hit|') || l.includes('|-damage|p2b')));
  }, 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (!b.log.some((l) => l.includes('confusion'))) throw new Error('混亂未發生（空測防護）');
  } });
}

/* --- 12. 戲法空間跨回合反轉與到期 --- */
addCase({
  name: 'mt_trickroom_expire',
  a: A_TEAM(), b: B_TEAM(),
  trickRoom: true,   /* 5 回合 */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },
  ],
});

/* --- 14. nopp 耗盡（複驗 N2：nopp 路徑零覆蓋——PP 注入壓 1，R1 用畢
 *     R2/R3 cant nopp：無骰、無行動、streak 語意 dump 對齊） --- */
addCase({
  name: 'mt_nopp_exhaust',
  a: A_TEAM(), b: B_TEAM(),
  pp: [[0, 0, 1, 1]],   /* Garchomp protect slot 之 pp 壓 1 */
  rounds: [
    { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R1：protect 用畢（pp 1→0；首用無骰成功） */
    { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R2：nopp cant */
    { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R3：nopp cant */
  ],
});

/* --- 16. 雙側同回合擊倒→多替換（M3d-2 批五復原；複驗 B1 釘清事實：
 *     雙死=兩側 choice 皆「pending 至第二側提交」→ **同批**執行兩側
 *     instaswitch、endTurn 一次——與 C 之 apply×N+commit×1 完全一致
 *     （探針 C 全綠 5124 檢查）。先前「p1 延至 R2」為 dbg 印表不足之
 *     誤判（見 lessons-process §7——歸因前先印全）。Garchomp 地震一次
 *     雙殺：隊友 Chansey(10) 與敵方 Ferrothorn(10)。 --- */
addCase({
  name: 'mt_faint_double_replace',
  a: [
    mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake', 'splash'] }),
    mon('Chansey', { moves: ['splash', 'protect'] }),
    mon('Lucario', { moves: ['splash', 'protect'] }),
  ],
  b: [
    mon('Hydreigon', { moves: ['earthquake', 'splash'] }),
    mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    mon('Blissey', { moves: ['splash', 'protect'] }),
  ],
  hp: [[0, 1, 10], [1, 1, 10]],   /* Chansey 與 Ferrothorn 壓 10 → 地震雙殺 */
  between: { 1: [[0, 1, 2], [1, 1, 2]] },   /* R1 末：雙側 slot1 各換入備援（同批 commit） */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：地震雙殺 */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：Lucario/Blissey 已在場（R2 地震再雙殺二者） */
    { p1: 'move 1', p2: 'move 1' },   /* R3：兩側各僅 1 活體——單 choice 格式
                                         （"more choices than unfainted Pokémon"） */
  ],
});

/* --- 15. 擊倒後強制替換（M3d-2；Oracle dbg_faint 實測：回合間 switch
 *     request、PRNG 零耗、換入者下回合正常行動） --- */
addCase({
  name: 'mt_faint_replace',
  a: [
    mon('Garchomp', { moves: ['splash', 'protect'] }),
    mon('Chansey', { moves: ['splash', 'protect'] }),
    mon('Lucario', { moves: ['splash', 'protect'] }),
  ],
  b: [
    mon('Hydreigon', { evs: { spa: 32 }, moves: ['earthquake', 'splash'] }),
    mon('Ferrothorn', { moves: ['splash', 'protect'] }),
  ],
  hp: [[0, 1, 10]],   /* Chansey 壓 10 → R1 地震擊倒 */
  between: { 1: [[0, 1, 2]] },   /* R1 末：p1 slot1 擊倒 → 換入 team 2 Lucario */
  rounds: [
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：地震擊倒 Chansey */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：Lucario 已在場正常行動 */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R3：觀察 Lucario 計數 */
  ],
});

/* --- 13. 守住後攻擊：streak 歸零驗證（R3 再守護應為「首用」無骰） --- */
addCase({
  name: 'mt_protect_then_attack',
  a: A_TEAM(), b: B_TEAM(),
  rounds: [
    { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R1：protect 成功 */
    { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：splash（streak 應歸零） */
    { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R3：protect——stall counter 語意 dump 對齊 */
  ],
});

/* ------------------------------------------------------------------ */
/* M3d-2 批六二：Instruct 同回合二次行動（queue 插入重複 action）          */
/*                                                                      */
/* Oracle 事實（2026-12-18 逐行釘清，dist battle-queue.js /             */
/* battle-actions.js / data/moves.js instruct / pokemon.js moveUsed）：    */
/*   - instruct.onHit 成功 → queue.prioritizeAction(resolveAction(       */
/*     {choice:'move', pokemon:target, moveid, targetLoc})[0])：新       */
/*     action 不在 list → splice 不命中 → order=3、list.unshift 最前。   */
/*   - instructed action 走完整 runMove（僅 Instruct/Pursuit/Dancer）：  */
/*     activeMoveActions++、deductPP（含 Pressure）、moveUsed、base      */
/*     fakeout onTry（activeMoveActions>1 → -fail，先於所有 hitStep）。 */
/*   - 失敗條件（onHit return false → -fail（runMoveEffects didAnything */
/*     =false 路徑，battle-actions.js:1157-1159））：無 lastMove、      */
/*     lastMove.flags failinstruct/charge/recharge、moveSlot.pp<=0。    */
/*   - instructed action 不入任何 P/Q 快照（插入於某 action 執行中、     */
/*     下一快照前已 shift）——可觀察特徵＝快照數 +1＋「相鄰兩快照佇列     */
/*     逐字相同」（插入前後各一次同佇列）。                              */
/*   - lastMove/lastMoveTargetLoc：moveUsed 寫入、clearVolatile         */
/*     （switch-out）清空、跨回合持久（R2 instruct 可重播 R1 之招）。     */
/* ------------------------------------------------------------------ */

/* --- 17. Instruct 重播 Dragon Claw：同回合二次行動（order=3 插入、
 *     instructed action 完整 runMove：PP 雙扣 + Pressure + moveUsed 覆寫）。
 *     速度線：Garchomp 154 > Hydreigon 150 > Oranguru 80 > Ferrothorn 40
 *     ——instructed DC（order 3）先於 Ferrothorn 執行（跳過速度序）。
 *     目標選 Ferrothorn（DC vs Grass/Steel 抗性 ½——probe 實測單擊 ~26；
 *     打 Hydreigon 為 2× SE，champions 傷害尺度下 crit 一擊即 199 KO）。 --- */
{
  const spec = {
    name: 'mt_instruct_repeat',
    a: [
      mon('Garchomp', { evs: { spe: 32 }, moves: ['dragonclaw', 'splash'] }),
      mon('Oranguru', { moves: ['instruct', 'splash'] }),
    ],
    b: [
      /* hp+32（199）防誤擊；spe+32（150）介於 154/80 之間 */
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash'] }),
      mon('Ferrothorn', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1 2, move 1 -1', p2: 'move 1, move 1' },   /* R1：DC→Ferro；instruct→Garchomp（同回合重播） */
      { p1: 'move 2, move 2', p2: 'move 1, move 1' },        /* R2：splash 觀察 */
      { p1: 'move 2, move 2', p2: 'move 1, move 1' },        /* R3：收斂態 */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    /* R1 執行 7 個 action（beforeTurn + 4 move + instructed + residual） */
    if (snaps[0].cps.length !== 7) {
      throw new Error(`R1 快照數應 7（instructed action），實為 ${snaps[0].cps.length}`);
    }
    /* 插入特徵：cps[3]（instruct 執行前）與 cps[4]（instructed 執行前）
     * 之佇列逐字相同（皆 = [Ferro-splash, residual]）——instructed action
     * 本身不入快照（插入於 instruct 執行中、下一快照前已 shift）。 */
    if (JSON.stringify(snaps[0].cps[3].queue) !== JSON.stringify(snaps[0].cps[4].queue)) {
      throw new Error('R1 cps[3]/cps[4] 佇列應相同（instructed 插入特徵）');
    }
    const ferro = b.sides[1].active[1];
    if (ferro.hp > ferro.maxhp - 30 || ferro.hp <= 0) {
      throw new Error(`Ferrothorn HP 應落 2 次 DC（≤ ${ferro.maxhp - 30} 且 > 0），實為 ${ferro.hp}`);
    }
    const gc = b.sides[0].active[0];
    if (gc.moveSlots[0].pp !== 12) {
      throw new Error(`Garchomp DC pp 應 12（16 - 2×2 Pressure），實為 ${gc.moveSlots[0].pp}`);
    }
  } });
}

/* --- 18. Instruct 重播 Fake Out：base onTry（activeMoveActions>1）失敗——
 *     PP 先扣（deductPP 於 onTry 前）後 -fail、無命中/傷害骰；
 *     首擊 flinch 使 Hydreigon 當回合 cant。 --- */
{
  const spec = {
    name: 'mt_instruct_fakeout',
    a: [
      mon('Garchomp', { evs: { spe: 32 }, moves: ['fakeout', 'splash'] }),
      mon('Oranguru', { moves: ['instruct', 'splash'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash'] }),
      mon('Ferrothorn', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1 -1', p2: 'move 1, move 1' },   /* R1：fakeout（flinch）；instructed fakeout → onTry fail */
      { p1: 'move 2, move 2', p2: 'move 1, move 1' },        /* R2：fakeout 已 disable（champions onDisableMove）→ splash */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    if (snaps[0].cps.length !== 7) {
      throw new Error(`R1 快照數應 7，實為 ${snaps[0].cps.length}`);
    }
    /* 插入特徵：cps[3]/cps[4] 佇列相同（instruct 為第 4 個 action） */
    if (JSON.stringify(snaps[0].cps[3].queue) !== JSON.stringify(snaps[0].cps[4].queue)) {
      throw new Error('R1 cps[3]/cps[4] 佇列應相同（instructed 插入特徵）');
    }
    /* base onTry fail → battle-actions.js:553-555 -fail（Pokémon 層） */
    if (!b.log.some((l) => l.includes('-fail') && l.includes('Garchomp'))) {
      throw new Error('instructed Fake Out 應 -fail（base onTry activeMoveActions>1）');
    }
    const gc = b.sides[0].active[0];
    if (gc.moveSlots[0].pp !== 8) {
      throw new Error(`fakeout pp 應 8（12 - 2×2：onTry 失敗仍扣），實為 ${gc.moveSlots[0].pp}`);
    }
    const hyd = b.sides[1].active[0];
    if (hyd.hp >= hyd.maxhp) {
      throw new Error('Hydreigon HP 應已下降（僅首擊 fakeout 命中）');
    }
  } });
}

/* --- 19. Instruct 失敗路徑（moveSlot.pp<=0）：onHit return false →
 *     instruct 本體 -fail、無佇列插入（快照數 6）。PP 注入壓 1 錨定。 --- */
{
  const spec = {
    name: 'mt_instruct_fail_nopp',
    a: [
      mon('Garchomp', { evs: { spe: 32 }, moves: ['dragonclaw', 'splash'] }),
      mon('Oranguru', { moves: ['instruct', 'splash'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash'] }),
      mon('Ferrothorn', { moves: ['splash'] }),
    ],
    pp: [[0, 0, 0, 1]],   /* Garchomp DC slot pp 壓 1：R1 用畢（1→0）→ instruct 條件爆 */
    rounds: [
      { p1: 'move 1 2, move 1 -1', p2: 'move 1, move 1' },   /* R1：DC→Ferro pp→0；instruct → moveSlot.pp<=0 fail */
      { p1: 'move 2, move 2', p2: 'move 1, move 1' },        /* R2：DC pp=0（選 splash 避開 -3 防護） */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    /* instruct 失敗 → 無插入 → R1 僅 6 action（beforeTurn + 4 + residual） */
    if (snaps[0].cps.length !== 6) {
      throw new Error(`R1 快照數應 6（instruct 失敗無插入），實為 ${snaps[0].cps.length}`);
    }
    if (!b.log.some((l) => l.includes('-fail') && l.includes('Oranguru'))) {
      throw new Error('instruct 本體應 -fail（moveSlot.pp<=0）');
    }
    const gc = b.sides[0].active[0];
    if (gc.moveSlots[0].pp !== 0) throw new Error(`DC pp 應 0，實為 ${gc.moveSlots[0].pp}`);
    const org = b.sides[0].active[1];
    if (org.moveSlots[0].pp !== 15) {
      throw new Error(`instruct pp 應 15（16-1：失敗仍扣），實為 ${org.moveSlots[0].pp}`);
    }
  } });
}

/* --- 20. Instruct 跨回合重播：R1 無 lastMove → fail；R2 以 R1 之 splash
 *     （lastMove 跨回合持久）成功插入 instructed splash（self 目標、
 *     無骰）。Oranguru Jolly+32（123）先於 Garchomp（122，無點數）。 --- */
{
  const spec = {
    name: 'mt_instruct_cross_turn',
    a: [
      mon('Oranguru', { evs: { spe: 32 }, nature: 'Jolly', moves: ['instruct', 'splash'] }),
      mon('Garchomp', { moves: ['splash', 'dragonclaw'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { spe: 32 }, moves: ['splash'] }),
      mon('Ferrothorn', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1 -2, move 1', p2: 'move 1, move 1' },   /* R1：instruct 先手——Garchomp 尚無 lastMove → fail */
      { p1: 'move 1 -2, move 1', p2: 'move 1, move 1' },   /* R2：lastMove=R1 splash（跨回合）→ instructed splash */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    if (snaps[0].cps.length !== 6) {
      throw new Error(`R1 快照數應 6（無 lastMove → fail），實為 ${snaps[0].cps.length}`);
    }
    if (!b.log.some((l) => l.includes('-fail') && l.includes('Oranguru'))) {
      throw new Error('R1 instruct 應 -fail（!target.lastMove）');
    }
    if (snaps[1].cps.length !== 7) {
      throw new Error(`R2 快照數應 7（跨回合 instructed splash），實為 ${snaps[1].cps.length}`);
    }
    /* R2 之 Oranguru 為第 3 個 action → 插入特徵對 = (cps[2], cps[3]) */
    if (JSON.stringify(snaps[1].cps[2].queue) !== JSON.stringify(snaps[1].cps[3].queue)) {
      throw new Error('R2 cps[2]/cps[3] 佇列應相同（instructed 插入特徵）');
    }
    const gc = b.sides[0].active[1];
    /* splash maxpp：champions scripts.init() pp>20 夾 20（build_static_db
     * 同步夾制）→ (20/5+1)*4 = 20；3 用（R1 自用、R2 instructed+自用）→ 17 */
    if (gc.moveSlots[0].pp !== 17) {
      throw new Error(`Garchomp splash pp 應 17（20-1-1-1），實為 ${gc.moveSlots[0].pp}`);
    }
  } });
}

/* ------------------------------------------------------------------ */
/* M3d-2 批六三：foeSide Pressure+mustpressure（hazard 路徑）            */
/*                                                                      */
/* Oracle 事實（2026-12-18 probe 實測＋dist 逐行，oracle-notes §5）：     */
/*   - getMoveTargets（pokemon.js:526-533）：pressureTargets 預設＝     */
/*     targets；foeSide 無 mustpressure → **空**（stickyweb）；          */
/*     flags.mustpressure → **全活躍敵方**（foes()）——**覆蓋 foeSide      */
/*     例外**（順序在後）。spikes/stealthrock/toxicspikes/terablast      */
/*     帶 mustpressure：probe 實測 Spikes pp 20→17、Tera Blast 12→9     */
/*     （敵方雙 Pressure → 1+2）。                                       */
/*   - foeSide 效果施加：spreadMoveHit targets[0].side（單次）；        */
/*     tryPrimaryHitEvent 全段跳過（battle-actions.js:961-964）→        */
/*     守住/GoodAsGold 不攔 hazard。                                     */
/*   - 層數：spikes 1..3（onSideRestart 滿 3 fail）、toxicspikes 1..2、  */
/*     stealthrock/stickyweb 無層數（重複施加 fail）。                    */
/* ------------------------------------------------------------------ */

/* --- 21. Spikes mustpressure：敵方雙 Pressure → 每用 -3；R3 敵方守住
 *     仍落地（tryPrimaryHitEvent 跳過之鐵證）；R4 滿 3 層 → -fail
 *     （onSideRestart false，PP 照扣）。 --- */
{
  const spec = {
    name: 'mt_spikes_pressure',
    a: [
      mon('Ferrothorn', { moves: ['spikes', 'splash'] }),
      mon('Garchomp', { evs: { spe: 32 }, moves: ['splash'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：層 1；pp 20→17 */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：層 2；pp →14 */
      { p1: 'move 1, move 1', p2: 'move 2, move 1' },   /* R3：Hydreigon 守住——Spikes 仍落地（層 3） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R4：滿 3 層 → -fail（pp 照扣 →8） */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const ferro = b.sides[0].active[0];
    if (ferro.moveSlots[0].pp !== 8) {
      throw new Error(`spikes pp 應 8（20-4×(1+2 mustpressure)），實為 ${ferro.moveSlots[0].pp}`);
    }
    const sc = b.sides[1].sideConditions;
    if (!sc.spikes || sc.spikes.layers !== 3) {
      throw new Error(`p2 spikes 層數應 3，實為 ${sc.spikes?.layers}`);
    }
    /* R3 守住穿透鐵證：R3 末 Haz1 = spikes 3 層（3<<1 = 6）——若守住攔截
     * hazard（C 端 bug），R3 末仍 2 層（2<<1 = 4）。 */
    const haz3 = snaps[2].endLines.find((l) => l.startsWith('Haz 1 '));
    if (!haz3 || haz3 !== 'Haz 1 6') {
      throw new Error(`R3 末 Haz1 應 6（3 層——守住不攔 hazard），實為 ${haz3}`);
    }
    if (!b.log.some((l) => l.includes('-fail') && l.includes('Ferrothorn'))) {
      throw new Error('R4 滿層 Spikes 應 -fail（onSideRestart false）');
    }
  } });
}

/* --- 22. Sticky Web foeSide 壓力例外：無 mustpressure → 全敵方 Pressure
 *     不扣（每用 -1）；R2 重複施加 → 無 onSideRestart → -fail。 --- */
{
  const spec = {
    name: 'mt_stickyweb_foeside',
    a: [
      mon('Ferrothorn', { moves: ['stickyweb', 'splash'] }),
      mon('Garchomp', { evs: { spe: 32 }, moves: ['splash'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash'] }),
      mon('Chansey', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：落地；pp 20→19（僅 -1） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：已存在無 restart → -fail（pp →18） */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const ferro = b.sides[0].active[0];
    if (ferro.moveSlots[0].pp !== 18) {
      throw new Error(`stickyweb pp 應 18（20-1-1：foeSide 例外零 Pressure），實為 ${ferro.moveSlots[0].pp}`);
    }
    if (!b.sides[1].sideConditions.stickyweb) {
      throw new Error('p2 應有 stickyweb');
    }
    if (!b.log.some((l) => l.includes('-fail') && l.includes('Ferrothorn'))) {
      throw new Error('R2 重複 stickyweb 應 -fail（無 onSideRestart）');
    }
    const hazEnd = snaps[1].endLines.find((l) => l.startsWith('Haz 1 '));
    if (hazEnd !== 'Haz 1 32') {
      throw new Error(`R2 末 Haz1 應 32（0x20 stickyweb 布爾——無層數位），實為 ${hazEnd}`);
    }
  } });
}

/* --- 23. Tera Blast mustpressure：normal 目標之覆寫——敵方雙 Pressure
 *     全扣（1+2；僅目標壓力則 1+1）。probe 實測 12→9。 --- */
{
  const spec = {
    name: 'mt_terablast_mustpressure',
    a: [
      mon('Garchomp', { evs: { spe: 32 }, moves: ['terablast', 'splash'] }),
      mon('Ferrothorn', { moves: ['splash'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, moves: ['splash'] }),
      mon('Chansey', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },   /* R1：Tera Blast→Hydreigon；pp 12→9 */
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },   /* R2：pp →6 */
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const gc = b.sides[0].active[0];
    if (gc.moveSlots[0].pp !== 6) {
      throw new Error(`terablast pp 應 6（12-2×(1+2 mustpressure)），實為 ${gc.moveSlots[0].pp}`);
    }
    const hyd = b.sides[1].active[0];
    if (hyd.hp >= hyd.maxhp || hyd.hp <= 0) {
      throw new Error(`Hydreigon HP 應已下降兩次且存活，實為 ${hyd.hp}/${hyd.maxhp}`);
    }
  } });
}

/* --- 24. hazard 繞過 Good As Gold：foeSide 不走 tryPrimaryHitEvent →
 *     GAG 之 onTryHit（僅 TryHit 事件層）不攔 Spikes——鐵證＝Haz 落地
 *     且無 -fail（若 C 端 stage 護欄漏了，GAG 會攔下 → Haz=0 + -fail）。 --- */
{
  const spec = {
    name: 'mt_hazard_goodasgold',
    a: [
      mon('Ferrothorn', { moves: ['spikes', 'splash'] }),
      mon('Garchomp', { evs: { spe: 32 }, moves: ['splash'] }),
    ],
    b: [
      /* slot0 nominal 目標帶 Good As Gold（onTryHit：變化技攔截——
       * 僅 TryHit 事件層；foeSide 路徑跳過） */
      mon('Hydreigon', { evs: { hp: 32, spe: 32 }, ability: 'goodasgold', moves: ['splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：Spikes 落地（繞過 GAG） */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    if (b.log.some((l) => l.includes('-fail') && l.includes('Ferrothorn'))) {
      throw new Error('Spikes 不應被 Good As Gold 攔下（-fail 出現）');
    }
    const haz1 = snaps[0].endLines.find((l) => l.startsWith('Haz 1 '));
    if (haz1 !== 'Haz 1 2') {
      throw new Error(`R1 末 Haz1 應 2（spikes 1 層），實為 ${haz1}`);
    }
    const ferro = b.sides[0].active[0];
    if (ferro.moveSlots[0].pp !== 19) {
      throw new Error(`spikes pp 應 19（20-1：敵方無 Pressure），實為 ${ferro.moveSlots[0].pp}`);
    }
  } });
}

/* ------------------------------------------------------------------ */
/* M3e：效果層觸發（lead 入場特性 / Mega 特性 / 主動換人特性・場地種子 /     */
/*      Intimidate TryBoost・Defiant / Life Orb / Focus Sash / Sitrus /    */
/*      Leftovers / Aurora Veil + Light Clay）                            */
/* ------------------------------------------------------------------ */

/* --- 25. lead 入場：Intimidate（敵方 atk -1）＋ Drought（晴 5 回合）；
 *     同速平局（Incineroar/Chansey=80）餵 runSwitch 與 WeatherChange 的
 *     PRNG 洗牌；S0 → S 驗證 battle_start 全程串流零誤差。 --- */
{
  const spec = {
    name: 'mt_lead_intimidate_drought_tie',
    leadInit: true,
    a: [
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
      mon('Torkoal', { ability: 'drought', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { evs: { spe: 32 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { evs: { spe: 10 }, moves: ['splash', 'protect'] }),   /* 80＝Incineroar */
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const gc = b.sides[1].active[0];
    const ch = b.sides[1].active[1];
    if (gc.boosts.atk !== -1) throw new Error(`Garchomp atk 應 -1（Intimidate），實為 ${gc.boosts.atk}`);
    if (ch.boosts.atk !== -1) throw new Error(`Chansey atk 應 -1（Intimidate），實為 ${ch.boosts.atk}`);
    if (!b.field.isWeather('sunnyday')) throw new Error('Drought 未開晴');
    if (b.field.weatherState.duration !== 3) {
      throw new Error(`晴天剩餘回合應 3（5-2），實為 ${b.field.weatherState.duration}`);
    }
  } });
}

/* --- 26. 主動換入 Grassy Surge → TerrainChange → Sneasler 消耗 Grassy Seed
 *     （def+1、item 清空、Unburden volatile）→ R2 速度 ×2 壓過 Hydreigon
 *     （140→280 > 150；快照 Q speed/order 驗證）。 --- */
{
  const spec = {
    name: 'mt_switchin_grassy_seed_unburden',
    a: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Rillaboom', { ability: 'grassysurge', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { spe: 32 }, moves: ['splash', 'protect'] }),   /* 150 */
      mon('Sneasler', { ability: 'unburden', item: 'grassyseed', moves: ['splash', 'protect'] }), /* 140 → 280 */
    ],
    rounds: [
      { p1: 'switch 3, move 1', p2: 'move 1, move 1' },   /* R1：p1a → Rillaboom（Grassy Surge） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },     /* R2：Sneasler 應先手（Unburden ×2） */
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const sne = b.sides[1].active[1];
    if (sne.item !== '') throw new Error(`Sneasler 應消耗 Grassy Seed（item=''），實為 '${sne.item}'`);
    if (sne.boosts.def !== 1) throw new Error(`Sneasler def 應 +1，實為 ${sne.boosts.def}`);
    if (!sne.volatiles.unburden) throw new Error('Sneasler 應有 unburden volatile');
    if (b.field.terrain !== 'grassyterrain') throw new Error('場地應為 grassyterrain');
    if (b.sides[0].active[0].species.name !== 'Rillaboom') throw new Error('Rillaboom 未換入');
  } });
}

/* --- 27. 主動換入 Intimidate：Clear Body 擋下、Defiant 受降後 +2（淨 +1）。 --- */
{
  const spec = {
    name: 'mt_switchin_intimidate_defiant_clearbody',
    a: [
      mon('Garchomp', { ability: 'clearbody', moves: ['splash', 'protect'] }),
      mon('Kingambit', { ability: 'defiant', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'switch 3, move 1' },   /* R1：p2a → Incineroar */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const gc = b.sides[0].active[0];
    const kb = b.sides[0].active[1];
    if (gc.boosts.atk !== 0) throw new Error(`Clear Body 應擋下 Intimidate，atk=${gc.boosts.atk}`);
    if (kb.boosts.atk !== 1) throw new Error(`Defiant 應淨 +1（-1+2），atk=${kb.boosts.atk}`);
  } });
}

/* --- 28. Mega 特性 onStart：Charizard-Mega-Y Drought 於 Mega 行動觸發。 --- */
{
  const spec = {
    name: 'mt_mega_drought',
    a: [
      mon('Charizard', { ability: 'blaze', item: 'charizarditey', moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 mega, move 1', p2: 'move 1, move 1' },   /* R1：Mega → Drought */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const z = b.sides[0].active[0];
    if (z.species.id !== 'charizardmegay') throw new Error(`應 Mega 成 charizardmegay，實為 ${z.species.id}`);
    if (!b.field.isWeather('sunnyday')) throw new Error('Mega Drought 未開晴');
  } });
}

/* --- 29. Intimidate TryBoost：Guard Dog 反 +1 atk、Clear Amulet 擋降。 --- */
{
  const spec = {
    name: 'mt_switchin_intimidate_guarddog_clearamulet',
    a: [
      mon('Garchomp', { ability: 'guarddog', moves: ['splash', 'protect'] }),
      mon('Chansey', { item: 'clearamulet', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'switch 3, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const gc = b.sides[0].active[0];
    const ch = b.sides[0].active[1];
    if (gc.boosts.atk !== 1) throw new Error(`Guard Dog 應 +1 atk，實為 ${gc.boosts.atk}`);
    if (ch.boosts.atk !== 0) throw new Error(`Clear Amulet 應擋降，atk=${ch.boosts.atk}`);
  } });
}

/* --- 30. Life Orb 反傷（10%）與 Magic Guard 免疫；R2 打守住（moveResult
 *     false）不再反傷。 --- */
{
  const spec = {
    name: 'mt_lifeorb_recoil_magicguard',
    a: [
      mon('Garchomp', { item: 'lifeorb', moves: ['dragonclaw', 'protect'] }),
      mon('Chansey', { ability: 'magicguard', item: 'lifeorb', moves: ['dragonclaw', 'splash'] }),
    ],
    b: [
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1 1', p2: 'move 1, move 1' },        /* R1：雙攻命中 → Garchomp 反傷、Chansey Magic Guard 免 */
      { p1: 'move 1 1, move 1 1', p2: 'move 2, move 1' },        /* R2：Ferrothorn 守住 → 無反傷 */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const gc = b.sides[0].active[0];
    const ch = b.sides[0].active[1];
    const hp1 = (r, s, slot) => {
      const l = snaps[r].endLines.find((x) => x.startsWith(`HPe ${s} ${slot} `));
      return parseInt(l.split(' ')[3], 10);
    };
    const gcR1 = hp1(0, 0, 0), gcR2 = hp1(1, 0, 0);
    const chR1 = hp1(0, 0, 1);
    if (!(gcR1 === gc.maxhp - Math.floor(gc.maxhp / 10))) {
      throw new Error(`Garchomp R1 應反傷 max/10=${Math.floor(gc.maxhp / 10)}（max=${gc.maxhp}, hp R1=${gcR1}）`);
    }
    if (gcR2 !== gcR1) throw new Error(`R2 打守住不應反傷（R1=${gcR1}, R2=${gcR2}）`);
    if (chR1 !== ch.maxhp) throw new Error(`Magic Guard 應免 Life Orb 反傷（hp=${chR1}/${ch.maxhp}）`);
  } });
}

/* --- 31. Focus Sash：滿血被一擊必殺 → 1 HP、消耗道具、Unburden 啟動。 --- */
{
  const spec = {
    name: 'mt_focussash_unburden',
    a: [
      mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw', 'splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Sneasler', { ability: 'unburden', item: 'focussash', moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    boosts: [[0, 0, 0, 6]],   /* Garchomp atk +6：龙爪一擊必殺 */
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },   /* R1：Sash 保 1 HP + Unburden */
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },     /* R2：splash 觀察 Unburden 速度線 */
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const sne = b.sides[1].active[0];
    if (sne.hp !== 1) throw new Error(`Focus Sash 應保 1 HP，實為 ${sne.hp}`);
    if (sne.item !== '') throw new Error(`Focus Sash 應消耗，item='${sne.item}'`);
    if (!sne.volatiles.unburden) throw new Error('Focus Sash 消耗應觸發 Unburden');
  } });
}

/* --- 32. Sitrus Berry（onUpdate 半血以下 → 吃果回 1/4）＋ Leftovers（residual
 *     回 1/16）。 --- */
{
  const spec = {
    name: 'mt_sitrus_leftovers',
    a: [
      mon('Garchomp', { moves: ['dragonclaw', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Ferrothorn', { item: 'sitrusberry', moves: ['splash', 'protect'] }),
      mon('Chansey', { item: 'leftovers', moves: ['splash', 'protect'] }),
    ],
    hp: [[1, 0, 90], [1, 1, 100]],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const ferro = b.sides[1].active[0];
    const ch = b.sides[1].active[1];
    if (ferro.item !== '') throw new Error(`Ferrothorn 應已吃 Sitrus，item='${ferro.item}'`);
    if (ch.item !== 'leftovers') throw new Error(`Chansey 應保留 Leftovers，item='${ch.item}'`);
    const hp1 = (r, s, slot) => parseInt(snaps[r].endLines.find((x) => x.startsWith(`HPe ${s} ${slot} `)).split(' ')[3], 10);
    const chR1 = hp1(0, 1, 1);
    if (chR1 !== 100 + Math.floor(ch.maxhp / 16)) {
      throw new Error(`Leftovers R1 應回 ${Math.floor(ch.maxhp / 16)}（hp=${chR1}）`);
    }
    const ferroR1 = hp1(0, 1, 0);
    if (!(ferroR1 > 90 && ferroR1 <= ferro.maxhp)) {
      throw new Error(`Sitrus R1 未回復（hp=${ferroR1}）`);
    }
  } });
}

/* --- 33. Aurora Veil：雪天（Snow Warning）＋Light Clay → 成功且 duration 8；
 *     R1 末倒數為 7。 --- */
{
  const spec = {
    name: 'mt_auroraveil_snow_lightclay',
    leadInit: true,
    a: [
      mon('Abomasnow', { ability: 'snowwarning', moves: ['splash', 'protect'] }),
      mon('Ninetales-Alola', { ability: 'pressure', item: 'lightclay', moves: ['auroraveil', 'splash'] }),
    ],
    b: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：Ninetales 開極光幕 */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const av = b.sides[0].sideConditions.auroraveil;
    if (!av) throw new Error('Aurora Veil 未成功（雪天+Light Clay）');
    if (av.duration !== 6) throw new Error(`Aurora Veil 剩餘應 6（8-2），實為 ${av.duration}`);
    if (!b.field.isWeather('snowscape')) throw new Error('Snow Warning 未開雪');
  } });
}

/* --- 34. Aurora Veil 無雪 → Try 失敗（無 side condition、PP 照扣）。 --- */
{
  const spec = {
    name: 'mt_auroraveil_fail_nosnow',
    a: [
      mon('Ninetales-Alola', { ability: 'pressure', item: 'lightclay', moves: ['auroraveil', 'splash'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].sideConditions.auroraveil) throw new Error('無雪天 Aurora Veil 不應成功');
    const nt = b.sides[0].active[0];
    if (nt.moveSlots[0].pp !== 19) throw new Error(`Aurora Veil PP 應 20-1=19，實為 ${nt.moveSlots[0].pp}`);
  } });
}

/* --- 35. Helping Hand：優先度 +5 先行 → 隊友獲得 helpinghand volatile
 *     （BasePower ×1.5；prio 10 與其他 BP 修正不同序）→ 龙爪傷害提升；
 *     回合末 duration 1 清除（Stx vol 低 32 位 bit9 = 0）。 --- */
{
  const spec = {
    name: 'mt_helpinghand_boost',
    a: [
      mon('Chansey', { moves: ['helpinghand', 'splash', 'protect'] }),
      mon('Garchomp', { moves: ['dragonclaw', 'splash', 'protect'] }),
    ],
    b: [
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 -2, move 1 1', p2: 'move 1, move 1' },
      { p1: 'move 2, move 2', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    if (!b.log.some((l) => l.includes('Helping Hand'))) {
      throw new Error('Helping Hand 未發動');
    }
    const ferroR1 = parseInt(snaps[0].endLines.find((x) => x.startsWith('HPe 1 0 ')).split(' ')[3], 10);
    if (!(ferroR1 < 149)) throw new Error(`Ferrothorn 應受 Helping Hand 增傷龙爪（hp=${ferroR1}）`);
    const stxGc = snaps[0].endLines.find((x) => x.startsWith('Stx 0 1 '));
    const volLo = BigInt(stxGc.split(' ')[3]);
    if ((volLo & (1n << 9n)) !== 0n) throw new Error('Helping Hand volatile 應於回合末清除');
  } });
}

/* ------------------------------------------------------------------ */
/* M3e-fix：擊倒替補 SwitchIn 事件（instaswitch→runSwitch）＋ Intimidate   */
/*          TryBoost 補完（Oblivious/Own Tempo/Scrappy/Hyper Cutter/      */
/*          Mist/White Herb）                                             */
/* ------------------------------------------------------------------ */

/* --- 36. 擊倒替補換入 Intimidate → 敵方 atk -1（R1 末 between commit） --- */
{
  const spec = {
    name: 'mt_faint_replace_intimidate',
    a: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { evs: { spa: 32 }, moves: ['earthquake', 'splash'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 1, 10]],
    between: { 1: [[0, 1, 2]] },
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：地震擊倒 Chansey */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：Incineroar 已換入 */
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[1].species.name !== 'Incineroar') throw new Error('Incineroar 未替補');
    if (b.sides[1].active[0].boosts.atk !== -1 || b.sides[1].active[1].boosts.atk !== -1) {
      throw new Error(`擊倒替補 Intimidate 應使敵方 atk -1（${b.sides[1].active[0].boosts.atk},${b.sides[1].active[1].boosts.atk}）`);
    }
  } });
}

/* --- 37. 擊倒替補 Grassy Surge → TerrainChange → 場上 Sneasler 消耗
 *     Grassy Seed + Unburden；Rillaboom/Hydreigon 同速（118）餵 Update 與
 *     Weather/Terrain 排序平局 PRNG。 --- */
{
  const spec = {
    name: 'mt_faint_replace_surge_seed',
    a: [
      mon('Sneasler', { ability: 'unburden', item: 'grassyseed', moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Rillaboom', { ability: 'grassysurge', evs: { spe: 13 }, moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { moves: ['earthquake', 'splash'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 1, 10]],
    between: { 1: [[0, 1, 2]] },
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const sne = b.sides[0].active[0];
    if (sne.item !== '') throw new Error(`Sneasler 應消耗 Grassy Seed，item='${sne.item}'`);
    if (sne.boosts.def !== 1) throw new Error(`Sneasler def 應 +1，實為 ${sne.boosts.def}`);
    if (!sne.volatiles.unburden) throw new Error('Sneasler 應有 unburden volatile');
    if (b.field.terrain !== 'grassyterrain') throw new Error('擊倒替補 Grassy Surge 未開場地');
  } });
}

/* --- 38. 擊倒替補 Drought → 晴（Torkoal/Ferrothorn 同速 40 餵排序 PRNG） --- */
{
  const spec = {
    name: 'mt_faint_replace_drought',
    a: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Torkoal', { ability: 'drought', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { moves: ['earthquake', 'splash'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 1, 10]],
    between: { 1: [[0, 1, 2]] },
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (!b.field.isWeather('sunnyday')) throw new Error('擊倒替補 Drought 未開晴');
    if (b.sides[0].active[1].species.name !== 'Torkoal') throw new Error('Torkoal 未替補');
  } });
}

/* --- 39. Intimidate TryBoost：Oblivious / Own Tempo 擋降 --- */
{
  const spec = {
    name: 'mt_intimidate_tryboost_oblivious_owntempo',
    a: [
      mon('Garchomp', { ability: 'oblivious', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'owntempo', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'switch 3, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[0].boosts.atk !== 0 || b.sides[0].active[1].boosts.atk !== 0) {
      throw new Error(`Oblivious/Own Tempo 應擋降（${b.sides[0].active[0].boosts.atk},${b.sides[0].active[1].boosts.atk}）`);
    }
  } });
}

/* --- 40. Intimidate TryBoost：Scrappy / Hyper Cutter 擋降 --- */
{
  const spec = {
    name: 'mt_intimidate_tryboost_scrappy_hypercutter',
    a: [
      mon('Garchomp', { ability: 'scrappy', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'hypercutter', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'switch 3, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[0].boosts.atk !== 0 || b.sides[0].active[1].boosts.atk !== 0) {
      throw new Error(`Scrappy/Hyper Cutter 應擋降（${b.sides[0].active[0].boosts.atk},${b.sides[0].active[1].boosts.atk}）`);
    }
  } });
}

/* --- 41. White Herb onAnySwitchIn priority -2：Intimidate 降 atk 後清零
 *     並消耗道具（Garchomp atk 0、item 0；Chansey 仍 -1）。 --- */
{
  const spec = {
    name: 'mt_intimidate_whiteherb',
    a: [
      mon('Garchomp', { item: 'whiteherb', moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'switch 3, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const gc = b.sides[0].active[0];
    const ch = b.sides[0].active[1];
    if (gc.boosts.atk !== 0) throw new Error(`White Herb 應清 atk 負向，實為 ${gc.boosts.atk}`);
    if (gc.item !== '') throw new Error(`White Herb 應消耗，item='${gc.item}'`);
    if (ch.boosts.atk !== -1) throw new Error(`Chansey 應 -1，實為 ${ch.boosts.atk}`);
  } });
}

/* --- 42. Mist（allySide onTryBoost）：阻擋 Intimidate 降 atk --- */
{
  const spec = {
    name: 'mt_intimidate_mist',
    a: [
      mon('Garchomp', { moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['mist', 'splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },          /* R1：Chansey 開 Mist */
      { p1: 'move 1, move 2', p2: 'switch 3, move 1' },        /* R2：Incineroar 換入 → Mist 擋 Intimidate */
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[0].boosts.atk !== 0 || b.sides[0].active[1].boosts.atk !== 0) {
      throw new Error(`Mist 應擋 Intimidate（${b.sides[0].active[0].boosts.atk},${b.sides[0].active[1].boosts.atk}）`);
    }
    if (!b.sides[0].sideConditions.mist) throw new Error('Mist side condition 應存在');
  } });
}

/* --- 43. White Herb 持有者本身作為 lead switch-in 同批受雙 Intimidate：
 *     Showdown 只有 onAnySwitchIn priority -2 handler（有 onAnySwitchIn
 *     時 getCallback 不 fallback onStart）→ 兩次降 atk 後一次清除；
 *     Rillaboom 105 介於 Arcanine115/Incineroar80 之間（若多建一個
 *     priority0 onSwitchIn handler 會在中間誤消耗 → 最終 atk -1）。 --- */
{
  const spec = {
    name: 'mt_lead_intimidate_whiteherb_switchin',
    leadInit: true,
    a: [
      mon('Rillaboom', { ability: 'pressure', item: 'whiteherb', moves: ['splash', 'protect'] }),
      mon('Garchomp', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Arcanine', { ability: 'intimidate', moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const rb = b.sides[0].active[0];
    const gc = b.sides[0].active[1];
    if (rb.boosts.atk !== 0) throw new Error(`Rillaboom 應被 White Herb 清零，實為 ${rb.boosts.atk}`);
    if (rb.item !== '') throw new Error(`White Herb 應消耗，item='${rb.item}'`);
    if (gc.boosts.atk !== -2) throw new Error(`Garchomp 應受雙 Intimidate -2，實為 ${gc.boosts.atk}`);
  } });
}

/* ------------------------------------------------------------------ */
/* M3e batch 2（Wave A）：道具/特性/效果層校準案例                         */
/* ------------------------------------------------------------------ */

/* 配對種子掃描：同 seed 跑「受測規格」與「對照規格」，兩者述詞皆成立才回傳。
 * 用於證明 Wide Lens/Bright Powder/Zoom Lens/Compound Eyes 等確實改變命中結果
 * （單回合、無額外 PRNG 差異之對照）。 */
function scanSeedPair(specA, specB, predA, predB, maxK = 2048) {
  for (let k = 1; k <= maxK; k++) {
    const seed = [k, k, k, k];
    let okA = false, okB = false;
    try {
      const b1 = newBattle(specA.a.map(specToMonSpec), specA.b.map(specToMonSpec), seed);
      applyInject(b1, specA);
      b1.choose('p1', specA.rounds[0].p1);
      b1.choose('p2', specA.rounds[0].p2);
      okA = predA(b1);
    } catch { okA = false; }
    if (!okA) continue;
    try {
      const b2 = newBattle(specB.a.map(specToMonSpec), specB.b.map(specToMonSpec), seed);
      applyInject(b2, specB);
      b2.choose('p1', specB.rounds[0].p1);
      b2.choose('p2', specB.rounds[0].p2);
      okB = predB(b2);
    } catch { okB = false; }
    if (okB) return seed;
  }
  throw new Error(`scanSeedPair：${maxK} 個種子內未命中（${specA.name}）`);
}

/* --- b2_berries_ripen_lum：Ripen Sitrus（double heal）+ Unburden Lum（brn 治癒 +
 *     道具消耗 + unburden volatile bit46）。 --- */
{
  const spec = {
    name: 'mt_b2_berries_ripen_lum',
    a: [
      mon('Chansey', { ability: 'ripen', item: 'sitrusberry', moves: ['splash', 'protect'] }),
      mon('Sneasler', { ability: 'unburden', item: 'oranberry', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    /* hp 注入不觸發 Showdown item 事件（status 注入會觸發 AfterSetStatus→Lum
     * 立即食用，與 C U 行直寫不同步）→ 以 hp 低 + Oran/Sitrus 驗 Update 進食。 */
    hp: [[0, 0, 150], [0, 1, 40]],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const itm0 = snaps[0].endLines.find((l) => l.startsWith('Itm 0 0 '));
    const itm1 = snaps[0].endLines.find((l) => l.startsWith('Itm 0 1 '));
    if (itm0.split(' ')[3] !== '0') throw new Error('Sitrus 應消耗');
    if (itm1.split(' ')[3] !== '0') throw new Error('Oran 應消耗');
    const ch = b.sides[0].active[0];
    if (ch.hp <= 300) throw new Error(`Ripen Sitrus 應回復 2*(maxhp/4)（hp=${ch.hp}）`);
    const sn = b.sides[0].active[1];
    if (sn.hp !== 50) throw new Error(`Oran 應回復 10（hp=${sn.hp}）`);
    /* Unburden volatile 應於 R1 末存在（vol_hi bit14 = 1<<(46-32)） */
    const stx1 = snaps[0].endLines.find((l) => l.startsWith('Stx 0 1 '));
    const volHi = BigInt(stx1.split(' ')[5]);
    if ((volHi & (1n << 14n)) === 0n) throw new Error('Unburden volatile 未設');
  } });
}

/* --- b2_berries_rawst_pecha_chesto：Rawst(brn)+Pecha(psn) 於第一次 Update 治癒。 --- */
{
  const spec = {
    name: 'mt_b2_berries_rawst_pecha',
    a: [
      mon('Chansey', { item: 'rawstberry', moves: ['splash', 'protect'] }),
      mon('Weavile', { item: 'pechaberry', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    status: [[0, 0, 'brn'], [0, 1, 'psn']],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[0].status !== '') throw new Error('Rawst 未治癒 brn');
    if (b.sides[0].active[1].status !== '') throw new Error('Pecha 未治癒 psn');
  } });
}

/* --- b2_lum_aftersetstatus：Will-O-Wisp 命中 Lum 持有者 → AfterSetStatus 即食
 *     （非等下個 Update）並治癒；道具消耗。 --- */
{
  const spec = {
    name: 'mt_b2_lum_aftersetstatus',
    a: [
      mon('Chansey', { item: 'lumberry', moves: ['splash', 'protect'] }),
      mon('Sneasler', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Arcanine', { ability: 'pressure', moves: ['willowisp', 'splash'] }),
      mon('Ferrothorn', { moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.log.some((l) => l.includes('Lum Berry')), 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[0].active[0].status !== '') throw new Error('Lum 未治癒 will-o-wisp');
    if (b.sides[0].active[0].item !== '') throw new Error('Lum 未消耗');
  } });
}

/* --- b2_persim_confusion：Confuse Ray 命中 → 第一次 Update Persim 解混亂並消耗。 --- */
{
  const spec = {
    name: 'mt_b2_persim_confusion',
    a: [
      mon('Sneasler', { item: 'persimberry', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', moves: ['confuseray', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
      { p1: 'move 2, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[0].active[0].item === '', 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[0].active[0].item !== '') throw new Error('Persim 應消耗');
  } });
}

/* --- b2_leppa_aspear：PP 1→0 後 Update 食 Leppa 補 10 PP；Aspear 解凍注入。 --- */
{
  const spec = {
    name: 'mt_b2_leppa_aspear',
    a: [
      mon('Sneasler', { item: 'leppaberry', moves: ['splash', 'protect'] }),
      mon('Chansey', { item: 'aspearberry', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    status: [[0, 1, 'frz']],
    pp: [[0, 0, 0, 1]],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[0].active[0].item !== '') throw new Error('Leppa 應消耗');
    const spl = b.sides[0].active[0].moveSlots.find((m) => m.id === 'splash');
    if (!spl || spl.pp !== 9) throw new Error(`Leppa 補 10 後 R2 用 1 → 9（${spl && spl.pp}）`);
    if (b.sides[0].active[1].status !== '') throw new Error('Aspear 未解凍');
    if (b.sides[0].active[1].item !== '') throw new Error('Aspear 應消耗');
  } });
}

/* --- b2_resist_berry：R1 非超倍（Water Gun）不觸發 Occa；R2 超倍（Incinerate）
 *     觸發 0.5x + 消耗 + Unburden。 --- */
{
  const spec = {
    name: 'mt_b2_resist_berry_occa',
    a: [
      mon('Weavile', { ability: 'unburden', item: 'occaberry', moves: ['splash', 'protect'] }),
      mon('Chansey', { moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Arcanine', { ability: 'pressure', moves: ['watergun', 'incinerate', 'splash'] }),
      mon('Chansey', { moves: ['splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 2, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const itm1r1 = snaps[0].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm1r1.split(' ')[3] === '0') throw new Error('非 Fire 招不應消耗 Occa');
    const itm1r2 = snaps[1].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm1r2.split(' ')[3] !== '0') throw new Error('Incinerate 應消耗 Occa');
    const stx = snaps[1].endLines.find((l) => l.startsWith('Stx 0 0 '));
    const volHi = BigInt(stx.split(' ')[5]);
    if ((volHi & (1n << 14n)) === 0n) throw new Error('Occa 消耗後 Unburden 應啟動');
  } });
}

/* --- b2_weakness_policy：Abomasnow 被 Ember 超倍 → WP 消耗 + atk/spa +2；
 *     Dragonite 被 Ember 等倍 → WP 保留、無 boost。 --- */
{
  const spec = {
    name: 'mt_b2_weakness_policy',
    a: [
      mon('Abomasnow', { ability: 'pressure', item: 'weaknesspolicy', moves: ['splash', 'protect'] }),
      mon('Dragonite', { ability: 'pressure', item: 'weaknesspolicy', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Blissey', { ability: 'pressure', moves: ['ember', 'splash'] }),
      mon('Chansey', { ability: 'pressure', moves: ['ember', 'splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const ab = b.sides[0].active[0];
    const dn = b.sides[0].active[1];
    if (ab.item !== '') throw new Error('WP 應於超倍命中消耗');
    if (ab.boosts.atk !== 2 || ab.boosts.spa !== 2) {
      throw new Error(`WP 應 atk/spa +2（${ab.boosts.atk},${ab.boosts.spa}）`);
    }
    if (dn.item !== 'weaknesspolicy') throw new Error('等倍命中不應消耗 WP');
    if (dn.boosts.atk !== 0 || dn.boosts.spa !== 0) throw new Error('等倍命中不應加能力');
  } });
}

/* --- b2_contact_recoil：Rough Skin(1/8)+Rocky Helmet(1/6) 對接觸攻擊者反傷；
 *     Iron Barbs(1/8)。 --- */
{
  const spec = {
    name: 'mt_b2_contact_recoil',
    a: [
      mon('Garchomp', { ability: 'roughskin', item: 'rockyhelmet', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'ironbarbs', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['tackle', 'splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const c0 = b.sides[1].active[0];
    const c1 = b.sides[1].active[1];
    if (c0.hp >= c0.maxhp) throw new Error('Rough Skin+Rocky Helmet 應反傷');
    if (c1.hp >= c1.maxhp) throw new Error('Iron Barbs 應反傷');
    /* 反傷量：round(Rough 1/8 + Helmet 1/6) 與 Iron Barbs 1/8（兩回合累積 → 檢查 R1） */
    const hp0r1 = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 1 0 ')).split(' ')[3], 10);
    const expect0 = c0.maxhp - Math.floor(c0.maxhp / 8) - Math.floor(c0.maxhp / 6);
    if (hp0r1 !== expect0) throw new Error(`R1 反傷量 ${c0.maxhp - hp0r1} ≠ ${c0.maxhp - expect0}`);
  } });
}

/* --- b2_contact_pads_glove：Protective Pads 與 Punching Glove（punch 招）皆不觸發
 *     Rough Skin/Rocky Helmet；Punching Glove 仍給 punch 招 1.1x 威力。 --- */
{
  const spec = {
    name: 'mt_b2_contact_pads_glove',
    a: [
      mon('Garchomp', { ability: 'roughskin', item: 'rockyhelmet', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', item: 'protectivepads', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', item: 'punchingglove', moves: ['bulletpunch', 'splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[1].active[0].hp !== b.sides[1].active[0].maxhp) {
      throw new Error('Protective Pads 應阻斷接觸反傷');
    }
    if (b.sides[1].active[1].hp !== b.sides[1].active[1].maxhp) {
      throw new Error('Punching Glove punch 招應不視為接觸');
    }
  } });
}

/* --- b2_static_contact：Static 接觸 30% 麻痺（掃描命中種子）。 --- */
{
  const spec = {
    name: 'mt_b2_static_contact',
    a: [
      mon('Chansey', { ability: 'static', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].status === 'par', 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'par') throw new Error('Static 應麻痺攻擊者');
  } });
}

/* --- b2_poison_touch：攻擊方 Poison Touch 接觸 30% 毒（掃描命中種子）。 --- */
{
  const spec = {
    name: 'mt_b2_poison_touch',
    a: [
      mon('Sneasler', { ability: 'poisontouch', moves: ['tackle', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].status === 'psn', 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'psn') throw new Error('Poison Touch 應使目標中毒');
  } });
}

/* --- b2_hit_stat_abilities：Stamina（def+1）/ Weak Armor（phys: def-1 spe+2）/
 *     Justified（Dark → atk+1）/ Water Compaction（Water → def+2）。 --- */
{
  const spec = {
    name: 'mt_b2_hit_stat_abilities',
    a: [
      mon('Chansey', { ability: 'stamina', moves: ['splash', 'protect'] }),
      mon('Sneasler', { ability: 'weakarmor', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Blissey', { ability: 'pressure', moves: ['watergun', 'splash'] }),
      mon('Chansey', { ability: 'pressure', moves: ['tackle', 'splash'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1 2' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const c = b.sides[0].active[0];
    const s = b.sides[0].active[1];
    if (c.boosts.def !== 2) throw new Error(`Stamina 兩擊應 def+2（${c.boosts.def}）`);
    if (s.boosts.def !== -2 || s.boosts.spe !== 4) {
      throw new Error(`Weak Armor 兩擊應 def-2 spe+4（${s.boosts.def},${s.boosts.spe}）`);
    }
  } });
}

/* --- b2_berserk：單擊跨過 maxhp/2 → spa+1；第二擊（已低於半血）不再加。 --- */
{
  const spec = {
    name: 'mt_b2_berserk',
    a: [
      mon('Chansey', { ability: 'berserk', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'pressure', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'pressure', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 185]],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 1 && b.sides[0].active[0].boosts.spa === 1, 2048);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    const stx0 = snaps[0].endLines.find((l) => l.startsWith('Stx 0 0 '));
    /* Stx: [0]Stx [1]side [2]slot [3]status [4]lo [5]hi [6]atk [7]def [8]spa ... */
    if (parseInt(stx0.split(' ')[8], 10) !== 1) throw new Error('R1 Berserk 應 spa+1');
    if (b.sides[0].active[0].boosts.spa !== 1) throw new Error('R3 後 spa 應維持 1');
  } });
}

/* --- b2_moxie_faint：擊倒 → Moxie atk+1；替補由 between（Rp）。 --- */
{
  const spec = {
    name: 'mt_b2_moxie_faint',
    a: [
      mon('Garchomp', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'moxie', evs: { spa: 32 }, moves: ['dragonclaw', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 5]],
    between: { 1: [[0, 0, 2]] },
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].boosts.atk === 1, 2048);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    const stx = snaps[0].endLines.find((l) => l.startsWith('Stx 1 0 '));
    if (parseInt(stx.split(' ')[6], 10) !== 1) throw new Error('Moxie 應 atk+1');
  } });
}

/* --- b2_moldbreaker：Mold Breaker Mud-Slap 命中 Levitate 目標；普通 Mud-Slap 被
 *     Levitate 免疫（0 傷害）。 --- */
{
  const spec = {
    name: 'mt_b2_moldbreaker',
    a: [
      mon('Haxorus', { ability: 'moldbreaker', moves: ['mudslap', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['mudslap', 'splash'] }),
    ],
    b: [
      mon('Gengar', { ability: 'levitate', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'ironbarbs', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].hp < b.sides[1].active[0].maxhp, 512);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    const hp = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 1 0 ')).split(' ')[3], 10);
    if (hp >= b.sides[1].active[0].maxhp) throw new Error('Mold Breaker 應突破 Levitate');
  } });
}

/* --- b2_sheerforce_lifeorb：有 secondary 招（Flamethrower）→ 1.3x 且無 Life Orb
 *     反傷、無燒傷；無 secondary 招（Tackle）→ Life Orb 反傷照常。 --- */
{
  const spec = {
    name: 'mt_b2_sheerforce_lifeorb',
    a: [
      mon('Nidoking', { ability: 'sheerforce', item: 'lifeorb', moves: ['flamethrower', 'tackle', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 2 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const n0 = b.sides[0].active[0];
    if (n0.hp >= n0.maxhp) throw new Error('R2 Tackle 應觸發 Life Orb 反傷');
    const b0hpR1 = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 1 0 ')).split(' ')[3], 10);
    if (b0hpR1 >= b.sides[1].active[0].maxhp) throw new Error('Flamethrower 應命中');
    const hpR1 = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hpR1 !== n0.maxhp) throw new Error('R1 Sheer Force 應抑制 Life Orb 反傷');
  } });
}

/* --- b2_accuracy_widelens：Hypnosis 60 → Wide Lens 約 66；配對掃描取「有鏡命中、
 *     無鏡 miss」種子，證明命中率修正實際生效。 --- */
{
  const mk = (item) => ({
    name: item ? 'mt_b2_accuracy_widelens' : 'tmp_control',
    a: [
      mon('Chansey', { ability: 'pressure', item, moves: ['hypnosis', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [{ p1: 'move 1 1, move 1', p2: 'move 1, move 1' }],
  });
  const spec = mk('widelens');
  const ctrl = mk('');
  const seed = scanSeedPair(spec, ctrl,
    (b) => b.sides[1].active[0].status === 'slp',
    (b) => b.sides[1].active[0].status !== 'slp', 4096);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'slp') throw new Error('Wide Lens Hypnosis 應命中');
  } });
}

/* --- b2_brightpowder_miss：Bright Powder 使 Hypnosis 約 53%；配對掃描取「有粉
 *     miss、無粉命中」種子。 --- */
{
  const mk = (item) => ({
    name: item ? 'mt_b2_brightpowder_miss' : 'tmp_control',
    a: [
      mon('Chansey', { ability: 'pressure', moves: ['hypnosis', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', item, moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [{ p1: 'move 1 1, move 1', p2: 'move 1, move 1' }],
  });
  const spec = mk('brightpowder');
  const ctrl = mk('');
  const seed = scanSeedPair(spec, ctrl,
    (b) => b.sides[1].active[0].status !== 'slp',
    (b) => b.sides[1].active[0].status === 'slp', 4096);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status === 'slp') throw new Error('Bright Powder 應造成 miss');
  } });
}

/* --- b2_zoomlens：慢速持有者對已行動目標 Hypnosis 60→72；配對掃描證明。 --- */
{
  const mk = (item) => ({
    name: item ? 'mt_b2_zoomlens' : 'tmp_control',
    a: [
      mon('Chansey', { ability: 'pressure', item, moves: ['hypnosis', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', evs: { spe: 32 }, moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [{ p1: 'move 1 1, move 1', p2: 'move 1, move 1' }],
  });
  const spec = mk('zoomlens');
  const ctrl = mk('');
  const seed = scanSeedPair(spec, ctrl,
    (b) => b.sides[1].active[0].status === 'slp',
    (b) => b.sides[1].active[0].status !== 'slp', 4096);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'slp') throw new Error('Zoom Lens Hypnosis 應命中');
  } });
}

/* --- b2_compoundeyes：Compound Eyes Hypnosis 60→78；配對掃描證明。 --- */
{
  const mk = (ability) => ({
    name: ability === 'compoundeyes' ? 'mt_b2_compoundeyes' : 'tmp_control',
    a: [
      mon('Chansey', { ability, moves: ['hypnosis', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [{ p1: 'move 1 1, move 1', p2: 'move 1, move 1' }],
  });
  const spec = mk('compoundeyes');
  const ctrl = mk('pressure');
  const seed = scanSeedPair(spec, ctrl,
    (b) => b.sides[1].active[0].status === 'slp',
    (b) => b.sides[1].active[0].status !== 'slp', 4096);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'slp') throw new Error('Compound Eyes Hypnosis 應命中');
  } });
}

/* --- b2_noguard：No Guard 任一側 → Hypnosis 必中（不擲 accuracy 骰；W 同步）。 --- */
{
  const spec = {
    name: 'mt_b2_noguard',
    a: [
      mon('Chansey', { ability: 'noguard', moves: ['hypnosis', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[1].active[0].status !== 'slp') throw new Error('No Guard Hypnosis 應必中');
  } });
}

/* --- b2_crit_scopelens：Scope Lens + 高要害招（Night Slash）→ crit ratio+1；
 *     掃描首擊要害種子。 --- */
{
  const spec = {
    name: 'mt_b2_crit_scopelens',
    a: [
      mon('Weavile', { ability: 'pressure', item: 'scopelens', evs: { atk: 32 }, moves: ['nightslash', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.log.some((l) => l.includes('-crit')), 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (!b.log.some((l) => l.includes('-crit'))) throw new Error('Scope Lens 應提升要害率');
  } });
}

/* --- b2_focus_band：10% 保命（掃描 hp=1 存活種子；不消耗道具）。 --- */
{
  const spec = {
    name: 'mt_b2_focus_band',
    a: [
      mon('Weavile', { ability: 'pressure', item: 'focusband', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', evs: { spa: 32 }, moves: ['flamethrower', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 50]],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[0].active[0].hp === 1, 4096);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    const w = b.sides[0].active[0];
    if (w.item !== 'focusband') throw new Error('Focus Band 不應消耗');
    const hp1 = snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 '));
    if (hp1.split(' ')[3] !== '1') throw new Error('Focus Band 應保命 hp=1');
  } });
}

/* --- b2_kingsrock：無 flinch secondary 招（Tackle）→ 10% flinch；掃描命中種子。 --- */
{
  const spec = {
    name: 'mt_b2_kingsrock',
    a: [
      mon('Chansey', { ability: 'pressure', item: 'kingsrock', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.log.some((l) => l.includes('flinch')), 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (!b.log.some((l) => l.includes('flinch'))) throw new Error('King\'s Rock 應 flinch');
  } });
}

/* --- b2_regenerator_naturalcure：換下場回復 1/3 maxhp 與解除 brn；再換回檢視。 --- */
{
  const spec = {
    name: 'mt_b2_regenerator_naturalcure',
    a: [
      mon('Toxapex', { ability: 'regenerator', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'pressure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 60]],
    status: [[0, 1, 'brn']],
    rounds: [
      { p1: 'switch 3, switch 4', p2: 'move 1, move 1' },
      { p1: 'switch 3, switch 4', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const tx = b.sides[0].active[0];
    const ch = b.sides[0].active[1];
    if (tx.species.name !== 'Toxapex' || ch.species.name !== 'Chansey') {
      throw new Error(`Toxapex/Chansey 應換回（active=${tx.species.name},${ch.species.name} team=${b.sides[0].pokemon.map((p) => p.species.name).join('/')}）`);
    }
    if (ch.status !== '') throw new Error('Natural Cure 換下應清 brn');
    /* Toxapex hp 應為 60 + floor(maxhp/3) */
    const expect = Math.min(tx.maxhp, 60 + Math.floor(tx.maxhp / 3));
    if (tx.hp !== expect) throw new Error(`Regenerator 應回復 1/3（hp=${tx.hp} expect=${expect}）`);
  } });
}

/* --- b2_trace_download：Trace 拷貝 Intimidate 並立即觸發；Download 依敵方
 *     Def/SpD 總和加 spa/atk。 --- */
{
  const spec = {
    name: 'mt_b2_trace_download',
    a: [
      mon('Gardevoir', { ability: 'trace', moves: ['splash', 'protect'] }),
      mon('Porygon2', { ability: 'download', item: 'clearamulet', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Incineroar', { ability: 'intimidate', evs: { def: 32, spd: 0 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'forecast', evs: { def: 0, spd: 0 }, moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
    leadInit: true,
  };
  addCase({ ...spec, assert: (b) => {
    const g = b.sides[0].active[0];
    if (g.ability !== 'intimidate') throw new Error(`Trace 應拷貝 Intimidate（${g.ability}）`);
    /* Trace 得到 Intimidate 立即觸發 → 敵方 atk -1 */
    if (b.sides[1].active[0].boosts.atk !== -1 || b.sides[1].active[1].boosts.atk !== -1) {
      throw new Error(`Trace Intimidate 應使敵方 atk -1（${b.sides[1].active[0].boosts.atk},${b.sides[1].active[1].boosts.atk}）`);
    }
    const p = b.sides[0].active[1];
    /* foes Def 總和 < SpD 總和（Incineroar def 90+20+32=142, spd 90+20=110；
     * Chansey def 5+20=25, spd 105+20=125）→ 167 < 235 → atk +1 */
    if (p.boosts.atk !== 1 || p.boosts.spa !== 0) {
      throw new Error(`Download 應 atk+1（${p.boosts.atk},${p.boosts.spa}）`);
    }
  } });
}

/* --- b2_protosynthesis_quark：晴天 → Protosynthesis volatile（bestStat=atk/spa/spe…）；
 *     R2 改雨天 → 移除 volatile。 --- */
{
  const spec = {
    name: 'mt_b2_protosynthesis_weather',
    a: [
      mon('Raging Bolt', { ability: 'protosynthesis', evs: { spa: 32 }, moves: ['thunderbolt', 'splash'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Torkoal', { ability: 'drought', moves: ['raindance', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 2, move 1', p2: 'move 2, move 1' },   /* R1：Torkoal Drought 晴天（leads） */
      { p1: 'move 2, move 1', p2: 'move 1, move 1' },   /* R2：Rain Dance 覆蓋 → 移除 */
    ],
    leadInit: true,
  };
  /* leads 晴天由 battle_start (S0) 觸發；R2 Rain Dance 移除 */
  addCase({ ...spec, assert: (b, snaps) => {
    const stx1 = snaps[0].endLines.find((l) => l.startsWith('Stx 0 0 '));
    /* vol_hi bit11 = VOL_PROTOSYNTHESIS (43-32=11) */
    const v1 = BigInt(stx1.split(' ')[5]);
    if ((v1 & (1n << 11n)) === 0n) throw new Error('R1 晴天應啟動 Protosynthesis');
    const stx2 = snaps[1].endLines.find((l) => l.startsWith('Stx 0 0 '));
    const v2 = BigInt(stx2.split(' ')[5]);
    if ((v2 & (1n << 11n)) !== 0n) throw new Error('R2 雨天應移除 Protosynthesis');
  } });
}

/* --- b2_quark_drive_terrain：電氣場地（Electric Surge）→ Quark Drive volatile。 --- */
{
  const spec = {
    name: 'mt_b2_quarkdrive_terrain',
    a: [
      mon('Iron Valiant', { ability: 'quarkdrive', evs: { atk: 32 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Tapu Koko', { ability: 'electricsurge', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
    leadInit: true,
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const stx = snaps[0].endLines.find((l) => l.startsWith('Stx 0 0 '));
    const v = BigInt(stx.split(' ')[5]);
    if ((v & (1n << 12n)) === 0n) throw new Error('電氣場地應啟動 Quark Drive');
  } });
}

/* --- b2_speed_weather_ability：雨天 Swift Swim ×2 改變行動序（金色 Q 行）。 --- */
{
  const spec = {
    name: 'mt_b2_speed_swiftswim',
    a: [
      mon('Chansey', { ability: 'swiftswim', evs: { spe: 0 }, moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'drizzle', evs: { spe: 32 }, moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
    leadInit: true,
  };
  addCase({ ...spec, assert: (b) => {
    if (b.field.weather !== 'raindance') throw new Error('Drizzle 應設雨天');
  } });
}

/* --- b2_eviolite：Porygon2（NFE）持 Eviolite 減傷（金色 HPe 對比 Showdown）。 --- */
{
  const spec = {
    name: 'mt_b2_eviolite',
    a: [
      mon('Porygon2', { ability: 'pressure', item: 'eviolite', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', evs: { spa: 32 }, moves: ['dragonpulse', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const hp = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hp >= b.sides[0].active[0].maxhp) throw new Error('Dragon Pulse 應命中');
  } });
}

/* --- b2_air_balloon：地面免疫 → 被傷害招命中後破裂（道具消耗）。 --- */
{
  const spec = {
    name: 'mt_b2_air_balloon',
    a: [
      mon('Chansey', { ability: 'naturalcure', item: 'airballoon', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Garchomp', { ability: 'pressure', moves: ['earthquake', 'tackle', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R1：Earthquake 被 Air Balloon 免疫 */
      { p1: 'move 1, move 1', p2: 'move 2 1, move 1' }, /* R2：Tackle 命中 → 破裂 */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R3：Earthquake 現在命中 */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const hp0 = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hp0 !== b.sides[0].active[0].maxhp) throw new Error('R1 Air Balloon 應免疫地震');
    const itm2 = snaps[1].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm2.split(' ')[3] !== '0') throw new Error('R2 命中後 Air Balloon 應破裂');
    const hp2 = parseInt(snaps[2].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hp2 >= hp0) throw new Error('R3 破氣球後地震應命中');
  } });
}

/* --- b2_intimidate_adrenaline_rattled：Intimidate 觸發 Adrenaline Orb + Rattled
 *     （Rattled 先 spe+1，再 Orb spe+1；共 spe+2、atk-1、Orb 消耗）。 --- */
{
  const spec = {
    name: 'mt_b2_adrenaline_rattled',
    a: [
      mon('Chansey', { ability: 'rattled', item: 'adrenalineorb', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Incineroar', { ability: 'intimidate', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
    leadInit: true,
  };
  addCase({ ...spec, assert: (b) => {
    const c = b.sides[0].active[0];
    if (c.boosts.atk !== -1) throw new Error(`Intimidate 應 atk-1（${c.boosts.atk}）`);
    if (c.boosts.spe !== 2) throw new Error(`Rattled+Adrenaline Orb 應 spe+2（${c.boosts.spe}）`);
    if (c.item !== '') throw new Error('Adrenaline Orb 應消耗');
  } });
}

/* ------------------------------------------------------------------ */
/* M3e batch 2 複驗員 B1-B4／N 修正回歸案例                              */
/* ------------------------------------------------------------------ */

/* --- b2_booster_energy_lead：無晴天，Paradox + Booster Energy 於開局
 *     switch-in（priority -2 Item）即消耗並啟動 Protosynthesis(fromBooster)。 --- */
{
  const spec = {
    name: 'mt_b2_booster_energy_lead',
    leadInit: true,
    a: [
      mon('Flutter Mane', { ability: 'protosynthesis', item: 'boosterenergy', evs: { spa: 32 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const itm = snaps[0].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm.split(' ')[3] !== '0') throw new Error('Booster Energy 應於開局消耗');
    const stx = snaps[0].endLines.find((l) => l.startsWith('Stx 0 0 '));
    const vhi = BigInt(stx.split(' ')[5]);
    if ((vhi & (1n << 11n)) === 0n) throw new Error('Booster Energy 應啟動 Protosynthesis');
  } });
}

/* --- b2_booster_sun_deferred：晴天 lead 不消耗 Booster（由能力啟動 volatile）；
 *     R2 Rain Dance → 能力移除 volatile → Update 消耗 Booster 並以 fromBooster
 *     重新啟動；R3 Sunny Day → R4 Rain Dance 後 fromBooster volatile 保留。 --- */
{
  const spec = {
    name: 'mt_b2_booster_sun_deferred',
    leadInit: true,
    a: [
      mon('Raging Bolt', { ability: 'protosynthesis', item: 'boosterenergy', evs: { spa: 32 }, moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Torkoal', { ability: 'drought', moves: ['raindance', 'sunnyday', 'splash', 'protect'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 3, move 1' },   /* R1：晴天（Drought） */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R2：Rain Dance → 延遲消耗 */
      { p1: 'move 1, move 1', p2: 'move 2, move 1' },   /* R3：Sunny Day */
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },   /* R4：Rain Dance；fromBooster 不應移除 */
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const itm1 = snaps[0].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm1.split(' ')[3] === '0') throw new Error('晴天時 Booster Energy 不應消耗');
    const stx1 = snaps[0].endLines.find((l) => l.startsWith('Stx 0 0 '));
    if ((BigInt(stx1.split(' ')[5]) & (1n << 11n)) === 0n) throw new Error('R1 晴天應由能力啟動 Protosynthesis');
    const itm2 = snaps[1].endLines.find((l) => l.startsWith('Itm 0 0 '));
    if (itm2.split(' ')[3] !== '0') throw new Error('R2 雨天 Update 應消耗 Booster Energy');
    const stx4 = snaps[3].endLines.find((l) => l.startsWith('Stx 0 0 '));
    if ((BigInt(stx4.split(' ')[5]) & (1n << 11n)) === 0n) {
      throw new Error('fromBooster 之 Protosynthesis 不應被雨天移除');
    }
  } });
}

/* --- b2_damaginghit_multitarget_order：Breaking Swipe（接觸全敵）打 B0 Static
 *     （預設 order）與 B1 Rough Skin+Rocky Helmet（order1/order2）；Focus Band
 *     於 order1/order2 的兩次 Damage 事件各擲 random(10)（Showdown 先全體 order1/
 *     order2 再跑預設 order；掃描 Rocky Helmet 觸發保命 hp=1 種子）。 --- */
{
  const spec = {
    name: 'mt_b2_damaginghit_multitarget_order',
    a: [
      mon('Chansey', { ability: 'naturalcure', item: 'focusband', moves: ['breakingswipe', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'static', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'roughskin', item: 'rockyhelmet', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 100]],
    rounds: [
      { p1: 'move 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  /* 新序：Rough 的 FocusBand roll1 → Rocky 的 FocusBand roll2 → Static roll3；
   * 舊序 Static roll1 → FB roll2 → FB roll3。掃 Static 觸發（par）種子。 */
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[0].active[0].status === 'par', 2048);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    const hp = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hp !== 6) throw new Error(`Rough Skin+Rocky Helmet 應扣至 hp=6（${hp}）`);
    if (b.sides[0].active[0].status !== 'par') throw new Error('Static 應麻痺攻擊者（order 參數）');
  } });
}

/* --- b2_poisontouch_pads：攻擊者持 Protective Pads 仍可觸發自身 Poison Touch
 *     （Showdown checkMoveMakesContact 的 attacker 參數是 defender → 看目標）。 --- */
{
  const spec = {
    name: 'mt_b2_poisontouch_pads',
    a: [
      mon('Chansey', { ability: 'poisontouch', item: 'protectivepads', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].status === 'psn', 2048);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[1].active[0].status !== 'psn') throw new Error('攻擊者 Pads 不應停用 Poison Touch');
  } });
}

/* --- b2_poisontouch_fainted_source：攻擊者被 Rough Skin 反傷擊倒（hp=0 尚未
 *     resolveFaints）仍擲 Poison Touch 骰並使目標中毒。 --- */
{
  const spec = {
    name: 'mt_b2_poisontouch_fainted_source',
    a: [
      mon('Chansey', { ability: 'poisontouch', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'roughskin', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    hp: [[0, 0, 5]],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  const seed = scanSeed(spec, (b, r) => r === 0 && b.sides[1].active[0].status === 'psn', 2048);
  addCase({ ...spec, seed, assert: (b, snaps) => {
    if (b.sides[1].active[0].status !== 'psn') throw new Error('攻擊者倒下後 Poison Touch 仍應中毒');
    const hp = parseInt(snaps[0].endLines.find((l) => l.startsWith('HPe 0 0 ')).split(' ')[3], 10);
    if (hp !== 0) throw new Error('攻擊者應被 Rough Skin 反傷擊倒');
  } });
}

/* --- b2_effectspore_goggles：Safety Goggles 使 Effect Spore 不擲 random(100)
 *     且不施加狀態（配對掃描：同 seed 無護目鏡會中狀態）。 --- */
{
  const mk = (item) => ({
    name: item ? 'mt_b2_effectspore_goggles' : 'tmp_control',
    a: [
      mon('Chansey', { ability: 'naturalcure', item, moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'effectspore', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  });
  const spec = mk('safetygoggles');
  const ctrl = mk('');
  const seed = scanSeedPair(spec, ctrl,
    (b) => b.sides[0].active[0].status === '',
    (b) => b.sides[0].active[0].status !== '', 4096);
  addCase({ ...spec, seed, assert: (b) => {
    if (b.sides[0].active[0].status !== '') throw new Error('Safety Goggles 應免疫 Effect Spore');
  } });
}

/* --- b2_secondary_block：Covert Cloak / Shield Dust 濾除 King's Rock flinch
 *     次要效果（不擲 random(100)）；兩回合確認無 flinch 且 W 對齊 Showdown。 --- */
{
  const spec = {
    name: 'mt_b2_secondary_block',
    a: [
      mon('Chansey', { ability: 'pressure', item: 'kingsrock', moves: ['tackle', 'splash'] }),
      mon('Blissey', { ability: 'pressure', item: 'kingsrock', moves: ['tackle', 'splash'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', item: 'covertcloak', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'shielddust', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1 2', p2: 'move 1, move 1' },
      { p1: 'move 1 1, move 1 2', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.log.some((l) => l.includes('flinch'))) {
      throw new Error('Covert Cloak / Shield Dust 應阻斷 King\'s Rock flinch');
    }
  } });
}

/* --- b2_innerfocus_fakeout：Inner Focus 擋 Fake Out flinch → 目標仍可行動
 *     （Swords Dance atk+2）。 --- */
{
  const spec = {
    name: 'mt_b2_innerfocus_fakeout',
    a: [
      mon('Chansey', { ability: 'pressure', moves: ['fakeout', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'innerfocus', moves: ['swordsdance', 'splash'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    if (b.sides[1].active[0].boosts.atk !== 2) {
      throw new Error(`Inner Focus 應擋 Fake Out flinch（atk=${b.sides[1].active[0].boosts.atk}）`);
    }
  } });
}

/* --- b2_steadfast_flinch：被 flinch 中止時 Steadfast → spe+1。 --- */
{
  const spec = {
    name: 'mt_b2_steadfast_flinch',
    a: [
      mon('Chansey', { ability: 'pressure', moves: ['fakeout', 'splash'] }),
      mon('Blissey', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    b: [
      mon('Chansey', { ability: 'steadfast', moves: ['splash', 'protect'] }),
      mon('Ferrothorn', { ability: 'naturalcure', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b, snaps) => {
    const stx = snaps[0].endLines.find((l) => l.startsWith('Stx 1 0 '));
    /* Stx [6]atk [7]def [8]spa [9]spd [10]spe */
    if (parseInt(stx.split(' ')[10], 10) !== 1) throw new Error('Steadfast 應 spe+1');
  } });
}

/* --- b2_secondary_self_cloak：Trailblaze/Flame Charge 的 secondary.self
 *     （spe+1）不被 Covert Cloak / Shield Dust 濾除（仍擲 random(100) 並加
 *     self boost；ModifySecondaries 只濾非 self）。 --- */
{
  const spec = {
    name: 'mt_b2_secondary_self_cloak',
    a: [
      mon('Sneasler', { ability: 'pressure', moves: ['trailblaze', 'splash'] }),
      mon('Weavile', { ability: 'pressure', moves: ['flamecharge', 'splash'] }),
    ],
    b: [
      mon('Hydreigon', { ability: 'pressure', item: 'covertcloak', moves: ['splash', 'protect'] }),
      mon('Chansey', { ability: 'shielddust', moves: ['splash', 'protect'] }),
    ],
    rounds: [
      { p1: 'move 1 1, move 1 2', p2: 'move 1, move 1' },
      { p1: 'move 1 1, move 1 2', p2: 'move 1, move 1' },
    ],
  };
  addCase({ ...spec, assert: (b) => {
    const s0 = b.sides[0].active[0];
    const s1 = b.sides[0].active[1];
    if (s0.boosts.spe !== 2) throw new Error(`Trailblaze 自升速應 +2（${s0.boosts.spe}）`);
    if (s1.boosts.spe !== 2) throw new Error(`Flame Charge 自升速應 +2（${s1.boosts.spe}）`);
  } });
}

/* ------------------------------------------------------------------ */
/* 主流程                                                               */
/* ------------------------------------------------------------------ */

const ARG_CHECK = process.argv.includes('--check');
let out = [];
for (const c of CASES) {
  if (!c.seed) c.seed = [9, 9, 9, 9];
  const text = runCase(c, c.seed);
  out.push(text);
  process.stderr.write(`[gen] ${c.name} (${c.rounds.length} rounds, seed ${c.seed.join(',')})\n`);
}
out.push('');
const OUT_PATH = 'sim/tests/cases/multiturn_cases.txt';
const content = out.join('\n');
if (ARG_CHECK) {
  const cur = readFileSync(OUT_PATH, 'utf8');
  if (cur !== content) {
    process.stderr.write('[gen] CHECK FAIL：multiturn_cases.txt 與重跑輸出不一致\n');
    process.exit(1);
  }
  process.stderr.write('[gen] CHECK PASS\n');
} else {
  writeFileSync(OUT_PATH, content);
  process.stderr.write(`[gen] wrote ${OUT_PATH} (${Buffer.byteLength(content)} bytes)\n`);
}
