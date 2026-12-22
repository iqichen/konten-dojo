"""End-of-hand feedback has no access to the result or any concealed tiles."""
from copy import deepcopy
from types import SimpleNamespace
import os
import unittest

import riichienv

from backend.teaching.round_lesson import Moment, record_choice, round_lesson
from tests.lesson_fixtures import example


def discard(name, agreed=True):
    events, seat, options = example(name)
    cuts = [dict(mjai_type="dahai", pai=o["pai"]) for o in options]
    if not agreed:
        cuts.reverse()
    return events, seat, Moment(len(events), 4, *cuts, agreed, 0.0 if agreed else 1.2)


class RoundLessonTests(unittest.TestCase):
    def test_same_visible_position_even_if_result_and_hidden_tiles_change(self):
        events, seat, m = discard("paired-eight")
        note = round_lesson(events, seat, [m])
        self.assertEqual(set(note), {"tile", "text", "turn"})
        self.assertEqual((note["tile"], note["turn"]), ("8m", 4))
        self.assertIn("七八九万", note["text"])
        self.assertIn("宝牌南", note["text"])
        changed = deepcopy(events)
        for s in range(4):
            if s != seat:
                changed[0]["tehais"][s] = ["C"] * 13
        for ev in changed:
            if ev["type"] == "tsumo" and ev["actor"] != seat:
                ev["pai"] = "5mr"
        changed.extend([dict(type="dora", dora_marker="7m"),
                        dict(type="hora", actor=seat, ura_markers=["7m"])])
        self.assertEqual(note, round_lesson(changed, seat, [m]))

    def test_show_actual_discard_without_grading_it(self):
        events, seat, m = discard("riichi-pressure", False)
        note = round_lesson(events, seat, [m])
        self.assertEqual(note["tile"], "9m")
        self.assertTrue(note["text"].startswith("现物三索能防上家立直"))
        self.assertIn("七对子", note["text"])
        self.assertIn("对家", note["text"])
        self.assertNotRegex(note["text"], "错|恶手|失误|Q值")

    def test_wait_and_hand_plan(self):
        for name, detail in (("exhausted-wait", "振听"), ("discard-6m-vs-3p", "雀头")):
            events, seat, m = discard(name)
            self.assertIn(detail, round_lesson(events, seat, [m])["text"])

    def test_call_and_pass_use_real_discarder(self):
        hand = "1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P".split()
        events = [dict(type="start_kyoku", oya=0, bakaze="E", kyoku=1, honba=0, kyotaku=0,
                       scores=[25000]*4, dora_marker="9p", tehais=[["?"]*13]*3+[hand]),
                  dict(type="tsumo", actor=0, pai="?"),
                  dict(type="dahai", actor=0, pai="P", tsumogiri=True)]
        pon = dict(mjai_type="pon", pai="P", consumed=["P"]*2)
        passed = dict(mjai_type="none")
        for pick, other, label in ((pon, passed, "你选碰"), (passed, pon, "你选跳过")):
            note = round_lesson(events, 3, [Moment(3, 1, pick, other, True, 0.)])
            self.assertEqual((note["tile"], note["source"], note["action"]), ("P", "下家", label))
            self.assertIn("碰白就有役", note["text"])
            self.assertIn("门清", note["text"])

    def test_no_forced_lesson_or_substitution_of_red_five(self):
        self.assertIsNone(round_lesson([], 0, []))
        legal = [SimpleNamespace(tile=i, action_type=riichienv.ActionType.DISCARD) for i in (16, 17)]
        res = dict(mask=[True]*46, q_all=[0.]*46, best_q=0., greedy_idx=4, num_legal=2,
                   candidates=[dict(idx=4), dict(idx=34)])
        m = record_choice(2, 1, legal, legal[0], res)
        self.assertEqual((m.pick["pai"], m.other["pai"]), ("5mr", "5m"))
        self.assertIsNone(record_choice(2, 1, legal[:1], legal[0], res))
        res["mask"][34] = False
        self.assertIsNone(record_choice(2, 1, legal, legal[0], res))


if os.getenv("DOJO_MODEL_TEST"):
    class SessionLessonTests(unittest.TestCase):
        def test_undo_restores_lesson_candidates(self):
            from backend.engine.session import GameSession
            session = GameSession(seed=3100, human_seat=0, init_state={"oya": 0})
            state = session.apply_human_action(0)
            self.assertTrue(session._round_eval["moments"])
            self.assertIsNone(state["pending_round_summary"])
            session.undo_last_human_action()
            self.assertEqual(session._round_eval["moments"], [])

