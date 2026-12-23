#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_parse_replay.py — parse_replay.py 離線單元測試

覆蓋：showteam packed 解包（含 tera misc）、details/ident、OTS 對局
（leads/turn actions/mega/tera/replacements/winner/events）、CTS 無
showteam、bo3 雜訊行忽略、faint 替換歸類、to_id 正規化。

執行：python data/scripts/test_parse_replay.py
"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import parse_replay as pr  # noqa: E402

OTS_LOG = """|j|☆Alice
|j|☆Bob
|uhtml|bestof|<h2>Game 1</h2>
|t:|1
|gametype|doubles
|player|p1|Alice|266|1800
|player|p2|Bob|clair|
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D (Bo3)
|rated|
|rule|Species Clause: Limit one of each Pokemon
|clearpoke
|poke|p1|Raichu, L50, F|
|poke|p1|Rillaboom, L50, M|
|poke|p2|Glimmora, L50, F|
|poke|p2|Kingambit, L50, F|
|teampreview|4
|showteam|p1|Raichu||RaichuniteY|LightningRod|ZapCannon,FakeOut|Timid||F|||50|]Rillaboom||AssaultVest|GrassySurge|FakeOut,GrassyGlide|Adamant||M|||50|
|showteam|p2|Glimmora||Glimmoranite|ToxicDebris|SludgeBomb,Protect|Modest||F|||50|]Kingambit||LifeOrb|Defiant|KowtowCleave,Protect|Adamant||F|||50|
|inactive|Alice has 60 seconds left.
|start
|switch|p1a: Raichu|Raichu, L50, F|100/100
|switch|p1b: Rillaboom|Rillaboom, L50, M|100/100
|switch|p2a: Glimmora|Glimmora, L50, F|100/100
|switch|p2b: Kingambit|Kingambit, L50, F|100/100
|-fieldstart|move: Grassy Terrain|[from] ability: Grassy Surge|[of] p1b: Rillaboom
|turn|1
|t:|2
|switch|p1b: Rillaboom|Rillaboom, L50, M|100/100
|move|p2b: Kingambit|Kowtow Cleave|p1a: Raichu
|-damage|p1a: Raichu|40/100
|move|p1a: Raichu|Zap Cannon|p2b: Kingambit
|-damage|p2b: Kingambit|0 fnt
|faint|p2b: Kingambit
|upkeep
|t:|3
|switch|p2b: Kingambit|Kingambit, L50, F|100/100
|turn|2
|detailschange|p2a: Glimmora|Glimmora-Mega, L50, F
|-mega|p2a: Glimmora|Glimmora|Glimmoranite
|-terastallize|p1a: Raichu|Fairy
|move|p2a: Glimmora|Sludge Bomb|p1a: Raichu
|-damage|p1a: Raichu|0 fnt
|faint|p1a: Raichu
|cant|p2b: Kingambit|flinch
|upkeep
|win|Alice
|l|☆Bob
"""

CTS_LOG = """|player|p1|Carol|1|1600
|player|p2|Dave|2|1550
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|rated|
|clearpoke
|poke|p1|Garchomp, L50, M|
|poke|p2|Gholdengo, L50, G|
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p2a: Gholdengo|Gholdengo, L50, G|100/100
|turn|1
|move|p1a: Garchomp|Earthquake|p2a: Gholdengo
|-immune|p2a: Gholdengo
|move|p2a: Gholdengo|Make It Rain|p1a: Garchomp
|-damage|p1a: Garchomp|55/100
|upkeep
|win|Dave
"""

