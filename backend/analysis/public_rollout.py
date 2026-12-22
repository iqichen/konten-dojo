"""Paired decision-time rollouts. This module never accepts a source simulator or wall."""
from random import Random

import numpy as np

from backend.engine.seat_history import public_history
from backend.analysis.intent_analyzer import analyze_puzzle_options, paired_summary
from backend.ai.satori_engine import encode_decision, SatoriModel, TILE_NAMES_37, TILE_CN, mjai_to_deaka
from backend.ai.satori_engine import V4PlayerState, json
from backend.analysis.public_worlds import PublicPosition
from backend.analysis.rollout_evidence import compare_rollouts


def _evidence_sites(events, seat):
    """At most two observed non-tsumogiri discards per opponent, before hand lock."""
    chosen = []
    for actor in range(4):
        if actor == seat:
            continue
        eligible = []
        for i, event in enumerate(events):
            if event.get("actor") != actor:
                continue
            if event["type"] == "reach_accepted":
                break
            # An intervening dora event can reset V4's last action mask.
            if (event["type"] == "dahai" and not event.get("tsumogiri")
                    and events[i-1]["type"] in ("tsumo","chi","pon","reach")):
                eligible.append((i, actor, TILE_NAMES_37.index(event["pai"])))
        chosen.extend(eligible[-2:])
    return chosen


def _plausibility(model, histories, sites):
    """A bounded heuristic for synthetic deals, not a likelihood or a calibrated posterior."""
    if not sites:
        return np.zeros(len(histories))
    by_actor: dict[int, list[tuple[int, int, int]]] = {}
    for site_pos, (idx, actor, action) in enumerate(sites):
        by_actor.setdefault(actor, []).append((site_pos, idx, action))
    for actor_sites in by_actor.values():
        actor_sites.sort(key=lambda item: item[1])

    def _encode_world(h):
        world_rows = [None] * len(sites)
        for actor, actor_sites in by_actor.items():
            max_idx = actor_sites[-1][1]
            masked = public_history(h[:max_idx], actor)
            state = V4PlayerState(actor, quick_eval=False)
            cursor = 0
            for site_pos, idx, action in actor_sites:
                state.update_events([json.dumps(e) for e in masked[cursor:idx]], encode_last=True)
                obs, mask = state.cached_obs, state.cached_mask
                if obs is None or mask is None or not mask[action]:
                    raise ValueError("历史手切无法从该家视角复核")
                world_rows[site_pos] = (obs.copy(), mask.copy())
                cursor = idx
        return world_rows

    if len(histories) > 1 and getattr(model, "_encode_pool", None) is not None:
        rows = list(model._encode_pool.map(_encode_world, histories))
    else:
        rows = [_encode_world(h) for h in histories]
    inputs = [row for world in rows for row in world]
    indices = [action for _, _, action in sites] * len(histories)
    obs, mask = map(np.stack, zip(*inputs))
    q = model.forward_obs_batch(obs,mask).numpy()
    if not np.isfinite(q[mask]).all():
        raise ValueError("对手动作评分无效")
    regret = np.where(mask,q,-np.inf).max(axis=1) - q[np.arange(len(q)),indices]
    return np.clip(regret,0,4).reshape(len(histories),len(sites)).mean(axis=1)


def sample_worlds(position, n, seed, model, *, condition=True, cancelled=None, start_idx=0, chunk_size=16):
    """Independently propose candidate worlds per pair and sample one with a soft policy tilt."""
    sites = _evidence_sites(position.events,position.seat) if condition else []
    width = (3 if getattr(position, "open_threats", None) else 2) if sites else 1
    attempts, worlds = 0, []
    for start in range(start_idx,n,chunk_size):
        if cancelled and cancelled():
            raise InterruptedError
        stop = min(n,start+chunk_size)
        seeds = [(seed + i*10007 + j*97) for i in range(start,stop) for j in range(width)]
        proposals = list(model._encode_pool.map(position.sample,seeds))
        attempts += sum(a for _,_,a in proposals)
        gaps = _plausibility(model,[h for _,h,_ in proposals],sites)
        for k, idx in enumerate(range(start,stop)):
            offset = k*width
            if width > 1:
                # Temperature 1, clipped mean loss. All proposals retain support.
                weights = np.exp(-gaps[offset:offset+width])
                offset += Random(seed+idx*10007+673).choices(range(width),weights=weights,k=1)[0]
            env,h,_ = proposals[offset]
            worlds.append((env,h))
    return worlds, dict(attempts=attempts, accepted=(n-start_idx)*width, selected=n-start_idx, sites=len(sites))


