import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch
from riichienv import ActionType
from backend.teaching import win_lesson


def sample():
    return Obj(hand=list(range(14)), player_id=1,oya=0, round_wind=1, honba=4,
               riichi_sticks=0, scores=[73200,0,20900,5900],
               riichi_declared=[False]*4, drawn_tile=13, last_discard=33,
               melds=[[],[],[],[]], dora_indicators=[64],
               events=[dict(type="dahai",actor=3,pai="9m")])


class SettlementTests(unittest.TestCase):
    def test_ron_payer_changes_placement_even_at_equal_value(self):
        o = sample()
        o.hand.pop()
        win = Obj(action_type=ActionType.RON)
        with patch.object(win_lesson.core,"HandEvaluator") as ev:
            ev.return_value.calc.return_value = Obj(is_win=True,ron_agari=2000)
            direct = win_lesson.project(o,win)
            o.events[0]["actor"] = 0
            indirect = win_lesson.project(o,win)
            self.assertEqual(ev.return_value.calc.call_args.args[2],[])
        self.assertEqual(direct["gain"],3200)
        self.assertEqual(direct["gain"],indirect["gain"])
        self.assertEqual((direct["after_rank"],indirect["after_rank"]),(3,4))
        self.assertEqual(o.scores[1],0)

    def test_tsumo_splits_honba_and_awards_deposits_once(self):
        o = sample()
        o.riichi_sticks = 2
        o.riichi_declared[1] = True
        with patch.object(win_lesson.core,"HandEvaluator") as ev:
            ev.return_value.calc.return_value = Obj(is_win=True,tsumo_agari_oya=2000,tsumo_agari_ko=1000)
            result = win_lesson.project(o,Obj(action_type=ActionType.TSUMO))
            self.assertEqual(ev.call_args.args[0],list(range(13)))
        self.assertEqual(result["gain"],7200)
        self.assertEqual(len(o.hand),14)
        self.assertTrue(result["riichi"])

    def test_unknown_payer_or_special_win_is_not_zero_reward(self):
        o = sample()
        win = Obj(action_type=ActionType.RON)
        with patch.object(win_lesson.core,"HandEvaluator") as ev:
            ev.return_value.calc.return_value = Obj(is_win=False)
            self.assertIsNone(win_lesson.project(o,win))
        o.events.append(dict(type="kakan",actor=0))
        self.assertIsNone(win_lesson.project(o,win))
        with self.assertRaises(ValueError):
            win_lesson.project(o,Obj(action_type=ActionType.PASS))

    def test_initial_seat_breaks_ties(self):
        self.assertEqual([win_lesson.rank([25000]*4,j) for j in range(4)], [1,2,3,4])
