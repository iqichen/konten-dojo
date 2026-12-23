"""Decision protocol. Rates are fractions. Seats are absolute zero-based indices."""
import math
import numpy as np

TILES = tuple(f"{i}{s}" for s in "mps" for i in range(1, 10)) + tuple("ESWNPFC") + ("5mr", "5pr", "5sr")
POINT_TIERS = (1000, 2000, 4000, 8000, 12000, 18000)
ROUTES = ("riichi", "dama", "called")
RELATIVE = ("shimocha", "toimen", "kamicha")
DecisionAnalysis = dict


def dojo_slot(move):
    kind = move["type"]
    if kind in ("dahai", "reach_dahai"):
        return TILES.index(move["pai"]) + (100 if kind == "reach_dahai" else 0)
    if kind == "chi":
        return 38 + sum(t[0] < move["pai"][0] for t in move["consumed"])
    return {"reach": 37, "pon": 41, "daiminkan": 42, "ankan": 42, "kakan": 42,
            "hora": 43, "ryukyoku": 44, "none": 45}[kind]


def native_to_dojo(action_id, mjai):
    """682/683 are internal padding. Never offer either as PASS."""
    if not 0 <= action_id < 682:
        raise ValueError(action_id)
    slot = dojo_slot(mjai)
    row, family = divmod(action_id, 20)
    if row == 34:
        expected = (45, 44)[family]
    elif family < 8:
        tile = 34 + (4, 13, 22).index(row) if family % 2 else row
        expected = tile + 100 * (family >= 4)
        if bool(mjai.get("tsumogiri")) != bool(family & 2):
            raise ValueError((action_id, mjai))
    else:
        expected = (42, 43, 43, 41, 41, 42, 38, 39, 40, 38, 39, 40)[family-8]
    if slot != expected:
        raise ValueError((action_id, mjai))
    label = " ".join(filter(None, [mjai["type"], mjai.get("pai"), *mjai.get("consumed", [])]))
    if mjai.get("tsumogiri"):
        label += " (tsumogiri)"
    return dict(slot=slot, action_id=int(action_id), mjai=mjai, label=label.strip())


def dojo_to_native(slot, actions, *, action_id=None, mjai=None):
    """Resolve against this legal menu only. 37 selects the declaration family."""
    matches = [a for a in actions if (a["slot"] == slot or slot == 37 and 100 <= a["slot"] <= 136)
               and (action_id is None or a["action_id"] == action_id)
               and (mjai is None or a["mjai"] == mjai)]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous action. Specify action_id or full mjai")
    return matches[0]["action_id"]


def attack(ending):
    routes = np.asarray(ending[:18], dtype=float).reshape(3, 6)
    tiers = routes.sum(0)
    p = float(tiers.sum())
    points = float(tiers @ POINT_TIERS)
    return dict(zip(ROUTES, routes.tolist()), total_win_prob=p,
                route_probs=dict(zip(ROUTES, routes.sum(1).tolist())),
                expected_win_points=points/p if p else 0.,
                mangan_plus_prob=float(tiers[3:].sum())/p if p else 0.,
                expected_attack_value=points)


def platt(p, params):
    x = np.clip(p, 1e-7, 1-1e-7)
    z = params[0] * np.log(x/(1-x)) + params[1]
    return 1/(1+np.exp(-np.clip(z, -60, 60)))


def defenses(danger, seat, params=None):
    d = np.asarray(danger, dtype=float)
    if d.shape != (37, 3, 7):
        raise ValueError(d.shape)
    risks = 1-d[:, :, 0]
    loss = d[:, :, 1:] @ POINT_TIERS
    tail = d[:, :, 4:].sum(2)
    tail_loss = d[:, :, 4:] @ POINT_TIERS[3:]
    joint = 1-d[:, :, 0].prod(1)
    high = 1-(1-tail).prod(1)
    calibrated = platt(joint, params) if params is not None else None
    seats = [(seat+i)%4 for i in (1, 2, 3)]
    threats = []
    for j, p in enumerate(seats):
        top = [dict(tile=int(t), pai=TILES[t], deal_in_prob=float(risks[t,j]))
               for t in np.argsort(-risks[:, j], kind="stable")[:5]]
        mass = float(risks[:,j].sum())
        ratio = float(tail[:,j].sum())/mass if mass else 0.
        threats.append(dict(seat=p, relative=RELATIVE[j], max_danger_tile=top[0], top5=top,
                            mean_cond_loss_points=float(loss[:,j].sum())/mass if mass else 0.,
                            mangan_plus_prob=ratio, mangan_threat=ratio >= .5))
    rows = []
    for t in range(37):
        opp = []
        for j, p in enumerate(seats):
            risk = float(risks[t,j])
            opp.append(dict(seat=p, relative=RELATIVE[j], deal_in_prob=risk,
                            tier_probs=d[t,j,1:].tolist(), expected_loss=float(loss[t,j]),
                            cond_loss_points=float(loss[t,j])/risk if risk else 0.,
                            mangan_plus_prob=float(tail[t,j])/risk if risk else 0.))
        row = dict(tile=t, opponents=opp, joint_deal_in_prob=float(joint[t]),
                   joint_expected_loss=float(loss[t].sum()), joint_mangan_plus_prob=float(high[t]),
                   tail_expected_loss=float(tail_loss[t].sum()),
                   primary_threat_seat=seats[int(risks[t].argmax())] if joint[t] else None)
        if calibrated is not None:
            row["calibrated_deal_in_prob"] = float(calibrated[t])
        rows.append(row)
    return rows, threats