def _legal_pair(position, first, other):
    actions = []
    for idx, opt in enumerate((first,other)):
        kind, tile = opt.get("mjai_type"), opt.get("pai")
        if kind not in ("reach","dahai") or tile not in position.board["human_hand"]:
            raise ValueError("公开信息模拟仅支持两种合法切牌或立直切牌")
        actions.append(dict(mjai_type=kind,pai=tile,action_idx=idx))
    if actions[0]["pai"] == actions[1]["pai"] and actions[0]["mjai_type"] == actions[1]["mjai_type"]:
        raise ValueError("需要不同的动作")
    rows = encode_decision(position.events, position.seat, reach=any(o["mjai_type"] == "reach" for o in actions))
    if not rows or any(not rows[int(o["mjai_type"]=="reach")][1][TILE_NAMES_37.index(o["pai"])]
                       for o in actions):
        raise ValueError("动作与当前决策时点不一致")
    return actions


def _continuation(replies, cut, alternative):
    """Aggregate only observable choices. No simulated hand or draw is exported."""
    if any(o["mjai_type"] not in ("dahai", "reach") for o in (cut, alternative)):
        return None
    kept = alternative["pai"]
    if cut["mjai_type"] == "reach" or mjai_to_deaka(cut["pai"]) == mjai_to_deaka(kept):
        return None
    rows = [row for row in replies.values() if row is not None]
    hand_cuts = [seen for tile, drawn, seen in rows if tile == kept and drawn is False]
    return dict(cut=TILE_CN[cut["pai"]], kept=TILE_CN[kept], next_n=len(rows),
                played=len(hand_cuts), after_pass=sum(mjai_to_deaka(kept) in seen for seen in hand_cuts))


class PublicRun:
    """Keep the sampled starts and first outcomes private until the pick arrives."""

    def __init__(self, events, seat, n, model, seed=51423, condition=True, base_run=None):
        self.position = PublicPosition.from_events(events, seat)
        self.n, self.model, self.seed = n, model, seed
        self.condition = condition
        self.worlds = None
        self.stats = {}
        self.raw_stats = {}
        self.diagnostics = None
        self._base_n = 0
        self._base_raw_stats = None
        self._base_diagnostics = None
        self.completed = 0
        self.other = None
        if (base_run is not None and base_run.n < n and base_run.seed == seed
                and base_run.condition == condition and base_run.diagnostics and base_run.raw_stats):
            self._base_n = self.completed = base_run.n
            self._base_raw_stats = dict(base_run.raw_stats)
            self._base_diagnostics = dict(base_run.diagnostics)

    def _progress(self, completed):
        self.completed = completed

    def _analyze(self, missing, cancelled, *, worlds=None, offset=0, expected_n=None, seed_stats=None, progress=None):
        raw_out = {}
        target_n = self.n if expected_n is None else expected_n
        stats = analyze_puzzle_options(
            self.position.seat, self.position.board, missing,
            public_worlds=self.worlds if worlds is None else worlds,
            policy_seed=self.seed + 92821, on_progress=progress,
            world_offset=offset, seed_raw_stats=seed_stats, raw_stats_out=raw_out,
            cancel_check=cancelled, model=self.model)
        if stats is None or (cancelled and cancelled()):
            raise InterruptedError
        for item in missing:
            idx = item["action_idx"]
            if idx not in stats or stats[idx]["truncated"] or set(stats[idx]["world_points"]) != set(range(target_n)):
                raise ValueError("部分公开局面未能完整结束")
        self.stats.update(stats)
        self.raw_stats.update(raw_out)

    def prewarm_option(self, option, cancelled):
        if self.worlds is None or option["action_idx"] in self.stats or (cancelled and cancelled()):
            return False
        try:
            self._analyze([option], cancelled)
        except InterruptedError:
            return False
        return True

    def compute(self, first, other, cancelled):
        position = self.position
        options = [first, other] if other else [first]
        missing = [o for o in options if o["action_idx"] not in self.stats]
        offset, seed_stats = 0, None
        if (self.worlds is None and self._base_n and other and self._base_raw_stats
                and all(o["action_idx"] in self._base_raw_stats for o in options)):
            offset = self._base_n
            seed_stats = {o["action_idx"]: self._base_raw_stats[o["action_idx"]] for o in options}
        self.completed = offset if missing else self.n
        self.other = other
        if self.n == 500 and self.worlds is None and missing:
            diagnostics = dict(self._base_diagnostics) if offset else None
            running_raw = seed_stats
            for batch_start in range(offset, self.n, 20):
                batch_stop = min(self.n, batch_start + 20)
                batch_worlds, batch_diag = sample_worlds(
                    position, batch_stop, self.seed, self.model, condition=self.condition,
                    cancelled=cancelled, start_idx=batch_start, chunk_size=20)
                if diagnostics is None:
                    diagnostics = dict(batch_diag)
                else:
                    for key in ("attempts", "accepted", "selected"):
                        diagnostics[key] += batch_diag[key]
                self._analyze(missing, cancelled, worlds=batch_worlds, offset=batch_start,
                              expected_n=batch_stop, seed_stats=running_raw, progress=self._progress)
                running_raw = {o["action_idx"]: self.raw_stats[o["action_idx"]] for o in missing}
            self.diagnostics = diagnostics
        else:
            if self.worlds is None:
                self.worlds, self.diagnostics = sample_worlds(
                    position, self.n, self.seed, self.model, condition=self.condition,
                    cancelled=cancelled, start_idx=offset)
                if offset:
                    for key in ("attempts", "accepted", "selected"):
                        self.diagnostics[key] += self._base_diagnostics[key]
            if missing:
                self._analyze(missing, cancelled, offset=offset, seed_stats=seed_stats, progress=self._progress)
        rows = [self.stats[o["action_idx"]] for o in options]
        report = None
        if other:
            a, b = rows
            deltas = [b["world_points"][i] - a["world_points"][i] for i in range(self.n)]
            b.update(paired_summary(deltas))
            report = _report(position, options, rows, self.diagnostics, deltas, self.seed, self.model)
        data = {str(row["action_idx"]): {k: v for k, v in row.items()
                if k not in ("world_points", "outcomes", "replies")} for row in rows}
        if other:
            data[str(other["action_idx"])]["comparison"] = report["comparison"]
        if self.n == 500:
            self.worlds = None
            self.stats.clear()
            self.raw_stats.clear()
            self._base_raw_stats = None
        return dict(data=data, report=report, n=self.n)


