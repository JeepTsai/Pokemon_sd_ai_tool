#!/usr/bin/env node
/**
 * gen_turn_cases.mjs — M3a 行動順序校準 Oracle 產生器
 *
 * 以本機建置之 Pokémon Showdown 引擎（data/vendor/pokemon-showdown/dist/sim）
 * 為唯一真理來源：對每個案例建雙打戰場（固定 seed，Gen5 PRNG），以 monkey-patch
 * battle.runAction 在「每個 action 執行前」快照佇列內容與 PRNG 狀態，輸出供
 * sim/tests/test_turn.c 比對（鐵則 #5：順序/速度/priority/PRNG 串流零誤差）。
 *
 * M3a 範圍限制（產生器端保證）：
 *   - 招式僅用無骰點之 self/status 招式（splash / swordsdance / protect），
 *     避免傷害亂數造成 PRNG 串流分歧（C 端 move 為 no-op stub）。
 *   - 場景狀態（順風/戲法空間/麻痹/能力階級/HP）於選擇前直接注入 Showdown 狀態。
 *   - tailwind MOVE 與 gale wings 案例留 M3c（尾段重排會受 mid-turn side condition
 *     影響，需 C 端先實作 side condition 執行）。
 *
 * 用法：
 *   node data/scripts/gen_turn_cases.mjs   （直接覆寫 sim/tests/cases/turn_cases.txt）
 *
 * 輸出格式（空白分隔；kind 編碼：0=beforeTurn 1=beforeTurnMove 2=runSwitch
 * 3=switch 4=megaEvo 5=terastallize 6=move 7=residual）：
 *   T <name>
 *   S <w0> <w1> <w2> <w3>                     戰場 init 後、選擇前之 PRNG 狀態（C 之種子）
 *   M <side> <team> <species_id> <forme> <ability_id> <item_id>
 *     <mv1> <mv2> <mv3> <mv4> <evhp> <evatk> <evdef> <evspa> <evspd> <evspe>
 *     <nature_id> <tera_type>
 *   L <side> <slot> <team>                    場上配置
 *   X <side> <tailwind_turns>                 場景注入：順風
 *   Y <trick_room_turns>                      場景注入：戲法空間
 *   B <side> <slot> <boost_idx> <value>       場景注入：能力階級（boosts 陣列序）
 *   H <side> <slot> <hp>                      場景注入：HP（比例上限內）
 *   U <side> <slot> <status_code>             場景注入：異常（16=par）
 *   A <side> <slot> <kind> <move_slot> <target_side> <target_slot> <mega> <tera> <switch_team>
 *   P <count>                                 快標：以下 count 行 Q + 1 行 R
 *   Q <order> <priority_x10> <speed> <kind> <side> <slot> <team_idx> <move_id>
 *   R <w0> <w1> <w2> <w3>                     快照當下 PRNG 狀態
 *   HPe <side> <slot> <hp>                    回合末場上 HP
 *   Stt <side> <slot> <status> <vol_lo32> <vol_hi32> <boost×7> <streak_n> <stall_turns>
 *     回合末個體狀態差分（M3c-1）：status 編碼 = C MonState.status 位元
 *     （brn8 par16 psn32 tox64+stage frz128+count；slp=純計數 bits0..2）
 *   Sld <side> <tailwind> <reflect> <lightscreen> <aurora> <safeguard> <mist>
 *     回合末 side condition 剩餘回合（residual 倒數後）
 *   Fld <trickroom>                           回合末 pseudoWeather 剩餘回合
 *   END
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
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
const DEX = JSON.parse(readFileSync('data/raw/showdown_dex.json', 'utf8'));
const NATURE_INDEX = Object.fromEntries(DEX.natures.map((n, i) => [n.id, i]));

/* 物種反查：formeKey → [全國圖鑑 num, forme 序號]（registry_lock species_formes） */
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

const TYPE_ORDER = ['Normal', 'Fire', 'Water', 'Electric', 'Grass', 'Ice', 'Fighting',
  'Poison', 'Ground', 'Flying', 'Psychic', 'Bug', 'Rock', 'Ghost', 'Dragon', 'Dark',
  'Steel', 'Fairy'];
const typeIndexOf = (name) => TYPE_ORDER.indexOf(name);

const idOf = (table, key) => {
  const v = REGISTRY[table][key];
  if (v === undefined) throw new Error(`registry_lock 缺少 ${table}:${key}`);
  return v;
};

/* kind 對映（Showdown choice → C TA_* 編碼） */
const KIND = {
  beforeTurn: 0, beforeTurnMove: 1, runSwitch: 2, switch: 3,
  megaEvo: 4, terastallize: 5, move: 6, residual: 7,
};

/* ------------------------------------------------------------------ */
/* 戰場建構                                                            */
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

function newBattle(specsA, specsB, seed) {
  return new BattleCtor({
    formatid: 'gen9championsdoublescustomgame@@@!Team Preview',
    seed: seed ?? [1, 2, 3, 4],
    p1: { name: 'A', team: makeTeam(specsA) },
    p2: { name: 'B', team: makeTeam(specsB) },
  });
}

/* 場景注入（選擇前） */
function injectState(battle, inj) {
  for (const [side, slot, hp] of inj.hp ?? []) {
    battle.sides[side].active[slot].hp = Math.min(hp, battle.sides[side].active[slot].maxhp);
  }
  for (const [side, slot, status, toxStage] of inj.status ?? []) {
    const ok = battle.sides[side].active[slot].setStatus(status, null);
    if (!ok) throw new Error(`setStatus(${status}) 失敗（免疫？）side=${side} slot=${slot}`);
    /* B3（M4-c 複驗）：tox 可帶第 4 元素＝注入段數（statusState.stage——
     * setStatus 後直寫，無骰；frz time 同族先例）。tox 預設 stage 0。
     * 複驗 N2（B3 輪）：值域 0..15 硬閘——≥16 之 stage 會溢位計數位元
     * 撞其他狀態旗標（如 stage 16 → U=80 誤含 PAR bit）。 */
    if (status === 'tox' && toxStage !== undefined) {
      if (!Number.isInteger(toxStage) || toxStage < 0 || toxStage > 15) {
        throw new Error(`tox stage 值域 0..15，實得 ${toxStage}（≥16 溢位撞旗標位元）`);
      }
      battle.sides[side].active[slot].statusState.stage = toxStage;
    }
  }
  for (const [side, slot, idx, value] of inj.boosts ?? []) {
    const keys = ['atk', 'def', 'spa', 'spd', 'spe', 'accuracy', 'evasion'];
    battle.sides[side].active[slot].boosts[keys[idx]] = value;
  }
  for (const [side, turns] of inj.tailwind ?? []) {
    const src = battle.dex.moves.get('tailwind');
    const source = battle.sides[side].active[0];
    battle.sides[side].addSideCondition('tailwind', source, src);
  }
  if (inj.trickRoom) {
    const src = battle.dex.moves.get('trickroom');
    const source = battle.sides[0].active[0];
    battle.field.addPseudoWeather('trickroom', source, src);
    const pw = battle.field.pseudoWeather['trickroom'];
    inj.trickRoomTurns = pw.turns ?? pw.duration ?? 5;
  }
}

/* 快照序列化 */
function serAction(a) {
  const kind = KIND[a.choice];
  if (kind === undefined) throw new Error(`未知 action choice: ${a.choice}`);
  let side = -1, slot = -1, team = -1, moveId = 0;
  if (a.pokemon) {
    side = a.pokemon.side.n;
    /* 2 人戰 side.n ∈ {0,1}：position 為 side 內本地槽位 0..1 */
    slot = a.pokemon.position;
    team = a.pokemon.side.pokemon.indexOf(a.pokemon);
    if (a.choice === 'switch') {
      team = a.pokemon.side.pokemon.indexOf(a.target);
    }
    if (a.moveid) moveId = idOf('moves', a.moveid);
  }
  const prio = Math.round((a.priority ?? 0) * 10);
  return [a.order ?? 200, prio, a.speed ?? 0, kind, side, slot, team, moveId];
}

function serializeQueue(list) {
  return list.map(serAction);
}

/* ------------------------------------------------------------------ */
/* 案例產生                                                            */
/* ------------------------------------------------------------------ */

const SPLASH = 'splash';
const SD = 'swordsdance';
const PROTECT = 'protect';

const CASES = [];
const addCase = (name, opts) => CASES.push({ name, ...opts });

