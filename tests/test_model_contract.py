"""Native action identity, public views and the shared six-axis contract."""
import unittest

from backend.ai.satori_state import visible_event
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.teaching.radar import build_teaching_axes
from tests.lesson_fixtures import native_cut


def _events(seat, *, hidden="7m", dealer_draw="W", own_draw="7s", masked=False):
    dealer = (seat - 1) % 4
    hands = [["?"] * 13 for _ in range(4)]
    hands[seat] = "1m 2m 3m 1p 2p 3p 1s 2s 3s 4s 5s 5m 5mr".split()
    if not masked:
        hands[dealer] = f"E {hidden} 9m 1s 2s 3s 6s 9s 2p 3p 4p 6p 8p".split()
        hands[(seat + 1) % 4] = "2m 3m 4m 5p 5p 1s 2s 3s 4s 6s 8s 9s N".split()
        hands[(seat + 2) % 4] = "6m 7m 8m 4p 6p 9p 9p 1s 4s 6s N F C".split()
    return [
        dict(type="start_kyoku", bakaze="E", kyoku=dealer + 1, honba=0, kyotaku=0,
             oya=dealer, dora_marker="C", scores=[25000] * 4, tehais=hands),
        dict(type="tsumo", actor=dealer, pai="?" if masked else dealer_draw),
        dict(type="dahai", actor=dealer, pai="E", tsumogiri=False),
        dict(type="tsumo", actor=seat, pai=own_draw),
    ]


class ModelContract(unittest.TestCase):
    def test_hidden_tiles_do_not_change_public_views(self):
        for seat in range(4):
            def view(**changes):
                return [visible_event(e, seat) for e in _events(seat, **changes)]
            self.assertEqual(view(), view(hidden="N", dealer_draw="C"))
            self.assertEqual(view(), view(masked=True))
            self.assertNotEqual(view(), view(own_draw="N"))

    def test_joint_action_keeps_exposure_and_rule_scores(self):
        board = {"human_hand": _events(0)[0]["tehais"][0] + ["7s"]}
        previews = {"7s": dict(shanten=0, ukeire=4, ukeire_kinds=2)}
        values = dict(win_chance=78, hand_value=61, deal_in_safety=44, loss_control=32)
        scores = {k: dict(score=v) for k, v in values.items()}
        rows = [build_teaching_axes(board, dict(native_cut("7s", reach=reach, drawn=True),
                p_deal_in_now=.07, conditional_loss=7800, model_axes=scores), previews)
                for reach in (False, True)]
        self.assertEqual(rows[0]["axes"], rows[1]["axes"])
        self.assertEqual(rows[1]["teaching_axes"], dict(speed=92.5, shape=100, win=78,
                                                        value=61, safety=44, control=32))
        self.assertEqual(rows[1]["p_deal_in_now"], .07)
        self.assertEqual(rows[1]["conditional_loss"], 7800)
        self.assertEqual(rows[1]["action_idx"], 124)
        self.assertEqual(rows[1]["action_id"], 486)

    def test_identical_slot_requires_native_id(self):
        hand, draw = native_cut("7m"), native_cut("7m", drawn=True)
        match = PuzzleBank._find_matching_candidate
        self.assertIsNone(match([hand, draw], 6))
        self.assertIs(match([hand, draw], 6, must_include_id=122), draw)
        with self.assertRaises(ValueError):
            match([hand, draw], must_include_id=0)

    def test_adding_an_option_changes_display_weights_at_fixed_q(self):
        options = [{"q": 0.85}, {"q": 0.0}, {"q": -0.85}]
        self.assertEqual(PuzzleBank.calc_rel_probs(options[:2]), [73.1, 26.9])
        self.assertEqual(PuzzleBank.calc_rel_probs(options), [66.5, 24.5, 9.0])