def value_dist(probs, support, scoring, temperature):
    p = np.asarray(probs, dtype=float)
    if p.shape != (64,) or temperature <= 0:
        raise ValueError("Invalid value head")
    p = p/p.sum()
    x = np.linspace(*(scoring.pt(float(v)) for v in support), 64)
    mean = float(p @ x)
    q = x[np.searchsorted(p.cumsum(), [.1, .5, .9])].tolist()
    return dict(expected_pt=mean, p10=q[0], p50=q[1], p90=q[2],
                std_pt=math.sqrt(float(p @ (x-mean)**2)), temperature=temperature,
                probs=p.tolist(), support_pt=x.tolist())


def raw_axes(win, points, mangan, risk, tail_loss, relative_pt, points_per_pt):
    # Equal blend of mean and a 1k..18k potential proxy. Control in raw points.
    return dict(win_chance=win, hand_value=.5*(points+1000+17000*mangan),
                deal_in_safety=1-risk, loss_control=relative_pt*points_per_pt-tail_loss)


def model_axes(a, d, relative, scoring, anchors):
    # Non-discards have no immediate discard exposure. Future risk is unknown.
    d = d or {}
    raw = raw_axes(a["total_win_prob"], a["expected_win_points"], a["mangan_plus_prob"],
                   d.get("calibrated_deal_in_prob", d.get("joint_deal_in_prob", 0.)),
                   d.get("tail_expected_loss", 0.), relative, scoring.points_per_pt)
    result = {}
    for key, v in raw.items():
        limits = anchors.get(key)
        if limits:
            # Midrank for tied quantiles.
            x = sorted(set(limits))
            y = [sum(s for s, t in zip((5, 50, 95), limits) if t == u)/limits.count(u) for u in x]
            score = float(np.interp(v, x, y, left=0., right=100.))
        else:
            # Physical-scale fallback only, never report this as a percentile.
            if key == "loss_control":
                score = 100/(1+max(0., -v)/8000)
            elif key == "hand_value":
                score = 100*v/18000
            else:
                score = 100*v
        result[key] = dict(raw=v, score=min(100., max(0., score)),
                           normalization="percentile" if limits else "physical")
    return result


def ledger_vs_best(action, best):
    """Symmetric product decomposition, candidate minus best, immediate risk only.

    Use binary fixed point (2^-32 points) for exact additive closure in JSON doubles.
    """
    def terms(r):
        a, d = r["attack"], r["defense"] or {}
        return (a["total_win_prob"], a["expected_attack_value"],
                d.get("joint_deal_in_prob", 0.), d.get("joint_expected_loss", 0.))

    def split(p, v, q, w):
        eff = round((p-q)*.5*((v/p if p else 0.)+(w/q if q else 0.))*2**32)
        net = round(v*2**32)-round(w*2**32)
        return eff/2**32, (net-eff)/2**32

    p, v, r, l = terms(action)
    q, w, s, m = terms(best)
    ae, av = split(p, v, q, w)
    de, dv = split(s, m, r, l)
    return dict(attack_eff=ae, attack_val=av, defense_eff=de, defense_val=dv)


def analyze(frame, output, scoring, support, calibration, **metadata) -> DecisionAnalysis | None:
    menu = [(i, m) for i, m in frame.actions if i < 682]
    if not menu:
        return None
    logits = output["logits"]
    menu.sort(key=lambda pair: (-float(logits[pair[0]]), pair[0]))
    maximum = float(logits[menu[0][0]])
    temp = value = table = threats = None
    if "temperature" in output:
        temp = float(output["temperature"])
        value = value_dist(output["value_probs"], support, scoring, temp)
        table, threats = defenses(output["danger_probs"], metadata["seat"], calibration.get("platt"))
    actions = []
    scale = calibration.get("pt_to_delta_q")
    for i, move in menu:
        row = native_to_dojo(i, move)
        z = float(logits[i])
        pt = scoring.pt(temp*(z-maximum)) if temp is not None else None
        row.update(prob=float(output["probabilities"][i]), logit=z, relative_pt=pt,
                   equiv_delta_q=-pt*scale if scale is not None and pt is not None else None,
                   defense=None, attack=None, model_axes=None, ledger_vs_best=None)
        if table is not None:
            if move["type"] in ("dahai", "reach_dahai"):
                row["defense"] = table[row["slot"] % 100]
            row["attack"] = attack(output["ending_probs"][i])
            row["model_axes"] = model_axes(row["attack"], row["defense"], pt, scoring,
                                           calibration.get("anchors", {}))
            row["ledger_vs_best"] = ledger_vs_best(row, actions[0] if actions else row)
        actions.append(row)
    best = actions[0]
    return dict(policy=dict(best_slot=best["slot"], best_action_id=best["action_id"],
                            mjai=best["mjai"], prob=best["prob"],
                            top_k=[{k: a[k] for k in ("slot", "action_id", "label", "prob", "logit",
                                                      "relative_pt", "equiv_delta_q")} for a in actions]),
                actions=actions, opponent_threats=threats, defense=table, value_dist=value,
                model_axes=best["model_axes"],
                ledger_vs_best={a["action_id"]: a["ledger_vs_best"] for a in actions},
                metadata=dict(metadata, outcome=temp is not None, calibration_bot=calibration.get("bot")))
