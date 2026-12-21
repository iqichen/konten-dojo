"""Fixed, synthetic comparisons. No model, replay file or network is used."""

import unittest

from backend.analysis.rollout_evidence import compare_rollouts


def entries(n=80, delta=-340, half_width=480):
    baseline = {"action_idx": 18, "n_rollouts": n, "paired_n": 0, "truncated": 0}
    selected = {
        "action_idx": 0, "n_rollouts": n, "paired_n": n, "truncated": 0,
        "paired_ev_diff": delta, "paired_ev_ci95": half_width,
    }
    return baseline, selected


class RolloutEvidenceTests(unittest.TestCase):
    def test_close_includes_zero_and_both_endpoints(self):
        for delta in (-480, -340, 0, 480):
            with self.subTest(delta=delta):
                r = compare_rollouts(*entries(delta=delta), 80, complete=True)
                self.assertEqual((r["status"], r["delta"], r["half_width"]), ("close", delta, 480))
                self.assertIn("难分高下", r["summary"])
                self.assertIn(f"[{delta - 480}, {delta + 480}]", r["detail"])

    def test_single_comparison_direction_uses_selected_minus_baseline(self):
        for delta, status in ((220, "selected_higher"), (-220, "baseline_higher")):
            with self.subTest(delta=delta):
                r = compare_rollouts(*entries(500, delta, 100), 500, complete=True)
                self.assertEqual(r["status"], status)
                self.assertIn(f"{delta:+d} 点/局", r["detail"])
                self.assertIn("所选减首选", r["detail"])
                self.assertIn("同起点配对 500 盘", r["detail"])

    def test_same_action_and_missing_selection_have_no_difference(self):
        a, _ = entries()
        same = compare_rollouts(a, a.copy(), 80, complete=True)
        self.assertEqual(same["status"], "same")
        self.assertIsNone(same["delta"])
        for left, right in ((None, None), (a, None), (None, a), ({}, {})):
            self.assertEqual(compare_rollouts(left, right, 80, complete=True)["status"], "unavailable")
            self.assertEqual(compare_rollouts(left, right, 80, complete=False)["status"], "pending")

    def test_cancelled_or_intermediate_estimate_has_no_direction(self):
        r = compare_rollouts(*entries(100, 910, 310), 500, complete=False)
        self.assertEqual(r["status"], "pending")
        self.assertEqual(r["n"], 100)
        self.assertIn("[600, 1220]", r["detail"])

    def test_none_or_one_pair_never_subtracts_marginal_means(self):
        a, b = entries()
        a["robust_ev"], b["robust_ev"] = -900, 900
        for n in (0, 1):
            b.update(n_rollouts=n, paired_n=n)
            r = compare_rollouts(a, b, 80, complete=True)
            self.assertEqual((r["n"], r["delta"], r["half_width"]), (n, None, None))
            self.assertNotIn("点/局", r["detail"])

    def test_partial_overlap_is_distinct_from_confirmed_early_stopping(self):
        a, b = entries(delta=-1050, half_width=100)
        b.update(n_rollouts=20, paired_n=20)
        r = compare_rollouts(a, b, 80, complete=True)
        self.assertEqual((r["status"], r["n"]), ("limited", 20))
        self.assertNotIn("提前", r["summary"])
        b["early_stopped"] = True
        r = compare_rollouts(a, b, 80, complete=True)
        self.assertEqual(r["status"], "limited")
        self.assertIn("提前停止", r["summary"])
        self.assertIn("[-1150, -950]", r["detail"])

    def test_step_limit_on_either_side_weakens_evidence(self):
        for side in (0, 1):
            pair = entries(delta=1200)
            pair[side].update(truncated=1, n_rollouts=79)
            pair[1]["paired_n"] = 79
            r = compare_rollouts(*pair, 80, complete=True)
            self.assertEqual(r["status"], "limited")
            self.assertIn("步数上限", r["summary"])

    def test_unknown_target_small_n_and_missing_or_zero_width(self):
        for n, target, width in ((80, None, 100), (20, 20, 100), (80, 80, None), (80, 80, 0)):
            with self.subTest(n=n, target=target, width=width):
                r = compare_rollouts(*entries(n, 2000, width), target, complete=True)
                self.assertEqual(r["status"], "limited")
                if not width:
                    self.assertNotIn("95%", r["detail"])

    def test_rejects_bad_counts_swapped_baseline_and_malformed_difference(self):
        a, b = entries()
        self.assertEqual(compare_rollouts(b, a, 80, complete=True)["status"], "unavailable")
        for fields in ({"paired_n": 81}, {"paired_n": -1}, {"n_rollouts": True},
                       {"paired_ev_diff": float("nan")}, {"paired_ev_diff": None}):
            r = compare_rollouts(a, {**b, **fields}, 80, complete=True)
            self.assertEqual(r["status"], "unavailable")
            self.assertIsNone(r["delta"])

    def test_engine_pairs_only_shared_worlds_before_rounding(self):
        from backend.analysis.intent_analyzer import _soft_winsorize, _summarize_rollout_stats

        self.assertEqual(_soft_winsorize(12000, False), 9200)
        self.assertEqual(_soft_winsorize(-16000, True), -13200)

        def stats(scores):
            return {
                "world_winsor_deltas": {k: _soft_winsorize(v, False) for k, v in scores.items()},
                "n": len(scores), "truncated": 0, "wins": 0, "deal_ins": 0,
                "riichis": 0, "calls": 0, "win_pts_list": [], "yaku_cnt": {},
            }

        # Shared differences 0, 1000, 2000 give 1000 ± round(1.96 × 1000 / sqrt(3)).
        summaries = _summarize_rollout_stats(
            [{"action_idx": 18}, {"action_idx": 0}],
            {18: stats({0: 12000, 1: 1000, 2: -3000, 3: 12000}),
             0: stats({0: 12000, 1: 2000, 2: -1000, 4: -12000})},
            {}, is_oya=False,
        )
        a, b = summaries[18], summaries[0]
        self.assertLess(b["robust_ev"] - a["robust_ev"], 0)
        r = compare_rollouts(a, b, 5, complete=True)
        self.assertEqual((r["n"], r["delta"], r["half_width"]), (3, 1000, 1132))
        self.assertEqual(r["status"], "limited")
