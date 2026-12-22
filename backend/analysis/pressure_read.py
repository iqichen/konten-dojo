"""Compare public genbutsu coverage against actual progress and dora cost."""

from backend.ai.satori_engine import TILE_CN
from backend.analysis.public_context import opponent_threats

_SEATS = ("自家", "下家", "对家", "上家")


def distance(shanten):
    return "听牌" if shanten == 0 else "一两三四五六七八"[shanten - 1] + "向听"


def pressure_read(c, context, pairs, view=None):
    defense = context["defense"]
    if not defense["summary"]:
        return None
    safe, push = sorted(("ai", "user"), key=lambda s: -len(defense[s+"_safe"]))
    a, b = (TILE_CN[c[s+"_pai"]] for s in (safe, push))
    sa, sb = (c[s+"_shanten"] for s in (safe, push))
    delta = c[safe+"_ukeire"] - c[push+"_ukeire"]
    dora = context["dora"]
    if sa != sb:
        lead = f"切{b}能留{distance(sb)}，切{a}{'要退到' if sa > sb else '能进到'}{distance(sa)}"
    elif delta:
        metric = "进张" if sa else "待牌"
        lead = f"同为{distance(sa)}，切{a if delta > 0 else b}多{abs(delta)}枚{metric}"
    else:
        lead = "两手进张相同" if c["shared"] and not (c["ai_only"] or c["user_only"]) else f"同为{distance(sa)}，枚数相同"
    if pairs:
        lead = "两手都保留七对子路线，" + lead
    if dora["summary"]:
        lead += "，" + dora["summary"].rstrip("。")
    follow = defense["summary"]
    if not defense[push+"_safe"]:
        covered_seats = defense[safe+"_safe"]
        covered = "、".join(_SEATS[i] for i in covered_seats)
        rest = "、".join(_SEATS[i] for i in defense["threats"] if i not in covered_seats)
        caution = f"仍须防{rest}" if rest else f"{b}还没确认安全"
        if view is not None:
            r_seats, o_seats = opponent_threats(view)
            riichi, open_m = set(r_seats), set(o_seats)
        else:
            riichi, open_m = set(defense["threats"]), set()
        if covered_seats and all(i in riichi for i in covered_seats):
            target = f"{covered}的立直"
        elif covered_seats and all(i in open_m for i in covered_seats):
            target = f"{covered}的副露"
        else:
            target = covered
        follow = f"现物{a}能防{target}，{caution}。"
    return dict(lead=lead + "。", follow=follow)
