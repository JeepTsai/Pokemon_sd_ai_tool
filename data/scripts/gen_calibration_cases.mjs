#!/usr/bin/env node
/**
 * gen_calibration_cases.mjs — M2a 傷害校準 Oracle 產生器
 *
 * 以本機建置之 Pokémon Showdown 引擎（data/vendor/pokemon-showdown/dist/sim）
 * 為唯一真理來源：對每個案例用 actions.getDamage() + 逐段覆寫 battle.randomizer
 * 產出全 16 段亂數（85%..100%）之精確整數傷害，輸出供 sim/tests/test_damage.c
 * 比對（鐵則 #5：整數誤差 = 0）。
 *
 * 用法：
 *   node data/scripts/gen_calibration_cases.mjs   （直接覆寫 sim/tests/cases/damage_cases.txt，
 *                                                 stdout 僅供 console.error 訊息，勿重導向）
 *
 * 輸出格式（空白分隔、每案例多行）：
 *   CASE <name>
 *   MOVE <id> <bp_ovr> <type_ovr> <cat_ovr> <crit> <spread> <pbond> <stellar>
 *        <force_stab> <ign_imm> <ign_neg_off> <ign_pos_def> <ign_off> <ign_def>
 *        <ovr_atk_stat> <ovr_def_stat> <infiltrates> <analytic> <sheer_force>
 *        <effect_flags_override> <companion_used>          （21 欄）
 *   A/D <level> <t1> <t2> <bt1> <bt2> <terastate> <teratype> <ability> <item>
 *       <species> <hp> <maxhp> <stats×6> <boosts×7> <status> <gender> <speed>
 *       <active_turns> <fallen> <nfe> <terapagos_stellar> <stellar_mask>
 *       <gem_active>                                       （34 欄）
 *   F <weather> <terrain> <doubles> <screens> <aground> <dground>
 *     <ally_a_ability> <ally_d_ability> <ally_a_speed> <ally_d_speed>
 *     <ruin_def> <ruin_spd> <ruin_atk> <ruin_spa>          （14 欄）
 *   E <16 個期望傷害（升冪 85%..100%；免疫=全 0）>
 *   END
 *
 * 備註（M2a 範圍限制）：
 *   - 不含 OHKO、固定傷害、多段命中、Confusion damage（M2c）。
 *   - 屬性變化特性（Pixilate 等）由本腳本預先套用 move.type 變更
 *     （等同 Showdown onModifyMove 在 getDamage 前完成），並設定
 *     move.typeChangerBoosted 以觸發 Showdown 端 1.2x；C 端依同條件補 1.2x。
 *   - Sheer Force：move.hasSheerForce 由本腳本依「DB 有 secondary」條件設定，
 *     C 端以同條件（MoveEntry.secondary_chance>0 → 輸入旗標）判定。
 *   - Slow Start 以 abilityState.counter=5 模擬前 5 回合（C 端用 active_turns<5）。
 */
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { createRequire } from 'node:module';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
process.chdir(ROOT);

const require = createRequire(import.meta.url);
const showdownSim = require(path.join(ROOT, 'data', 'vendor', 'pokemon-showdown', 'dist', 'sim', 'index.js'));
const BattleCtor = showdownSim.Battle;
const Dex = showdownSim.Dex;

const REGISTRY = JSON.parse(readFileSync('data/static/registry_lock.json', 'utf8'));
const CHAMPS = Dex.mod('champions');

/* 屬性順序：與 sim/include/ids.h TypeID、build_static_db.py TYPE_ORDER 一致 */
const TYPE_ORDER = ['Normal', 'Fire', 'Water', 'Electric', 'Grass', 'Ice', 'Fighting',
  'Poison', 'Ground', 'Flying', 'Psychic', 'Bug', 'Rock', 'Ghost', 'Dragon', 'Dark',
  'Steel', 'Fairy'];
const TYPE = Object.fromEntries(TYPE_ORDER.map((n, i) => [n, i]));
TYPE.Stellar = 18;
TYPE['???'] = 19;
const TYPE_NONE = 255;

const STATUS = { brn: 8, par: 16, psn: 32, tox: 64, slp: 0, frz: 0 }; // 睡眠/冰凍不影響傷害段
const GENDER = { '': 0, M: 1, F: 2 };
const WEATHER = {
  none: 0, sunnyday: 1, raindance: 2, sandstorm: 3, snowscape: 4,
  desolateland: 5, primordialsea: 6,
};
const TERRAIN = { none: 0, electricterrain: 1, grassyterrain: 2, psychicterrain: 3, mistyterrain: 4 };
const SCREENS = { reflect: 1, lightscreen: 2, auroraveil: 4 };

const idOf = (table, key) => {
  const v = REGISTRY[table][key];
  if (v === undefined) throw new Error(`registry_lock 缺少 ${table}:${key}`);
  return v;
};

/* ------------------------------------------------------------------ */
/* Showdown 戰場建構                                                    */
/* ------------------------------------------------------------------ */