REVEAL_LOG = """|player|p1|Carol|1|1600
|player|p2|Dave|2|1550
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|rated|
|clearpoke
|poke|p1|Garchomp, L50, M|
|poke|p1|Incineroar, L50, M|
|poke|p2|Kingambit, L50, F|
|poke|p2|Floette, L50, F|
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p1b: Incineroar|Incineroar, L50, M|100/100
|switch|p2a: Kingambit|Kingambit, L50, F|100/100
|switch|p2b: Floette|Floette, L50, F|100/100
|-ability|p1b: Incineroar|Intimidate|boost
|-block|p1a: Garchomp|ability: Flower Veil|[of] p2b: Floette
|turn|1
|move|p1a: Garchomp|Dragon Claw|p2a: Kingambit
|-damage|p1a: Garchomp|90/100|[from] item: Life Orb
|move|p2b: Floette|Helping Hand|p2a: Kingambit
|-singleturn|p2a: Kingambit|Helping Hand|[of] p2b: Floette
|detailschange|p2b: Floette|Floette-Mega, L50, F
|-mega|p2b: Floette|Floette|Floettite
|-ability|p2b: Floette|Fairy Aura
|-fieldstart|move: Grassy Terrain|[from] ability: Grassy Surge|[of] p1b: Incineroar
|move|p2a: Kingambit|Spiky Shield|p2a: Kingambit
|-singleturn|p2a: Kingambit|move: Protect
|-activate|p2a: Kingambit|move: Protect
|move|p1b: Incineroar|Parting Shot|p2a: Kingambit
|-enditem|p2a: Kingambit|Mental Herb
|upkeep
|turn|2
|-terastallize|p1a: Garchomp|Steel
|-ability|p2a: Kingambit|Defiant|Trace|[from] ability: Trace|[of] p1b: Incineroar
|-ability|p2b: Floette|Insomnia|Flower Veil|[from] move: Worry Seed
|drag|p2b: Floette|Floette, L50, F|100/100
|move|p1a: Garchomp|Substitute|p1a: Garchomp
|-start|p2b: Floette|move: Yawn|[of] p2a: Kingambit
|-start|p2b: Floette|Disable|High Horsepower|[from] ability: Cursed Body|[of] p2a: Kingambit
|-singleturn|p1b: Incineroar|Helping Hand|[of] p1a: Garchomp
|-activate|p2a: Kingambit|move: Magma Storm|[of] p1a: Garchomp
|-start|p2a: Kingambit|move: Heal Block
|upkeep
|win|Carol
"""

ILLUSION_LOG = """|player|p1|Carol|1|1600
|player|p2|Dave|2|1550
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|clearpoke
|poke|p1|Audino, L50, M|
|poke|p1|Zoroark-Hisui, L50, M|
|poke|p2|Gholdengo, L50, G|
|start
|switch|p1a: Audino|Audino, L50, M|100/100
|switch|p2a: Gholdengo|Gholdengo, L50, G|100/100
|turn|1
|move|p1a: Audino|Taunt|p2a: Gholdengo
|-enditem|p1a: Audino|Focus Sash
|replace|p1a: Zoroark|Zoroark-Hisui, L50, M
|-end|p1a: Zoroark|Illusion
|move|p1a: Zoroark|Will-O-Wisp|p2a: Gholdengo
|turn|2
|move|p1a: Zoroark|Taunt|p2a: Gholdengo
|upkeep
|win|Carol
"""


