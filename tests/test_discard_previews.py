import unittest
from types import SimpleNamespace

from backend.analysis.intent_analyzer import count_visible_tiles
from unittest.mock import patch

from backend.engine.board_utils import discard_maps, discard_waits, table_waits, reconstruct_kyoku_state, rotate_kyoku_state
from backend.puzzle import puzzle_gen


class DiscardPreviewTests(unittest.TestCase):
    def setUp(self):
        self.board = dict(
            human_hand="4m 5mr 1p 2p 3p 7p 8p 9p 1s 2s 3s E E N".split(),
            discards=[[dict(pai="3m", called=True)], [dict(pai="6m")], [], []],
            melds=[[], [], [dict(tiles=["3m"] * 3)], []], dora_markers=["6m"])
        self.state = SimpleNamespace(at_furiten=False, waits=[False] * 34)

    def previews(self, *cuts):
        legal = [dict(kind="discard", tile=p) for p in cuts]
        return discard_maps(self.board, legal, count_visible_tiles(self.board), 0, self.state)[1]

    def test_waits_and_backtrack(self):
        previews = self.previews("N", "5mr", "N")
        self.assertEqual(previews["N"], dict(shanten=0, waits=["3m", "6m"], no_yaku_waits=[],
                                            remaining=3, ukeire=3, furiten=True, backtrack=False))
        self.assertGreater(previews["5mr"]["ukeire"], 0)
        self.assertEqual({k: v for k, v in previews["5mr"].items() if k != "ukeire"},
                         dict(shanten=1, waits=[], no_yaku_waits=[], remaining=0, furiten=False, backtrack=True))

    def test_exhausted_wait_and_temporary_furiten(self):
        self.board["dora_markers"].append("3m")
        self.assertTrue(self.previews("N")["N"]["furiten"])
        self.board["discards"][0].clear()
        self.assertFalse(self.previews("N")["N"]["furiten"])
        self.state.at_furiten = True
        self.assertTrue(self.previews("N")["N"]["furiten"])

    def test_discard_waits_keep_alternatives_separate(self):
        previews = self.previews("N", "5mr")
        self.assertEqual(discard_waits(previews), (["3m", "6m"], []))
        previews["E"] = dict(shanten=0, waits=["6m", "3m"])
        self.assertEqual(discard_waits(previews), (["3m", "6m"], []))
        previews["E"] = dict(shanten=0, waits=["6m", "9m"])
        self.assertEqual(discard_waits(previews), ([], ["3m", "6m", "9m"]))
        self.assertTrue(previews["N"]["furiten"])

    def test_open_waits_and_value_winds(self):
        self.board.update(round_label="南1局", seat_winds=["西"],
                          human_hand="2m 3m 4m 6s 7s 8s E E 8p 8p N".split())
        self.board["melds"][0] = [dict(type="chi", tiles="1p 2p 3p".split())]
        preview = self.previews("N")["N"]
        self.assertEqual(preview["waits"], ["8p", "E"])
        self.assertEqual(preview["no_yaku_waits"], preview["waits"])
        for wind, seat in [("东", "西"), ("南", "东")]:
            self.board.update(round_label=wind+"1局", seat_winds=[seat])
            self.assertEqual(self.previews("N")["N"]["no_yaku_waits"], ["8p"])
        obj = self.finalize(2, [("dahai", "N"), ("dahai", "2m")])
        self.assertEqual(obj["no_yaku_waits"], ["8p"])
        self.assertEqual(obj["all_legal"][0]["no_yaku_waits"], ["8p"])
        self.board["human_hand"].pop()
        self.assertEqual(table_waits(self.board, 0, preview["waits"], {})[2], ["8p"])

    def test_open_tanyao_and_closed_kan(self):
        self.board.update(round_label="东1局", seat_winds=["南"],
                          human_hand="2m 3m 4m 6s 7s 8s 4p 4p 8p 8p N".split())
        for kind, tiles in [("chi", "5p 6p 7p"), ("ankan", "1p 1p 1p 1p"),
                            ("pon", "P P P"), ("kakan", "P P P P"), ("daiminkan", "P P P P")]:
            self.board["melds"][0] = [dict(type=kind, tiles=tiles.split())]
            preview = self.previews("N")["N"]
            self.assertTrue(preview["waits"])
            self.assertEqual(preview["no_yaku_waits"], [], kind)

    def test_shared_wait_requires_a_specific_cut_to_have_yaku(self):
        previews = {
            "N": dict(shanten=0, waits=["E", "8p"], no_yaku_waits=["E", "8p"]),
            "W": dict(shanten=0, waits=["E", "8p"], no_yaku_waits=["8p"]),
        }
        self.assertEqual(table_waits(self.board, 0, [], previews), ([], ["8p", "E"], ["8p"]))

    def test_open_kan_and_furiten_do_not_hide_yakuless_waits(self):
        self.board.update(round_label="东1局", seat_winds=["南"],
                          human_hand="2m 3m 4m 6s 7s 8s 4p 4p 8p 8p N".split())
        self.board["discards"][0] = [dict(pai="8p")]
        for kind in ("daiminkan", "kakan"):
            self.board["melds"][0] = [dict(type=kind, tiles=["1p"] * 4)]
            preview = self.previews("N")["N"]
            self.assertEqual(preview["no_yaku_waits"], ["4p", "8p"])
            self.assertTrue(preview["furiten"])

    def test_no_discard(self):
        self.assertEqual(self.previews(), {})
        self.assertEqual(discard_maps(self.board, [{"kind": "pass"}],
                                      count_visible_tiles(self.board), 0, self.state)[1], {})

    def test_new_discard_is_visible_and_causes_furiten(self):
        self.board["discards"][0].clear()
        self.board["human_hand"][-1] = "6m"
        preview = self.previews("6m")["6m"]
        self.assertEqual(preview["remaining"], 2)
        self.assertTrue(preview["furiten"])

    def test_red_and_normal_cut(self):
        self.board["human_hand"][-1] = "5m"
        previews = self.previews("5mr", "5m")
        self.assertEqual(previews["5mr"], previews["5m"])
        self.assertEqual(previews["5m"]["waits"], ["3m", "6m"])


    def test_pending_then_accepted_after_rotation(self):
        events = [dict(type="start_kyoku"), dict(type="reach", actor=0),
                  dict(type="dahai", actor=0, pai="5pr")]
        board = rotate_kyoku_state(reconstruct_kyoku_state(events), 3)
        self.assertTrue(board["riichi_declared"][1])
        self.assertEqual(board["riichi_accepted"], [False]*4)
        events.append(dict(type="reach_accepted", actor=0))
        board = rotate_kyoku_state(reconstruct_kyoku_state(events), 3)
        self.assertEqual(board["riichi_accepted"], [False, True, False, False])
        self.assertEqual(board["scores"][1], 24000)

    def finalize(self, count, actions, events=()):
        bank = object.__new__(puzzle_gen.PuzzleBank)
        bank.model = SimpleNamespace(tag="test")
        bank._store_job_meta = lambda *_: None
        candidates = [dict(idx=i, action_idx=i, action_id=i, label=t, q=-i, relative_pt=None,
                           mjai=dict(type=t, pai=p), native_mjai=dict(type=t, pai=p))
                      for i, (t, p) in enumerate(actions)]
        with patch.object(puzzle_gen, "lesson_choices", return_value=candidates[:count or 4]), \
             patch.object(puzzle_gen, "extract_hidden_hands", return_value={}), \
             patch.object(puzzle_gen, "compute_ron_tiles", return_value=[]):
            return bank._finalize_puzzle_obj(
                state=self.state, stage="mid", turn=1, shanten=0, waits=[], at_furiten=False,
                board=self.board, all_cands=candidates, num_choices=count, env_snap=None,
                kyoku_events=events, pov_seat=3, replay_info={})[0]

    def test_puzzle_preview_scope_and_reach_ukeire(self):
        for suit in "mps":
            red = "5" + suit + "r"
            self.board["human_hand"][1] = red
            actions = [("dahai", p) for p in (red, "N", "1p", "2p", "3p")] + [("reach", "4m")]
            for count in (0, 2, 4):
                obj = self.finalize(count, actions)
                self.assertEqual(set(obj["discard_previews"]), {p for _, p in actions})
                self.assertEqual(obj["all_legal"][-1]["radar_v"], 3)
                self.assertIn("ukeire", obj["all_legal"][-1])
                self.assertNotIn("trigger_cue", obj)

    def test_puzzle_trigger_actions(self):
        events = [dict(type="dahai", actor=0, pai="5sr")]
        self.board["discards"][1].append(dict(pai="5sr", riichi=True))
        for action, kind in (("pon", "call"), ("hora", "ron"), ("none", "riichi")):
            obj = self.finalize(2, [(action, "5sr"), ("none", None)], events)
            self.assertEqual(obj["discard_previews"], {})
            self.assertEqual(obj["trigger_cue"], dict(kind=kind, seat=1, index=1))
        events.extend([dict(type="reach_accepted", actor=0), dict(type="tsumo", actor=3, pai="N")])
        obj = self.finalize(2, [("reach", "N"), ("dahai", "N")], events)
        self.assertEqual(obj["trigger_cue"]["kind"], "riichi")
        self.board["melds"][1].append(dict(type="kakan", tiles=["5s","5s","5sr","5s"], added_idx=2))
        events.append(dict(type="kakan", actor=0, pai="5sr"))
        obj = self.finalize(2, [("hora","5sr"), ("none",None)], events)
        self.assertEqual(obj["trigger_cue"], dict(kind="chankan", seat=1, index=0, added_idx=2))
        self.assertNotIn("trigger_cue", self.finalize(2, [("none",None)], events))