def public_rollout(events, seat, first, other, *, n=80, seed=51423, condition=True, cancelled=None,
                   model=None):
    run = PublicRun(events, seat, n, model or SatoriModel.get(), seed, condition)
    options = _legal_pair(run.position, first, other)
    return run.compute(*options, cancelled)["report"]


def _report(position, options, stats, diagnostics, deltas, seed, model):
    n = len(deltas)
    fields = (
        "win_rate", "deal_in_rate", "robust_ev", "n_rollouts", "riichi_rate", "call_rate",
        "wins", "deal_ins", "avg_deal_in_pts", "instant_deal_in_rate", "later_deal_in_rate",
        "tsumo_loss_rate", "other_ron_rate", "draw_rate", "tenpai_rate", "draw_tenpai_rate",
        "rank_up_rate", "rank_down_rate", "route_yaku_n", "route_yaku",
        "paired_baseline_better_pct", "paired_tie_pct", "paired_selected_better_pct",
    )
    sides = []
    for i, entry in enumerate(stats):
        outcomes = entry["outcomes"]
        if set(outcomes) != set(range(n)):
            raise ValueError("合成局面编号未对齐")
        side = {k: sum(row[k] for row in outcomes.values()) for k in outcomes[0]}
        side["continuation"] = _continuation(entry["replies"], options[i], options[1-i])
        side.update({k: entry[k] for k in fields if k in entry})
        sides.append(side)
    diagnostics["blocks"] = [int(round(float(np.mean(chunk)))) for chunk in np.array_split(deltas,4)] if n>=32 else []
    diagnostics["sampling"] = "public-constraints-v2"
    diagnostics["policy_weighted"] = bool(diagnostics["sites"])
    diagnostics["open_meld_conditioned"] = bool(getattr(position, "open_threats", None))
    if len(position.forbidden) >= 3:
        diagnostics["sampling_note"] = "立直家的听口按公开牌面模拟，实际等待和危险度可能不同。"
    elif getattr(position, "open_threats", None):
        diagnostics["sampling_note"] = "多副露家按巡目引入了听牌采样，其余未立直家从未见牌抽取，仍可能低估特定读牌和放铳风险。"
    else:
        diagnostics["sampling_note"] = "未立直家的暗手从未见牌中抽取，可能低估中后巡的听牌和放铳风险。"
    return dict(version=1,seed=seed,diagnostics=diagnostics,model_tag=getattr(model,"tag",None),
                actions=[[o["mjai_type"],o["pai"]] for o in options],
                sides=sides,
                comparison=compare_rollouts(stats[0],stats[1],n,complete=True))

