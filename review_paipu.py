#!/usr/bin/env python3
"""
魂天道场 · Mortal-S42 牌谱全自动复盘引擎 (review_paipu.py)

支持格式：
  1. 雀魂牌谱 JSON (魂天道场油猴脚本导出)
  2. 天凤牌谱 JSON (tenhou.net/6 格式)
  3. 天凤牌谱 XML / .mjlog (<mjloggm> 格式，支持 gzip 压缩)

特性：
  - 自动识别本家视角，无需手动选人
  - 统一复用魂天道场「操作分 + 运气分」评分体系
  - 为本地服务 `/api/review_all_seats` 提供四家总览与逐局恶手明细

用法：
  python review_paipu.py <牌谱路径> [--seat 0]
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Tuple

MORTAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MORTAL_DIR))

import numpy as np

from board_utils import (
    aggregate_game_luck,
    compute_kyoku_luck,
    compute_macro_play_bonus,
    compute_play_score,
    decision_leverage_weight,
    luck_tag_for,
)
from mortal_engine import (
    ACTION_SPACE,
    MortalModel,
    Q_BAD_MIN,
    Q_BEST_MAX,
    TILE_NAMES_37,
    V4PlayerState,
    action_idx_to_label,
    mjai_to_deaka,
    tile136_to_mjai,
)

# =====================================================================
# 1. Tile & Format Normalization (Majsoul + Tenhou JSON + Tenhou .mjlog)
# =====================================================================
Z_MAP = {"1z": "E", "2z": "S", "3z": "W", "4z": "N", "5z": "P", "6z": "F", "7z": "C"}
WIND_CN = ["东", "南", "西", "北"]


def ms_to_mjai(t: str) -> str:
    t = str(t).strip()
    if t in Z_MAP:
        return Z_MAP[t]
    if t == "0m":
        return "5mr"
    if t == "0p":
        return "5pr"
    if t == "0s":
        return "5sr"
    return t


def tenhou_int_to_mjai(n: int) -> str:
    if n == 51:
        return "5mr"
    if n == 52:
        return "5pr"
    if n == 53:
        return "5sr"
    if 11 <= n <= 19:
        return f"{n - 10}m"
    if 21 <= n <= 29:
        return f"{n - 20}p"
    if 31 <= n <= 39:
        return f"{n - 30}s"
    z_names = ["E", "S", "W", "N", "P", "F", "C"]
    if 41 <= n <= 47:
        return z_names[n - 41]
    return "E"


def mjai_to_idx37(t: str) -> int:
    return TILE_NAMES_37.index(t)


def tile_rank(t: str) -> int:
    if t in ("5mr", "5pr", "5sr"):
        return 5
    return int(t[0])


def chi_action_idx(pai: str, consumed: List[str]) -> int:
    p = tile_rank(pai)
    cs = sorted(tile_rank(x) for x in consumed)
    if p < cs[0]:
        return 38
    if p > cs[1]:
        return 40
    return 39


def round_label(chang: int, ju: int, ben: int) -> str:
    w = WIND_CN[chang % 4]
    base = f"{w}{ju + 1}局"
    return f"{base}·{ben}本" if ben > 0 else base


def detect_paipu_format(raw_bytes: bytes) -> str:
    """Return 'dojo_mjai', 'majsoul', 'tenhou_json', 'tenhou_xml', or 'unknown'."""
    if raw_bytes[:2] == b"\x1f\x8b":
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception:
            pass
    txt = raw_bytes.decode("utf-8", errors="ignore").lstrip()
    if txt.startswith("<mjloggm") or ("<INIT " in txt and "<mjloggm" in txt[:300]):
        return "tenhou_xml"
    if txt.startswith("{"):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict):
                if obj.get("format") == "dojo_mjai" and isinstance(obj.get("rounds"), list):
                    return "dojo_mjai"
                if "rounds" in obj and ("head" in obj or "uuid" in obj):
                    return "majsoul"
                if "log" in obj and isinstance(obj.get("log"), list) and "name" in obj:
                    return "tenhou_json"
        except Exception:
            pass
    return "unknown"


# =====================================================================
# 2. Unified MJAI Event Stream Converters
# =====================================================================
def _convert_majsoul(data: dict) -> dict:
    head = data.get("head") or {}
    players = [p.get("nickname") or f"席{i}" for i, p in enumerate(head.get("players") or [])]
    while len(players) < 4:
        players.append(f"席{len(players)}")

    pov_seat = 0
    acc_id = head.get("accountId") or head.get("account_id")
    if acc_id is not None:
        for p in head.get("players") or []:
            if p.get("accountId") == acc_id or p.get("account_id") == acc_id:
                pov_seat = int(p.get("seat", 0))
                break

    final_scores = [25000, 25000, 25000, 25000]
    for fr in head.get("finalResults") or []:
        s = int(fr.get("seat", 0))
        if 0 <= s < 4:
            final_scores[s] = int(fr.get("partPoint1", 25000))

    paishan_list = [
        (a.get("data") or {}).get("paishan", "")
        for a in (data.get("actions") or [])
        if a.get("type") == "RecordNewRound"
    ]
    rounds_out = []
    for rd in data.get("rounds") or []:
        ridx = int(rd.get("index", 0))
        if ridx == 0:
            continue
        ps_str = rd.get("paishan") or (paishan_list[len(rounds_out)] if len(rounds_out) < len(paishan_list) else "")
        chang = int(rd.get("chang", 0))
        ju = int(rd.get("ju", 0))
        ben = int(rd.get("ben", 0))
        liqibang = int(rd.get("liqibang", 0))
        scores_start = [int(x) for x in (rd.get("scoresStart") or [25000, 25000, 25000, 25000])]
        doras_start = [ms_to_mjai(t) for t in (rd.get("dorasStart") or ["1m"])]
        init_hands = [[ms_to_mjai(t) for t in h] for h in (rd.get("initialHands") or [])]
        oya = ju % 4

        first_tsumo = None
        tehais = []
        for s in range(4):
            h = list(init_hands[s])
            if s == oya and len(h) == 14:
                first_tsumo = h.pop()
            tehais.append(h)

        mjai_evs: List[dict] = [{
            "type": "start_kyoku",
            "bakaze": "E" if chang == 0 else ("S" if chang == 1 else "W"),
            "dora_marker": doras_start[0],
            "kyoku": ju + 1,
            "honba": ben,
            "kyotaku": liqibang,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        }]
        if first_tsumo is not None:
            mjai_evs.append({"type": "tsumo", "actor": oya, "pai": first_tsumo})

        hands = [list(h) for h in init_hands]
        pon_melds: List[dict] = [{}, {}, {}, {}]
        emitted_doras = list(doras_start)
        pending_reach = None
        last_discard_seat = None
        deltas = [0, 0, 0, 0]
        ura_markers: List[str] = []
        hora_info: List[dict] = []

        for ev in rd.get("events") or []:
            et = ev.get("type")
            d = ev.get("data") or {}
            if pending_reach is not None and et != "RecordHule":
                mjai_evs.append({"type": "reach_accepted", "actor": pending_reach})
                pending_reach = None

            if et == "RecordDealTile":
                s = int(d.get("seat", 0))
                tile = ms_to_mjai(d.get("tile", ""))
                nd = [ms_to_mjai(x) for x in (d.get("doras") or [])]
                if len(nd) > len(emitted_doras):
                    for dm in nd[len(emitted_doras):]:
                        mjai_evs.append({"type": "dora", "dora_marker": dm})
                    emitted_doras = nd
                hands[s].append(tile)
                mjai_evs.append({"type": "tsumo", "actor": s, "pai": tile})

            elif et == "RecordDiscardTile":
                s = int(d.get("seat", 0))
                tile = ms_to_mjai(d.get("tile", ""))
                is_liqi = bool(d.get("isLiqi") or d.get("is_liqi") or d.get("isWliqi") or d.get("is_wliqi"))
                if is_liqi:
                    mjai_evs.append({"type": "reach", "actor": s})
                    pending_reach = s
                if tile in hands[s]:
                    hands[s].remove(tile)
                mjai_evs.append({"type": "dahai", "actor": s, "pai": tile, "tsumogiri": bool(d.get("moqie"))})
                nd = [ms_to_mjai(x) for x in (d.get("doras") or [])]
                if len(nd) > len(emitted_doras):
                    for dm in nd[len(emitted_doras):]:
                        mjai_evs.append({"type": "dora", "dora_marker": dm})
                    emitted_doras = nd
                last_discard_seat = s

            elif et == "RecordChiPengGang":
                s = int(d.get("seat", 0))
                op = int(d.get("type", 0))
                tiles = [ms_to_mjai(x) for x in (d.get("tiles") or [])]
                froms = list(d.get("froms") or [])
                pai = None
                target = last_discard_seat if last_discard_seat is not None else ((s + 3) % 4)
                consumed = []
                for t, f in zip(tiles, froms):
                    if f != s and pai is None:
                        pai = t
                        target = int(f)
                    else:
                        consumed.append(t)
                        if t in hands[s]:
                            hands[s].remove(t)
                op_name = {0: "chi", 1: "pon", 2: "daiminkan"}.get(op, "pon")
                if op_name == "pon" and pai is not None:
                    pon_melds[s][mjai_to_deaka(pai)] = [pai] + list(consumed)
                mjai_evs.append({"type": op_name, "actor": s, "target": target, "pai": pai, "consumed": consumed})

            elif et == "RecordAnGangAddGang":
                s = int(d.get("seat", 0))
                op = int(d.get("type", 3))
                tile = ms_to_mjai(d.get("tiles", ""))
                if op == 2:
                    if tile in hands[s]:
                        hands[s].remove(tile)
                    base = mjai_to_deaka(tile)
                    prev_pon = pon_melds[s].pop(base, None)
                    kakan_consumed = prev_pon if (prev_pon and len(prev_pon) == 3) else [base, base, base]
                    mjai_evs.append({"type": "kakan", "actor": s, "pai": tile, "consumed": kakan_consumed})
                    last_discard_seat = s
                else:
                    base = mjai_to_deaka(tile)
                    consumed = []
                    for th in list(hands[s]):
                        if len(consumed) < 4 and mjai_to_deaka(th) == base:
                            consumed.append(th)
                            hands[s].remove(th)
                    while len(consumed) < 4:
                        consumed.append(tile)
                    mjai_evs.append({"type": "ankan", "actor": s, "consumed": consumed})

            elif et == "RecordHule":
                ds = d.get("deltaScores") or d.get("delta_scores") or [0, 0, 0, 0]
                deltas = [int(x) for x in ds]
                for hu in d.get("hules") or []:
                    w = int(hu.get("seat", 0))
                    zimo = bool(hu.get("zimo"))
                    target = w if zimo else (last_discard_seat if last_discard_seat is not None else w)
                    li = [ms_to_mjai(x) for x in (hu.get("liDoras") or hu.get("li_doras") or [])]
                    if li:
                        ura_markers = li
                    hora_info.append({"actor": w, "target": target, "deltas": deltas})
                    mjai_evs.append({"type": "hora", "actor": w, "target": target, "deltas": deltas, "ura_markers": li})

            elif et == "RecordNoTile":
                tot_ds = [0, 0, 0, 0]
                for sc in d.get("scores") or []:
                    ds = sc.get("deltaScores") or sc.get("delta_scores")
                    if ds and len(ds) >= 4:
                        for i in range(4):
                            tot_ds[i] += int(ds[i])
                deltas = tot_ds
                mjai_evs.append({"type": "ryukyoku", "deltas": deltas})

            elif et == "RecordLiuJu":
                mjai_evs.append({"type": "ryukyoku", "deltas": [0, 0, 0, 0]})

        mjai_evs.append({"type": "end_kyoku"})
        rounds_out.append({
            "idx": ridx,
            "label": round_label(chang, ju, ben),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": liqibang,
            "oya": oya,
            "scores_start": scores_start,
            "dora_markers": emitted_doras,
            "ura_markers": ura_markers,
            "deltas": deltas,
            "hora_info": hora_info,
            "paishan": ps_str,
            "round_wind": chang,
            "oya": oya,
            "honba": ben,
            "kyotaku": liqibang,
            "events": mjai_evs,
        })

    return {
        "source": "雀魂",
        "room": head.get("roomName") or "雀魂四麻",
        "players": players,
        "pov_seat": pov_seat,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def _decode_tenhou_meld(m: int, actor: int) -> Tuple[str, int, str, List[str]]:
    from_who = m & 3
    target = (actor + from_who) % 4
    if m & (1 << 2):
        t = (m >> 10) & 63
        r = t % 3
        t //= 3
        t = (t // 7) * 9 + (t % 7)
        base = t * 4
        offs = [(m >> 3) & 3, (m >> 5) & 3, (m >> 7) & 3]
        tids = [base + 4 * i + offs[i] for i in range(3)]
        pai = tile136_to_mjai(tids[r])
        consumed = [tile136_to_mjai(tids[i]) for i in range(3) if i != r]
        return "chi", target, pai, consumed
    if m & (1 << 3):
        unused = (m >> 5) & 3
        t = (m >> 9) & 127
        r = t % 3
        t //= 3
        tids = [t * 4 + i for i in range(4) if i != unused]
        pai = tile136_to_mjai(tids[r])
        consumed = [tile136_to_mjai(tids[i]) for i in range(3) if i != r]
        return "pon", target, pai, consumed
    if m & (1 << 4):
        added = (m >> 5) & 3
        t = ((m >> 9) & 127) // 3
        pai = tile136_to_mjai(t * 4 + added)
        consumed = [tile136_to_mjai(t * 4 + i) for i in range(4) if i != added]
        return "kakan", actor, pai, consumed
    t = (m >> 8) & 255
    tile_base = (t // 4) * 4
    tids = [tile_base + i for i in range(4)]
    if from_who == 0:
        return "ankan", actor, tile136_to_mjai(t), [tile136_to_mjai(x) for x in tids]
    pai = tile136_to_mjai(t)
    consumed = [tile136_to_mjai(x) for x in tids if x != t]
    return "daiminkan", target, pai, consumed


def _convert_tenhou_xml(raw_bytes: bytes) -> dict:
    if raw_bytes[:2] == b"\x1f\x8b":
        raw_bytes = gzip.decompress(raw_bytes)
    root = ET.fromstring(raw_bytes.decode("utf-8", errors="ignore"))
    players = ["席0", "席1", "席2", "席3"]
    un = root.find("UN")
    if un is not None:
        for i in range(4):
            nv = un.attrib.get(f"n{i}")
            if nv:
                players[i] = urllib.parse.unquote(nv)

    rounds_out = []
    final_scores = [25000, 25000, 25000, 25000]
    cur_rd = None
    ridx = 0
    last_draw = [None, None, None, None]

    for elem in root:
        tag = elem.tag
        if tag == "INIT":
            if cur_rd is not None:
                cur_rd["events"].append({"type": "end_kyoku"})
                rounds_out.append(cur_rd)
            ridx += 1
            seed_parts = [int(x) for x in elem.attrib["seed"].split(",")]
            kyoku_raw, ben, liqibang = seed_parts[0], seed_parts[1], seed_parts[2]
            dora_m = tile136_to_mjai(seed_parts[5])
            chang, ju = kyoku_raw // 4, kyoku_raw % 4
            oya = int(elem.attrib["oya"])
            scores_start = [int(x) * 100 for x in elem.attrib["ten"].split(",")]
            tehais = [[tile136_to_mjai(int(x)) for x in elem.attrib[f"hai{i}"].split(",") if x] for i in range(4)]
            cur_rd = {
                "idx": ridx,
                "label": round_label(chang, ju, ben),
                "chang": chang,
                "ju": ju,
                "ben": ben,
                "liqibang": liqibang,
                "oya": oya,
                "scores_start": scores_start,
                "dora_markers": [dora_m],
                "ura_markers": [],
                "deltas": [0, 0, 0, 0],
                "hora_info": [],
                "events": [{
                    "type": "start_kyoku",
                    "bakaze": "E" if chang == 0 else ("S" if chang == 1 else "W"),
                    "dora_marker": dora_m,
                    "kyoku": ju + 1,
                    "honba": ben,
                    "kyotaku": liqibang,
                    "oya": oya,
                    "scores": scores_start,
                    "tehais": tehais,
                }],
            }
            last_draw = [None, None, None, None]

        elif cur_rd is None:
            continue

        elif len(tag) >= 2 and tag[0] in "TUVW" and tag[1:].isdigit():
            s = "TUVW".index(tag[0])
            pai = tile136_to_mjai(int(tag[1:]))
            last_draw[s] = pai
            cur_rd["events"].append({"type": "tsumo", "actor": s, "pai": pai})

        elif len(tag) >= 2 and tag[0] in "DEFG" and tag[1:].isdigit():
            s = "DEFG".index(tag[0])
            pai = tile136_to_mjai(int(tag[1:]))
            tsumogiri = (pai == last_draw[s])
            last_draw[s] = None
            cur_rd["events"].append({"type": "dahai", "actor": s, "pai": pai, "tsumogiri": tsumogiri})

        elif tag == "N":
            s = int(elem.attrib["who"])
            m = int(elem.attrib["m"])
            op, target, pai, consumed = _decode_tenhou_meld(m, s)
            ev = {"type": op, "actor": s, "consumed": consumed}
            if op in ("chi", "pon", "daiminkan"):
                ev["target"] = target
                ev["pai"] = pai
            elif op == "kakan":
                ev["pai"] = pai
            cur_rd["events"].append(ev)

        elif tag == "DORA":
            dm = tile136_to_mjai(int(elem.attrib["hai"]))
            cur_rd["dora_markers"].append(dm)
            cur_rd["events"].append({"type": "dora", "dora_marker": dm})

        elif tag == "REACH":
            s = int(elem.attrib["who"])
            step = int(elem.attrib["step"])
            cur_rd["events"].append({"type": "reach" if step == 1 else "reach_accepted", "actor": s})

        elif tag == "AGARI":
            w = int(elem.attrib["who"])
            from_w = int(elem.attrib["fromWho"])
            sc = [int(x) for x in elem.attrib["sc"].split(",")]
            deltas = [sc[i * 2 + 1] * 100 for i in range(4)]
            cur_rd["deltas"] = [cur_rd["deltas"][i] + deltas[i] for i in range(4)]
            ura = [tile136_to_mjai(int(x)) for x in elem.attrib.get("doraHaiUra", "").split(",") if x]
            if ura:
                cur_rd["ura_markers"] = ura
            cur_rd["hora_info"].append({"actor": w, "target": from_w, "deltas": deltas})
            cur_rd["events"].append({"type": "hora", "actor": w, "target": from_w, "deltas": deltas, "ura_markers": ura})
            if "owari" in elem.attrib:
                ow = [float(x) for x in elem.attrib["owari"].split(",")]
                final_scores = [int(ow[i * 2] * 100) for i in range(4)]

        elif tag == "RYUUKYOKU":
            sc = [int(x) for x in elem.attrib.get("sc", "0,0,0,0,0,0,0,0").split(",")]
            deltas = [sc[i * 2 + 1] * 100 for i in range(4)] if len(sc) >= 8 else [0, 0, 0, 0]
            cur_rd["deltas"] = deltas
            cur_rd["events"].append({"type": "ryukyoku", "deltas": deltas})
            if "owari" in elem.attrib:
                ow = [float(x) for x in elem.attrib["owari"].split(",")]
                final_scores = [int(ow[i * 2] * 100) for i in range(4)]

    if cur_rd is not None:
        cur_rd["events"].append({"type": "end_kyoku"})
        rounds_out.append(cur_rd)

    if final_scores == [25000, 25000, 25000, 25000] and rounds_out:
        last_r = rounds_out[-1]
        final_scores = [last_r["scores_start"][i] + last_r["deltas"][i] for i in range(4)]

    return {
        "source": "天凤",
        "room": "天凤四麻",
        "players": players,
        "pov_seat": 0,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def _convert_tenhou_json(data: dict) -> dict:
    players = list(data.get("name") or ["席0", "席1", "席2", "席3"])
    while len(players) < 4:
        players.append(f"席{len(players)}")
    title_arr = data.get("title") or []
    room = str(title_arr[0]) if title_arr else "天凤四麻"

    rounds_out = []
    final_scores = [25000, 25000, 25000, 25000]

    for ridx, entry in enumerate(data.get("log") or [], 1):
        kyoku_raw, ben, liqibang = int(entry[0][0]), int(entry[0][1]), int(entry[0][2])
        chang, ju = kyoku_raw // 4, kyoku_raw % 4
        oya = ju % 4
        scores_start = [int(x) for x in entry[1]]
        doras = [tenhou_int_to_mjai(int(x)) for x in (entry[2] or [11])]
        uras = [tenhou_int_to_mjai(int(x)) for x in (entry[3] or [])]
        tehais = [[tenhou_int_to_mjai(int(x)) for x in entry[4 + s * 3]] for s in range(4)]
        draws = [list(entry[5 + s * 3]) for s in range(4)]
        discs = [list(entry[6 + s * 3]) for s in range(4)]
        result = entry[16] if len(entry) > 16 else []

        mjai_evs: List[dict] = [{
            "type": "start_kyoku",
            "bakaze": "E" if chang == 0 else ("S" if chang == 1 else "W"),
            "dora_marker": doras[0],
            "kyoku": ju + 1,
            "honba": ben,
            "kyotaku": liqibang,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        }]

        d_ptr = [0, 0, 0, 0]
        k_ptr = [0, 0, 0, 0]
        cur_seat = oya
        last_discard_seat = None
        last_discard_tile = None
        pending_reach = None
        dora_idx = 1

        def parse_call_str(s_val: str, actor: int):
            if s_val.startswith("c"):
                nums = [int(s_val[i:i+2]) for i in range(1, len(s_val), 2)]
                tiles = [tenhou_int_to_mjai(x) for x in nums]
                return "chi", (actor + 3) % 4, tiles[0], tiles[1:]
            if "p" in s_val:
                idx = s_val.index("p")
                nums = [int(x) for x in re.findall(r"\d\d", s_val)]
                tiles = [tenhou_int_to_mjai(x) for x in nums]
                pai_i = min(len(tiles) - 1, idx // 2)
                pai = tiles[pai_i]
                cons = [tiles[i] for i in range(len(tiles)) if i != pai_i]
                return "pon", last_discard_seat if last_discard_seat is not None else (actor + 3) % 4, pai, cons
            if "m" in s_val:
                idx = s_val.index("m")
                nums = [int(x) for x in re.findall(r"\d\d", s_val)]
                tiles = [tenhou_int_to_mjai(x) for x in nums]
                pai_i = min(len(tiles) - 1, idx // 2)
                pai = tiles[pai_i]
                cons = [tiles[i] for i in range(len(tiles)) if i != pai_i]
                return "daiminkan", last_discard_seat if last_discard_seat is not None else (actor + 3) % 4, pai, cons
            if "k" in s_val:
                nums = [int(x) for x in re.findall(r"\d\d", s_val)]
                tiles = [tenhou_int_to_mjai(x) for x in nums]
                return "kakan", actor, tiles[0], tiles[1:]
            if "a" in s_val:
                nums = [int(x) for x in re.findall(r"\d\d", s_val)]
                tiles = [tenhou_int_to_mjai(x) for x in nums]
                return "ankan", actor, tiles[0], tiles
            return None, actor, "", []

        for _ in range(400):
            called = False
            if last_discard_seat is not None:
                for offset in (1, 2, 3):
                    s = (last_discard_seat + offset) % 4
                    if d_ptr[s] < len(draws[s]) and isinstance(draws[s][d_ptr[s]], str):
                        sv = draws[s][d_ptr[s]]
                        if sv.startswith("c") or ("p" in sv) or ("m" in sv):
                            if pending_reach is not None:
                                mjai_evs.append({"type": "reach_accepted", "actor": pending_reach})
                                pending_reach = None
                            op, _, pai, cons = parse_call_str(sv, s)
                            d_ptr[s] += 1
                            mjai_evs.append({"type": op, "actor": s, "target": last_discard_seat, "pai": last_discard_tile or pai, "consumed": cons})
                            cur_seat = s
                            called = True
                            if op == "daiminkan":
                                if dora_idx < len(doras):
                                    mjai_evs.append({"type": "dora", "dora_marker": doras[dora_idx]})
                                    dora_idx += 1
                                if d_ptr[s] < len(draws[s]) and isinstance(draws[s][d_ptr[s]], int):
                                    mjai_evs.append({"type": "tsumo", "actor": s, "pai": tenhou_int_to_mjai(draws[s][d_ptr[s]])})
                                    d_ptr[s] += 1
                            break
            if not called:
                if d_ptr[cur_seat] >= len(draws[cur_seat]):
                    break
                if pending_reach is not None:
                    mjai_evs.append({"type": "reach_accepted", "actor": pending_reach})
                    pending_reach = None
                dv = draws[cur_seat][d_ptr[cur_seat]]
                d_ptr[cur_seat] += 1
                drawn_tile = tenhou_int_to_mjai(dv) if isinstance(dv, int) else None
                if drawn_tile:
                    mjai_evs.append({"type": "tsumo", "actor": cur_seat, "pai": drawn_tile})
            else:
                drawn_tile = None

            while k_ptr[cur_seat] < len(discs[cur_seat]):
                kv = discs[cur_seat][k_ptr[cur_seat]]
                k_ptr[cur_seat] += 1
                if isinstance(kv, str) and ("a" in kv or "k" in kv):
                    op, _, pai, cons = parse_call_str(kv, cur_seat)
                    ev = {"type": op, "actor": cur_seat, "consumed": cons}
                    if op == "kakan":
                        ev["pai"] = pai
                    mjai_evs.append(ev)
                    if dora_idx < len(doras):
                        mjai_evs.append({"type": "dora", "dora_marker": doras[dora_idx]})
                        dora_idx += 1
                    if d_ptr[cur_seat] < len(draws[cur_seat]) and isinstance(draws[cur_seat][d_ptr[cur_seat]], int):
                        drawn_tile = tenhou_int_to_mjai(draws[cur_seat][d_ptr[cur_seat]])
                        d_ptr[cur_seat] += 1
                        mjai_evs.append({"type": "tsumo", "actor": cur_seat, "pai": drawn_tile})
                    continue

                is_riichi = isinstance(kv, str) and kv.startswith("r")
                val = int(kv[1:]) if is_riichi else int(kv)
                tsumogiri = (val == 60)
                pai = drawn_tile if (tsumogiri and drawn_tile) else tenhou_int_to_mjai(val)
                if is_riichi:
                    mjai_evs.append({"type": "reach", "actor": cur_seat})
                    pending_reach = cur_seat
                mjai_evs.append({"type": "dahai", "actor": cur_seat, "pai": pai, "tsumogiri": tsumogiri})
                last_discard_seat = cur_seat
                last_discard_tile = pai
                cur_seat = (cur_seat + 1) % 4
                break
            else:
                break

        deltas = [0, 0, 0, 0]
        hora_info = []
        if result and result[0] == "和了":
            for j in range(1, len(result), 2):
                if j + 1 < len(result):
                    ds = [int(x) for x in result[j]]
                    info = result[j + 1]
                    w, tgt = int(info[0]), int(info[1])
                    deltas = [deltas[i] + ds[i] for i in range(4)]
                    hora_info.append({"actor": w, "target": tgt, "deltas": ds})
                    mjai_evs.append({"type": "hora", "actor": w, "target": tgt, "deltas": ds, "ura_markers": uras})
        elif result and len(result) >= 2 and isinstance(result[1], list):
            deltas = [int(x) for x in result[1]]
            mjai_evs.append({"type": "ryukyoku", "deltas": deltas})
        else:
            mjai_evs.append({"type": "ryukyoku", "deltas": deltas})

        mjai_evs.append({"type": "end_kyoku"})
        final_scores = [scores_start[i] + deltas[i] for i in range(4)]
        rounds_out.append({
            "idx": ridx,
            "label": round_label(chang, ju, ben),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": liqibang,
            "oya": oya,
            "scores_start": scores_start,
            "dora_markers": doras,
            "ura_markers": uras,
            "deltas": deltas,
            "hora_info": hora_info,
            "events": mjai_evs,
        })

    return {
        "source": "天凤",
        "room": room,
        "players": players,
        "pov_seat": 0,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def _convert_dojo_mjai(data: dict) -> dict:
    players = list(data.get("players") or ["席0", "席1", "席2", "席3"])
    while len(players) < 4:
        players.append(f"席{len(players)}")
    rounds_out = []
    for i, rd in enumerate(data.get("rounds") or [], 1):
        evs = list(rd.get("events") or [])
        if not evs or evs[0].get("type") != "start_kyoku":
            continue
        sk = evs[0]
        chang = int(rd.get("chang", {"E": 0, "S": 1, "W": 2, "N": 3}.get(sk.get("bakaze", "E"), 0)))
        ju = int(rd.get("ju", int(sk.get("kyoku", 1)) - 1))
        ben = int(rd.get("ben", int(sk.get("honba", 0))))
        rounds_out.append({
            "idx": int(rd.get("idx", i)),
            "label": str(rd.get("label") or round_label(chang, ju, ben)),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": int(rd.get("liqibang", int(sk.get("kyotaku", 0)))),
            "oya": int(rd.get("oya", int(sk.get("oya", 0)))),
            "scores_start": [int(x) for x in (rd.get("scores_start") or sk.get("scores") or [25000] * 4)],
            "dora_markers": list(rd.get("dora_markers") or ([sk["dora_marker"]] if sk.get("dora_marker") else [])),
            "ura_markers": list(rd.get("ura_markers") or []),
            "deltas": [int(x) for x in (rd.get("deltas") or [0, 0, 0, 0])],
            "hora_info": list(rd.get("hora_info") or []),
            "events": evs,
        })
    final_scores = [int(x) for x in (data.get("final_scores") or [25000, 25000, 25000, 25000])]
    if len(final_scores) < 4:
        final_scores = (final_scores + [25000] * 4)[:4]
    return {
        "source": str(data.get("source") or "道场"),
        "room": str(data.get("room") or "道场实战"),
        "players": players[:4],
        "pov_seat": int(data.get("pov_seat", 0)) % 4,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def load_paipu_bytes(raw_bytes: bytes) -> dict:
    fmt = detect_paipu_format(raw_bytes)
    if fmt == "dojo_mjai":
        return _convert_dojo_mjai(json.loads(raw_bytes.decode("utf-8")))
    if fmt == "majsoul":
        return _convert_majsoul(json.loads(raw_bytes.decode("utf-8")))
    if fmt == "tenhou_json":
        return _convert_tenhou_json(json.loads(raw_bytes.decode("utf-8")))
    if fmt == "tenhou_xml":
        return _convert_tenhou_xml(raw_bytes)
    raise ValueError("不支持的牌谱格式（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml / 道场 MJAI）")


# =====================================================================
# 3. Mortal-S42 Evaluation + Exact 魂天道场 Play Score & Luck Score
# =====================================================================
def _eval_decision(model: MortalModel, state: V4PlayerState, seat: int, actual_idx: int, turn: int, kind: str) -> Optional[dict]:
    res = model.evaluate_state(state, seat, "konten")
    mask = res["mask"]
    if res["num_legal"] <= 1:
        return None
    q_all = res["q_all"]
    best_q = res["best_q"]

    if 0 <= actual_idx < ACTION_SPACE and mask[actual_idx]:
        actual_q = float(q_all[actual_idx])
    elif 0 <= actual_idx <= 36:
        tname = TILE_NAMES_37[actual_idx]
        alt = {"5m": "5mr", "5mr": "5m", "5p": "5pr", "5pr": "5p", "5s": "5sr", "5sr": "5s"}.get(tname)
        if alt and mask[TILE_NAMES_37.index(alt)]:
            actual_idx = TILE_NAMES_37.index(alt)
            actual_q = float(q_all[actual_idx])
        else:
            return None
    else:
        return None

    q_loss = max(0.0, best_q - actual_q)
    best_idx = res["greedy_idx"]
    weight = decision_leverage_weight(q_all, mask, res["num_legal"])
    return {
        "turn": turn,
        "kind": kind,
        "actual_idx": actual_idx,
        "best_idx": best_idx,
        "actual_label": action_idx_to_label(actual_idx, state),
        "best_label": res["top"][0]["label"],
        "q_loss": round(q_loss, 3),
        "weight": round(weight, 3),
        "is_best": (actual_idx == best_idx or q_loss <= Q_BEST_MAX),
        "is_bad": (q_loss >= Q_BAD_MIN),
    }


def evaluate_game(game: dict, seat: Optional[int] = None, model: Optional[MortalModel] = None) -> dict:
    if model is None:
        model = MortalModel.get()
    pov = game["pov_seat"] if seat is None else int(seat) % 4

    round_reports = []
    tot_decs = 0
    tot_best = 0
    tot_bad = 0
    tot_q = 0.0
    tot_w = 0.0
    tot_wins = 0
    tot_deal_ins = 0
    score_curve = []

    for rd in game["rounds"]:
        evs = rd["events"]
        state = V4PlayerState(pov, quick_eval=False)
        state.update(json.dumps({"type": "start_game", "id": pov}))

        sk = evs[0]
        pov_hand = list(sk["tehais"][pov])
        pov_melds_tiles: List[str] = []
        init_shanten = 3
        turn = 0
        skip_next_tsumo_turn = False
        decs: List[dict] = []

        for idx_e, ev in enumerate(evs):
            et = ev["type"]
            actor = ev.get("actor", -1)
            ev_json = json.dumps(ev, separators=(",", ":"))

            if et == "start_kyoku":
                state.update(ev_json)
                try:
                    init_shanten = int(state.shanten)
                except Exception:
                    init_shanten = 3
                continue

            if et == "tsumo":
                if actor == pov:
                    if skip_next_tsumo_turn:
                        skip_next_tsumo_turn = False
                    else:
                        turn += 1
                    pov_hand.append(ev["pai"])
                    state.update_events([ev_json], encode_last=True)
                else:
                    state.update(ev_json)

            elif et == "reach":
                if actor == pov:
                    d = _eval_decision(model, state, pov, 37, turn, "reach")
                    if d:
                        d["ev_idx"] = idx_e
                        d["round_idx"] = rd["idx"]
                        decs.append(d)
                    state.update_events([ev_json], encode_last=True)
                else:
                    state.update(ev_json)

            elif et == "dahai":
                pai = ev["pai"]
                if actor == pov:
                    d = _eval_decision(model, state, pov, mjai_to_idx37(pai), turn, "dahai")
                    if d:
                        d["ev_idx"] = idx_e
                        d["round_idx"] = rd["idx"]
                        decs.append(d)
                    if pai in pov_hand:
                        pov_hand.remove(pai)
                    state.update(ev_json)
                else:
                    state.update_events([ev_json], encode_last=True)
                    if state.cached_mask is not None and int(np.sum(state.cached_mask)) > 1:
                        react_idx = 45
                        trumped = False
                        # Scan immediate reactions (skipping dora/reach_accepted markers,
                        # and checking ALL consecutive hora events for Double/Triple Ron)
                        k = idx_e + 1
                        while k < len(evs) and evs[k]["type"] in ("dora", "reach_accepted"):
                            k += 1
                        if k < len(evs):
                            nxt = evs[k]
                            nt = nxt["type"]
                            if nt == "hora":
                                hora_actors = set()
                                while k < len(evs) and evs[k]["type"] == "hora":
                                    hora_actors.add(evs[k].get("actor"))
                                    k += 1
                                if pov in hora_actors:
                                    react_idx = 43
                                elif not bool(state.cached_mask[43]):
                                    # Another player Ron'd, trumping pov's chi/pon/kan opportunity
                                    trumped = True
                            elif nxt.get("actor") == pov:
                                if nt == "chi":
                                    react_idx = chi_action_idx(nxt["pai"], nxt["consumed"])
                                elif nt == "pon":
                                    react_idx = 41
                                elif nt == "daiminkan":
                                    react_idx = 42
                            elif nt in ("pon", "daiminkan") and not bool(state.cached_mask[43]):
                                # Another player Pon/Daiminkan'd, trumping pov's chi opportunity
                                trumped = True
                        if react_idx != 43 and not trumped:
                            d = _eval_decision(model, state, pov, react_idx, max(1, turn), "call")
                            if d:
                                d["ev_idx"] = idx_e + 1
                                d["round_idx"] = rd["idx"]
                                decs.append(d)

            elif et in ("chi", "pon", "daiminkan"):
                if actor == pov:
                    for c in ev.get("consumed") or []:
                        if c in pov_hand:
                            pov_hand.remove(c)
                        pov_melds_tiles.append(c)
                    if ev.get("pai"):
                        pov_melds_tiles.append(ev["pai"])
                    if et in ("chi", "pon"):
                        turn += 1
                        state.update_events([ev_json], encode_last=True)
                    else:
                        state.update(ev_json)
                else:
                    state.update(ev_json)

            elif et in ("ankan", "kakan"):
                if actor == pov:
                    d = _eval_decision(model, state, pov, 42, turn, "kan")
                    if d:
                        d["ev_idx"] = idx_e
                        d["round_idx"] = rd["idx"]
                        decs.append(d)
                    skip_next_tsumo_turn = True
                    if et == "kakan" and ev.get("pai") in pov_hand:
                        pov_hand.remove(ev["pai"])
                        pov_melds_tiles.append(ev["pai"])
                    elif et == "ankan":
                        for c in ev.get("consumed") or []:
                            if c in pov_hand:
                                pov_hand.remove(c)
                            pov_melds_tiles.append(c)
                state.update(ev_json)

            else:
                state.update(ev_json)

        n_dec = len(decs)
        q_sum = sum(min(d["q_loss"], 2.2) * d.get("weight", 1.0) for d in decs)
        w_sum = sum(d.get("weight", 1.0) for d in decs)
        play_sc = compute_play_score(q_sum, w_sum)
        bads = [d for d in decs if d["is_bad"]]

        # Unified 5-dimension Process Luck Score v2 (shared with server.py)
        hora_info = rd["hora_info"]
        winners_set = {h["actor"] for h in hora_info}
        ron_losers = {h["target"] for h in hora_info if h["actor"] != h["target"]}
        delta = rd["deltas"][pov]
        if pov in winners_set:
            tot_wins += 1
        elif pov in ron_losers:
            tot_deal_ins += 1
        lk = compute_kyoku_luck(evs, pov, hora_info, rd["deltas"], rd["ura_markers"])
        luck_sc = lk["score"]
        tot_decs += n_dec
        tot_best += sum(1 for d in decs if d["is_best"])
        tot_bad += len(bads)
        tot_q += q_sum
        tot_w += w_sum
        score_curve.append(rd["scores_start"][pov])

        round_reports.append({
            "idx": rd["idx"],
            "label": rd["label"],
            "score_start": rd["scores_start"][pov],
            "delta": delta,
            "play_score": play_sc,
            "luck_score": luck_sc,
            "luck_tag": luck_tag_for(luck_sc),
            "bad_moves": bads,
        })

    score_curve.append(game["final_scores"][pov])

    order = sorted(range(4), key=lambda s: (-game["final_scores"][s], s))
    pov_rank = order.index(pov) + 1
    standings = [
        {"rank": i + 1, "seat": s, "name": game["players"][s], "score": game["final_scores"][s], "is_pov": (s == pov)}
        for i, s in enumerate(order)
    ]

    overall_luck = aggregate_game_luck([r["luck_score"] for r in round_reports])
    base_play = compute_play_score(tot_q, tot_w)
    macro_bonus, macro_tag = compute_macro_play_bonus(overall_luck, pov_rank, game["final_scores"][pov], tot_deal_ins)
    overall_play = max(0, min(100, base_play + macro_bonus))
    match_rate = round(100.0 * tot_best / tot_decs, 1) if tot_decs else 0.0

    return {
        "source": game["source"],
        "room": game["room"],
        "pov_seat": pov,
        "pov_name": game["players"][pov],
        "pov_rank": pov_rank,
        "pov_score": game["final_scores"][pov],
        "overall_play": overall_play,
        "macro_bonus": macro_bonus,
        "macro_tag": macro_tag,
        "overall_luck": overall_luck,
        "overall_luck_tag": luck_tag_for(overall_luck),
        "match_rate": match_rate,
        "decisions": tot_decs,
        "bad_moves": tot_bad,
        "wins": tot_wins,
        "deal_ins": tot_deal_ins,
        "standings": standings,
        "score_curve": score_curve,
        "rounds": round_reports,
    }


def evaluate_all_seats(raw_or_game, model: Optional[MortalModel] = None) -> dict:
    """Evaluate all 4 seats of a Majsoul/Tenhou paipu for the Tampermonkey companion & Dojo URL import."""
    game = raw_or_game if isinstance(raw_or_game, dict) else load_paipu_bytes(raw_or_game)
    if model is None:
        model = MortalModel.get()
    seats_out = []
    for s in range(4):
        rep = evaluate_game(game, seat=s, model=model)
        seats_out.append({
            "seat": s,
            "name": rep["pov_name"],
            "rank": rep["pov_rank"],
            "score": rep["pov_score"],
            "overall_play": rep["overall_play"],
            "macro_bonus": rep["macro_bonus"],
            "macro_tag": rep["macro_tag"],
            "overall_luck": rep["overall_luck"],
            "overall_luck_tag": rep["overall_luck_tag"],
            "match_rate": rep["match_rate"],
            "decisions": rep["decisions"],
            "bad_moves": rep["bad_moves"],
            "wins": rep["wins"],
            "deal_ins": rep["deal_ins"],
            "rounds": rep["rounds"],
        })
    seats_out.sort(key=lambda x: x["rank"])
    return {
        "source": game["source"],
        "room": game["room"],
        "pov_seat": game["pov_seat"],
        "num_rounds": len(game["rounds"]),
        "seats": seats_out,
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="雀魂 / 天凤牌谱 Mortal-S42 全自动复盘工具")
    parser.add_argument("input", type=Path, help="牌谱文件路径（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")
    parser.add_argument("--seat", type=int, default=None, help="可选覆盖座位号 0-3（默认自动识别本家）")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"找不到牌谱文件: {args.input}", file=sys.stderr)
        return 1

    game = load_paipu_bytes(args.input.read_bytes())
    report = evaluate_game(game, seat=args.seat)
    mb_str = f" ({report['macro_tag']}{report['macro_bonus']:+d})" if report.get("macro_bonus") else ""
    print(
        f"复盘完成: {report['pov_name']} ({report['pov_rank']}位 {report['pov_score']}点) | "
        f"操作={report['overall_play']}分{mb_str} | 运气={report['overall_luck']}({report['overall_luck_tag']}) | "
        f"一致={report['match_rate']}% | 恶手={report['bad_moves']}/{report['decisions']}"
    )
    for r in report["rounds"]:
        dt = f"{r['delta']:+d}" if r["delta"] != 0 else "±0"
        print(f"  {r['label']:<8} {dt:>7} | 操作 {r['play_score']:>3} | 运气 {r['luck_score']:>2}({r['luck_tag']}) | 恶手 {len(r['bad_moves'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