class TestHelpers(unittest.TestCase):
    def test_to_id(self):
        self.assertEqual(pr.to_id("Raichu-Mega-Y"), "raichumegay")
        self.assertEqual(pr.to_id("Flabébé"), "flabebe")
        self.assertEqual(pr.to_id("Make It Rain"), "makeitrain")

    def test_parse_ident(self):
        self.assertEqual(pr.parse_ident("p1a: Raichu"),
                         {"side": "p1", "pos": "a", "name": "Raichu"})
        self.assertEqual(pr.parse_ident("p2: Bob"),
                         {"side": "p2", "pos": None, "name": "Bob"})
        self.assertIsNone(pr.parse_ident("garbage"))
        self.assertIsNone(pr.parse_ident("p3a: X"))

    def test_parse_details(self):
        d = pr.parse_details("Raichu-Mega-Y, L50, F")
        self.assertEqual(d, {"species": "Raichu-Mega-Y", "level": 50,
                             "gender": "F", "shiny": False})
        d2 = pr.parse_details("Gholdengo, L50, G, shiny")
        self.assertEqual(d2["shiny"], True)
        self.assertEqual(d2["level"], 50)

    def test_unpack_showteam(self):
        packed = ("Raichu||RaichuniteY|LightningRod|ZapCannon,FakeOut|Timid|"
                  "32,0,0,0,0,0|F|||50|]"
                  "Glimmora||Glimmoranite|ToxicDebris|SludgeBomb,Protect|"
                  "Modest||F|||50|,0,PokeBall,,10,Fairy")
        team = pr.unpack_showteam(packed)
        self.assertEqual(len(team), 2)
        a = team[0]
        self.assertEqual(a["species"], "Raichu")
        self.assertEqual(a["species_id"], "raichu")
        self.assertEqual(a["item"], "RaichuniteY")
        self.assertEqual(a["item_id"], "raichunitey")
        self.assertEqual(a["ability_id"], "lightningrod")
        self.assertEqual(a["moves"], ["ZapCannon", "FakeOut"])
        self.assertEqual(a["move_ids"], ["zapcannon", "fakeout"])
        self.assertEqual(a["evs"], [32, 0, 0, 0, 0, 0])
        self.assertIsNone(a["ivs"])
        self.assertEqual(a["level"], 50)
        self.assertEqual(a["gender"], "F")
        self.assertEqual(a["happiness"], 255)
        self.assertIsNone(a["tera_type"])
        b = team[1]
        self.assertIsNone(b["evs"])
        self.assertEqual(b["level"], 50)
        self.assertEqual(b["pokeball"], "PokeBall")
        self.assertEqual(b["dynamax_level"], 10)
        self.assertEqual(b["tera_type"], "Fairy")
        self.assertEqual(pr.unpack_showteam(""), [])


