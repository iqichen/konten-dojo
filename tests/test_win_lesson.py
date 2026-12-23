import unittest
from types import SimpleNamespace
from unittest.mock import patch

from riichienv import ActionType as A
from backend.teaching import win_lesson as teach
from tests.test_win_chase import RON, PASS, TSUMO, action, board


class LessonTests(unittest.TestCase):
    def test_rank_cost_and_tsumo_chance(self):
        o = board()
        o.round_wind, o.kyoku_index = 1, 3
        topic, line, plan, diagram = teach.lesson(o, RON, PASS)
        self.assertEqual(topic, "南四顺位")
        self.assertIsNone(diagram)
        self.assertIn("四位结束半庄", line)
        self.assertIn("同巡振听", plan)
        self.assertIn("若能自摸赤五索", plan)
        self.assertNotIn("一定", plan)

    def test_direct_hit_after_temp_furiten(self):
        o = board()
        info = teach.options(o, RON, PASS)
        info["tsumo"] = []
        with patch.object(teach, "options", return_value=info):
            _, line, plan, _ = teach.lesson(o, RON, PASS)
        self.assertIn("仍是四位", line)
        self.assertNotIn("结束半庄", line)
        self.assertIn("解振后", plan)
        self.assertIn("对家的赤五索", plan)

    def test_reach_and_declined_draw_are_different(self):
        o = board()
        o.riichi_declared[1] = True
        result = teach.lesson(o, RON, PASS)
        self.assertIn("振听到本局结束", result[2])
        draw = teach.lesson(board(True), TSUMO, action(A.DISCARD, 4))
        self.assertIn("切二万会自舍振听", draw[2])
        self.assertNotIn("同巡振听", draw[2])

    def test_unavailable_estimate_abstains(self):
        with patch.object(teach, "options", return_value=dict(now=None)):
            self.assertIsNone(teach.lesson(board(), RON, PASS))

    def test_live_pass_can_be_compared_to_win_in_either_order(self):
        from backend.teaching.live_coach import live_feedback
        o = board()
        legal = [SimpleNamespace(action_type=k, tile=None, consume_tiles=[]) for k in (A.RON, A.PASS)]
        o.legal_actions = lambda: legal
        win = dict(idx=43, action_idx=43, slot=43, action_id=390, mjai=dict(type="hora"),
                   native_mjai=dict(type="hora"), q=0.)
        skip = dict(idx=45, action_idx=45, slot=45, action_id=680, mjai=dict(type="none"),
                    native_mjai=dict(type="none"), q=.2)
        history = [dict(type="start_kyoku", tehais=[["?"]*13 for _ in range(4)], scores=o.scores),
                   dict(type="dahai", actor=0, pai="2s", tsumogiri=False)]
        def feedback(choice, candidates, obs=o):
            return live_feedback(history, 1, 12, legal, legal[choice], candidates, observation=obs,
                                 actual_id=(win, skip)[choice]["action_id"])
        for choice in (0,1):
            result = feedback(choice, [skip, win])
            self.assertEqual(result["agreed"], bool(choice))
            self.assertIn("四位", result["text"])
            self.assertIn("同巡振听", result["plan"])
        self.assertIsNone(feedback(0, [win,skip]))
        self.assertIsNone(feedback(0, [skip,win], None))
        self.assertEqual(feedback(1, [win,skip])["topic"], "和牌取舍")