function makeTeam(specs) {
  return specs.map((s) => ({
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
}

function newBattle(specsA, specsB) {
  return new BattleCtor({
    formatid: 'gen9championsdoublescustomgame@@@!Team Preview',
    seed: [1, 2, 3, 4],
    p1: { name: 'A', team: makeTeam(specsA) },
    p2: { name: 'B', team: makeTeam(specsB) },
  });
}

/* isGrounded() 之案例子集複刻（重力/半隱形等 M2a 不使用；順序對齊 Showdown） */
function isGrounded(mon) {
  if (mon.item === 'ironball') return true;
  if (mon.types.includes('Flying')) return false;
  if (mon.ability === 'levitate') return false;
  if (mon.item === 'airballoon') return false;
  return true;
}

/* ------------------------------------------------------------------ */
/* 案例產生                                                            */
/* ------------------------------------------------------------------ */

const CASES = [];
const addCase = (name, opts) => CASES.push({ name, ...opts });

const DUMMY = { species: 'Ditto', ability: 'pressure', moves: ['splash'] };

function buildMonSpec(side, spec) {
  return {
    species: spec.species ?? 'Ditto',
    ability: spec.ability ?? 'pressure',
    item: spec.item ?? '',
    evs: spec.evs ?? {},
    nature: spec.nature ?? 'Serious',
    moves: spec.moves ?? ['splash'],
    gender: spec.gender ?? 'N',
    teraType: spec.teraType,
    level: spec.level ?? 50,
  };
}

/** 產生一組案例：對每個 case 建 Showdown 戰場、16 段亂數、輸出 */
function runCase(c) {
  const a = c.attacker;
  const d = c.defender;
  let companionUsed = false;
  const battle = newBattle(
    [buildMonSpec(0, a), buildMonSpec(0, c.attackerAlly ?? DUMMY)],
    [buildMonSpec(1, d), buildMonSpec(1, c.defenderAlly ?? DUMMY)],
  );
  const atk = battle.sides[0].active[0];
  const def = battle.sides[1].active[0];
  if (!atk || !def) throw new Error(`battle active 缺失：${c.name}`);

  /* 狀態注入 */
  for (const [stat, v] of Object.entries(a.boosts ?? {})) atk.boosts[stat] = v;
  for (const [stat, v] of Object.entries(d.boosts ?? {})) def.boosts[stat] = v;
  if (a.hp !== undefined) { atk.hp = Math.min(a.hp, atk.maxhp); }
  if (d.hp !== undefined) { def.hp = Math.min(d.hp, def.maxhp); }
  if (a.status) atk.setStatus(a.status, null);
  if (d.status) def.setStatus(d.status, null);
  if (a.activeTurns !== undefined) atk.activeTurns = a.activeTurns;
  if (d.activeTurns !== undefined) def.activeTurns = d.activeTurns;
  if (d.newlySwitched !== undefined) def.newlySwitched = d.newlySwitched;
  if (a.fallen !== undefined) atk.abilityState.fallen = a.fallen;
  if (atk.ability === 'slowstart' && (a.activeTurns ?? 1) < 5) {
    atk.abilityState.counter = 5;   // Slow Start 前 5 回合（onResidual 遞減）
  }
  if (a.tera) {
    atk.terastallized = a.tera === 'Stellar' ? 'Stellar' : a.tera;
    if (a.tera === 'Stellar' && a.stellarBoosted) {
      atk.stellarBoostedTypes = a.stellarBoosted.slice();
    }
  }
  if (d.tera) def.terastallized = d.tera === 'Stellar' ? 'Stellar' : d.tera;

  /* 屬性寶石 volatile（gem）：onSourceTryPrimaryHit 在 getDamage 前掛上 */
  if (c.gem) atk.addVolatile('gem', null);
  /* Fusion Flare/Bolt：夥伴招式本回合已先命中（lastSuccessfulMoveThisTurn） */
  if (c.fusionUsed) {
    battle.lastSuccessfulMoveThisTurn = c.move === 'fusionflare' ? 'fusionbolt' : 'fusionflare';
    companionUsed = true;
  }

  /* 場地 */
  if (c.weather) {
    battle.field.setWeather(CHAMPS.conditions.get(c.weather), atk);
  }
  if (c.terrain) {
    battle.field.setTerrain(CHAMPS.conditions.get(c.terrain), atk);
  }
  if (c.defScreens) {
    for (const s of c.defScreens) {
      battle.sides[1].addSideCondition(s, def);
    }
  }

  /* 招式（每次呼叫 getDamage 用全新 ActiveMove，避免 stellarBoosted 帶入） */
  const moveId = c.move;
  const moveData = CHAMPS.moves.get(moveId);

  /* useMove 前置情境（Unaware / Mold Breaker 類 handler 依 activePokemon/activeTarget 判定） */
  battle.activePokemon = atk;
  battle.activeTarget = c.confusion ? atk : def;   // 混亂自傷：activeTarget = 自己

  /* Sheer Force：C 端以 DB secondary 條件判定；此處同條件設定 hasSheerForce */
  const sheerForceActive = atk.ability === 'sheerforce' &&
    (moveData.secondaries?.length || moveData.secondary);
  /* Infiltrator：onModifyMove 在 getDamage 前設定 move.infiltrates */
  const infiltrates = c.infiltrates || atk.ability === 'infiltrator';
  /* 屬性變化特性：預先套用（等同 onModifyMove 在 getDamage 前完成） */
  const CHANGER = { pixilate: 'Fairy', aerilate: 'Flying', refrigerate: 'Ice', galvanize: 'Electric', normalize: 'Normal' };
  const changerType = CHANGER[atk.ability];
  const TYPECHANGER_EXC = ['judgment', 'multiattack', 'naturalgift', 'revelationdance',
    'technoblast', 'terrainpulse', 'weatherball'];
  const changerApplies = changerType && moveData.type === 'Normal' &&
      !TYPECHANGER_EXC.includes(moveId) &&
      !(moveId === 'hiddenpower' && atk.ability === 'normalize') &&
      !(moveId === 'terablast' && a.tera);
  /* Weather Ball / Terrain Pulse：onModifyType/onModifyMove 於 getDamage 前完成 */
  const WEATHERBALL_TYPE = { sunnyday: 'Fire', desolateland: 'Fire', raindance: 'Water',
    primordialsea: 'Water', sandstorm: 'Rock', snowscape: 'Ice' };
  const TERRAINPULSE_TYPE = { electricterrain: 'Electric', grassyterrain: 'Grass',
    psychicterrain: 'Psychic', mistyterrain: 'Fairy' };
  /* 固定傷害：move.damage / ohko / damageCallback（免疫檢查後直接回傳） */
  let fixedDamage = 0;
  if (moveData.ohko) {
    fixedDamage = 65534;  // DMG_FIXED_OHKO
  } else if (moveData.damage === 'level') {
    fixedDamage = 65535;  // DMG_FIXED_LEVEL
  } else if (typeof moveData.damage === 'number') {
    fixedDamage = moveData.damage;
  } else if (typeof moveData.damageCallback === 'function') {
    fixedDamage = Math.trunc(moveData.damageCallback.call(battle, atk, def));
  }
  const offensiveFromTarget = moveData.overrideOffensivePokemon === 'target' ? 1 : 0;
  const isConfusion = c.confusion === true;
  /* Tera Blast：太晶化時改為太晶屬性；unboosted atk > spa → 物理 */
  let categoryOverride = 255;
  let bpOverride = 0;
  let typeOverride = 255;
  let resolvedTypeName = moveData.type;
  if (moveId === 'terablast' && a.tera) {
    resolvedTypeName = a.tera === 'Stellar' ? 'Stellar' : a.tera;
    typeOverride = TYPE[resolvedTypeName];
    if (atk.getStat('atk', false, true) > atk.getStat('spa', false, true)) {
      categoryOverride = 0; // Physical
    }
  } else if (changerApplies) {
    resolvedTypeName = changerType;
    typeOverride = TYPE[resolvedTypeName];
  } else if (moveId === 'terastarstorm' &&
             (a.species ?? '') === 'terapagos-stellar' && a.tera) {
    /* Terapagos-Stellar 專屬招式轉星晶屬性（onModifyType 在 getDamage 前完成） */
    resolvedTypeName = 'Stellar';
    typeOverride = TYPE.Stellar;
  } else if (moveId === 'weatherball' && c.weather) {
    resolvedTypeName = WEATHERBALL_TYPE[c.weather] ?? moveData.type;
    typeOverride = TYPE[resolvedTypeName];
    bpOverride = 100;   // onModifyMove：威力 ×2
  } else if (moveId === 'terrainpulse' && c.terrain && isGrounded(atk)) {
    resolvedTypeName = TERRAINPULSE_TYPE[c.terrain] ?? moveData.type;
    typeOverride = TYPE[resolvedTypeName];
    bpOverride = 100;   // onModifyMove：威力 ×2
  }
  /* Body Press：資料欄位 overrideOffensiveStat: 'def'（STAT_DEF = 2） */
  const overrideOffensiveStat = moveId === 'bodypress' ? 2 : 255;
  /* Psyshock 系：資料欄位 overrideDefensiveStat: 'def'（STAT_DEF = 2） */
  const overrideDefensiveStat = ['psyshock', 'psystrike', 'secretsword'].includes(moveId) ? 2 : 255;
  /* Parental Bond：第二擊（move.hit>1 且 multihitType=parentalbond）→ 0.25x */
  const pbond = c.pbond === true;
  /* 動態威力招式：以 Showdown basePowerCallback 結果作為 C 端 bp 覆寫。
   * Showdown 端 getDamage 內自行呼叫 callback，C 端吃同一數值。 */
  if (typeof moveData.basePowerCallback === 'function') {
    const probe = battle.dex.getActiveMove(moveId);
    if (changerApplies || moveId === 'terablast') probe.type = resolvedTypeName;
    if (categoryOverride !== 255) probe.category = categoryOverride === 0 ? 'Physical' : 'Special';
    bpOverride = Math.trunc(moveData.basePowerCallback.call(battle, atk, def, probe));
    if (bpOverride <= 0) throw new Error(`basePowerCallback 回傳 ${bpOverride}：${c.name}`);
  }

  /* 期望值收集；免疫 → getDamage 回傳 false → 0 */
  const expected = [];

  /* 抗性莓果：eatItem() 會在 getDamage 內消耗道具並記錄 berryWeaken
   * （Ripen 於 EatItem 事件寫入 abilityState）。逐 roll 還原以保持單擊語意。 */
  const RESIST_BERRY_ITEMS = new Set(['occaberry', 'chartiberry', 'chilanberry', 'chopleberry',
    'cobaberry', 'colburberry', 'habanberry', 'kasibberry', 'kebiaberry', 'passhoberry',
    'payapaberry', 'rindoberry', 'roseliberry', 'shucaberry', 'tangaberry', 'wacanberry',
    'yacheberry', 'babiriberry']);
  const defBerry = RESIST_BERRY_ITEMS.has(d.item ?? '') ? d.item : null;

  /* 招式旗標位元（對齊 build_static_db.py MOVE_FLAG_BITS）；Punching Glove 於
   * getDamage 前移除 contact（onModifyMove） */
  const FLAG_BITS = { protect: 0, mirror: 1, contact: 2, sound: 3, punch: 4, bite: 5,
    pulse: 6, bullet: 7, wind: 8, slicing: 9, powder: 10, heal: 11, bypasssub: 12,
    allyanim: 13, metronome: 14, gravity: 15, charge: 16, recharge: 17, failencore: 18,
    nonsky: 19, distance: 20, noassist: 21, futuremove: 22 };
  const flagMask = (flags) => Object.entries(flags ?? {})
    .reduce((m, [k, v]) => (v && k in FLAG_BITS ? m | (1 << FLAG_BITS[k]) : m), 0);
  const flagsOverride = (atk.item === 'punchingglove' && (moveData.flags ?? {}).punch)
    ? flagMask({ ...moveData.flags, contact: 0 }) : 0;

  for (let r = 0; r < 16; r++) {
    const factor = 85 + r; // 升冪
    battle.randomizer = (base) => Math.trunc(Math.trunc(base * factor) / 100);
    const move = battle.dex.getActiveMove(moveId);
    move.willCrit = c.crit === true;
    if (c.spread) move.spreadHit = true;
    if (sheerForceActive) move.hasSheerForce = true;
    if (infiltrates) move.infiltrates = true;
    if (changerApplies) {
      move.typeChangerBoosted = CHAMPS.abilities.get(atk.ability);
    }
    if (resolvedTypeName !== moveData.type) {
      move.type = resolvedTypeName;
    }
    if (bpOverride && typeof moveData.basePowerCallback !== 'function') {
      move.basePower = bpOverride;   // onModifyMove 預加倍（Weather Ball 等；callback 招式由引擎自算）
    }
    if (categoryOverride !== 255) move.category = categoryOverride === 0 ? 'Physical' : 'Special';
    if (pbond) {
      move.multihitType = 'parentalbond';
      move.hit = 2;
    }
    if (flagsOverride) {
      move.flags = { ...move.flags };
      delete move.flags.contact;   // Punching Glove onModifyMove
    }
    if (defBerry) {
      def.setItem(defBerry);
      delete def.abilityState.berryWeaken;
    }
    /* Stellar 一次性增幅：每段亂數前還原 */
    const sbtSnapshot = atk.stellarBoostedTypes ? atk.stellarBoostedTypes.slice() : null;
    const dmg = isConfusion
      ? battle.actions.getConfusionDamage(atk, 40)
      : battle.actions.getDamage(atk, def, move);
    if (sbtSnapshot) atk.stellarBoostedTypes = sbtSnapshot;
    if (dmg === false || dmg === undefined || dmg === null) {
      expected.push(0);
    } else if (typeof dmg !== 'number') {
      throw new Error(`getDamage 回傳非數值 ${dmg}：${c.name}`);
    } else {
      expected.push(dmg);
    }
  }

  /* --- 組 C 端輸入 --- */
  const monOut = (mon, spec, isAttacker) => {
    const sp = CHAMPS.species.get(spec.species ?? 'Ditto');
    const types = mon.getTypes().slice();
    const baseTypes = mon.getTypes(false, true).slice();
    const t = (name) => (name === undefined || name === '???' ? TYPE_NONE : TYPE[name]);
    let teraState = 0;
    let teraType = TYPE_NONE;
    if (mon.terastallized === 'Stellar') {
      teraState = 2;
      teraType = TYPE.Stellar;
    } else if (mon.terastallized) {
      teraState = 1;
      teraType = TYPE[mon.terastallized];
    }
    const status = STATUS[mon.status] ?? 0;
    const stats = [mon.storedStats.hp ?? sp.baseStats.hp, mon.storedStats.atk, mon.storedStats.def,
      mon.storedStats.spa, mon.storedStats.spd, mon.storedStats.spe];
    const hp = isAttacker ? (a.hp !== undefined ? Math.min(a.hp, mon.maxhp) : mon.hp)
      : (d.hp !== undefined ? Math.min(d.hp, mon.maxhp) : mon.hp);
    const boostList = ['atk', 'def', 'spa', 'spd', 'spe', 'accuracy', 'evasion']
      .map((k) => mon.boosts[k] ?? 0);
    const stellarMask = (mon.stellarBoostedTypes ?? [])
      .reduce((m, ty) => m | (1 << TYPE[ty]), 0);
    return [
      mon.level ?? 50,
      t(types[0]), t(types[1]),
      t(baseTypes[0]), t(baseTypes[1]),
      teraState, teraType,
      idOf('abilities', mon.ability || 'pressure'),
      spec.item ? idOf('items', spec.item) : 0,
      sp.num,
      hp, mon.maxhp,
      ...stats,
      ...boostList,
      status,
      GENDER[mon.gender] ?? 0,
      mon.getStat('spe'),
      mon.activeTurns ?? 0,
      (isAttacker ? (a.fallen ?? 0) : 0),
      sp.nfe ? 1 : 0,
      (spec.species ?? '') === 'Terapagos-Stellar' ? 1 : 0,
      stellarMask,
      (isAttacker && c.gem) ? 1 : 0,
    ];
  };

  const aLine = monOut(atk, a, true);
  const dLine = monOut(def, d, false);

  const screens = (c.defScreens ?? []).reduce((m, s) => m | SCREENS[s], 0);
  const atkAlly = battle.sides[0].active[1];
  const defAlly = battle.sides[1].active[1];
  /* Ruin 系（onAnyModify*）：持有者速度；持有者即 stat owner 時不觸發 → 0。
   * Showdown handler：target（stat owner）自身持有同名 Ruin → early return，
   * 故即使場上另一隻也持有，對該 stat owner 一律不降。 */
  const ruinSpeed = (ability, holderMon, ownerMon) =>
    (holderMon && holderMon.ability === ability && holderMon !== ownerMon &&
     ownerMon.ability !== ability)
      ? holderMon.getStat('spe') : 0;
  const fLine = [
    WEATHER[c.weather ?? 'none'],
    TERRAIN[c.terrain ?? 'none'],
    1, // doubles（本引擎雙打）
    screens,
    isGrounded(atk) ? 1 : 0,
    isGrounded(def) ? 1 : 0,
    (c.attackerAlly?.ability ?? '') ? idOf('abilities', c.attackerAlly.ability) : 0,
    (c.defenderAlly?.ability ?? '') ? idOf('abilities', c.defenderAlly.ability) : 0,
    atkAlly ? atkAlly.getStat('spe') : 0,
    defAlly ? defAlly.getStat('spe') : 0,
    ruinSpeed('swordofruin', atk, def) || ruinSpeed('swordofruin', defAlly, def),
    ruinSpeed('beadsofruin', atk, def) || ruinSpeed('beadsofruin', defAlly, def),
    ruinSpeed('tabletsofruin', def, atk) || ruinSpeed('tabletsofruin', atkAlly, atk),
    ruinSpeed('vesselofruin', def, atk) || ruinSpeed('vesselofruin', atkAlly, atk),
  ];

  const mLine = [
    idOf('moves', moveId),
    bpOverride,
    typeOverride,
    categoryOverride,
    c.crit ? 1 : 0,
    c.spread ? 1 : 0,
    c.pbond ? 1 : 0,
    c.stellarBoosted ? 1 : 0,
    0, 0, 0, 0, 0, 0, // force_stab / ignore_* （M2a 案例不使用）
    overrideOffensiveStat,
    overrideDefensiveStat,
    infiltrates ? 1 : 0,
    c.analytic ? 1 : 0,
    sheerForceActive ? 1 : 0,
    flagsOverride,
    companionUsed ? 1 : 0,
    fixedDamage,
    offensiveFromTarget,
    isConfusion ? 1 : 0,
  ];

  CASES_OUT.push({ name: c.name, m: mLine, a: aLine, d: dLine, f: fLine, e: expected });
}

const CASES_OUT = [];

/* ================================================================== */
/* 案例集                                                              */
/* ================================================================== */

/* --- 基礎公式（無特性/道具修正） ---------------------------------- */
addCase('base_flamethrower', {
  move: 'flamethrower',
  attacker: { species: 'Charizard', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'Garchomp', evs: { hp: 32, spd: 4 }, nature: 'Jolly', moves: ['earthquake'] },
});

/* --- 19 屬性全覆蓋（典型 Reg M-D 招式 vs 單/雙屬性守方） ----------- */
const atkMovesByType = {
  Normal: 'doubleedge', Fire: 'flamethrower', Water: 'hydropump', Electric: 'thunderbolt',
  Grass: 'energyball', Ice: 'icebeam', Fighting: 'closecombat', Poison: 'sludgebomb',
  Ground: 'earthquake', Flying: 'airslash', Psychic: 'psychic', Bug: 'xscissor',
  Rock: 'stoneedge', Ghost: 'shadowball', Dragon: 'dracometeor', Dark: 'knockoff',
  Steel: 'ironhead', Fairy: 'moonblast',
};
const defenders = ['garchomp', 'tyranitar', 'skarmory', 'gengar', 'ferrothorn',
  'dragapult', 'sylveon', 'heatran', 'ursaluna'];
for (const [ty, mv] of Object.entries(atkMovesByType)) {
  for (const dName of defenders) {
    addCase(`type_${ty.toLowerCase()}_vs_${dName}`, {
      move: mv,
      attacker: { species: 'Salamence', evs: { atk: 32, spa: 32 }, nature: 'Serious', moves: [mv] },
      defender: { species: dName, evs: { hp: 32 }, moves: ['rest'] },
    });
  }
}

/* --- 雙屬性守方（相剋疊乘 / 免疫） --------------------------------- */
for (const mv of ['earthquake', 'icebeam', 'closecombat', 'shadowball', 'dracometeor']) {
  addCase(`dual_${mv}`, {
    move: mv,
    attacker: { species: 'Salamence', evs: { atk: 32, spa: 32 }, moves: [mv] },
    defender: { species: 'dragonite', evs: { hp: 32 }, moves: ['rest'] },
  });
}

/* --- 階級（±1..±6；要害忽略攻負/守正） ----------------------------- */
for (const boost of [-6, -3, -1, 0, 1, 3, 6]) {
  addCase(`boost_atk${boost >= 0 ? '+' : ''}${boost}_closecombat`, {
    move: 'closecombat',
    attacker: { species: 'zarude', evs: { atk: 32 }, moves: ['closecombat'], boosts: { atk: boost } },
    defender: { species: 'miltank', evs: { hp: 32, def: 32 }, moves: ['rest'] },
  });
  addCase(`boost_def${boost >= 0 ? '+' : ''}${boost}_closecombat`, {
    move: 'closecombat',
    attacker: { species: 'zarude', evs: { atk: 32 }, moves: ['closecombat'] },
    defender: { species: 'miltank', evs: { hp: 32, def: 32 }, moves: ['rest'], boosts: { def: boost } },
  });
  addCase(`boost_spa${boost >= 0 ? '+' : ''}${boost}_psychic`, {
    move: 'psychic',
    attacker: { species: 'mesprit', evs: { spa: 32 }, moves: ['psychic'], boosts: { spa: boost } },
    defender: { species: 'golisopod', evs: { hp: 32, spd: 32 }, moves: ['rest'] },
  });
}
addCase('boost_crit_ignores', {
  move: 'stoneedge',
  crit: true,
  attacker: { species: 'lycanroc', evs: { atk: 32 }, moves: ['stoneedge'], boosts: { atk: -3 } },
  defender: { species: 'conkeldurr', evs: { hp: 32, def: 32 }, moves: ['rest'], boosts: { def: +3 } },
});
addCase('boost_unaware_attacker_boosts', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], boosts: { atk: 3 } },
  defender: { species: 'miltank', evs: { hp: 32, def: 32 }, moves: ['rest'], ability: 'unaware' },
});
addCase('boost_unaware_defender_boosts', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'miltank', evs: { hp: 32, def: 32 }, moves: ['rest'], ability: 'unaware', boosts: { def: 3 } },
});
addCase('bodypress', {
  move: 'bodypress',
  attacker: { species: 'corviknight', evs: { def: 32 }, moves: ['bodypress'], ability: 'mirrorarmor' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- 要害 --------------------------------------------------------- */
addCase('crit_stoneedge', {
  move: 'stoneedge', crit: true,
  attacker: { species: 'lycanroc', evs: { atk: 32 }, moves: ['stoneedge'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('crit_flowertrick_battlearmor', {
  move: 'flowertrick', crit: true,
  attacker: { species: 'meowscarada', evs: { spa: 32 }, moves: ['flowertrick'] },
  defender: { species: 'kangaskhan', evs: { hp: 32, spd: 16 }, moves: ['rest'], ability: 'battlearmor' },
});
addCase('crit_sniper', {
  move: 'stoneedge', crit: true,
  attacker: { species: 'dodrio', evs: { atk: 32 }, moves: ['drillpeck'], ability: 'sniper' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- 雙打分散 ------------------------------------------------------ */
addCase('spread_earthquake', {
  move: 'earthquake', spread: true,
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('spread_hypervoice', {
  move: 'hypervoice', spread: true,
  attacker: { species: 'sylveon', evs: { spa: 32 }, nature: 'Modest', moves: ['hypervoice'] },
  defender: { species: 'garchomp', evs: { hp: 32, spd: 16 }, moves: ['rest'] },
});
addCase('spread_reflect', {
  move: 'closecombat', spread: true,
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defScreens: ['reflect'],
});

/* --- 天氣 ---------------------------------------------------------- */
addCase('sun_fire_vs_water', {
  move: 'flamethrower', weather: 'sunnyday',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'blastoise', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('sun_fire_vs_fire', {
  move: 'flamethrower', weather: 'sunnyday',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'charizard', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('sun_water', {
  move: 'hydropump', weather: 'sunnyday',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['hydropump'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('sun_hydrosteam', {
  move: 'hydrosteam', weather: 'sunnyday',
  attacker: { species: 'volcanion', evs: { spa: 32 }, nature: 'Modest', moves: ['hydrosteam'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('rain_water', {
  move: 'hydropump', weather: 'raindance',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['hydropump'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('rain_fire', {
  move: 'flamethrower', weather: 'raindance',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('harsh_sun_fire', {
  move: 'flamethrower', weather: 'desolateland',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('heavy_rain_water', {
  move: 'hydropump', weather: 'primordialsea',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['hydropump'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('sand_rock_spd', {
  move: 'psychic', weather: 'sandstorm',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('snow_ice_def', {
  move: 'icebeam', weather: 'snowscape',
  attacker: { species: 'weavile', evs: { spa: 32 }, nature: 'Modest', moves: ['icebeam'] },
  defender: { species: 'lapras', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('snow_ice_def_special', {
  move: 'moonblast', weather: 'snowscape',
  attacker: { species: 'sylveon', evs: { spa: 32 }, nature: 'Modest', moves: ['moonblast'] },
  defender: { species: 'lapras', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- 場地 ---------------------------------------------------------- */
addCase('terrain_electric', {
  move: 'thunderbolt', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrain_electric_ungrounded', {
  move: 'thunderbolt', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'], item: 'airballoon' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrain_grassy', {
  move: 'energyball', terrain: 'grassyterrain',
  attacker: { species: 'rillaboom', evs: { spa: 32 }, nature: 'Modest', moves: ['energyball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrain_grassy_eq', {
  move: 'earthquake', terrain: 'grassyterrain',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('terrain_grassy_eq_ungrounded', {
  move: 'earthquake', terrain: 'grassyterrain',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'noivern', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('terrain_psychic', {
  move: 'psychic', terrain: 'psychicterrain',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrain_misty_dragon', {
  move: 'dracometeor', terrain: 'mistyterrain',
  attacker: { species: 'hydreigon', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrain_misty_dragon_ungrounded', {
  move: 'dracometeor', terrain: 'mistyterrain',
  attacker: { species: 'hydreigon', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'] },
  defender: { species: 'noivern', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- 反牆 ---------------------------------------------------------- */
addCase('screen_reflect_phys', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defScreens: ['reflect'],
});
addCase('screen_lightscreen_spec', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  defScreens: ['lightscreen'],
});
addCase('screen_veil_phys', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defScreens: ['auroraveil'],
});
addCase('screen_veil_spec', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  defScreens: ['auroraveil'],
});
addCase('screen_reflect_crit', {
  move: 'stoneedge', crit: true,
  attacker: { species: 'lycanroc', evs: { atk: 32 }, moves: ['stoneedge'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defScreens: ['reflect'],
});
addCase('screen_reflect_infiltrator', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], ability: 'infiltrator' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defScreens: ['reflect'],
});

/* --- 異常（灼傷） --------------------------------------------------- */
addCase('burn_physical', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], status: 'brn' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('burn_guts', {
  move: 'closecombat',
  attacker: { species: ' Ursaluna'.trim(), evs: { atk: 32 }, moves: ['closecombat'], status: 'brn', ability: 'guts' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('burn_facade', {
  move: 'facade',
  attacker: { species: 'dodrio', evs: { atk: 32 }, moves: ['facade'], status: 'brn' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('burn_special_ignored', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], status: 'brn' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- 道具 ---------------------------------------------------------- */
addCase('item_choiceband', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], item: 'choiceband' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('item_choicespecs', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], item: 'choicespecs' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_lifeorb', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], item: 'lifeorb' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_expertbelt_se', {
  move: 'icebeam',
  attacker: { species: 'weavile', evs: { spa: 32 }, nature: 'Modest', moves: ['icebeam'], item: 'expertbelt' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_expertbelt_resisted', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'], item: 'expertbelt' },
  defender: { species: 'charizard', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_muscleband', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], item: 'muscleband' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('item_wiseglasses', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], item: 'wiseglasses' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_charcoal', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'], item: 'charcoal' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('item_assaultvest', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'], item: 'assaultvest' },
});
addCase('item_eviolite', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'munchlax', evs: { hp: 32, def: 16 }, moves: ['rest'], item: 'eviolite' },
});
addCase('item_lightball_pikachu', {
  move: 'thunderbolt',
  attacker: { species: 'pikachu', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'], item: 'lightball' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- 特性：攻方 BP 系 ---------------------------------------------- */
addCase('ab_technician', {
  move: 'machpunch',
  attacker: { species: 'scizor', evs: { atk: 32 }, moves: ['machpunch'], ability: 'technician' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_technician_terrain', {
  move: 'machpunch', terrain: 'electricterrain',
  attacker: { species: 'pikachu', evs: { atk: 32 }, moves: ['thunderpunch'], ability: 'technician' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_toughclaws', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['furyswipes'], ability: 'toughclaws' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_ironfist', {
  move: 'thunderpunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['thunderpunch'], ability: 'ironfist' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_strongjaw', {
  move: 'crunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['crunch'], ability: 'strongjaw' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_megalauncher', {
  move: 'darkpulse',
  attacker: { species: 'bidoof', evs: { spa: 32 }, nature: 'Modest', moves: ['darkpulse'], ability: 'megalauncher' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_sharpness', {
  move: 'nightslash',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['nightslash'], ability: 'sharpness' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_reckless', {
  move: 'bravebird',
  attacker: { species: 'staraptor', evs: { atk: 32 }, moves: ['bravebird'], ability: 'reckless' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_punkrock_sound', {
  move: 'boomburst',
  attacker: { species: 'exploud', evs: { spa: 32 }, nature: 'Modest', moves: ['boomburst'], ability: 'punkrock' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_sheerforce', {
  move: 'icepunch',
  attacker: { species: 'darmanitan', evs: { atk: 32 }, moves: ['icepunch'], ability: 'sheerforce' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_analytic', {
  move: 'psychic', analytic: true,
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], ability: 'analytic' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_supremeoverlord', {
  move: 'closecombat',
  attacker: { species: 'kingambit', evs: { atk: 32 }, moves: ['closecombat'], ability: 'supremeoverlord', fallen: 3 },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_rivalry_same', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], ability: 'rivalry', gender: 'M' },
  defender: { species: 'nidoking', evs: { hp: 32, def: 16 }, moves: ['rest'], gender: 'M' },
});
addCase('ab_rivalry_diff', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], ability: 'rivalry', gender: 'M' },
  defender: { species: 'nidoqueen', evs: { hp: 32, def: 16 }, moves: ['rest'], gender: 'F' },
});

/* --- 特性：攻方 Atk/SpA 系 ----------------------------------------- */
addCase('ab_hugepower', {
  move: 'closecombat',
  attacker: { species: 'azumarill', evs: { atk: 32 }, moves: ['closecombat'], ability: 'hugepower' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_guts', {
  move: 'closecombat',
  attacker: { species: ' Ursaluna'.trim(), evs: { atk: 32 }, moves: ['closecombat'], ability: 'guts', status: 'psn' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_blaze', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'], ability: 'blaze', hp: 30 },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_waterbubble_water', {
  move: 'liquidation',
  attacker: { species: 'araquanid', evs: { atk: 32 }, moves: ['liquidation'], ability: 'waterbubble' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_waterbubble_fire_halved', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'araquanid', evs: { hp: 32 }, moves: ['rest'], ability: 'waterbubble' },
});
addCase('ab_transistor', {
  move: 'thunderbolt',
  attacker: { species: 'raichu', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'], ability: 'transistor' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_slowstart', {
  move: 'closecombat',
  attacker: { species: 'regigigas', evs: { atk: 32 }, moves: ['closecombat'], ability: 'slowstart', activeTurns: 0 },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_defeatist', {
  move: 'wingattack',
  attacker: { species: 'archen', evs: { atk: 32 }, moves: ['wingattack'], ability: 'defeatist', hp: 40 },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_stakeout', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], ability: 'stakeout' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'], activeTurns: 0 },
});
addCase('ab_solarpower', {
  move: 'thunderbolt', weather: 'sunnyday',
  attacker: { species: 'heliolisk', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'], ability: 'solarpower' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_hadronengine', {
  move: 'thunderbolt', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'], ability: 'hadronengine' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_orichalcumpulse', {
  move: 'closecombat', weather: 'sunnyday',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], ability: 'orichalcumpulse' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- 特性：守方系 --------------------------------------------------- */
addCase('ab_furcoat', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'delibird', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'furcoat' },
});
addCase('ab_thickfat', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'ursaring', evs: { hp: 32 }, moves: ['rest'], ability: 'thickfat' },
});
addCase('ab_thickfat_ice', {
  move: 'icebeam',
  attacker: { species: 'weavile', evs: { spa: 32 }, nature: 'Modest', moves: ['icebeam'] },
  defender: { species: 'ursaring', evs: { hp: 32 }, moves: ['rest'], ability: 'thickfat' },
});
addCase('ab_heatproof', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'bronzong', evs: { hp: 32 }, moves: ['rest'], ability: 'heatproof' },
});
addCase('ab_filter', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'mudsdale', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'filter' },
});
addCase('ab_multiscale', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'dragonite', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'multiscale' },
});
addCase('ab_multiscale_damaged', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'dragonite', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'multiscale', hp: 30 },
});
addCase('ab_icescales', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'flittle', evs: { hp: 32 }, moves: ['rest'], ability: 'icescales' },
});
addCase('ab_icescales_phys', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'flittle', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'icescales' },
});
addCase('ab_fluffy_fire', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'lurantis', evs: { hp: 32 }, moves: ['rest'], ability: 'fluffy' },
});
addCase('ab_fluffy_contact', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'lurantis', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'fluffy' },
});
addCase('ab_fluffy_fire_contact', {
  move: 'firepunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['firepunch'] },
  defender: { species: 'lurantis', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'fluffy' },
});
addCase('ab_tintedlens', {
  move: 'psychic',
  attacker: { species: 'butterfree', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], ability: 'tintedlens' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_neuroforce', {
  move: 'psychic',
  attacker: { species: 'necrozma', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], ability: 'neuroforce' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('ab_solidrock', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'carracosta', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'solidrock' },
});
addCase('ab_marvelscale', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'miltank', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'marvelscale', status: 'par' },
});
addCase('ab_grasspelt', {
  move: 'closecombat', terrain: 'grassyterrain',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'quagsire', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'grasspelt' },
});

/* --- STAB / 太晶化 / 星晶 ------------------------------------------- */
addCase('stab_single', {
  move: 'flamethrower',
  attacker: { species: 'charizard', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('stab_dual_type_match', {
  move: 'dracometeor',
  attacker: { species: 'hydreigon', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('tera_atacker_new_type', {
  move: 'moonblast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['moonblast'], tera: 'Fairy' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('tera_attacker_base_type', {
  move: 'dracometeor',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'], tera: 'Dragon' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('tera_defender', {
  move: 'moonblast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['moonblast'] },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'], tera: 'Fairy' },
});
addCase('tera_defender_resist', {
  move: 'moonblast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['moonblast'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'], tera: 'Steel' },
});
addCase('stellar_attacker_base_type', {
  move: 'dracometeor',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'], tera: 'Stellar' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('stellar_attacker_consumed', {
  move: 'dracometeor',
  attacker: {
    species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'],
    tera: 'Stellar', stellarBoosted: ['Dragon'],
  },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('stellar_attacker_new_type', {
  move: 'moonblast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['moonblast'], tera: 'Stellar' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('stellar_terapagos', {
  move: 'terastarstorm',
  attacker: { species: 'terapagos-stellar', evs: { spa: 32 }, nature: 'Modest', moves: ['terastarstorm'], tera: 'Stellar' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terablast_normal', {
  move: 'terablast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['terablast'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terablast_tera_fairy', {
  move: 'terablast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['terablast'], tera: 'Fairy' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terablast_tera_stellar', {
  move: 'terablast',
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['terablast'], tera: 'Stellar' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terablast_physical', {
  move: 'terablast',
  attacker: { species: ' Zarude'.trim(), evs: { atk: 32, spa: 4 }, moves: ['terablast'], tera: 'Grass' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- 屬性變化特性 --------------------------------------------------- */
addCase('ab_pixilate_normal', {
  move: 'doubleedge',
  attacker: { species: 'sylveon', evs: { atk: 32, spa: 32 }, nature: 'Serious', moves: ['doubleedge'], ability: 'pixilate' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_aerilate_normal', {
  move: 'doubleedge',
  attacker: { species: 'salamence', evs: { atk: 32 }, moves: ['doubleedge'], ability: 'aerilate' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_refrigerate_normal', {
  move: 'doubleedge',
  attacker: { species: 'aurorus', evs: { atk: 32 }, moves: ['doubleedge'], ability: 'refrigerate' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_galvanize_normal', {
  move: 'doubleedge',
  attacker: { species: 'geodude', evs: { atk: 32 }, moves: ['doubleedge'], ability: 'galvanize' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_normalize_scratch', {
  move: 'scratch',
  attacker: { species: 'skitty', evs: { atk: 32 }, moves: ['scratch'], ability: 'normalize' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ab_pixilate_stab', {
  move: 'doubleedge',
  attacker: { species: 'sylveon', evs: { spa: 32 }, nature: 'Modest', moves: ['return'], ability: 'pixilate' },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- 免疫 ----------------------------------------------------------- */
addCase('immune_electric_ground', {
  move: 'thunderbolt',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('immune_levitate', {
  move: 'earthquake',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'chimecho', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'levitate' },
});
addCase('immune_airballoon', {
  move: 'earthquake',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'], item: 'airballoon' },
});
addCase('immune_flying', {
  move: 'earthquake',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'noivern', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('immune_ironball_flying', {
  move: 'earthquake',
  attacker: { species: 'excadrill', evs: { atk: 32 }, moves: ['earthquake'] },
  defender: { species: 'noivern', evs: { hp: 32, def: 16 }, moves: ['rest'], item: 'ironball' },
});
addCase('struggle_typeless', {
  move: 'struggle',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['struggle'] },
  defender: { species: 'gengar', evs: { hp: 32, def: 16 }, moves: ['rest'], tera: 'Ghost' },
});

/* --- M2b-1：抗性莓果（onSourceModifyDamage 0.5x；Chilan 不要求超倍） -- */
addCase('berry_occaberry_se', {
  move: 'flamethrower',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'bronzong', evs: { hp: 32 }, moves: ['rest'], item: 'occaberry' },
});
addCase('berry_occaberry_resisted', {
  move: 'hydropump',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['hydropump'] },
  defender: { species: 'bronzong', evs: { hp: 32 }, moves: ['rest'], item: 'occaberry' },
});
addCase('berry_yacheberry_se', {
  move: 'icebeam',
  attacker: { species: 'weavile', evs: { spa: 32 }, nature: 'Modest', moves: ['icebeam'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'], item: 'yacheberry' },
});
addCase('berry_chilanberry', {
  move: 'bodyslam',
  attacker: { species: 'snorlax', evs: { atk: 32 }, moves: ['bodyslam'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'], item: 'chilanberry' },
});
addCase('berry_ripen_double', {
  move: 'thunderbolt',
  attacker: { species: 'raichu', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'] },
  defender: { species: 'gyarados', evs: { hp: 32 }, moves: ['rest'], item: 'wacanberry', ability: 'ripen' },
});
addCase('berry_ripen_no_berry', {
  move: 'thunderbolt',
  attacker: { species: 'raichu', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'] },
  defender: { species: 'gyarados', evs: { hp: 32 }, moves: ['rest'], ability: 'ripen' },
});

/* --- M2b-1：屬性寶石（gem volatile priority 14） -------------------- */
addCase('gem_firegem', {
  move: 'flamethrower', gem: true,
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['flamethrower'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('gem_firegem_technician', {
  move: 'firepunch', gem: true,
  attacker: { species: 'scizor', evs: { atk: 32 }, moves: ['firepunch'], ability: 'technician' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- M2b-1：Punching Glove（punch 1.1x + 移除 contact） -------------- */
addCase('item_punchingglove', {
  move: 'icepunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['icepunch'], item: 'punchingglove' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('item_punchingglove_fluffy', {
  move: 'thunderpunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['thunderpunch'], item: 'punchingglove' },
  defender: { species: 'lurantis', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'fluffy' },
});

/* --- M2b-1：Friend Guard（守方隊友 0.75x） --------------------------- */
addCase('ab_friendguard', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defenderAlly: { species: 'miltank', ability: 'friendguard', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});
addCase('ab_friendguard_combo', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], item: 'lifeorb' },
  defender: { species: 'mudsdale', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'filter' },
  defenderAlly: { species: 'miltank', ability: 'friendguard', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});
addCase('ab_friendguard_slow_ally', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defenderAlly: { species: 'munchlax', ability: 'friendguard', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- M2b-1：Flower Gift（攻方隊友晴天 Atk 1.5x） --------------------- */
addCase('ab_flowergift_atk', {
  move: 'closecombat', weather: 'sunnyday',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  attackerAlly: { species: 'cherrim', ability: 'flowergift', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});
addCase('ab_flowergift_no_sun', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  attackerAlly: { species: 'cherrim', ability: 'flowergift', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});

/* --- M2b-2：災禍四神獸（Ruin 系 onAnyModify*） ----------------------- */
addCase('ruin_sword_def_ally', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  defenderAlly: { species: 'chienpao', ability: 'swordofruin', evs: { spe: 32 }, nature: 'Jolly', moves: ['ruinousgleam'] },
});
addCase('ruin_sword_def_self', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'chienpao', evs: { hp: 32, def: 16 }, moves: ['ruinousgleam'], ability: 'swordofruin' },
});
addCase('ruin_beads_spd_ally', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  defenderAlly: { species: 'chiyu', ability: 'beadsofruin', evs: { spe: 32 }, nature: 'Jolly', moves: ['heatwave'] },
});
addCase('ruin_tablets_atk_ally', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
  attackerAlly: { species: 'wochien', ability: 'tabletsofruin', evs: { spe: 32 }, nature: 'Jolly', moves: ['knockoff'] },
});
addCase('ruin_tablets_atk_self', {
  move: 'closecombat',
  attacker: { species: 'wochien', evs: { atk: 32 }, moves: ['closecombat'], ability: 'tabletsofruin' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('ruin_vessel_spa_ally', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  attackerAlly: { species: 'tinglu', ability: 'vesselofruin', evs: { spe: 32 }, nature: 'Jolly', moves: ['earthpower'] },
});
addCase('ruin_sword_atk_holder', {
  move: 'thunderbolt',
  attacker: { species: 'raichu', evs: { spa: 32 }, nature: 'Modest', moves: ['thunderbolt'] },
  defender: { species: 'bronzong', evs: { hp: 32 }, moves: ['rest'] },
  /* 攻方持 Sword of Ruin → 守方 Def 0.75x（物理不適用此特殊招式；驗證 SpD 無 Ruin） */
});

/* --- M2b-2：Psyshock 系（overrideDefensiveStat = def） --------------- */
addCase('psyshock_vs_def', {
  move: 'psyshock',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psyshock'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 32, spd: 0 }, moves: ['rest'], tera: 'Water' },
});
addCase('psystrike_vs_def', {
  move: 'psystrike',
  attacker: { species: 'mewtwo', evs: { spa: 32 }, nature: 'Modest', moves: ['psystrike'] },
  defender: { species: 'blissey', evs: { hp: 32, def: 0, spd: 32 }, moves: ['softboiled'] },
});
addCase('secretsword_vs_def', {
  move: 'secretsword',
  attacker: { species: 'keldeo', evs: { spa: 32 }, nature: 'Modest', moves: ['secretsword'] },
  defender: { species: 'blissey', evs: { hp: 32, def: 0, spd: 32 }, moves: ['softboiled'] },
});

/* --- M2b-2：Parental Bond（第二擊 0.25x） ---------------------------- */
addCase('pbond_second_hit', {
  move: 'bodypress', pbond: true,
  attacker: { species: 'kangaskhan', evs: { def: 32 }, moves: ['bodypress'], ability: 'parentalbond' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('pbond_second_hit_se', {
  move: 'dracometeor', pbond: true,
  attacker: { species: 'salamence', evs: { spa: 32 }, nature: 'Modest', moves: ['dracometeor'], ability: 'parentalbond' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});

/* --- M2b-3：動態威力招式（basePowerCallback） ------------------------ */
addCase('dyn_gyroball_fast_attacker', {
  move: 'gyroball',
  attacker: { species: 'aggron', evs: { atk: 32 }, moves: ['gyroball'] },
  defender: { species: 'blissey', evs: { hp: 32, spd: 16 }, moves: ['softboiled'] },
});
addCase('dyn_gyroball_slow_attacker', {
  move: 'gyroball',
  attacker: { species: 'shuckle', evs: { atk: 32, spe: 0 }, moves: ['gyroball'] },
  defender: { species: 'electrode', evs: { hp: 32, spd: 16 }, nature: 'Jolly', moves: ['thunderbolt'] },
});
addCase('dyn_heavyslam_heavy', {
  move: 'heavyslam',
  attacker: { species: 'aggron', evs: { atk: 32 }, moves: ['heavyslam'] },
  defender: { species: 'blissey', evs: { hp: 32, def: 16 }, moves: ['softboiled'] },
});
addCase('dyn_heavyslam_light', {
  move: 'heavyslam',
  attacker: { species: 'flittle', evs: { atk: 32 }, moves: ['heavyslam'] },
  defender: { species: 'wailord', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('dyn_lowkick_big', {
  move: 'lowkick',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['lowkick'] },
  defender: { species: 'wailord', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('dyn_lowkick_small', {
  move: 'lowkick',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['lowkick'] },
  defender: { species: 'flittle', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('dyn_electroball_fast', {
  move: 'electroball',
  attacker: { species: 'electrode', evs: { spa: 32 }, nature: 'Modest', moves: ['electroball'] },
  defender: { species: 'shuckle', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_electroball_se', {
  move: 'electroball',
  attacker: { species: 'electrode', evs: { spa: 32 }, nature: 'Modest', moves: ['electroball'] },
  defender: { species: 'quagsire', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_eruption_full', {
  move: 'eruption',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['eruption'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_eruption_low', {
  move: 'eruption',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['eruption'], hp: 60 },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_waterspout_low', {
  move: 'waterspout',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['waterspout'], hp: 80 },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_dragonenergy_full', {
  move: 'dragonenergy',
  attacker: { species: 'regigigas', evs: { spa: 32 }, nature: 'Modest', moves: ['dragonenergy'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_dragonenergy_low', {
  move: 'dragonenergy',
  attacker: { species: 'regigigas', evs: { spa: 32 }, nature: 'Modest', moves: ['dragonenergy'], hp: 70 },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_hex_psn', {
  move: 'hex',
  attacker: { species: 'gengar', evs: { spa: 32 }, nature: 'Modest', moves: ['hex'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'], status: 'psn' },
});
addCase('dyn_hex_clean', {
  move: 'hex',
  attacker: { species: 'gengar', evs: { spa: 32 }, nature: 'Modest', moves: ['hex'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_brine_half', {
  move: 'brine',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['brine'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'], hp: 100 },
});
addCase('dyn_brine_full', {
  move: 'brine',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['brine'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_risingvoltage_terrain', {
  move: 'risingvoltage', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['risingvoltage'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_risingvoltage_terrain_ungrounded', {
  move: 'risingvoltage', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['risingvoltage'] },
  defender: { species: 'noivern', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('dyn_payback_boosted', {
  move: 'payback',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['payback'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'], newlySwitched: false },
});
addCase('dyn_payback_no_boost', {
  move: 'payback',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['payback'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'], newlySwitched: true },
});
addCase('dyn_flail_low', {
  move: 'flail',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['flail'], hp: 8 },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('dyn_reversal_low', {
  move: 'reversal',
  attacker: { species: 'machop', evs: { atk: 32 }, moves: ['reversal'], hp: 5 },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- M2b-4：Weather Ball / Terrain Pulse / Knock Off / Fusion -------- */
addCase('weatherball_sun', {
  move: 'weatherball', weather: 'sunnyday',
  attacker: { species: 'torkoal', evs: { spa: 32 }, nature: 'Modest', moves: ['weatherball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('weatherball_rain', {
  move: 'weatherball', weather: 'raindance',
  attacker: { species: 'blastoise', evs: { spa: 32 }, nature: 'Modest', moves: ['weatherball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('weatherball_sand', {
  move: 'weatherball', weather: 'sandstorm',
  attacker: { species: 'tyranitar', evs: { spa: 32 }, nature: 'Modest', moves: ['weatherball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('weatherball_snow', {
  move: 'weatherball', weather: 'snowscape',
  attacker: { species: 'weavile', evs: { spa: 32 }, nature: 'Modest', moves: ['weatherball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('weatherball_none', {
  move: 'weatherball',
  attacker: { species: 'bidoof', evs: { spa: 32 }, nature: 'Modest', moves: ['weatherball'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrainpulse_electric', {
  move: 'terrainpulse', terrain: 'electricterrain',
  attacker: { species: 'miraidon', evs: { spa: 32 }, nature: 'Modest', moves: ['terrainpulse'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('terrainpulse_ungrounded', {
  move: 'terrainpulse', terrain: 'electricterrain',
  attacker: { species: 'noivern', evs: { spa: 32 }, nature: 'Modest', moves: ['terrainpulse'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('knockoff_item', {
  move: 'knockoff',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['knockoff'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'], item: 'leftovers' },
});
addCase('knockoff_no_item', {
  move: 'knockoff',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['knockoff'] },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fusionflare_after_bolt', {
  move: 'fusionflare', fusionUsed: true,
  attacker: { species: 'kyurem', evs: { spa: 32 }, nature: 'Modest', moves: ['fusionflare'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fusionbolt_alone', {
  move: 'fusionbolt',
  attacker: { species: 'zekrom', evs: { atk: 32 }, moves: ['fusionbolt'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* --- M2b-6：驗收回歸（驗證員發現之 7 項阻斷級數值錯誤之正反案例） ------ */
addCase('fix_toxicboost_physical', {
  move: 'closecombat',
  attacker: { species: ' Ursaluna'.trim(), evs: { atk: 32 }, moves: ['closecombat'], ability: 'toxicboost', status: 'tox' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_flareboost_special', {
  move: 'psychic',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], ability: 'flareboost', status: 'brn' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fix_reckless_hjk', {
  move: 'highjumpkick',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['highjumpkick'], ability: 'reckless' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_reckless_bravebird', {
  move: 'bravebird',
  attacker: { species: 'staraptor', evs: { atk: 32 }, moves: ['bravebird'], ability: 'reckless' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_reckless_axekick', {
  move: 'axekick',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['axekick'], ability: 'reckless' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_reckless_jumpkick', {
  move: 'jumpkick',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['jumpkick'], ability: 'reckless' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_reckless_supercellslam', {
  move: 'supercellslam',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['supercellslam'], ability: 'reckless' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_ironfist_punchingglove', {
  move: 'icepunch',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['icepunch'], ability: 'ironfist', item: 'punchingglove' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_speed_over255', {
  move: 'gyroball',
  attacker: { species: 'regieleki', evs: { spe: 32, atk: 0 }, nature: 'Timid', moves: ['gyroball'], item: 'choicescarf' },
  defender: { species: 'shuckle', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fix_gorillatactics_special', {
  move: 'psychic',
  attacker: { species: 'bidoof', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], ability: 'gorillatactics' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fix_thickclub_special', {
  move: 'psychic',
  attacker: { species: 'marowak', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'], item: 'thickclub' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fix_deepseatooth_physical', {
  move: 'closecombat',
  attacker: { species: 'clamperl', evs: { atk: 32 }, moves: ['closecombat'], item: 'deepseatooth' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('fix_psyshock_vs_assaultvest', {
  move: 'psyshock',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psyshock'] },
  defender: { species: 'garchomp', evs: { hp: 32, def: 32 }, moves: ['rest'], item: 'assaultvest' },
});
addCase('fix_psyshock_vs_furcoat', {
  move: 'psyshock',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psyshock'] },
  defender: { species: 'delibird', evs: { hp: 32, def: 32 }, moves: ['rest'], ability: 'furcoat' },
});
addCase('fix_psyshock_vs_marvelscale', {
  move: 'psyshock',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psyshock'] },
  defender: { species: 'miltank', evs: { hp: 32, def: 32 }, moves: ['rest'], ability: 'marvelscale', status: 'par' },
});
addCase('fix_flowergift_spa_no_boost', {
  move: 'psychic', weather: 'sunnyday',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  attackerAlly: { species: 'cherrim', ability: 'flowergift', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});
addCase('fix_flowergift_ally_spd', {
  move: 'psychic', weather: 'sunnyday',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  defenderAlly: { species: 'cherrim', ability: 'flowergift', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});
addCase('fix_flowergift_ally_spd_rain', {
  move: 'psychic', weather: 'raindance',
  attacker: { species: 'mesprit', evs: { spa: 32 }, nature: 'Modest', moves: ['psychic'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
  defenderAlly: { species: 'cherrim', ability: 'flowergift', evs: { spe: 32 }, nature: 'Jolly', moves: ['rest'] },
});

/* --- M2c：Foul Play / 固定傷害 / 混亂自傷 ----------------------------- */
addCase('foulplay', {
  move: 'foulplay',
  attacker: { species: 'bidoof', evs: { atk: 0, def: 16 }, moves: ['foulplay'] },
  defender: { species: 'tyranitar', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'] },
});
addCase('foulplay_defender_boosted', {
  move: 'foulplay',
  attacker: { species: 'bidoof', evs: { atk: 0, def: 16 }, moves: ['foulplay'] },
  defender: { species: 'tyranitar', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'], boosts: { atk: 2 } },
});
addCase('foulplay_vs_assaultvest', {
  move: 'foulplay',
  attacker: { species: 'bidoof', evs: { atk: 0, def: 16 }, moves: ['foulplay'] },
  defender: { species: 'miltank', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'], item: 'assaultvest' },
});
addCase('foulplay_defender_unaware', {
  move: 'foulplay',
  attacker: { species: 'bidoof', evs: { atk: 0, def: 16 }, moves: ['foulplay'] },
  defender: { species: 'tyranitar', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'], boosts: { atk: 2 }, ability: 'unaware' },
});
addCase('foulplay_defender_unaware_crit', {
  move: 'foulplay', crit: true,
  attacker: { species: 'bidoof', evs: { atk: 0, def: 16 }, moves: ['foulplay'] },
  defender: { species: 'tyranitar', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'], boosts: { atk: 2 }, ability: 'unaware' },
});
addCase('foulplay_attacker_unaware', {
  move: 'foulplay',
  attacker: { species: 'miltank', evs: { atk: 0, def: 16 }, moves: ['foulplay'], ability: 'unaware' },
  defender: { species: 'tyranitar', evs: { hp: 32, atk: 32, def: 16 }, moves: ['rest'], boosts: { def: 2 } },
});
addCase('seismictoss', {
  move: 'seismictoss',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['seismictoss'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('seismictoss_ghost_immune', {
  move: 'seismictoss',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['seismictoss'] },
  defender: { species: 'gengar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('nightshade', {
  move: 'nightshade',
  attacker: { species: 'gengar', evs: { hp: 32 }, moves: ['nightshade'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('nightshade_normal_immune', {
  move: 'nightshade',
  attacker: { species: 'gengar', evs: { hp: 32 }, moves: ['nightshade'] },
  defender: { species: 'blissey', evs: { hp: 32 }, moves: ['softboiled'] },
});
addCase('dragonrage', {
  move: 'dragonrage',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['dragonrage'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('sonicboom', {
  move: 'sonicboom',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['sonicboom'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('superfang_half', {
  move: 'superfang',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['superfang'] },
  defender: { species: 'tyranitar', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('fissure_ohko', {
  move: 'fissure',
  attacker: { species: 'bidoof', evs: { hp: 32 }, moves: ['fissure'] },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('confusion_self', {
  move: 'splash', confusion: true,
  attacker: { species: 'ditto', evs: { atk: 32, def: 32 }, moves: ['splash'] },
  defender: { species: 'ditto', evs: {}, moves: ['splash'] },
});
addCase('confusion_self_boosted', {
  move: 'splash', confusion: true,
  attacker: { species: 'ditto', evs: { atk: 32, def: 32 }, moves: ['splash'], boosts: { atk: 2, def: -1 } },
  defender: { species: 'ditto', evs: {}, moves: ['splash'] },
});

/* --- 組合案例 -------------------------------------------------------- */
addCase('combo_lifeorb_filter_reflect', {
  move: 'closecombat',
  attacker: { species: 'bidoof', evs: { atk: 32 }, moves: ['closecombat'], item: 'lifeorb' },
  defender: { species: 'mudsdale', evs: { hp: 32, def: 16 }, moves: ['rest'], ability: 'filter' },
  defScreens: ['reflect'],
});
addCase('combo_specs_adaptability', {
  move: 'triattack',
  attacker: { species: 'porygonz', evs: { spa: 32 }, nature: 'Modest', moves: ['triattack'], ability: 'adaptability', item: 'choicespecs' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('combo_adaptability_tera_stab', {
  move: 'triattack',
  attacker: { species: 'porygonz', evs: { spa: 32 }, nature: 'Modest', moves: ['triattack'], ability: 'adaptability', tera: 'Normal' },
  defender: { species: 'garchomp', evs: { hp: 32 }, moves: ['rest'] },
});
addCase('combo_band_hugepower', {
  move: 'closecombat',
  attacker: { species: 'azumarill', evs: { atk: 32 }, moves: ['closecombat'], ability: 'hugepower', item: 'choiceband' },
  defender: { species: 'tyranitar', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('combo_crit_sniper_lifeorb', {
  move: 'stoneedge', crit: true,
  attacker: { species: 'dodrio', evs: { atk: 32 }, moves: ['drillpeck'], ability: 'sniper', item: 'lifeorb' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});
addCase('combo_tech_terablast_punch', {
  move: 'icepunch',
  attacker: { species: 'scizor', evs: { atk: 32 }, moves: ['icepunch'], ability: 'technician', item: 'lifeorb' },
  defender: { species: 'garchomp', evs: { hp: 32, def: 16 }, moves: ['rest'] },
});

/* ================================================================== */
/* 輸出                                                                */
/* ================================================================== */

for (const c of CASES) runCase(c);

const lines = [];
lines.push('# damage_cases.txt — 由 data/scripts/gen_calibration_cases.mjs 自動產生');
lines.push('# Oracle：本機建置 Pokémon Showdown 引擎（gen9championsdoublescustomgame）');
lines.push('# 期望值 = actions.getDamage() 全 16 段亂數（升冪 85%..100%；免疫 = 0）');
lines.push(`# count ${CASES_OUT.length}`);
for (const c of CASES_OUT) {
  lines.push(`CASE ${c.name}`);
  lines.push(`MOVE ${c.m.join(' ')}`);
  lines.push(`A ${c.a.join(' ')}`);
  lines.push(`D ${c.d.join(' ')}`);
  lines.push(`F ${c.f.join(' ')}`);
  lines.push(`E ${c.e.join(' ')}`);
  lines.push('END');
}
lines.push('');

mkdirSync('sim/tests/cases', { recursive: true });
writeFileSync('sim/tests/cases/damage_cases.txt', lines.join('\n'), 'utf8');
console.error(`wrote sim/tests/cases/damage_cases.txt: ${CASES_OUT.length} cases`);
