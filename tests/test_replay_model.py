"""Local temporary replay library only. No model weights or user data."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.replay import paipu_store as store
from backend.ai.satori_identity import MODEL_TAG


RAW = b'{"uuid":"synthetic-sample","rounds":[]}'


def review(points=80, pov=2):
    seats = []
    for i in range(4):
        moves = [dict(ev_idx=12, turn=4, actual_label="5s", best_label="8p",
                      actual_idx=22, actual_id=440, best_id=320, q_loss=1.25, relative_pt=-.07037)] if i == 2 else []
        seats.append(dict(seat=i, name=f"player{i}", rank=i+1, score=40000-10000*i,
                          overall_play=points+i, overall_luck=60-i, bad_moves=len(moves),
                          rounds=[dict(idx=3, label="东四局", bad_moves=moves)]))
    return dict(model_tag=MODEL_TAG, room="测试", pov_seat=pov, seats=seats)


class ArchiveSourceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.index = self.root / "index.json"
        paths = {key: self.root / value.name for key, value in store.SUBDIRS.items()}
        redirect = patch.multiple(store, REPLAYS_DIR=self.root, SUBDIRS=paths, INDEX_PATH=self.index,
                                  _legacy_migrated=True)
        redirect.start()
        self.addCleanup(redirect.stop)

    def mistake_fixture(self):
        report = review(pov=0)
        report["seats"][2]["rounds"].append(dict(idx=4, bad_moves=[dict(ev_idx=2)]))
        events = [dict(type="start_kyoku")] + [dict(type="tsumo")] * 12
        game = dict(source="majsoul", room="测试", wall_provenance="original",
                    is_hanchan=True, rounds=[dict(idx=i, events=events) for i in (3, 4)])
        return report, game

    def test_complete_set_marks_existing_archive_without_duplicate(self):
        from collections import OrderedDict
        from backend.api import server

        report, game = self.mistake_fixture()
        with (patch.object(server, "_import_jobs", OrderedDict()),
              patch.object(server, "_paipu_cache", OrderedDict()),
              patch.object(server, "load_paipu_bytes", return_value=game),
              patch.object(server, "get_puzzle_bank"), patch.object(server.SatoriModel, "get"),
              patch.object(server, "evaluate_all_seats", return_value=report)):
            result, archive = server._review_and_archive_paipu(RAW)
            entry_id = archive["id"]
            store.update_meta(entry_id, tags=["押引", "复习"])
            initial = set(self.root.rglob("*.json"))
            script = server.api_majsoul_import_job(server.MajsoulImportJobReq(
                model_tag=MODEL_TAG, paipu_id=result["paipu_id"], pov_seat=2,
                items=[dict(round_idx=4, ev_idx=2), dict(round_idx=3, ev_idx=12)]))
            library = server.api_paipu_open_majsoul(server.OpenSavedMajsoulReq(entry_id=entry_id, pov_seat=2))
            for job in (script, library):
                saved = server.api_save_mistake_set(job["job_id"])
                self.assertTrue(saved["deduplicated"])
                self.assertEqual(saved["archived_id"], entry_id)
                self.assertTrue(saved["archive_ok"])
                self.assertIsNone(saved["archive_error"])
                self.assertTrue(saved["entry"]["starred"])
                self.assertEqual(saved["entry"]["tags"], ["押引", "复习", "错题集"])
            self.assertEqual(store.list_entries(), [saved["entry"]])
            self.assertEqual(set(self.root.rglob("*.json")), initial)
            self.assertEqual(store.load_entry_bytes(entry_id)[1], RAW)

    def test_partial_or_different_positions_save_independently(self):
        from backend.api import server

        report, game = self.mistake_fixture()
        archive = store.archive_majsoul(RAW, report)
        first, second = dict(round_idx=3, ev_idx=12), dict(round_idx=4, ev_idx=2)
        job = dict(job_id="set", game=game, mode="mistakes", player_name="A", room="测试",
                   ms_uuid=archive["ms_uuid"], wall_mode="original", pov_seat=2, items=[first, second])
        with patch.object(server, "_import_jobs", {"set": job}):
            for items in ([first], [first, dict(round_idx=4, ev_idx=3)], [first, first]):
                job["items"] = items
                saved = server.api_save_mistake_set("set")
                self.assertFalse(saved["deduplicated"])
                self.assertEqual(saved["entry"]["category"], "mistake_set")
                self.assertEqual(saved["entry"]["mistake_count"], len(items))
            self.assertFalse(store.list_entries("majsoul")[0]["starred"])
            job["items"] = [first, second]
            job["pov_seat"] = 1
            self.assertFalse(server.api_save_mistake_set("set")["deduplicated"])
            job["pov_seat"] = 2
            self.assertTrue(server.api_save_mistake_set("set")["deduplicated"])

    def test_mistake_ledger_uses_selected_seat_and_only_selected_moves(self):
        from collections import OrderedDict
        from backend.api import server

        report = review(pov=0)
        report["seats"][2].update(match_rate=87.5, decisions=8, best_count=7, wins=2,
                                  deal_ins=1, overall_luck_tag="好调")
        report["seats"].reverse()
        original = store.archive_majsoul(RAW, report)
        items = [dict(round_idx=4, ev_idx=2, label="南1局"), dict(round_idx=4, ev_idx=1)]
        game = dict(source="majsoul", room="金之间·半庄", wall_provenance="original",
                    is_hanchan=True, rounds=[dict(idx=4, events=[dict(type="start_kyoku"),dict(type="tsumo")])])
        job = dict(job_id="queue", game=game, items=items, mode="mistakes", player_name="",
                   room=game["room"], wall_mode="original", pov_seat=2)
        with (patch.object(server, "_import_jobs", OrderedDict(queue=job)),
              patch.object(server, "evaluate_all_seats", side_effect=AssertionError)):
            for link in (dict(archived_id=original["id"]), dict(ms_uuid=original["ms_uuid"]),
                         dict(review_seats=store.review_seats(report))):
                server._import_jobs["queue"] = dict(job, **link)
                row = server.api_save_mistake_set("queue")["entry"]
                self.assertEqual((row["pov_name"], row["rank"], row["score"]), ("player2", 3, 20000))
                self.assertEqual((row["overall_play"], row["match_rate"], row["overall_luck"]), (82, 87.5, 58))
                self.assertEqual([s["bads"] for s in row["seats"]], [[], [], items, []])
                self.assertEqual(row["bad_count"], len(items))
                meta, payload = store.load_entry_payload(row["id"])
                for key in ("seats", "pov_name", "pov_seat", "room", "is_hanchan", "bad_count", *store._LEDGER_FIELDS):
                    self.assertEqual(meta[key], payload[key])
            store.delete_entry(original["id"])
            imported, = store.import_bundle(store.export_bundle([row["id"]]))
            self.assertEqual(imported["seats"], row["seats"])
            reopened = server.api_open_mistake_set(imported["id"])
            saved = server.api_save_mistake_set(reopened["job_id"])["entry"]
            self.assertEqual(saved["overall_luck_tag"], "好调")
            self.assertEqual((saved["decisions"],saved["best_count"],saved["wins"],saved["deal_ins"]), (8,7,2,1))
            game.update(players=list("ABCD"),final_scores=[29000,29000,30000,12000])
            server._import_jobs["queue"] = job
            fallback = server.api_save_mistake_set("queue")["entry"]
            self.assertEqual([s["rank"] for s in fallback["seats"]], [2,3,1,4])
            self.assertEqual((fallback["pov_name"], fallback["score"]), ("C",30000))
            self.assertIsNone(fallback["overall_play"])

    def test_script_job_keeps_review_metrics_after_archive_removal(self):
        from collections import OrderedDict
        from backend.api import server

        game = dict(source="majsoul", room="玉之间", wall_provenance="original",
                    is_hanchan=True, rounds=[dict(idx=0, events=[dict(type="start_kyoku")])])
        with (patch.object(server, "_import_jobs", OrderedDict()),
              patch.object(server, "_paipu_cache", OrderedDict()),
              patch.object(server, "load_paipu_bytes", return_value=game),
              patch.object(server, "get_puzzle_bank"), patch.object(server.SatoriModel, "get"),
              patch.object(server, "evaluate_all_seats", return_value=review()) as evaluate):
            result, archive = server._review_and_archive_paipu(RAW)
            store.delete_entry(archive["id"])
            created = server.api_majsoul_import_job(server.MajsoulImportJobReq(
                model_tag=MODEL_TAG, paipu_id=result["paipu_id"], pov_seat=1,
                items=[dict(round_idx=0, ev_idx=1)]))
            entry = server.api_save_mistake_set(created["job_id"])["entry"]
            self.assertEqual((entry["pov_name"], entry["overall_play"]), ("player1", 81))
            evaluate.assert_called_once()

    def test_mistake_set_survives_restart_and_bundle_without_review(self):
        from collections import OrderedDict
        from backend.api import server

        events = [{"type":"start_kyoku"}, {"type":"tsumo"}, {"type":"dahai"}]
        game = dict(source="tenhou", room="特上·半庄", wall_provenance="reconstructed",
                    is_hanchan=True, rounds=[dict(idx=i, events=events) for i in (4, 7)])
        items = [dict(round_idx=i, ev_idx=2, actual_id=i+10) for i in (7, 4)]
        job = dict(job_id="old", game=game, items=items, mode="mistakes", player_name="A",
                   room=game["room"], wall_mode="random", pov_seat=2)
        with (patch.object(server, "_import_jobs", OrderedDict(old=job)),
              patch.object(server, "_paipu_cache", OrderedDict()),
              patch.object(server, "_review_and_archive_paipu", side_effect=AssertionError),
              patch.object(server, "get_puzzle_bank") as bank,
              patch.object(server, "pause_prefetch"),
              patch.object(server, "build_majsoul_replay_spec") as spec):
            saved = server.api_save_mistake_set("old")
            self.assertFalse(saved["deduplicated"])
            entry = saved["entry"]
            self.assertEqual(entry["category"], "mistake_set")
            self.assertIsNone(entry["rank"])
            self.assertIsNone(entry["score"])
            self.assertEqual(entry["title"], "特上·半庄 · 错题集")
            self.assertEqual((entry["mistake_count"], entry["subtitle"]), (2, "2道错题"))
            self.assertEqual(store.list_entries("mistake_set")[0]["id"], entry["id"])
            self.assertNotIn("rounds", entry)
            store.update_meta(entry["id"], True, ["复习"])
            bundle = store.export_bundle()
            payload = bundle["entries"][0]["payload"]
            self.assertNotIn("job_id", payload)
            self.assertEqual(payload["rounds"], game["rounds"])
            self.assertTrue(store.delete_entry(entry["id"]))
            self.assertFalse((self.root / entry["rel_path"]).exists())
            server._import_jobs.clear()
            restored, = store.import_bundle(bundle)
            self.assertTrue(restored["starred"])
            self.assertEqual(restored["tags"], ["复习"])
            public = server.api_open_mistake_set(restored["id"])
            self.assertNotEqual(public["job_id"], "old")
            self.assertEqual(public, server.api_get_majsoul_import_job(public["job_id"]))
            self.assertEqual(public["items"], items)
            self.assertNotIn("rounds", public)
            bank.assert_not_called()
            spec.return_value = dict(seed=1, game_mode="4p-red-half", pov_seat=2, steps=[],
                                     init_state={}, meta=game)
            bank.return_value.build_puzzle_from_replay.return_value = {}
            req = server.MajsoulLoadTurnReq(job_id=public["job_id"], item_index=1)
            result = server.api_majsoul_load_turn(req)
            spec.assert_called_once_with(game, round_idx=4, ev_idx=2, pov_seat=2, wall_mode="random")
            self.assertEqual(result["majsoul_meta"]["item_index"], 1)
            self.assertEqual(result["majsoul_meta"]["actual_id"], 14)
            with (patch.object(server, "GameSession") as session,
                  patch.object(server, "_resume", return_value={}),
                  patch.object(server, "_replace_session", side_effect=lambda _, state, req: state)):
                req.target_mode = "play"
                req.item_index = 0
                play = server.api_majsoul_load_turn(req)
                self.assertEqual(play["majsoul_meta"]["item_index"], 0)
                self.assertEqual(spec.call_args.kwargs["round_idx"], 7)
                self.assertEqual(session.call_args.kwargs["human_seat"], 2)
            payload["items"][0]["ev_idx"] = 999
            with self.assertRaises(ValueError):
                store.import_bundle(bundle)
            self.assertEqual(len(store.list_entries()), 1)

    def test_metadata_limits_and_partial_updates(self):
        self.assertIsNone(store.update_meta("missing", starred=True))
        self.assertEqual(store._normalize_tags(None), [])
        row = store.save_dojo_snapshot({"model": MODEL_TAG}, "puzzle")
        self.assertEqual((row["starred"], row["tags"]), (False, []))
        store.update_meta(row["id"], starred=True)
        raw = [" # 押引 ", "", "##", None, "押引", "好" * 7] + list("abcdef")
        updated = store.update_meta(row["id"], tags=raw)
        self.assertTrue(updated["starred"])
        self.assertEqual(updated["tags"], ["押引", "好" * 5])
        self.assertEqual(store.list_entries(), [updated])
        cleared = store.update_meta(row["id"], False, [])
        self.assertEqual(cleared, row)

    def test_manage_tag_rename_merge_and_remove_preserves_files(self):
        game = store.archive_majsoul(RAW, review())
        puzzle = store.save_dojo_snapshot({"model": MODEL_TAG}, "puzzle")
        other = store.save_dojo_snapshot({"model": MODEL_TAG}, "play")
        store.update_meta(game["id"], True, ["押引", "立直"])
        store.update_meta(puzzle["id"], tags=["鸣牌", "押引"])
        before = {e["id"]: store.load_entry_bytes(e["id"])[1] for e in store.list_entries()}
        with patch.object(store, "_save_index_unlocked", wraps=store._save_index_unlocked) as save:
            self.assertEqual(store.manage_tag(" #押引 ", " ##防守 "),
                             dict(updated=2, old_tag="押引", new_tag="防守"))
            save.assert_called_once()
        self.assertEqual(store.list_entries("majsoul")[0]["tags"], ["防守", "立直"])
        self.assertEqual(store.manage_tag("防守", "#立直")["updated"], 2)
        self.assertEqual(store.list_entries("majsoul")[0]["tags"], ["立直"])
        self.assertEqual(store.list_entries("puzzle")[0]["tags"], ["鸣牌", "立直"])
        self.assertEqual(store.manage_tag("#立直"), dict(updated=2, old_tag="立直", new_tag=None))
        self.assertEqual(store.list_entries("play"), [other])
        self.assertTrue(store.list_entries("majsoul")[0]["starred"])
        self.assertEqual([e["tags"] for e in store.list_entries()], [[], ["鸣牌"], []])
        self.assertEqual(before, {e["id"]: store.load_entry_bytes(e["id"])[1] for e in store.list_entries()})

    def test_manage_tag_limits_noops_and_interrupted_write(self):
        row = store.save_dojo_snapshot({"model": MODEL_TAG}, "play")
        store.update_meta(row["id"], tags=list("abcdefgh"))
        before = self.index.read_bytes()
        with patch.object(store.os, "replace", side_effect=OSError("busy")):
            self.assertEqual(store.manage_tag(" ## ", "x"), dict(updated=0, old_tag="", new_tag=None))
            self.assertEqual(store.manage_tag("a", "#a")["updated"], 0)
            self.assertEqual(store.manage_tag("missing")["updated"], 0)
            with self.assertRaises(OSError):
                store.manage_tag("a", "b")
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(store.manage_tag("a", "长" * 8)["new_tag"], "长" * 5)
        self.assertEqual(store.manage_tag("长" * 6)["updated"], 0)
        self.assertEqual(store.list_entries()[0]["tags"], ["长" * 5, "b"])
        self.assertEqual(store.manage_tag("b", " # ")["new_tag"], None)
        self.assertEqual(len(store.list_entries()[0]["tags"]), 1)

    def test_metadata_survives_rearchive_and_review(self):
        row = store.archive_majsoul(RAW, review())
        store.update_meta(row["id"], True, ["押引"])
        old = store.archive_majsoul(RAW, dict(review(), model_tag="old"))
        self.assertEqual(row["id"], old["id"])
        visible, = store.list_entries()
        refreshed = store.refresh_review(row["id"], RAW, review())
        for item in (old, visible, refreshed, store.list_entries()[0]):
            self.assertEqual((item["starred"], item["tags"]), (True, ["押引"]))

    def test_bundle_metadata_round_trip_and_legacy_defaults(self):
        def archive(raw, source, pov_override):
            return None, store.archive_majsoul(raw, review(pov=pov_override), source=source)

        rows = [store.archive_majsoul(RAW, review()),
                store.save_dojo_snapshot({"model": MODEL_TAG}, "play")]
        for row in rows:
            store.update_meta(row["id"], True, ["立直"])
        bundle = store.export_bundle()
        for row in rows:
            store.delete_entry(row["id"])
        store.import_bundle(json.loads(json.dumps(bundle)), archive)
        self.assertEqual(store.export_bundle(), bundle)
        for item in bundle["entries"]:
            del item["starred"], item["tags"]
        snapshot, game = store.import_bundle(bundle, archive)
        self.assertEqual((snapshot["starred"], snapshot["tags"]), (False, []))
        self.assertEqual((game["starred"], game["tags"]), (True, ["立直"]))

    def test_xml_bundle_subset_and_metadata(self):
        raw = b"<mjloggm/>"
        game = store.archive_majsoul(raw, review())
        store.update_meta(game["id"], True, ["天凤"])
        store.save_dojo_snapshot({"model": MODEL_TAG}, "puzzle")
        bundle = store.export_bundle([game["id"]])
        store.delete_entry(game["id"])

        def archive(data, source, pov_override):
            self.assertEqual((data, source, pov_override), (raw, "tenhou", 2))
            return None, store.archive_majsoul(data, review(), source=source)

        imported, = store.import_bundle(bundle, archive)
        self.assertEqual((imported["starred"], imported["tags"]), (True, ["天凤"]))
        self.assertEqual(store.load_entry_bytes(imported["id"])[1], raw)

    def test_new_sources_and_bad_moves_round_trip(self):
        entry = store.archive_majsoul(RAW, review())
        self.assertEqual(entry["model_tag"], MODEL_TAG)
        self.assertEqual((entry["overall_play"], entry["bad_count"]), (82, 1))
        self.assertEqual(entry["seats"][2]["bads"][0]["actual_id"], 440)
        self.assertEqual(entry["seats"][2]["bads"][0]["best"], "8p")
        self.assertEqual(entry["seats"][2]["bads"][0]["relative_pt"], -.07037)
        self.assertEqual(entry["seats"][2]["bads"][0]["model_tag"], MODEL_TAG)
        self.assertEqual(store.list_entries("majsoul"), [entry])
        for category in ("puzzle", "play"):
            saved = store.save_dojo_snapshot(dict(model=MODEL_TAG), category)
            self.assertEqual(saved["model_tag"], MODEL_TAG)
            self.assertEqual(store.list_entries(category), [saved])

    def test_pov_metrics_and_legacy_luck_fallback(self):
        data = review()
        stats = dict(match_rate=87.5, decisions=8, best_count=7, wins=2, deal_ins=0,
                     overall_luck=58, overall_luck_tag="好调")
        data["seats"][2].update(stats)
        entry = store.archive_majsoul(RAW, data)
        for key, value in stats.items():
            self.assertEqual(entry[key], value)
            self.assertEqual(entry["seats"][2][key], value)
        legacy = {k: v for k, v in entry.items() if k not in stats}
        visible = store._visible_entry(legacy)
        self.assertIsNone(visible["match_rate"])
        self.assertEqual((visible["overall_luck"], visible["overall_luck_tag"]), (58, "好调"))
        self.assertNotIn("overall_luck", legacy)

    def test_old_scores_hidden_without_altering_snapshot_or_index(self):
        review_entry = store.archive_majsoul(RAW, review())
        snapshot = store.save_dojo_snapshot(dict(model="outdated", stage="old score"), "puzzle")
        records = json.loads(self.index.read_bytes())
        records[1].pop("model_tag")
        self.index.write_text(json.dumps(records), encoding="utf-8")
        before = self.index.read_bytes()
        old_puzzle, old_review = store.list_entries()
        self.assertEqual(old_review["id"], review_entry["id"])
        self.assertEqual(old_review["score"], 20000)
        self.assertEqual(old_review["rank"], 3)
        self.assertEqual(old_puzzle["id"], snapshot["id"])
        self.assertNotIn("subtitle", old_puzzle)
        self.assertTrue(old_review["read_only"])
        self.assertIsNone(old_review["model_tag"])
        for field in ("overall_play", "bad_count", "seats", "filename", "rel_path"):
            self.assertNotIn(field, old_review)
        self.assertEqual(store.list_entries("majsoul"), [old_review])
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(store.load_entry_bytes(review_entry["id"])[1], RAW)

    def test_rescore_in_place_preserves_pov_and_seat_metadata(self):
        old = store.archive_majsoul(RAW, dict(review(40), model_tag="outdated"), source="dojo")
        path = self.root / old["rel_path"]
        detail = path.stat()
        snapshot = store.save_dojo_snapshot(dict(model=MODEL_TAG), "play")
        # A fresh evaluator can have a different default POV and seat order.
        new = review(90, pov=0)
        new["seats"][2].update(name="different", rank=4, score=0, rounds=[], bad_moves=0)
        new["seats"][2].update(overall_luck=50, luck_version=2, luck_summary=["里宝×2", "一发"])
        stats = dict(match_rate=75, decisions=4, best_count=3, wins=0, deal_ins=1,
                     overall_luck=50, overall_luck_tag="平")
        new["seats"][2].update(stats)
        new["seats"].reverse()
        result = store.refresh_review(old["id"], RAW, new)
        self.assertEqual(store.list_entries(), [snapshot, result])
        self.assertEqual((result["model_tag"], result["overall_play"], result["bad_count"]),
                         (MODEL_TAG, 92, 0))
        self.assertEqual(result["seats"][2]["bads"], [])
        seat = result["seats"][2]
        self.assertEqual((seat["overall_luck"], seat["luck_version"], seat["luck_summary"]), (50, 2, ["里宝×2"]))
        for key, value in stats.items():
            self.assertEqual(result[key], value)
            self.assertEqual(seat[key], value)
        for key in old.keys() - stats.keys() - {"overall_play", "bad_count", "model_tag", "seats"}:
            self.assertEqual(result[key], old[key])
        for before, after in zip(old["seats"], result["seats"]):
            self.assertEqual(after["overall_play"], 90 + before["seat"])
            for key in ("seat", "name", "rank", "score"):
                self.assertEqual(before[key], after[key])
        self.assertEqual(store.load_entry_bytes(old["id"]), (result, RAW))
        self.assertEqual(path.stat().st_mtime_ns, detail.st_mtime_ns)

    def test_overlapping_reimport_does_not_take_stale_results(self):
        old = store.archive_majsoul(RAW, review())
        changed = RAW.replace(b"[]", b"[1]")
        new = store.archive_majsoul(changed, review(85))
        self.assertEqual(new["id"], old["id"])
        before = self.index.read_bytes()
        with self.assertRaisesRegex(ValueError, "牌谱已变更"):
            store.refresh_review(old["id"], RAW, review(45))
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(store.load_entry_bytes(new["id"]), (new, changed))

    def test_invalid_source_partial_results_and_wrong_target_do_not_write(self):
        entry = store.archive_majsoul(RAW, review())
        snapshot = store.save_dojo_snapshot(dict(model=MODEL_TAG), "play")
        before = self.index.read_bytes()
        for invalid in (dict(review(), model_tag=None), dict(review(), seats=review()["seats"][:3])):
            with self.assertRaises(ValueError):
                store.refresh_review(entry["id"], RAW, invalid)
        with self.assertRaises(ValueError):
            store.refresh_review(snapshot["id"], RAW, review())
        with self.assertRaises(FileNotFoundError):
            store.refresh_review("unknown", RAW, review())
        self.assertEqual(self.index.read_bytes(), before)

    def test_interrupted_index_replace_leaves_original_intact(self):
        entry = store.archive_majsoul(RAW, review())
        before = self.index.read_bytes()
        with patch.object(store.os, "replace", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                store.update_meta(entry["id"], True, ["押引"])
            self.assertEqual(self.index.read_bytes(), before)
            with self.assertRaises(OSError):
                store.refresh_review(entry["id"], RAW, review(40))
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(store.load_entry_bytes(entry["id"]), (entry, RAW))