/* 單體 spec 捷徑：evs = { hp, atk, def, spa, spd, spe }（CL stat points 0..32） */
const mon = (species, opts = {}) => ({ species, ...opts });

/* --- 基礎速度序 --- */
addCase('order_basic_speed', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 同速平局（PRNG 洗牌）--- */
addCase('order_speed_tie', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Hydreigon', { evs: { spe: 32 } })],
  b: [mon('Salamence', { evs: { spe: 32 } }), mon('Garchomp', { evs: { spe: 32 } })],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 四體全同速（最大洗牌組）--- */
addCase('order_all_tie', {
  a: [mon('Garchomp'), mon('Garchomp')],
  b: [mon('Garchomp'), mon('Garchomp')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Prankster：變化技 +1 --- */
addCase('order_prankster', {
  a: [mon('Whimsicott', { ability: 'prankster', moves: [PROTECT, SD] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 戲法空間：10000 - speed --- */
addCase('order_trick_room', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Ferrothorn')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Chansey')],
  trickRoom: true,
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 順風（注入）×2 --- */
addCase('order_tailwind', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Ferrothorn')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Chansey')],
  tailwind: [[0, 4]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 麻痹（prio -101 最後；含 Quick Feet 免除對照見 order_quickfeet）--- */
addCase('order_paralysis', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Ferrothorn')],
  b: [mon('Hydreigon', { evs: { spe: 16 } }), mon('Chansey')],
  status: [[1, 0, 'par']],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Quick Feet：麻痹下 ×1.5（覆蓋 par handler 之 hasAbility 分支）--- */
addCase('order_quickfeet', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Rapidash', { ability: 'quickfeet', evs: { spe: 16 } }), mon('Chansey')],
  status: [[1, 0, 'par']],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 講究圍巾 ×1.5 --- */
addCase('order_scarf', {
  a: [mon('Garchomp', { evs: { spe: 32 }, item: 'choicescarf', moves: [SD, SPLASH] }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Unburden：無道具 ×2 --- */
addCase('order_unburden', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Hitmonlee', { ability: 'unburden', evs: { spe: 32 } }), mon('Chansey')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 速度階級 ±2 --- */
addCase('order_boost_spe', {
  a: [mon('Garchomp', { evs: { spe: 16 } }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { spe: 16 } }), mon('Ferrothorn')],
  boosts: [[0, 0, 4, -2], [1, 0, 4, 2]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Slow Start ×0.5（首回合 counter=5）--- */
addCase('order_slowstart', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Regigigas', { ability: 'slowstart', evs: { spe: 32 } }), mon('Chansey')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 完全麻痹 1/8 觸發/分岔帶/不觸發 × 速度平局（B1 回歸：
 *     champions conditions.ts par 覆寫 1/8（主線 1/4）。random(8) 之骰值帶：
 *     [0,2^29) → 全麻痹（跳過 hitStep 2 次 Update 洗牌）；
 *     [2^29,2^30) → 不麻痹但 random(4) 判會麻痹（B1 分岔帶，最關鍵回歸）；
 *     [2^30,2^32) → 不麻痹（一般路徑）。三帶各一案例，種子由掃描取得。 --- */

/* par 案例共用配置：Hydreigon(par) 對 two Chansey（70/70 平局，
 * hitStep Update 洗牌會耗 PRNG → 觸發與否之 PRNG 分岔可被快照捕捉） */
const PAR_TIES = {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: {} }), mon('Chansey')],
  status: [[1, 0, 'par']],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
};

addCase('order_par_full_para_ties', { ...PAR_TIES, seed: null, expectCant: [1, true] });
addCase('order_par_band_ties', { ...PAR_TIES, seed: null, expectCant: [1, false] });
addCase('order_par_no_para_ties', { ...PAR_TIES, seed: null, expectCant: [1, false] });

/* --- Quark Drive（volatile 存在 + bestStat=spe → ×1.5；V 行注入
 *     boosted_stat_info；188 → 282 覆蓋 statcalc 之 quark 分支）--- */
addCase('order_quark_drive', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Iron Bundle', { ability: 'quarkdrive', evs: { spe: 32 } }), mon('Chansey')],
  quark: [[1, 0, 5]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Lagging Tail：-0.1（同速者之後行動）--- */
addCase('order_laggingtail', {
  a: [mon('Garchomp', { evs: { spe: 32 }, item: 'laggingtail' }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Stall：-0.1 --- */
addCase('order_stall', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Wobbuffet', { ability: 'stall', evs: { spe: 32 } }), mon('Chansey')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Mycelium Might：變化技 -0.1 --- */
addCase('order_myceliummight', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Toedscruel', { ability: 'myceliummight', evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Quick Draw：30% +0.1（骰點消耗 PRNG 串流）--- */
addCase('order_quickdraw', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Excadrill', { ability: 'quickdraw', evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Quick Claw：20% +0.1（骰點消耗 PRNG 串流）--- */
addCase('order_quickclaw', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Ferrothorn', { item: 'quickclaw' }), mon('Chansey')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B2 回歸：Stall + Lagging Tail → 覆寫語意 = -0.1（非累加 -0.2）--- */
addCase('order_stall_laggingtail', {
  a: [mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Wobbuffet', { ability: 'stall', item: 'laggingtail', evs: { spe: 32 } }), mon('Chansey')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B2 回歸：Quick Claw × 高 priority 招式（Protect p=4）——Quick Claw 條件
 *     用「當前 relay(=0) <= 0」→ 仍擲 random(5)；命中則 priority 41（+0.1）--- */
addCase('order_quickclaw_protect', {
  a: [mon('Ferrothorn', { item: 'quickclaw', moves: [PROTECT] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 換場先行（order 103 < 200）與 runSwitch 插入 --- */
addCase('order_switch_first', {
  a: [mon('Garchomp', { evs: { spe: 32 } }), mon('Chansey'), mon('Ferrothorn')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Ferrothorn'), mon('Chansey')],
  choices: { p1: `switch 3, move 1`, p2: `move 1, switch 3` },
});

/* --- 雙換場同速（switch 平局洗牌 + runSwitch 逐插）--- */
addCase('order_switch_tie', {
  a: [mon('Garchomp'), mon('Garchomp'), mon('Ferrothorn'), mon('Chansey')],
  b: [mon('Garchomp'), mon('Garchomp'), mon('Ferrothorn'), mon('Chansey')],
  choices: { p1: `switch 3, switch 4`, p2: `switch 3, switch 4` },
});

/* --- Mega 進化後速度重排（Salamence 136→156 超越 Hydreigon 150：
 *     pre-mega 慢、post-mega 快 → 尾段動態重排之先後反轉可見）--- */
addCase('order_mega_speed', {
  a: [mon('Salamence', { item: 'salamencite', evs: { spe: 16 }, moves: [SD, SPLASH] }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 mega, move 1`, p2: `move 1, move 1` },
});

/* --- 太晶宣告：champions mod 已禁用太晶（actions.canTerastallize 恆 null），
 *     Oracle 無法產生 tera 案例之執行快照；C 端實作保留，校準留待啟用太晶之規則集。
 *     （order 106 排序位置已由 queue 常數表覆蓋，風險低。）--- */

/* --- 混合：雙側 Mega（Salamence 152→? 與 Aerodactyl 182→? 之動態重排）--- */
addCase('order_mega_both', {
  a: [mon('Salamence', { item: 'salamencite', evs: { spe: 32 } }), mon('Chansey')],
  b: [mon('Aerodactyl', { item: 'aerodactylite', evs: { spe: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 mega, move 1`, p2: `move 1 mega, move 1` },
});

/* ================================================================== */
/* M3b：命中與傷害管線案例（無 secondary、無 self-boost、目標非守住、      */
/* 單體目標；EQ=allAdjacent 為 spread，留 M3c）                          */
/* ================================================================== */

/* --- 物理標準：逆鱗爪 dragonclaw（acc 100 → random(100) 恆消耗；
 *     critRatio 正規化預設 1 → random(24)；random(16) 傷害骰）--- */
addCase('damage_dragonclaw_basic', {
  a: [mon('Garchomp', { evs: { atk: 32, spe: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32, def: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 免疫：逆鱗爪 vs 妖精系（hitStepTypeImmunity 過濾 → 0 次迴圈 Update、無骰）--- */
addCase('damage_dragonclaw_immune', {
  a: [mon('Garchomp', { evs: { atk: 32, spe: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Clefable', { evs: { def: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 多段：鱗射 rockblast [2,5]（random(20) 骰擊數 + 每擊 random(16)；acc 90）--- */
addCase('damage_rockblast', {
  a: [mon('Golem', { evs: { atk: 32 }, moves: ['rockblast'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 高要害：尖石攻擊（critRatio 2 → random(8)；acc 80）--- */
addCase('damage_stoneedge', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['stoneedge'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32, def: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- OHKO：斷層（低等級目標 → acc 30+level差；命中即瀕死 → 潮汐后續 action 跳過）--- */
addCase('damage_fissure_ohko', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['fissure'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 }, level: 30 }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 固定傷害：地震圖痕（damage:'level' → 無骰；目標等級 30 → 30 傷害）--- */
addCase('damage_seismictoss', {
  a: [mon('Chansey', { evs: {}, moves: ['seismictoss'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 }, level: 30 }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 特殊固定傷害：暗影偷襲 nightshade（damage:'level'；目標非一般系以覆蓋
 *     level 命中路徑；ghost vs 一般 = 免疫之路徑另由 dragonclaw_immune 覆蓋型態）--- */
addCase('damage_nightshade', {
  a: [mon('Mismagius', { evs: {}, moves: ['nightshade'] }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: { hp: 32 }, level: 30 }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- B4/B5 回歸：勇鳥猛擊 overkill（H 注入低血目標 → 實際扣血 = 剩餘 HP；
 *     反傷基數 = applied 而非 raw；目標瀕死 → 後續 action 跳過）---
 *     Brave Bird recoil 33/100、hasCrashDamage（目標存活命中故無 crash）--- */
addCase('damage_bravebird_overkill', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['bravebird'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 }, level: 30 }), mon('Ferrothorn')],
  hp: [[1, 0, 60]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- willCrit：水流連擊打 surgingstrikes（武道熊師-連擊流；multihit 3 +
 *     必定要害 → 不擲 crit 骰、3 擊皆 crit ×1.5）--- */
addCase('damage_surgingstrikes', {
  a: [mon('Urshifu-Rapid-Strike', { evs: { atk: 32 }, moves: ['surgingstrikes'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32, def: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- miss 案例與 OHKO 命中案例：種子由掃描取得（見 pre-pass damageScan）--- */
addCase('damage_rockblast_miss', {
  a: [mon('Golem', { evs: { atk: 32 }, moves: ['rockblast'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanMiss: 1,
});
addCase('damage_fissure_hit', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['fissure'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 }, level: 30 }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanOhkoHit: 1,
});

/* ================================================================== */
/* M3c-1：secondary 管線 + 異常施加 + 能力升降 + 守住家族 + 場地狀態      */
/* 範圍限制（C 端未實作者不入案例）：flinch secondary（ironhead 僅耗骰不入）、 */
/* damageCallback 傷害、Endure/替身/spread/重導向、tox 場景、ability 型免疫、 */
/* King's Shield/Silk Trap（champions isNonstandard Past）。                */
/* ================================================================== */

/* --- secondary：燒傷 10%（隨機骰 random(100)；種子掃描各取觸發/未觸發）--- */
addCase('sec_flamethrower_burn', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['flamethrower'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanStatus: [1, 0, 'brn', 1],
});
addCase('sec_flamethrower_none', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['flamethrower'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanStatus: [1, 0, 'brn', 0],
});

/* --- secondary：scald 燒傷 30%（機率帶差異）+ 灼傷回合末 1/16 residual --- */
addCase('sec_scald_burn', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['scald'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanStatus: [1, 0, 'brn', 1],
});

/* --- secondary：毒 30%（回合末 psn 1/8 residual 傷害可見）--- */
addCase('sec_poisonjab_psn', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['poisonjab'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanStatus: [1, 0, 'psn', 1],
});

/* --- 異常施加：雷霆波（acc 90 + trySetStatus par）--- */
addCase('st_thunderwave', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 異常施加：型別免疫（電系免疫 par；trySetStatus 失敗 → -fail、
 *     hitStep 0 次 Update（hit===1 早退））--- */
addCase('st_thunderwave_immune', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Rotom', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 異常施加：已有異常（U 注入 par → trySetStatus fail → -fail）--- */
addCase('st_thunderwave_already', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  status: [[1, 0, 'par']],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 異常施加：鬼火（brn，acc 85）+ Safeguard 無 --- */
addCase('st_willowisp', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['willowisp'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 異常施加：火系免疫 brn（trySetStatus 失敗 → -fail）--- */
addCase('st_willowisp_immune', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['willowisp'] }), mon('Chansey')],
  b: [mon('Charizard', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 異常施加：睡眠粉（slp；champions sample([2,3,3]) → random(3)）--- */
addCase('st_sleeppowder', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['sleeppowder'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 易變狀態：混亂（random(2,6)；Safeguard 見 safeguard 案例）--- */
addCase('st_confuseray', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['confuseray'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Safeguard 先行 → 後續 thunderwave 被擋（onSetStatus/onTryAddVolatile）--- */
addCase('st_safeguard_blocks', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['safeguard'] }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: {}, moves: ['thunderwave'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1 1, move 1` },
});

/* --- 能力升降：劍舞 self +2（effect 4 target=self；residual 無）--- */
addCase('st_swordsdance', {
  a: [mon('Garchomp', { evs: {}, moves: ['swordsdance'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 能力升降：clamp（atk +5 → +2 只能 +1；boostBy 回傳 1 → success）--- */
addCase('st_swordsdance_capped', {
  a: [mon('Garchomp', { evs: {}, moves: ['swordsdance'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  boosts: [[0, 0, 0, 5]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 能力升降：成長失敗（atk 已 +6 → boostBy 0 → -fail、無效果）--- */
addCase('st_boost_fail_cap', {
  a: [mon('Garchomp', { evs: {}, moves: ['swordsdance'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  boosts: [[0, 0, 0, 6]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 能力升降：charm（target atk -2）--- */
addCase('st_charm', {
  a: [mon('Garchomp', { evs: {}, moves: ['charm'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 能力升降：charm clamp（atk -5 → -2 只能 -1）--- */
addCase('st_charm_capped', {
  a: [mon('Garchomp', { evs: {}, moves: ['charm'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  boosts: [[1, 0, 0, -5]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：攔截攻擊（TryHit 步驟；priority +4 先行；
 *     首用無 StallMove 骰；residual 清除 volatile + stall 倒數）--- */
addCase('prot_attack_blocked', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['protect'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：攔截變化技（thunderwave 有 protect 旗標 → 被擋）--- */
addCase('prot_status_blocked', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['protect'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：非接觸招式無反制（icebeam vs protect → 純攔截）--- */
addCase('prot_noncontact', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['icebeam'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['protect'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：尖刺防守接觸反制（attacker 扣 baseMaxhp/8 trunc）--- */
addCase('prot_spiky_contact', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['spikyshield'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：毒峒堡壘接觸反制（attacker trySetStatus psn）--- */
addCase('prot_baneful_contact', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['banefulbunker'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 守住家族：烈焰堡壘接觸反制（attacker trySetStatus brn）--- */
addCase('prot_burning_contact', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['burningbulwark'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地狀態：順風（sideCondition duration 4；residual 4→3）--- */
addCase('st_tailwind_move', {
  a: [mon('Garchomp', { evs: {}, moves: ['tailwind'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地狀態：反射壁（duration 5；residual 5→4）--- */
addCase('st_reflect_move', {
  a: [mon('Garchomp', { evs: {}, moves: ['reflect'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地狀態：戲法空間（priority -7 → 最後行動；residual 5→4）--- */
addCase('st_trickroom_move', {
  a: [mon('Garchomp', { evs: {}, moves: ['trickroom'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* ================================================================== */
/* M3c-2：重導向 / spread / flinch / Endure / heal / damageCallback      */
/* ================================================================== */

/* --- 重導向：Follow Me（攻擊方目標為另一槽位——重導向實際生效）--- */
addCase('red_followme', {
  a: [mon('Whimsicott', { evs: { hp: 16 }, moves: ['followme'] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1 2, move 1` },
});

/* --- 重導向：Rage Powder × 草系攻擊者免疫（powder → 不被吸；
 *     攻擊方目標為另一槽位）--- */
addCase('red_ragepowder_grass', {
  a: [mon('Amoonguss', { evs: { hp: 16 }, moves: ['ragepowder'] }), mon('Chansey')],
  b: [mon('Whimsicott', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1 2, move 1` },
});

/* --- spread：地震 allAdjacent（鄰接隊友 + 雙敵 = 3 目標；acc true 無骰；
 *     每目標獨立 randomizer/crit 骰）--- */
addCase('spread_eq_two', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- spread：地震 vs 單邊守住（TryHit 逐目標：守住者被擋、另一目標命中）--- */
addCase('spread_eq_protect', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['protect'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Endure：致命傷害 → 殘 1 HP（onDamage 回傳 hp-1）--- */
addCase('st_endure_survive', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['endure'] }), mon('Ferrothorn')],
  hp: [[1, 0, 40]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- flinch：Fake Out（secondary flinch 100% + priority；受害者行動中止）--- */
addCase('st_flinch_fakeout', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['fakeout'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['splash'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- flinch：鐵頭 20%（編碼 secondary flinch；種子掃描觸發/未觸發）--- */
addCase('sec_flinch_ironhead_hit', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['ironhead'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['splash'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanFlinch: [1, 0, 1],
});
addCase('sec_flinch_ironhead_none', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['ironhead'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {}, moves: ['splash'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanFlinch: [1, 0, 0],
});

/* --- heal：生態回復滿血 → -fail（heal 失敗 = damage[i]=false → 早退、0 Update）--- */
addCase('st_recover_full', {
  a: [mon('Chansey', { evs: {}, moves: ['recover'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- heal：注入低血 → 回復 round(baseMaxhp/2)（clamp 至 maxhp）--- */
addCase('st_recover_heal', {
  a: [mon('Chansey', { evs: {}, moves: ['recover'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  hp: [[0, 0, 100]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- damageCallback：爆裂拳一半（superfang：trunc(target.hp/2) clamp≥1；acc 90）--- */
addCase('dmg_superfang', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['superfang'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- damageCallback：破滅之願（ruination：floor(target.hp/2) clamp≥1；acc 90）--- */
addCase('dmg_ruination', {
  a: [mon('Mismagius', { evs: { spa: 32 }, moves: ['ruination'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- damageCallback：垂死掙扎（endeavor：target.hp - source.hp；
 *     onTryImmunity：source.hp >= target.hp → -immune 過濾無骰）--- */
addCase('dmg_endeavor', {
  a: [mon('Garchomp', { evs: {}, moves: ['endeavor'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  hp: [[0, 0, 30]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});
addCase('dmg_endeavor_fail', {
  a: [mon('Garchomp', { evs: {}, moves: ['endeavor'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 } }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- B3 回歸（複驗員）：失敗效果 × 速度平局（Update 洗牌之 PRNG 分岔）--- */
addCase('b3_boost_fail_tie', {
  a: [mon('Garchomp', { evs: {}, moves: ['swordsdance'] }), mon('Garchomp')],
  b: [mon('Garchomp', { evs: {}, moves: ['swordsdance'] }), mon('Garchomp')],
  boosts: [[0, 0, 0, 6]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B3 回歸：順風已存在再放（addSideCondition fail → 早退）× 平局 --- */
addCase('b3_tailwind_dup_tie', {
  a: [mon('Garchomp', { evs: {}, moves: ['tailwind'] }), mon('Garchomp')],
  b: [mon('Garchomp', { evs: {}, moves: ['splash'] }), mon('Garchomp')],
  tailwind: [[0, 4]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B4 回歸：Trick Room 重開（onFieldRestart → remove、不重加 → 0）--- */
addCase('b4_trickroom_reuse', {
  a: [mon('Garchomp', { evs: {}, moves: ['trickroom'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  trickRoom: true,
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B5 回歸：全員守住（最慢者 willAct null → 招式失敗、streak 不動）--- */
addCase('b5_protect_last_fails', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['protect'] }), mon('Ferrothorn', { moves: ['protect'] })],
  b: [mon('Chansey', { moves: ['protect'] }), mon('Blissey', { moves: ['protect'] })],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- thunderwave vs Ground（MOVE_FLAG_STATUS_TYPE_IMMUNE：型別免疫零骰）--- */
addCase('st_thunderwave_ground', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- 混亂自傷分岔（confusion onBeforeMove 33% self-hit；種子掃描）--- */
addCase('st_confuseray_selfhit', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['confuseray'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 32 }, moves: ['splash'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
  scanConfusionHit: [1, 0, 1],
});

/* ================================================================== */
/* M3c-3：特性 onTryHit（absorb/immune 型）+ Levitate + 能力重導向       */
/*（複驗員 B10 修復：每案例顯式掛上正確 ability；重導向案例目標指向      */
/*  另一槽位以真正觸發 onAnyRedirectTarget）                             */
/* ================================================================== */

/* --- Flash Fire：火招命中 → flashfire volatile（後續火招 1.5x 屬 M3d 多回合）--- */
addCase('abs_flashfire', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['flamethrower'] }), mon('Chansey')],
  b: [mon('Heatran', { evs: {}, ability: 'flashfire' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Water Absorb：水招 → 回復 baseMaxhp/4 + 免疫 --- */
addCase('abs_waterabsorb', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['scald'] }), mon('Chansey')],
  b: [mon('Vaporeon', { evs: { hp: 16 }, ability: 'waterabsorb' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Volt Absorb：電招 → 回復 --- */
addCase('abs_voltabsorb', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderbolt'] }), mon('Chansey')],
  b: [mon('Jolteon', { evs: { hp: 16 }, ability: 'voltabsorb' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Earth Eater：地面招 → 回復 --- */
addCase('abs_eartheater', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Chansey')],
  b: [mon('Orthworm', { evs: { hp: 16 }, ability: 'eartheater' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Lightning Rod：重導向（onAnyRedirectTarget：目標 Ferrothorn →
 *     被吸往 Pikachu）+ 免疫 + spa+1 --- */
addCase('abs_lightningrod_redirect', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderbolt'] }), mon('Chansey')],
  b: [mon('Pikachu', { evs: { hp: 16 }, ability: 'lightningrod' }), mon('Ferrothorn')],
  choices: { p1: `move 1 2, move 1`, p2: `move 1, move 1` },
});

/* --- Storm Drain：重導向（Water）+ 免疫 + spa+1 --- */
addCase('abs_stormdrain_redirect', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['scald'] }), mon('Chansey')],
  b: [mon('Gastrodon', { evs: { hp: 16 }, ability: 'stormdrain' }), mon('Ferrothorn')],
  choices: { p1: `move 1 2, move 1`, p2: `move 1, move 1` },
});

/* --- Levitate：Ground 招式 -immune（非飛行系路徑）--- */
addCase('abs_levitate', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Chansey')],
  b: [mon('Mismagius', { evs: {}, ability: 'levitate' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Sap Sipper：草招 → atk+1 + 免疫 --- */
addCase('abs_sapsipper', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['energyball'] }), mon('Chansey')],
  b: [mon('Marill', { evs: {}, ability: 'sapsipper' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Motor Drive：電招 → spe+1 + 免疫 --- */
addCase('abs_motordrive', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderbolt'] }), mon('Chansey')],
  b: [mon('Electivire', { evs: {}, ability: 'motordrive' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Dry Skin：水招 → 回復 --- */
addCase('abs_dryskin', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['surf'] }), mon('Chansey')],
  b: [mon('Toxicroak', { evs: { hp: 16 }, ability: 'dryskin' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Bulletproof：bullet 旗標招式免疫（Sanction? 用 octolock? —
 *     bullet 招：Sludge Bomb? no — bullet 例：Aura Sphere/Bullet Punch/
 *     Octazooka? — 採 'bulletpunch'（bullet 旗標 + MeFirst?）；
 *     用 'aurasphere'（aura 系非 bullet）不行——確認 bullet 旗標：
 *     sludgebomb 非 bullet。用 'bulletseed'（bullet ✓ + Grass）--- */
addCase('abs_bulletproof', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['bulletseed'] }), mon('Chansey')],
  b: [mon('Chesnaught', { evs: {}, ability: 'bulletproof' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Sturdy：OHKO 免疫（TryHit 攔截，先於命中骰 → 零骰）--- */
addCase('abs_sturdy_ohko', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['fissure'] }), mon('Chansey')],
  b: [mon('Donphan', { evs: {}, ability: 'sturdy' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Good as Gold：變化技免疫 --- */
addCase('abs_goodasgold', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Gholdengo', { evs: {}, ability: 'goodasgold' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Well-Baked Body：火招 → def+2 + 免疫 --- */
addCase('abs_wellbakedbody', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['flamethrower'] }), mon('Chansey')],
  b: [mon('Dachsbun', { evs: {}, ability: 'wellbakedbody' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Soundproof：sound 旗標招式免疫（boomburst/snarl/belch? —
 *     用 'snarl'（sound ✓ + Dark 特殊群攻）--- */
addCase('abs_soundproof', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['snarl'] }), mon('Chansey')],
  b: [mon('Exploud', { evs: {}, ability: 'soundproof' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Overcoat：powder 旗標招式免疫（非草系目標路徑）--- */
addCase('abs_overcoat', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['sleeppowder'] }), mon('Chansey')],
  b: [mon('Mandibuzz', { evs: {}, ability: 'overcoat' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Telepathy：隊友之非變化技 → 免疫（我方互打）--- */
addCase('abs_telepathy', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Gardevoir', { ability: 'telepathy' })],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Wind Rider：wind 旗標招式 → atk+1 + 免疫（Bleakwind Storm 等；
 *     用 'icywind'? 非 wind 旗標——wind 旗標招：Sandstorm 招式/尾風類；
 *     採 'sandstorm'（wind ✓ status 招 → onTryHit 於變化技路徑觸發？）
 *     改用 'bleakwindstorm'（Wind Move ✓）--- */
addCase('abs_windrider', {
  a: [mon('Tornadus', { evs: { spa: 32 }, moves: ['bleakwindstorm'] }), mon('Chansey')],
  b: [mon('Brambleghast', { evs: {}, ability: 'windrider' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B11 回歸：Flash Fire volatile（F 行注入）→ 自身火招 ×1.5 --- */
addCase('abs_flashfire_boost', {
  a: [mon('Heatran', { evs: { spa: 32 }, ability: 'flashfire', moves: ['flamethrower'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  flashfire: [[0, 0]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- B12 回歸：Flash Fire + spread 火招（Heat Wave 雙目標——
 *     accuracy=true mutation 使後續目標命中骰跳過）--- */
addCase('abs_flashfire_spread', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['heatwave'] }), mon('Chansey')],
  b: [mon('Heatran', { evs: {}, ability: 'flashfire' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* ================================================================== */
/* M3c-2 複驗員 B6–B9 回歸案例                                           */
/* ================================================================== */

/* --- B6：spread + secondary 骰序（Icy Wind 雙目標：
 *     全目標傷害骰 → secondaries random(100) → Update）--- */
addCase('b6_spread_icywind', {
  a: [mon('Mismagius', { evs: { spa: 32 }, moves: ['icywind'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 16 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B7：spread 招式被 flinch 中止（執行期 getTarget 骰於 BeforeMove 前
 *     照樣消耗）--- */
addCase('b7_spread_flinch_abort', {
  a: [mon('Whimsicott', { evs: { spe: 32 }, moves: ['fakeout'] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- B8：多目標變化技部分失敗（Garchomp atk+6 飽和 → 失敗；
 *     Ferrothorn atk0 → 成功 -1；不中止、Update 照跑）--- */
addCase('b8_spread_growl_partial', {
  a: [mon('Chansey', { evs: {}, moves: ['growl'] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: {} }), mon('Ferrothorn')],
  boosts: [[1, 0, 0, 6]],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B9：spread 目標濾已瀕死（Garchomp 先擊倒 20 HP Blissey；
 *     慢速 Chansey EQ → 目標僅 ally Garchomp + 存活 Ferrothorn）--- */
addCase('b9_spread_fainted', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['dragonclaw'] }), mon('Chansey', { evs: { hp: 16 }, moves: ['earthquake'] })],
  b: [mon('Blissey', { evs: {}, level: 1 }), mon('Ferrothorn')],
  hp: [[1, 0, 20]],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* ================================================================== */
/* M3c-4：多重能力階級 / 天氣 / 場地                                     */
/* ================================================================== */

/* --- 多重階級：Shift Gear（spe+2 → atk+1；boost 表插入序）--- */
addCase('mb_shiftgear', {
  a: [mon('Garchomp', { evs: {}, moves: ['shiftgear'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 多重階級：Dragon Dance（atk+1 → spe+1）--- */
addCase('mb_dragondance', {
  a: [mon('Garchomp', { evs: {}, moves: ['dragondance'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 多重階級：Coil（atk+1 → def+1 → acc+1，三項）--- */
addCase('mb_coil', {
  a: [mon('Garchomp', { evs: {}, moves: ['coil'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 天氣：Sandstorm（殘留傷害 1/16；Rock/Ground/Steel 免疫；duration 5→4；
 *     Chansey/Ferrothorn 同速 70 → upkeep 洗牌耗 PRNG）--- */
addCase('wx_sandstorm', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: { hp: 16 } }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 天氣：取代（快者 Sandstorm → 慢者 Rain Dance 取代；Fld = rain 4）--- */
addCase('wx_rain_replace', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Vaporeon', { evs: {}, moves: ['raindance'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 天氣：同天氣 → 失敗（didSomething false → hit===1 早退、B3 語意）--- */
addCase('wx_sandstorm_dup', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Hippowdon', { evs: {}, moves: ['sandstorm'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地：Grassy Terrain（grounded 殘留回復 baseMaxhp/16；
 *     飛行系 Hydreigon 不回復；duration 5→4）--- */
addCase('ter_grassy', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['grassyterrain'] }), mon('Chansey')],
  b: [mon('Hydreigon', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地：同場地 → 失敗（早退）--- */
addCase('ter_grassy_dup_fail', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['grassyterrain'] }), mon('Chansey')],
  b: [mon('Rillaboom', { evs: {}, moves: ['grassyterrain'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地：取代（快者 Electric → 慢者 Grassy 取代）--- */
addCase('ter_replace', {
  a: [mon('Tapu Koko', { evs: { spe: 32 }, moves: ['electricterrain'] }), mon('Chansey')],
  b: [mon('Tapu Bulu', { evs: {}, moves: ['grassyterrain'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- 場地：Electric Terrain 睡眠阻斷（onSetStatus slp → trySetStatus 失敗 →
 *     hit===1 早退；命中骰 75 照擲）--- */
addCase('ter_electric_sleep_block', {
  a: [mon('Tapu Koko', { evs: { spe: 32 }, moves: ['electricterrain'] }), mon('Chansey')],
  b: [mon('Breloom', { evs: {}, moves: ['sleeppowder'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1 1, move 1` },
});

/* --- 場地：Grassy Terrain 對 grounded 目標 EQ 減半（onBasePower 0.5）--- */
addCase('ter_grassy_eq_weaken', {
  a: [mon('Tapu Bulu', { evs: { spe: 32 }, moves: ['grassyterrain'] }), mon('Chansey')],
  b: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* ================================================================== */
/* M3c-5：Wonder Guard / Simple / Contrary / selfDrops                   */
/* ================================================================== */

/* --- Wonder Guard：非絕對弱點之非變化技 → 免疫（typeMod 計算；零骰）--- */
addCase('wg_earthquake', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['earthquake'] }), mon('Chansey')],
  b: [mon('Shedinja', { evs: {}, ability: 'wonderguard' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Wonder Guard：變化技穿透（TW vs Shedinja → par 成立）--- */
addCase('wg_status_pass', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['thunderwave'] }), mon('Chansey')],
  b: [mon('Shedinja', { evs: {}, ability: 'wonderguard' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Simple：目標受階級減半之能力階級加倍（charm -2 → -4；cap -6）--- */
addCase('sim_simple_charm', {
  a: [mon('Garchomp', { evs: {}, moves: ['charm'] }), mon('Chansey')],
  b: [mon('Swoobat', { evs: {}, ability: 'simple' }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- Contrary：目標受階級反轉（growl atk -1 → +1）--- */
addCase('sim_contrary_growl', {
  a: [mon('Garchomp', { evs: {}, moves: ['growl'] }), mon('Chansey')],
  b: [mon('Malamar', { evs: {}, ability: 'contrary' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Contrary × selfDrops：Leaf Storm self spa-2 → Contrary 反轉 spa+2 --- */
addCase('sim_contrary_leafstorm', {
  a: [mon('Serperior', { evs: { spa: 32 }, ability: 'contrary', moves: ['leafstorm'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- selfDrops：Close Combat self def-1/spd-1（隨機 100 必擲、arg2/arg3）--- */
addCase('sd_closecombat', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['closecombat'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- selfDrops：Spin Out self spe-2（單一 self 階級）--- */
addCase('sd_spinout', {
  a: [mon('Garchomp', { evs: { atk: 32 }, moves: ['spinout'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* ================================================================== */
/* M3c-3/4 複驗員 B2–B6 回歸                                             */
/* ================================================================== */

/* --- B1 回歸確認（原三案已在 abs_* 區，此處不重複）--- */

/* --- B2：Flash Fire 排在非 FF 目標之後（accuracy=true mutation 需於
 *     TryHit 階段對全目標生效——順序反轉回歸）--- */
addCase('b2_ff_spread_reversed', {
  a: [mon('Garchomp', { evs: { spa: 32 }, moves: ['heatwave'] }), mon('Chansey')],
  b: [mon('Ferrothorn', { evs: {} }), mon('Heatran', { evs: {}, ability: 'flashfire' })],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B3：Levitate 於場地（複驗員 M3c 全量複驗 B3——原案例空測：choices 全選
 *     slot 0 場地招、攻擊招從未使用。重寫為真實路徑：較快個體先放場地，
 *     Levitate 個體同回合之後行動，突變 mon_is_grounded 恆 1 時 atk 案吃
 *     Electric 1.3x、def 案吃 Misty 0.5x → HPe 必變 → 案例 FAIL）--- */
addCase('b3_terrain_levitate_atk', {
  /* Heliolisk(109) 先放 Electric Terrain → Mismagius(105, Levitate) Thunderbolt
   * 打 Blissey：Levitate → ungrounded → 電招不得吃場地 1.3x。 */
  a: [mon('Mismagius', { evs: { spa: 32 }, ability: 'levitate', moves: ['thunderbolt', 'splash'] }), mon('Chansey', { evs: {} })],
  b: [mon('Heliolisk', { evs: {}, moves: ['electricterrain', 'splash'] }), mon('Blissey', { evs: {} })],
  choices: { p1: `move 1 2, move 1`, p2: `move 1, move 1` },
});
addCase('b3_terrain_levitate_def', {
  /* Mismagius(105, Levitate) 先放 Misty Terrain → Garchomp(102) Dragon Claw
   * 打 Mismagius：Misty 減半條件為「防守者 grounded」——Levitate → 不減半。 */
  a: [mon('Mismagius', { evs: {}, ability: 'levitate', moves: ['mistyterrain', 'splash'] }), mon('Chansey', { evs: {} })],
  b: [mon('Garchomp', { evs: {}, moves: ['dragonclaw', 'splash'] }), mon('Ferrothorn', { evs: {} })],
  choices: { p1: `move 1, move 1`, p2: `move 1 1, move 1` },
});

/* --- B7：Magic Guard 對回合末 brn/psn/tox 殘留傷害免疫（複驗員 M3c 全量
 *     複驗 B7 阻斷；tox 之 stage++ 照 Showdown 前置、僅傷害被攔）--- */
addCase('abs_magicguard_brn', {
  a: [mon('Clefable', { evs: {}, ability: 'magicguard', moves: ['splash', 'protect'] }), mon('Chansey', { evs: {} })],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn', { evs: {} })],
  status: [[0, 0, 'brn']],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});
addCase('abs_magicguard_tox', {
  a: [mon('Clefable', { evs: {}, ability: 'magicguard', moves: ['splash', 'protect'] }), mon('Chansey', { evs: {} })],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn', { evs: {} })],
  status: [[0, 0, 'tox']],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- Facade × tox（M3d-1 順帶修復）：原 `!(status & MASK)` 對 tox 誤判
 *     「無異常」→ 漏 ×2；brn 對照已有（damage 層 burn_facade）。--- */
addCase('facade_tox', {
  a: [mon('Conkeldurr', { evs: { atk: 32 }, moves: ['facade', 'splash'] }), mon('Chansey', { evs: {} })],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn', { evs: {} })],
  status: [[0, 0, 'tox']],
  choices: { p1: `move 1 1, move 1`, p2: `move 1, move 1` },
});

/* --- B3（M4-c 複驗揭露）：tox stage≥8 之計數位元（bits0..3）與
 *     STATUS_BRN（bit3）重疊——引擎三處 BRN 讀點不得誤觸：
 *     (a) turn.c 回合末 burn 殘餘（不得與 tox 9/16 疊加）；
 *     (b) damage.c 物攻灼傷減半（Conkeldurr bodyslam 不得減半）；
 *     (c) effects.c Flare Boost（Heatran flamethrower 特攻不得 ×1.5）。
 *     雙活躍同注 tox stage 8（U=72）：一次案例三探針；Stt 回合末 status
 *     = 64+9=73 兩活躍各一對。--- */
addCase('tox_stage8_burn_collision', {
  a: [
    mon('Conkeldurr', { evs: { atk: 32 }, moves: ['bodyslam', 'splash'] }),
    mon('Chandelure', { ability: 'flareboost', evs: { spa: 32 }, moves: ['flamethrower', 'splash'] }),
  ],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn', { evs: {} })],
  status: [[0, 0, 'tox', 8], [0, 1, 'tox', 8]],
  choices: { p1: `move 1 1, move 1 1`, p2: `move 1, move 1` },
});

/* --- B4：天氣/場地事件 speedSort（4 隻同速 30；WeatherChange/TerrainChange
 *     與 eachEvent('Weather')/Update 之洗牌耗 PRNG）--- */
const TIE4 = {
  a: [mon('Trapinch', { evs: {}, moves: ['sandstorm'] }), mon('Bonsly', { evs: {}, moves: ['splash'] })],
  b: [mon('Ferroseed', { evs: {}, moves: ['splash'] }), mon('Gossifleur', { evs: {}, moves: ['grassyterrain'] })],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
};
addCase('b4_weather_tie_prng', TIE4);
addCase('b4_terrain_tie_prng', {
  a: [mon('Trapinch', { evs: {}, moves: ['grassyterrain'] }), mon('Bonsly', { evs: {}, moves: ['splash'] })],
  b: [mon('Ferroseed', { evs: {}, moves: ['splash'] }), mon('Gossifleur', { evs: {}, moves: ['splash'] })],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B5：天氣/場地道具延長（Smooth Rock → 8；Terrain Extender → 8）--- */
addCase('b5_weather_smoothrock', {
  a: [mon('Garchomp', { evs: {}, item: 'smoothrock', moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});
addCase('b5_terrain_extender', {
  a: [mon('Tapu Bulu', { evs: {}, item: 'terrainextender', moves: ['grassyterrain'] }), mon('Chansey')],
  b: [mon('Blissey', { evs: {} }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* --- B6：沙暴殘留免疫（Overcoat 非岩三系、Magic Guard 非直接傷害）--- */
addCase('b6_sandstorm_overcoat', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Mandibuzz', { evs: {}, ability: 'overcoat' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});
addCase('b6_sandstorm_magicguard', {
  a: [mon('Garchomp', { evs: { spe: 32 }, moves: ['sandstorm'] }), mon('Chansey')],
  b: [mon('Clefable', { evs: {}, ability: 'magicguard' }), mon('Ferrothorn')],
  choices: { p1: `move 1, move 1`, p2: `move 1, move 1` },
});

/* ------------------------------------------------------------------ */
/* 執行                                                                */
/* ------------------------------------------------------------------ */

function specToMonSpec(s) {
  return {
    species: s.species,
    evs: s.evs ?? {},
    nature: s.nature ?? 'Serious',
    moves: s.moves ?? [SPLASH],
    ability: s.ability ?? 'pressure',
    item: s.item ?? '',
    teraType: s.teraType,
    level: s.level ?? 50,
  };
}

function runCase(c) {
  const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), c.seed);
  const inj = {
    hp: c.hp ?? [],
    status: c.status ?? [],
    boosts: c.boosts ?? [],
    tailwind: c.tailwind ?? [],
    trickRoom: !!c.trickRoom,
    quark: c.quark ?? [],
    flashfire: c.flashfire ?? [],
  };
  injectState(battle, inj);
  /* Quark/Proto 加成注入：addVolatile 觸發引擎 onStart（bestStat 由 stat 索引映射；
   * STAT 0..5 = hp/atk/def/spa/spd/spe）。 */
  for (const [side, slot, stat] of inj.quark ?? []) {
    const p = battle.sides[side].active[slot];
    p.addVolatile('quarkdrive');
    p.volatiles['quarkdrive'].bestStat = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'][stat];
  }
  /* Flash Fire volatile 注入（addVolatile，無 PRNG；複驗員 B11） */
  for (const [side, slot] of inj.flashfire ?? []) {
    battle.sides[side].active[slot].addVolatile('flashfire', null);
  }

  const initWords = battle.prng.rng.seed.slice();
  const checkpoints = [];
  const origRunAction = battle.runAction.bind(battle);
  battle.runAction = function (action) {
    checkpoints.push({
      queue: serializeQueue(battle.queue.list),
      words: battle.prng.rng.seed.slice(),
    });
    return origRunAction(action);
  };

  battle.choose('p1', c.choices.p1);
  battle.choose('p2', c.choices.p2);

  /* 完全麻痹觸發期望斷言（par 1/8 檢查之案例覆蓋） */
  if (c.expectCant !== undefined) {
    const who = `p${(c.expectCant[0] ?? 0) + 1}`;
    const hasCant = battle.log.some((l) => l.includes('|cant|') && l.includes(who));
    if (c.expectCant[1] !== hasCant) {
      throw new Error(`案例 ${c.name} 完全麻痺期望不符（${c.expectCant[1]} → ${hasCant}）`);
    }
  }

  const lines = [];
  lines.push(`T ${c.name}`);
  lines.push(`S ${initWords.join(' ')}`);
  const specsAll = [...c.a, ...c.b];
  specsAll.forEach((s, idx) => {
    const sideN = idx < c.a.length ? 0 : 1;
    const teamIdx = sideN === 0 ? idx : idx - c.a.length;
    const [num, forme] = speciesOf(s.species);
    /* 招式欄固定 4 槽（未滿補 MOVE_NONE=0） */
    const mvs = [...(s.moves ?? [SPLASH])];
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
  /* 場上配置：lead = team 0/1（本地編號，與 M 行/Q 行一致） */
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) lines.push(`L ${sideN} ${slot} ${slot}`);
  }
  for (const [sideN, turns] of c.tailwind ?? []) lines.push(`X ${sideN} ${turns}`);
  if (c.trickRoom) lines.push(`Y ${inj.trickRoomTurns ?? 5}`);
  for (const [sideN, slot, idx, value] of c.boosts ?? []) lines.push(`B ${sideN} ${slot} ${idx} ${value}`);
  for (const [sideN, slot, hp] of c.hp ?? []) lines.push(`H ${sideN} ${slot} ${hp}`);
  for (const [sideN, slot, stat] of c.quark ?? []) lines.push(`V ${sideN} ${slot} ${stat}`);
  for (const [sideN, slot] of c.flashfire ?? []) lines.push(`F ${sideN} ${slot}`);
  /* U 行：異常注入（16=par 8=brn 32=psn 64=tox 128=frz）；slp 需攤平計數骰、
   * 不支援注入（案例不得使用）；tox 第 4 元素＝段數（64+stage；B3 案例
   * stage 8..15 → 計數位元與 brn bit3 重疊之校準）。 */
  const STATUS_BITS = { brn: 8, par: 16, psn: 32, tox: 64, frz: 128 };
  for (const [sideN, slot, status, toxStage] of c.status ?? []) {
    const bits = STATUS_BITS[status];
    if (bits === undefined) throw new Error(`U 注入不支援狀態 '${status}'（案例 ${c.name}）`);
    if (status === 'tox' && toxStage !== undefined) {
      lines.push(`U ${sideN} ${slot} ${bits + toxStage}`);
    } else {
      lines.push(`U ${sideN} ${slot} ${bits}`);
    }
  }

  /* A 行（玩家選擇）：由 choices 字串解析為結構化行動 */
  for (const [sideN, key] of [[0, 'p1'], [1, 'p2']]) {
    for (const [slot, part] of c.choices[key].split(',').entries()) {
      const tok = part.trim().split(/\s+/);
      if (tok[0] === 'move') {
        const moveSlot = parseInt(tok[1], 10) - 1;
        const mega = tok.includes('mega') ? 1 : 0;
        const tera = tok.includes('terastallize') ? 1 : 0;
        /* 目標：targetLoc 1=敵左 2=敵右 -1=我方左 -2=我方右（缺省 = self/全體）。
         * M3d-2 批六二：regex 吃負號（原 /^[0-9]+$/ 靜默丟棄 -1/-2——
         * 與 gen_multiturn_cases.mjs 同根因；本案集無負 loc 案例，輸出不變）。 */
        let tgtSide = 255, tgtSlot = 255;
        if (tok[2] !== undefined && /^-?[0-9]+$/.test(tok[2])) {
          const loc = parseInt(tok[2], 10);
          if (loc === 1) { tgtSide = 1 - sideN; tgtSlot = 0; }
          else if (loc === 2) { tgtSide = 1 - sideN; tgtSlot = 1; }
          else if (loc === -1) { tgtSide = sideN; tgtSlot = 0; }
          else if (loc === -2) { tgtSide = sideN; tgtSlot = 1; }
        }
        lines.push(`A ${sideN} ${slot} 1 ${moveSlot} ${tgtSide} ${tgtSlot} ${mega} ${tera} 0`);
      } else if (tok[0] === 'switch') {
        lines.push(`A ${sideN} ${slot} 2 0 255 255 0 0 ${parseInt(tok[1], 10) - 1}`);
      } else {
        lines.push(`A ${sideN} ${slot} 0 0 255 255 0 0 0`);
      }
    }
  }

  for (const cp of checkpoints) {
    lines.push(`P ${cp.queue.length}`);
    for (const row of cp.queue) lines.push(`Q ${row.join(' ')}`);
    lines.push(`R ${cp.words.join(' ')}`);
  }
  /* HPe：回合結束後場上個體 HP（M3b 傷害套用校準） */
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) {
      const p = battle.sides[sideN].active[slot];
      lines.push(`HPe ${sideN} ${slot} ${p ? p.hp : -1}`);
    }
  }
  /* Stt/Sld/Fld：回合末狀態差分（M3c-1；與 C turn_step 尾段同點取樣） */
  const VOLBITS = {
    protect: 1n << 0n, spikyshield: 1n << 1n, banefulbunker: 1n << 2n,
    burningbulwark: 1n << 3n, silktrap: 1n << 4n, endure: 1n << 5n,
    flinch: 1n << 6n, followme: 1n << 7n, ragepowder: 1n << 8n,
    confusion: 1n << 24n, protosynthesis: 1n << 43n, quarkdrive: 1n << 44n,
    flashfire: 1n << 45n, unburden: 1n << 46n, focusenergy: 1n << 47n,
    charged: 1n << 48n, gastroacid: 1n << 49n, smackdown: 1n << 50n,
    mustrecharge: 1n << 51n,
  };
  /* 不映射 C 狀態之 volatile（本階段 C 未建模，狀態差分不比對） */
  const VOL_IGNORE = new Set(['stall', 'choicelock']);
  const STATUS_BIT = { brn: 8, par: 16, psn: 32, tox: 64, frz: 128 };
  for (const sideN of [0, 1]) {
    for (const slot of [0, 1]) {
      const p = battle.sides[sideN].active[slot];
      if (!p) { lines.push(`Stt ${sideN} ${slot} 0 0 0 0 0 0 0 0 0 0 0 0 0`); continue; }
      let vol = 0n;
      for (const key of Object.keys(p.volatiles)) {
        if (VOL_IGNORE.has(key)) continue;
        const bit = VOLBITS[key];
        if (bit !== undefined) vol |= bit;
        else throw new Error(`案例 ${c.name}：未映射 volatile '${key}'（side ${sideN} slot ${slot}）`);
      }
      let statusByte = 0;
      if (p.status === 'slp') {
        statusByte = p.statusState.time ?? 0;                       /* slp：計數位元（無旗標） */
      } else if (p.status === 'frz') {
        statusByte = STATUS_BIT.frz | (p.statusState.time ?? 0);    /* frz：旗標 + 倒數 */
      } else if (p.status === 'tox') {
        statusByte = STATUS_BIT.tox | (p.statusState.stage ?? 0);   /* tox：旗標 + 段數 */
      } else if (p.status) {
        statusByte = STATUS_BIT[p.status] ?? 0;
      }
      /* 能力階級（C boosts 陣列序 atk/def/spa/spd/spe/acc/eva） */
      const bs = ['atk', 'def', 'spa', 'spd', 'spe', 'accuracy', 'evasion'].map((k) => p.boosts[k] ?? 0);
      /* 守住 streak：stall volatile counter = 3^n */
      const counter = p.volatiles.stall ? p.volatiles.stall.counter ?? 3 : 0;
      let n = 0;
      for (let cc = counter; cc > 1; cc /= 3) n++;
      const stallTurns = p.volatiles.stall ? p.volatiles.stall.duration ?? 0 : 0;
      lines.push(`Stt ${sideN} ${slot} ${statusByte} ${vol & 0xFFFFFFFFn} ${vol >> 32n} ${bs.join(' ')} ${n} ${stallTurns}`);
    }
  }
  const SIDE_COND_KEYS = ['tailwind', 'reflect', 'lightscreen', 'auroraveil', 'safeguard', 'mist'];
  for (const sideN of [0, 1]) {
    const sc = battle.sides[sideN].sideConditions;
    const vals = SIDE_COND_KEYS.map((k) => sc[k] ? sc[k].duration ?? 0 : 0);
    lines.push(`Sld ${sideN} ${vals.join(' ')}`);
  }
  const tr = battle.field.pseudoWeather.trickroom;
  const wxId = { '': 0, sunnyday: 1, raindance: 2, sandstorm: 3, snow: 4 };
  const terId = { '': 0, electricterrain: 1, grassyterrain: 2, psychicterrain: 3, mistyterrain: 4 };
  const wx = battle.field.weather || '';
  const ter = battle.field.terrain || '';
  lines.push(`Fld ${tr ? tr.duration ?? 0 : 0} ${wxId[wx] ?? 0} ${battle.field.weatherState?.duration ?? 0} ${terId[ter] ?? 0} ${battle.field.terrainState?.duration ?? 0}`);
  lines.push('END');
  return lines.join('\n');
}

/* ------------------------------------------------------------------ */
/* 主流程                                                              */
/* ------------------------------------------------------------------ */

/* pre-pass：掃描種子取得「完全麻痹觸發 / 未觸發」之確定性種子各一
 * （champions par = randomChance(1,8)；場上含 Chansey 70/70 平局，
 *  觸發與否改變 hitStep Update 洗牌次數 → 覆蓋 B1 分岔）。 */
{
  /* 掃描 par 檢查點之骰值帶：record prng.random(from) 呼叫序與 raw next 值，
   * 找出 n=8（par 檢查）之骰值，分類 [0,2^29)/[2^29,2^30)/[2^30,2^32) 各一種子。 */
  const bands = [undefined, undefined, undefined];
  let nbands = 0;
  for (let k = 1; k <= 512 && nbands < 3; k++) {
    const battle = newBattle(PAR_TIES.a.map(specToMonSpec), PAR_TIES.b.map(specToMonSpec), [k, k, k, k]);
    const nexts = [];
    const onext = battle.prng.rng.next.bind(battle.prng.rng);
    battle.prng.rng.next = function () { const r = onext(); nexts.push(r); return r; };
    const callsN = [];
    const orand = battle.prng.random.bind(battle.prng);
    battle.prng.random = function (from, to) { callsN.push(from); return orand(from, to); };
    battle.sides[1].active[0].setStatus('par', null);
    battle.choose('p1', PAR_TIES.choices.p1);
    battle.choose('p2', PAR_TIES.choices.p2);
    const idx = callsN.indexOf(8);
    if (idx < 0 || idx >= nexts.length) continue;
    const r = nexts[idx];
    const band = r < 2 ** 29 ? 0 : (r < 2 ** 30 ? 1 : 2);
    if (bands[band] === undefined) { bands[band] = k; nbands++; }
  }
  if (nbands < 3) throw new Error(`par 種子掃描失敗（bands=${JSON.stringify(bands)}）`);
  process.stderr.write(`par seeds: full=${bands[0]} band=${bands[1]} normal=${bands[2]}\n`);
  const mk = (k) => [k, k, k, k];
  for (const c of CASES) {
    if (c.name === 'order_par_full_para_ties') c.seed = mk(bands[0]);
    if (c.name === 'order_par_band_ties') c.seed = mk(bands[1]);
    if (c.name === 'order_par_no_para_ties') c.seed = mk(bands[2]);
  }

  /* M3b pre-pass：miss / OHKO 命中之確定性種子掃描（以回合末狀態判定） */
  for (const c of CASES) {
    if (c.scanMiss !== 1 && c.scanOhkoHit !== 1) continue;
    let found = false;
    for (let k = 1; k <= 512 && !found; k++) {
      const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), mk(k));
      battle.choose('p1', c.choices.p1);
      battle.choose('p2', c.choices.p2);
      if (c.scanMiss === 1) {
        /* rockblast acc 90：miss → 目標 HP 不變 */
        if (battle.sides[1].active[0].hp === battle.sides[1].active[0].maxhp) { c.seed = mk(k); found = true; }
      } else {
        /* fissure：命中 → 目標瀕死 */
        if (battle.sides[1].active[0].hp === 0) { c.seed = mk(k); found = true; }
      }
    }
    if (!found) throw new Error(`damage 種子掃描失敗：${c.name}`);
    process.stderr.write(`seed scan: ${c.name} k=${c.seed[0]}\n`);
  }

  /* M3c-1 pre-pass：secondary 異常觸發/未觸發種子掃描
   * scanStatus = [side, slot, statusName, wantTrigger] */
  for (const c of CASES) {
    if (!c.scanStatus) continue;
    const [sideN, slot, st, want] = c.scanStatus;
    let found = false;
    for (let k = 1; k <= 512 && !found; k++) {
      const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), mk(k));
      battle.choose('p1', c.choices.p1);
      battle.choose('p2', c.choices.p2);
      const p = battle.sides[sideN].active[slot];
      const triggered = p.status === st;
      if (triggered === !!want) { c.seed = mk(k); found = true; }
    }
    if (!found) throw new Error(`scanStatus 種子掃描失敗：${c.name}（${st} want=${want}）`);
    process.stderr.write(`seed scan: ${c.name} k=${c.seed[0]}\n`);
  }

  /* M3c-2 pre-pass：flinch / 混亂自傷之確定性種子掃描 */
  for (const c of CASES) {
    if (c.scanFlinch) {
      const [sideN, slot, want] = c.scanFlinch;
      let found = false;
      for (let k = 1; k <= 512 && !found; k++) {
        const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), mk(k));
        battle.choose('p1', c.choices.p1);
        battle.choose('p2', c.choices.p2);
        const flinched = battle.log.some((l) =>
          l.startsWith(`|cant|p${sideN + 1}`) && l.includes('flinch'));
        if (flinched === !!want) { c.seed = mk(k); found = true; }
      }
      if (!found) throw new Error(`scanFlinch 種子掃描失敗：${c.name}`);
      process.stderr.write(`seed scan: ${c.name} k=${c.seed[0]}\n`);
    }
    if (c.scanConfusionHit) {
      const [sideN, slot, want] = c.scanConfusionHit;
      let found = false;
      for (let k = 1; k <= 512 && !found; k++) {
        const battle = newBattle(c.a.map(specToMonSpec), c.b.map(specToMonSpec), mk(k));
        battle.choose('p1', c.choices.p1);
        battle.choose('p2', c.choices.p2);
        const p = battle.sides[sideN].active[slot];
        const hit = p.hp < p.maxhp;   /* 混亂自傷 → HP 減少 */
        if (hit === !!want) { c.seed = mk(k); found = true; }
      }
      if (!found) throw new Error(`scanConfusionHit 種子掃描失敗：${c.name}`);
      process.stderr.write(`seed scan: ${c.name} k=${c.seed[0]}\n`);
    }
  }
}

const out = [];
for (const c of CASES) {
  process.stderr.write(`... ${c.name}\n`);
  out.push(runCase(c));
}
/* 複驗 N1（B3 輪）：--check 真實唯讀比對模式（原無實作——帶 --check 仍
 * 直接覆寫；先前 WORKLOG 之「--check PASS」實為重跑 byte 巧合一致）。
 * 與 gen_multiturn_cases.mjs ARG_CHECK 同構：不一致 exit 1、不寫檔。 */
const ARG_CHECK = process.argv.includes('--check');
const OUT_PATH = 'sim/tests/cases/turn_cases.txt';
const content = out.join('\n') + '\n';
if (ARG_CHECK) {
  const cur = readFileSync(OUT_PATH, 'utf8');
  if (cur !== content) {
    process.stderr.write('[gen] CHECK FAIL：turn_cases.txt 與重跑輸出不一致\n');
    process.exit(1);
  }
  process.stderr.write('[gen] CHECK PASS\n');
} else {
  mkdirSync('sim/tests/cases', { recursive: true });
  writeFileSync(OUT_PATH, content);
  process.stderr.write(`turn cases: ${CASES.length} cases → ${OUT_PATH}\n`);
}