class TestParseLog(unittest.TestCase):
    def test_called_move_not_duplicate_action(self):
        log = """|player|p1|A|1|1600
|player|p2|B|2|1600
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|start
|switch|p1a: Doncho|Dondozo, L50, M|100/100
|switch|p2a: Heatran|Heatran, L50, M|100/100
|turn|1
|move|p1a: Doncho|Sleep Talk|p1a: Doncho
|move|p1a: Doncho|Order Up|p2a: Heatran|[from] move: Sleep Talk
|-damage|p2a: Heatran|60/100
|upkeep
|win|A
"""
        p = pr.parse_log(log)
        moves = [a for a in p["turns"][0]["actions"]
                 if a.get("kind") == "move"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["move"], "Sleep Talk")

    def test_ally_switch_maps_preturn_slots(self):
        log = """|player|p1|A|1|1600
|player|p2|B|2|1600
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|start
|switch|p1a: Ceruledge|Ceruledge, L50, M|100/100
|switch|p1b: Ninetales|Ninetales, L50, F|100/100
|switch|p2a: Staraptor|Staraptor, L50, M|100/100
|switch|p2b: Sylveon|Sylveon, L50, F|100/100
|turn|1
|move|p1a: Ceruledge|Ally Switch|p1a: Ceruledge
|swap|p1a: Ceruledge|1|[from] move: Ally Switch
|move|p2a: Staraptor|Close Combat|p1b: Ceruledge
|-immune|p1b: Ceruledge
|move|p1a: Ninetales|Blizzard|p2a: Staraptor|[spread] p2a,p2b
|upkeep
|win|A
"""
        p = pr.parse_log(log)
        moves = [a for a in p["turns"][0]["actions"]
                 if a.get("kind") == "move"]
        self.assertEqual([(m["actor"].split(": ")[1], m["pos"])
                          for m in moves],
                         [("Ceruledge", "a"), ("Staraptor", "a"),
                          ("Ninetales", "b")])
        st = [m for m in moves if "Staraptor" in m["actor"]][0]
        # Target slot index (targetLoc) is absolute; post-swap Close Combat
        # targets slot b (where Ceruledge moved), not Ceruledge's pre-turn slot.
        self.assertEqual((st["target_side"], st["target_pos"]), ("p1", "b"))

    def test_ots_game(self):
        p = pr.parse_log(OTS_LOG)
        self.assertEqual(p["gen"], 9)
        self.assertTrue(p["rated"])
        self.assertTrue(p["ots"])
        self.assertEqual(p["players"]["p1"]["name"], "Alice")
        self.assertEqual(p["players"]["p1"]["rating"], 1800.0)
        self.assertIsNone(p["players"]["p2"]["rating"])
        self.assertEqual(p["winner"], "p1")
        self.assertEqual([x["species"] for x in p["poke"]["p1"]],
                         ["Raichu", "Rillaboom"])
        self.assertEqual(len(p["showteam"]["p1"]), 2)
        self.assertEqual(len(p["showteam"]["p2"]), 2)

        # 開局 leads 4 隻（不進 actions）
        self.assertEqual([(l["side"], l["pos"], l["name"])
                          for l in p["leads"]],
                         [("p1", "a", "Raichu"), ("p1", "b", "Rillaboom"),
                          ("p2", "a", "Glimmora"), ("p2", "b", "Kingambit")])
        # pre_turn_events 含 fieldstart
        self.assertTrue(any(e[0] == "-fieldstart"
                            for e in p["pre_turn_events"]))

        self.assertEqual([t["turn"] for t in p["turns"]], [1, 2])
        t1 = p["turns"][0]
        kinds = [a["kind"] for a in t1["actions"]]
        # turn1: 主動換人 + 2 moves（faint 非 action）
        self.assertEqual(kinds, ["switch", "move", "move"])
        sw = t1["actions"][0]
        self.assertEqual(sw["side"], "p1")
        self.assertEqual(sw["pos"], "b")
        self.assertEqual(sw["species"], "Rillaboom")
        mv = t1["actions"][1]
        self.assertEqual(mv["move"], "Kowtow Cleave")
        self.assertEqual(mv["move_id"], "kowtowcleave")
        self.assertEqual(mv["side"], "p2")
        self.assertEqual(mv["target"], "p1a: Raichu")
        self.assertEqual(mv["target_side"], "p1")
        self.assertEqual(mv["target_pos"], "a")
        self.assertTrue(any(e[0] == "-damage" for e in t1["events"]))
        self.assertIn(["upkeep"], t1["events"])

        # turn1 末擊倒替換 → replacements（不是 turn2 action）
        self.assertEqual(len(p["replacements"]), 1)
        rep = p["replacements"][0]
        self.assertEqual((rep["side"], rep["pos"], rep["species"],
                          rep["after_turn"]),
                         ("p2", "b", "Kingambit", 1))

        t2 = p["turns"][1]
        self.assertEqual([a["kind"] for a in t2["actions"]],
                         ["mega", "tera", "move", "cant"])
        mega = t2["actions"][0]
        self.assertEqual((mega["side"], mega["pos"], mega["item"]),
                         ("p2", "a", "Glimmoranite"))
        tera = t2["actions"][1]
        self.assertEqual((tera["side"], tera["pos"], tera["tera_type"]),
                         ("p1", "a", "Fairy"))
        cant = t2["actions"][3]
        self.assertEqual(cant["reason"], "flinch")

    def test_cts_game_without_showteam(self):
        p = pr.parse_log(CTS_LOG)
        self.assertFalse(p["ots"])
        self.assertEqual(p["showteam"], {"p1": [], "p2": []})
        self.assertEqual(p["winner"], "p2")
        self.assertEqual([x["species"] for x in p["poke"]["p1"]],
                         ["Garchomp"])
        self.assertEqual(len(p["leads"]), 2)
        self.assertEqual([t["turn"] for t in p["turns"]], [1])
        acts = p["turns"][0]["actions"]
        self.assertEqual([(a["side"], a["move"]) for a in acts],
                         [("p1", "Earthquake"), ("p2", "Make It Rain")])

    def test_reveal_events(self):
        p = pr.parse_log(REVEAL_LOG)
        evs = p["reveal_events"]

        def find(kind, side, species, value):
            return [e for e in evs
                    if e["kind"] == kind and e["side"] == side
                    and e["species"] == species and e["value"] == value]

        # 一般 move / 特性 / 道具（[from] item 無 [of] → 擁有者=事件目標）
        self.assertEqual(len(find("ability", "p1", "Incineroar",
                                  "Intimidate")), 1)
        self.assertEqual(evs[0]["turn"], 0)
        self.assertEqual(len(find("ability", "p2", "Floette",
                                  "Flower Veil")), 1)
        self.assertEqual(len(find("move", "p1", "Garchomp",
                                  "Dragon Claw")), 1)
        self.assertEqual(len(find("item", "p1", "Garchomp", "Life Orb")), 1)
        # 招式只從 |move| / |-prepare| 收集：-singleturn/-start/-activate
        # 的 move: 是 volatile/效果名，不可當額外招式揭露
        self.assertEqual(len(find("move", "p2", "Floette",
                                  "Helping Hand")), 1)
        self.assertEqual(len([e for e in evs
                              if e["species"] == "Kingambit"
                              and e["value"] == "Helping Hand"]), 0)
        # detailschange 後揭露歸 Mega 形態（species_id 相同）；
        # Mega 石與 Mega 特性
        self.assertEqual(len(find("item", "p2", "Floette-Mega",
                                  "Floettite")), 1)
        self.assertEqual(len(find("ability", "p2", "Floette-Mega",
                                  "Fairy Aura")), 1)
        # [from] ability 通用：owner = [of]
        self.assertEqual(len(find("ability", "p1", "Incineroar",
                                  "Grassy Surge")), 1)
        # Spiky Shield 的通用 Protect volatile（-singleturn/-activate）不揭露
        self.assertEqual(len([e for e in evs
                              if e["value"] == "Protect"]), 0)
        # -enditem
        self.assertEqual(len(find("item", "p2", "Kingambit",
                                  "Mental Herb")), 1)
        # -terastallize（turn 2）
        tera = find("tera", "p1", "Garchomp", "Steel")
        self.assertEqual(len(tera), 1)
        self.assertEqual(tera[0]["turn"], 2)
        # Trace：原特性為 Trace（非 args[2] 複製到的特性）
        trace = find("ability", "p2", "Kingambit", "Trace")
        self.assertEqual(len(trace), 1)
        self.assertEqual(len(find("ability", "p2", "Kingambit",
                                  "Defiant")), 0)
        # Worry Seed：args[2] 為原特性 Flower Veil（Mega 形態 species）
        self.assertEqual(len(find("ability", "p2", "Floette-Mega",
                                  "Flower Veil")), 1)
        # -start/-singleturn/-activate 的 move: 不再當招式揭露（Yawn/
        # Helping Hand/Magma Storm/Heal Block 皆非 args[0] 的招式）
        self.assertEqual(len(find("move", "p2", "Kingambit", "Yawn")), 0)
        self.assertEqual(len(find("move", "p1", "Garchomp",
                                  "Helping Hand")), 0)
        self.assertEqual(len(find("move", "p2", "Kingambit",
                                  "Magma Storm")), 0)
        self.assertEqual(len(find("move", "p2", "Kingambit",
                                  "Heal Block")), 0)
        # -start 早退不可漏掉 [from] ability: Cursed Body（owner=[of]）
        cursed = find("ability", "p2", "Kingambit", "Cursed Body")
        self.assertEqual(len(cursed), 1)
        self.assertEqual(cursed[0]["turn"], 2)
        # drag（Dragon Tail 等強制換人）歸類 pivot 替換
        drag_reps = [r for r in p["replacements"] if r.get("pivot")]
        self.assertEqual(len(drag_reps), 1)
        self.assertEqual(drag_reps[0]["species"], "Floette")
        self.assertEqual(drag_reps[0]["after_turn"], 2)

    def test_cant_and_lock_volatile_events(self):
        log = """|player|p1|A|1|1600
|player|p2|B|2|1600
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p2a: Pikachu|Pikachu, L50, M|100/100
|turn|1
|move|p2a: Pikachu|Protect|p2a: Pikachu
|-singleturn|p2a: Pikachu|Protect
|move|p1a: Garchomp|Encore|p2a: Pikachu
|-start|p2a: Pikachu|Encore|Protect
|move|p1a: Garchomp|Taunt|p2a: Pikachu
|-start|p2a: Pikachu|move: Taunt
|upkeep
|turn|2
|move|p1a: Garchomp|Disable|p2a: Pikachu
|-start|p2a: Pikachu|Disable|Protect|[from] move: Disable
|cant|p2a: Pikachu|Disable
|-end|p2a: Pikachu|Encore
|-end|p2a: Pikachu|move: Taunt
|upkeep
"""
        p = pr.parse_log(log)
        t1, t2 = p["turns"]
        self.assertIn("-start", [e[0] for e in t1["events"]])
        self.assertIn("-end", [e[0] for e in t2["events"]])
        self.assertEqual(t2["actions"][-1]["kind"], "cant")
        self.assertEqual(t2["actions"][-1]["reason"], "Disable")

    def test_illusion_replace_reattributes(self):
        p = pr.parse_log(ILLUSION_LOG)
        # lead 顯示 Audino，但 replace 後來源紀錄改寫為真實物種 Zoroark-Hisui
        self.assertEqual(p["leads"][0]["species"], "Zoroark-Hisui")
        evs = p["reveal_events"]
        # 假冒期間的招式與道具全部改歸戶 Zoroark-Hisui
        z_vals = {(e["kind"], e["value"]) for e in evs
                  if e["species"] == "Zoroark-Hisui"}
        self.assertIn(("move", "Taunt"), z_vals)
        self.assertIn(("move", "Will-O-Wisp"), z_vals)
        self.assertIn(("item", "Focus Sash"), z_vals)
        self.assertEqual([e for e in evs if e["species"] == "Audino"], [])
        # replace 不是擊倒/換人（不新增 replacements）
        self.assertEqual(p["replacements"], [])
        self.assertEqual(len(p["turns"]), 2)
        self.assertEqual(len(p["turns"][0]["actions"]), 2)

    def test_noise_lines_ignored(self):
        p = pr.parse_log(
            "|j|☆X\n|html|<b>hi</b>\n|t:|99\n|raw|blah\n|inactive|z\n"
            "|player|p1|X|1|\n|player|p2|Y|2|\n|start\n|turn|1\n|upkeep\n")
        self.assertEqual(p["players"]["p1"]["name"], "X")
        self.assertEqual(len(p["turns"]), 1)
        # 雜訊行不進 events
        cmds = [e[0] for e in p["turns"][0]["events"]]
        self.assertEqual(cmds, ["upkeep"])

    def test_pivot_switch_marked_pivot(self):
        log = ("|player|p1|A|1|\n|player|p2|B|2|\n|start\n"
               "|switch|p1a: Raichu|Raichu, L50, F|100/100\n"
               "|switch|p2a: Glimmora|Glimmora, L50, F|100/100\n"
               "|turn|1\n"
               "|move|p2a: Glimmora|Flip Turn|p1a: Raichu\n"
               "|-damage|p1a: Raichu|50/100\n"
               "|switch|p2a: Kingambit|Kingambit, L50, F|100/100|"
               "[from] move: Flip Turn\n"
               "|move|p1a: Raichu|Protect|p1a: Raichu\n"
               "|upkeep\n"
               "|switch|p2a: Glimmora|Glimmora, L50, F|100/100\n"
               "|turn|2\n")
        p = pr.parse_log(log)
        reps = p["replacements"]
        self.assertEqual(len(reps), 2)
        self.assertTrue(reps[0]["pivot"])
        self.assertEqual(reps[0]["from"], "[from] move: Flip Turn")
        self.assertFalse(reps[1]["pivot"])

    def test_parse_replay_record_wrapper(self):
        rec = {"id": "abc-123", "format": "fmt", "formatid": "fmt",
               "rating": 1700, "uploadtime": 42, "seed_userid": "alice",
               "log": OTS_LOG}
        p = pr.parse_replay_record(rec)
        self.assertEqual(p["replay_id"], "abc-123")
        self.assertEqual(p["format"], "fmt")
        self.assertEqual(p["seed_userid"], "alice")
        self.assertEqual(len(p["turns"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
