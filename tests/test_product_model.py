"""Exercise the shipped model across the public menu, live game and saved review."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from backend.replay import paipu_store as store
from backend.api import server
from backend.engine.board_utils import find_legal_idx
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.ai.satori_engine import MODEL_TAG, SatoriModel, V4PlayerState, match_idx_to_legal
from backend.ai.satori_network import COMPONENTS, OUTCOME_COMPONENTS, Satori2Network, SatoriV21Head
from tests.lesson_fixtures import LESSONS, example


class ScoreContract(unittest.TestCase):
    def test_never_load_unverified_weights(self):
        with tempfile.TemporaryDirectory() as root, patch("torch.load") as loader:
            path = Path(root)/"bad.pt"
            with self.assertRaises(FileNotFoundError):
                SatoriModel(path)
            path.write_bytes(b"wrong version")
            with self.assertRaisesRegex(ValueError, "校验"):
                SatoriModel(path)
            loader.assert_not_called()

    def test_policy_is_independent_of_explanations(self):
        with torch.random.fork_rng(devices=[]), torch.no_grad():
            torch.manual_seed(43)
            head = SatoriV21Head().eval()
            head.policy_head.weight.normal_(std=.01)
            x = torch.randn(3, 1024)
            spatial = torch.randn(3, 192, 34)
            mask = torch.zeros((3, 46), dtype=torch.bool)
            mask[0, [4, 34, 22, 37]] = True
            mask[1, [41, 45]] = True
            mask[2, [13, 43]] = True
            out = head(x, spatial, mask)
            raw = head.policy_head(x)
            for i, m in enumerate(mask):
                torch.testing.assert_close(out.q[i, m], raw[i, m] - raw[i, m].mean())
            self.assertEqual(COMPONENTS, ("speed", "shape", "value", "risk", "residual"))
            self.assertEqual(out.attr.shape, (3, 46, 5))
            self.assertEqual(out.outcomes.shape, (3, 46, 4))
            self.assertFalse(out.q[~mask].any())
            self.assertFalse(out.attr[:, 37:, :4].any())
            self.assertFalse(out.outcomes[:, 37:, 1].any())
            torch.testing.assert_close(out.attr[:, :37].sum(-1), out.q[:, :37])
            head.attr_head[-1].weight.normal_(std=1.)
            torch.testing.assert_close(head(x, spatial, mask).q, out.q)

    def test_fast_path_skips_explanation_heads(self):
        with torch.inference_mode():
            net = Satori2Network().eval()
            obs = torch.zeros(2, 1012, 34)
            mask = torch.ones(2, 46, dtype=torch.bool)
            net.head.policy_head.bias[7] = 1.
            full, _ = net(obs, mask)
            with patch.object(net.head, "forward", side_effect=AssertionError):
                fast = net.policy_scores(obs, mask)
            torch.testing.assert_close(fast, full.q)
            self.assertEqual(fast.argmax(-1).tolist(), [7, 7])


@unittest.skipUnless(os.getenv("DOJO_MODEL_TEST"), "requires the local Satori 2.0 checkpoint")
class SatoriIntegration(unittest.TestCase):
    def test_same_winner_across_examples_single_batch_and_review(self):
        model = SatoriModel.get()
        self.assertIs(PuzzleBank().model, model)
        items, expected = [], []
        for name in LESSONS:
            events,seat,choices = example(name)
            state = V4PlayerState(seat,quick_eval=False)
            state.update_events(list(map(json.dumps,events)),encode_last=True)
            items.append((state,seat,"konten"))
            expected.append(choices[0]["action_idx"])
            result = model.evaluate_state(state,seat)
            self.assertEqual(result["greedy_idx"],expected[-1])
            for c in result["candidates"]:
                self.assertTrue(all(k in c for k in OUTCOME_COMPONENTS))
                self.assertEqual(c["attribution_available"], c["idx"] < 37)
                if c["idx"] >= 37:
                    self.assertNotIn("components", c)
                    continue
                self.assertTrue(0 <= c["p_deal_in_now"] <= 1)
                self.assertEqual(tuple(c["components"]),COMPONENTS)
                self.assertLess(abs(sum(c["components"].values())-c["q"]),.00051)
        self.assertEqual([i for i,kan in model.evaluate_batch_indices(items)],expected)
        batch = model.evaluate_batch(items)
        self.assertEqual([r["candidates"][0]["idx"] for r in batch], expected)
        for r in batch:
            for c in r["candidates"]:
                self.assertNotIn("components", c)
                self.assertNotIn("p_deal_in_now", c)
        obs = np.stack([s.cached_obs for s,_,_ in items])
        mask = np.stack([s.cached_mask for s,_,_ in items])
        q = model.forward_obs_batch(obs,mask).numpy()
        self.assertEqual(q.argmax(1).tolist(),expected)
        self.assertTrue(np.isneginf(q[~mask]).all())
        mask[0] = False
        with self.assertRaises(ValueError):
            model.forward_obs_batch(obs,mask)

    def test_half_game_then_four_seat_review_and_refresh(self):
        # Use real session transitions but never open the user's replay library.
        session = server.GameSession(seed=430401,human_seat=0,difficulties=["konten"]*3)
        self.assertIs(session.model,server.get_puzzle_bank().model)
        for _ in range(5000):
            if session.env.done():
                break
            if session.pending_round_summary:
                session.continue_next_round()
            elif session._needs_bot_step():
                session.step_one_bot()
            else:
                obs = session.obs_map[0]
                legal = obs.legal_actions()
                idx = 0
                if len(legal)>1:
                    result = session.model.evaluate_state(session.states[0],0)
                    choice = match_idx_to_legal(legal,result["chosen_idx"],result["kan_tile_idx"])
                    idx = find_legal_idx(obs,choice)
                session.apply_human_action(idx)
        self.assertTrue(session.env.done())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = {key:root/path.name for key,path in store.SUBDIRS.items()}
            with (patch.multiple(store,REPLAYS_DIR=root,INDEX_PATH=root/"index.json",SUBDIRS=sub),
                  patch.object(server,"_session",session),patch.object(server,"_paipu_cache",{})):
                report = server.api_review_current_play()
                self.assertEqual(report["model_tag"],MODEL_TAG)
                self.assertEqual(sorted(s["rank"] for s in report["seats"]),[1,2,3,4])
                self.assertTrue(all(s["decisions"]>0 for s in report["seats"]))
                key = report["archived_id"]
                entry,raw = store.load_entry_bytes(key)
                entry.pop("model_tag")
                store._save_index_unlocked([entry])
                self.assertNotIn("overall_play",server.api_paipu_list()["entries"][0])
                refreshed = server.api_review_saved(key)["entry"]
                self.assertEqual(refreshed["model_tag"],MODEL_TAG)
                self.assertEqual(refreshed["seats"],entry["seats"])
                self.assertEqual(store.load_entry_bytes(key)[1],raw)
