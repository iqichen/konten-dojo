#!/usr/bin/env python3
"""
魂天道场 · Mortal-S42 牌谱全自动复盘出图工具 (review_paipu.py)

支持格式：
  1. 雀魂牌谱 JSON (majsoul-exporter 导出)
  2. 天凤牌谱 JSON (tenhou.net/6 格式)
  3. 天凤牌谱 XML / .mjlog (<mjloggm> 格式，支持 gzip 压缩)

特性：
  - 自动识别本家视角，无需手动选人
  - 统一复用魂天道场「操作分 + 运气分」评分体系
  - 直接输出 1500px 宽暗夜电竞风高清复盘 PNG（左 22% 紧凑双行局总览 + 右 78% 双行恶手小卡，无恶手留空）

用法：
  python review_paipu.py <牌谱路径> [-o 输出.png] [--seat 0]
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MORTAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MORTAL_DIR))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from board_utils import aggregate_game_luck, compute_kyoku_luck, compute_macro_play_bonus, dora_from_marker, luck_tag_for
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
    """Return 'majsoul', 'tenhou_json', 'tenhou_xml', or 'unknown'."""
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

    rounds_out = []
    for rd in data.get("rounds") or []:
        ridx = int(rd.get("index", 0))
        if ridx == 0:
            continue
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
                mjai_evs.append({"type": op_name, "actor": s, "target": target, "pai": pai, "consumed": consumed})

            elif et == "RecordAnGangAddGang":
                s = int(d.get("seat", 0))
                op = int(d.get("type", 3))
                tile = ms_to_mjai(d.get("tiles", ""))
                if op == 2:
                    if tile in hands[s]:
                        hands[s].remove(tile)
                    base = mjai_to_deaka(tile)
                    mjai_evs.append({"type": "kakan", "actor": s, "pai": tile, "consumed": [base, base, base]})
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
                for sc in d.get("scores") or []:
                    ds = sc.get("deltaScores") or sc.get("delta_scores")
                    if ds:
                        deltas = [int(x) for x in ds]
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


def load_paipu_bytes(raw_bytes: bytes) -> dict:
    fmt = detect_paipu_format(raw_bytes)
    if fmt == "majsoul":
        return _convert_majsoul(json.loads(raw_bytes.decode("utf-8")))
    if fmt == "tenhou_json":
        return _convert_tenhou_json(json.loads(raw_bytes.decode("utf-8")))
    if fmt == "tenhou_xml":
        return _convert_tenhou_xml(raw_bytes)
    raise ValueError("不支持的牌谱格式（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")


# =====================================================================
# 3. Mortal-S42 Evaluation + Exact 魂天道场 Play Score & Luck Score
# =====================================================================
def compute_play_score(q_loss_sum: float, decisions: int) -> int:
    if decisions <= 0:
        return 80
    return int(round(max(0.0, min(100.0, 108.0 - (q_loss_sum / decisions) * 120.0))))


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
    return {
        "turn": turn,
        "kind": kind,
        "actual_idx": actual_idx,
        "best_idx": best_idx,
        "actual_label": action_idx_to_label(actual_idx, state),
        "best_label": res["top"][0]["label"],
        "q_loss": round(q_loss, 3),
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
                    turn += 1
                    pov_hand.append(ev["pai"])
                    state.update_events([ev_json], encode_last=True)
                else:
                    state.update(ev_json)

            elif et == "reach":
                if actor == pov:
                    d = _eval_decision(model, state, pov, 37, turn, "reach")
                    if d:
                        decs.append(d)
                    state.update_events([ev_json], encode_last=True)
                else:
                    state.update(ev_json)

            elif et == "dahai":
                pai = ev["pai"]
                if actor == pov:
                    d = _eval_decision(model, state, pov, mjai_to_idx37(pai), turn, "dahai")
                    if d:
                        decs.append(d)
                    if pai in pov_hand:
                        pov_hand.remove(pai)
                    state.update(ev_json)
                else:
                    state.update_events([ev_json], encode_last=True)
                    if state.cached_mask is not None and int(np.sum(state.cached_mask)) > 1:
                        react_idx = 45
                        if idx_e + 1 < len(evs):
                            nxt = evs[idx_e + 1]
                            if nxt.get("actor") == pov:
                                nt = nxt["type"]
                                if nt == "chi":
                                    react_idx = chi_action_idx(nxt["pai"], nxt["consumed"])
                                elif nt == "pon":
                                    react_idx = 41
                                elif nt == "daiminkan":
                                    react_idx = 42
                                elif nt == "hora":
                                    react_idx = 43
                        if react_idx != 43:
                            d = _eval_decision(model, state, pov, react_idx, turn, "call")
                            if d:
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
                        state.update_events([ev_json], encode_last=True)
                    else:
                        state.update(ev_json)
                else:
                    state.update(ev_json)

            elif et in ("ankan", "kakan"):
                if actor == pov:
                    d = _eval_decision(model, state, pov, 42, turn, "kan")
                    if d:
                        decs.append(d)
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
        q_sum = sum(min(d["q_loss"], 2.2) for d in decs)
        play_sc = compute_play_score(q_sum, n_dec)
        bads = sorted([d for d in decs if d["is_bad"]], key=lambda x: -x["q_loss"])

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
    base_play = compute_play_score(tot_q, tot_decs)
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


# =====================================================================
# 4. Crisp Dark Cyber PNG Renderer (22% 2-Line Left | 78% 2-Line Mistake Cards)
# =====================================================================
def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msyh.ttc"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]
    )
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _compact_action_tokens(idx: int) -> Tuple[str, Optional[str]]:
    if 0 <= idx <= 36:
        return "", TILE_NAMES_37[idx]
    if idx == 37:
        return "立直", None
    if idx in (38, 39, 40):
        return "吃", None
    if idx == 41:
        return "碰", None
    if idx == 42:
        return "杠", None
    if idx == 43:
        return "和", None
    if idx == 44:
        return "九种", None
    return "过", None


def _draw_mini_tile(draw: ImageDraw.ImageDraw, x: int, y: int, tile_mj: str, f_tile: ImageFont.FreeTypeFont) -> int:
    w, h = 32, 26
    is_red = tile_mj.endswith("r")
    suit = tile_mj[1] if len(tile_mj) >= 2 else "z"
    bg = (255, 241, 242) if is_red else (248, 250, 252)
    border = (244, 63, 94) if is_red else (148, 163, 184)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=4, fill=bg, outline=border, width=1)

    z_cn = {"E": "东", "S": "南", "W": "西", "N": "北", "P": "白", "F": "发", "C": "中"}
    s_cn = {"m": "万", "p": "筒", "s": "索"}
    if tile_mj in z_cn:
        txt = z_cn[tile_mj]
        col = (22, 163, 74) if tile_mj == "F" else ((220, 38, 38) if tile_mj == "C" else (30, 41, 59))
    else:
        txt = f"{tile_mj[0]}{s_cn.get(suit, '')}"
        col = (220, 38, 38) if (suit == "m" or is_red) else ((29, 78, 216) if suit == "p" else (21, 128, 61))

    bbox = draw.textbbox((0, 0), txt, font=f_tile)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((x + (w - tw) / 2, y + (h - th) / 2 - 2), txt, font=f_tile, fill=col)
    return w


def _measure_2line_card(draw: ImageDraw.ImageDraw, m: dict, f_md: ImageFont.FreeTypeFont, f_sm: ImageFont.FreeTypeFont) -> int:
    p1, tile1 = _compact_action_tokens(m["actual_idx"])
    p2, tile2 = _compact_action_tokens(m["best_idx"])
    top_w = 0
    if p1:
        top_w += int(draw.textlength(p1, font=f_md)) + 2
    if tile1:
        top_w += 34
    top_w += int(draw.textlength("→", font=f_md)) + 4
    if p2:
        top_w += int(draw.textlength(p2, font=f_md)) + 2
    if tile2:
        top_w += 34
    bot_txt = f"T{m['turn']} · -{m['q_loss']:.1f}"
    bot_w = int(draw.textlength(bot_txt, font=f_sm))
    return max(92, max(top_w, bot_w) + 18)


def _draw_2line_card(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    m: dict,
    w: int,
    f_md: ImageFont.FreeTypeFont,
    f_sm: ImageFont.FreeTypeFont,
    f_tile: ImageFont.FreeTypeFont,
):
    h = 54
    severe = m["q_loss"] >= 1.8
    bg = (64, 18, 32) if severe else (42, 30, 18)
    bd = (244, 63, 94) if severe else (245, 158, 11)
    q_col = (253, 164, 175) if severe else (253, 224, 71)

    draw.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=bg, outline=bd, width=1)

    # Top line: [actual] -> [best] centered
    p1, tile1 = _compact_action_tokens(m["actual_idx"])
    p2, tile2 = _compact_action_tokens(m["best_idx"])
    arrow_w = int(draw.textlength("→", font=f_md))
    top_w = (int(draw.textlength(p1, font=f_md)) + 2 if p1 else 0) + (32 if tile1 else 0) + arrow_w + 6
    top_w += (int(draw.textlength(p2, font=f_md)) + 2 if p2 else 0) + (32 if tile2 else 0)
    cx = x + (w - top_w) // 2
    ty = y + 5

    if p1:
        draw.text((cx, ty + 3), p1, font=f_md, fill=(254, 202, 202))
        cx += int(draw.textlength(p1, font=f_md)) + 2
    if tile1:
        cx += _draw_mini_tile(draw, cx, ty, tile1, f_tile)
    cx += 3
    draw.text((cx, ty + 3), "→", font=f_md, fill=(148, 163, 184))
    cx += arrow_w + 3
    if p2:
        draw.text((cx, ty + 3), p2, font=f_md, fill=(125, 211, 252))
        cx += int(draw.textlength(p2, font=f_md)) + 2
    if tile2:
        _draw_mini_tile(draw, cx, ty, tile2, f_tile)

    # Bottom line: T6 · -2.7 centered
    bot_txt = f"T{m['turn']} · -{m['q_loss']:.1f}"
    bbb = draw.textbbox((0, 0), bot_txt, font=f_sm)
    draw.text((x + (w - (bbb[2] - bbb[0])) / 2, y + 34), bot_txt, font=f_sm, fill=q_col)


def render_review_png(report: dict, out_path: Optional[Path] = None) -> bytes:
    W = 1500
    PAD = 28
    LEFT_W = 324       # ~22% ultra-compact 2-line round overview
    RIGHT_X = PAD + LEFT_W + 16
    RIGHT_W = W - RIGHT_X - PAD  # ~76% spacious 2-line mistake lane (fits 8-10 cards per row!)

    f_title = _load_font(26, bold=True)
    f_big = _load_font(30, bold=True)
    f_md = _load_font(16, bold=False)
    f_mdb = _load_font(16, bold=True)
    f_sm = _load_font(13, bold=False)
    f_smb = _load_font(13, bold=True)
    f_tile = _load_font(13, bold=True)

    dummy_draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    row_layouts = []
    for r in report["rounds"]:
        lines: List[List[Tuple[dict, int]]] = []
        cur_line: List[Tuple[dict, int]] = []
        cur_w = 0
        for m in r["bad_moves"]:
            cw = _measure_2line_card(dummy_draw, m, f_mdb, f_smb)
            if cur_line and cur_w + 8 + cw > RIGHT_W - 8:
                lines.append(cur_line)
                cur_line = [(m, cw)]
                cur_w = cw
            else:
                cur_w = (cur_w + 8 + cw) if cur_line else cw
                cur_line.append((m, cw))
        if cur_line:
            lines.append(cur_line)
        n_lines = max(1, len(lines))
        row_h = 68 if n_lines == 1 else (14 + n_lines * 62)
        row_layouts.append((r, lines, row_h))

    HEADER_H = 160
    TBL_HEAD_H = 38
    FOOTER_H = 36
    H = PAD + HEADER_H + 14 + TBL_HEAD_H + sum(x[2] for x in row_layouts) + FOOTER_H + PAD

    img = Image.new("RGB", (W, H), (10, 16, 31))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 5], fill=(56, 189, 248))

    # --- TOP 3-COLUMN SUMMARY ---
    y0 = PAD + 4
    c1_w, c2_w = 560, 400
    c3_w = W - PAD * 2 - c1_w - c2_w - 28
    c1_x = PAD
    c2_x = c1_x + c1_w + 14
    c3_x = c2_x + c2_w + 14

    for cx, cw in ((c1_x, c1_w), (c2_x, c2_w), (c3_x, c3_w)):
        draw.rounded_rectangle([cx, y0, cx + cw, y0 + HEADER_H], radius=14, fill=(17, 25, 44), outline=(38, 52, 78), width=1)

    def draw_ring(cx: int, cy: int, rad: int, score: int, label: str, ring_col: Tuple[int, int, int]):
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(11, 18, 34), outline=(35, 48, 72), width=6)
        end_ang = -90 + int(360 * max(0, min(100, score)) / 100.0)
        draw.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=-90, end=end_ang, fill=ring_col, width=6)
        stxt = str(score)
        bb = draw.textbbox((0, 0), stxt, font=f_big)
        draw.text((cx - (bb[2] - bb[0]) / 2, cy - 22), stxt, font=f_big, fill=ring_col)
        lbb = draw.textbbox((0, 0), label, font=f_sm)
        draw.text((cx - (lbb[2] - lbb[0]) / 2, cy + 12), label, font=f_sm, fill=(203, 213, 225))

    play_col = (74, 222, 128) if report["overall_play"] >= 85 else ((56, 189, 248) if report["overall_play"] >= 70 else (248, 113, 113))
    luck_col = (251, 191, 36) if report["overall_luck"] >= 75 else ((148, 163, 184) if report["overall_luck"] >= 60 else ((192, 132, 252) if report["overall_luck"] >= 45 else (248, 113, 113)))
    draw_ring(c1_x + 68, y0 + HEADER_H // 2, 47, report["overall_play"], "操作分", play_col)
    draw_ring(c1_x + 176, y0 + HEADER_H // 2, 47, report["overall_luck"], report["overall_luck_tag"], luck_col)

    ix = c1_x + 242
    draw.text((ix, y0 + 20), report["pov_name"][:12], font=f_title, fill=(248, 250, 252))
    rk_col = (250, 204, 21) if report["pov_rank"] == 1 else ((248, 113, 113) if report["pov_rank"] == 4 else (148, 163, 184))
    rk_bg = (66, 52, 14) if report["pov_rank"] == 1 else ((76, 20, 32) if report["pov_rank"] == 4 else (30, 41, 59))
    rk_txt = f"{report['pov_rank']}位 · {report['pov_score']}点"
    rbb = draw.textbbox((0, 0), rk_txt, font=f_mdb)
    draw.rounded_rectangle([ix, y0 + 60, ix + (rbb[2] - rbb[0]) + 18, y0 + 88], radius=7, fill=rk_bg)
    draw.text((ix + 9, y0 + 63), rk_txt, font=f_mdb, fill=rk_col)
    if report.get("macro_tag") and report.get("macro_bonus"):
        mb = report["macro_bonus"]
        mb_txt = f"{report['macro_tag']} {mb:+d}"
        m_col = (74, 222, 128) if mb > 0 else (253, 164, 175)
        m_bg = (16, 62, 42) if mb > 0 else (76, 20, 32)
        mx = ix + (rbb[2] - rbb[0]) + 26
        mbb = draw.textbbox((0, 0), mb_txt, font=f_sm)
        draw.rounded_rectangle([mx, y0 + 62, mx + (mbb[2] - mbb[0]) + 14, y0 + 86], radius=6, fill=m_bg)
        draw.text((mx + 7, y0 + 65), mb_txt, font=f_sm, fill=m_col)

    draw.text((ix, y0 + 99), f"一致 {report['match_rate']}%  ·  恶手 {report['bad_moves']}/{report['decisions']}", font=f_md, fill=(203, 213, 225))
    draw.text((ix, y0 + 125), f"{report['source']} · {report['room']} ({len(report['rounds'])}局) · {report['wins']}和 {report['deal_ins']}铳", font=f_sm, fill=(148, 163, 184))

    # Card 2: 4-Player Final Standings
    draw.text((c2_x + 18, y0 + 13), "终局顺位", font=f_mdb, fill=(148, 163, 184))
    for i, st in enumerate(report["standings"]):
        ry = y0 + 42 + i * 28
        name_col = (250, 204, 21) if st["rank"] == 1 else ((56, 189, 248) if st["is_pov"] else (226, 232, 240))
        if st["is_pov"]:
            draw.rounded_rectangle([c2_x + 12, ry - 2, c2_x + c2_w - 12, ry + 23], radius=6, fill=(26, 42, 68))
        draw.text((c2_x + 20, ry), f"{st['rank']}位  {st['name'][:12]}", font=f_mdb if st["is_pov"] else f_md, fill=name_col)
        sc_s = f"{st['score']}"
        sbb = draw.textbbox((0, 0), sc_s, font=f_mdb)
        draw.text((c2_x + c2_w - 20 - (sbb[2] - sbb[0]), ry), sc_s, font=f_mdb, fill=name_col)

    # Card 3: Score Progression Sparkline
    draw.text((c3_x + 18, y0 + 13), "点数走势", font=f_mdb, fill=(148, 163, 184))
    curve = report["score_curve"]
    gx0, gy0, gw, gh = c3_x + 20, y0 + 44, c3_w - 40, HEADER_H - 64
    lo = min(0, min(curve) - 2000)
    hi = max(35000, max(curve) + 2000)
    y25 = gy0 + gh - int((25000 - lo) / max(1, hi - lo) * gh)
    draw.line([(gx0, y25), (gx0 + gw, y25)], fill=(51, 65, 85), width=1)
    pts = []
    for i, v in enumerate(curve):
        px = gx0 + int(i * gw / max(1, len(curve) - 1))
        py = gy0 + gh - int((v - lo) / max(1, hi - lo) * gh)
        pts.append((px, py))
    if len(pts) >= 2:
        draw.line(pts, fill=(56, 189, 248), width=3, joint="curve")
    for i, (px, py) in enumerate(pts):
        if i == 0:
            col = (148, 163, 184)
        else:
            dv = curve[i] - curve[i - 1]
            col = (74, 222, 128) if dv >= 4000 else ((248, 113, 113) if dv <= -4000 else (56, 189, 248))
        draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill=col)

    # --- TABLE HEADER ---
    ty = y0 + HEADER_H + 14
    draw.rounded_rectangle([PAD, ty, W - PAD, ty + TBL_HEAD_H], radius=8, fill=(22, 33, 56))
    draw.text((PAD + 16, ty + 9), "局数 / 变动", font=f_mdb, fill=(148, 163, 184))
    draw.text((PAD + 158, ty + 9), "操作", font=f_mdb, fill=(148, 163, 184))
    draw.text((PAD + 244, ty + 9), "运气", font=f_mdb, fill=(148, 163, 184))
    draw.line([(RIGHT_X - 8, ty + 7), (RIGHT_X - 8, ty + TBL_HEAD_H - 7)], fill=(51, 65, 85), width=1)
    draw.text((RIGHT_X + 6, ty + 9), "明显失误（上: 实打→推荐 · 下: 巡目·Q损失 · 无恶手留空）", font=f_mdb, fill=(148, 163, 184))

    # --- PER-ROUND VERTICAL ROWS ---
    ry = ty + TBL_HEAD_H
    for idx_row, (r, lines, row_h) in enumerate(row_layouts):
        row_bg = (14, 21, 38) if idx_row % 2 == 0 else (11, 17, 32)
        draw.rectangle([PAD, ry, W - PAD, ry + row_h], fill=row_bg)
        draw.line([(PAD, ry + row_h - 1), (W - PAD, ry + row_h - 1)], fill=(26, 37, 60), width=1)
        draw.line([(RIGHT_X - 8, ry + 6), (RIGHT_X - 8, ry + row_h - 6)], fill=(30, 44, 70), width=1)

        # Left Col 1: 2-line (Round label on top, score delta directly underneath)
        top_y = ry + (row_h - 44) // 2
        draw.text((PAD + 16, top_y), r["label"], font=f_mdb, fill=(226, 232, 240))
        dt = r["delta"]
        dt_s = f"{dt:+d}" if dt != 0 else "±0"
        dt_col = (74, 222, 128) if dt > 0 else ((248, 113, 113) if dt < 0 else (100, 116, 139))
        draw.text((PAD + 16, top_y + 23), dt_s, font=f_smb, fill=dt_col)

        # Left Col 2: Play score pill
        mid_y = ry + (row_h - 30) // 2
        ps = r["play_score"]
        p_bg = (16, 62, 42) if ps >= 85 else ((18, 48, 76) if ps >= 65 else (74, 20, 32))
        p_fg = (74, 222, 128) if ps >= 85 else ((56, 189, 248) if ps >= 65 else (253, 164, 175))
        draw.rounded_rectangle([PAD + 148, mid_y, PAD + 208, mid_y + 30], radius=7, fill=p_bg)
        ps_s = str(ps)
        pbb = draw.textbbox((0, 0), ps_s, font=f_mdb)
        draw.text((PAD + 178 - (pbb[2] - pbb[0]) / 2, mid_y + 4), ps_s, font=f_mdb, fill=p_fg)

        # Left Col 3: 2-line Luck score + tag
        ls = r["luck_score"]
        l_fg = (250, 204, 21) if ls >= 75 else ((203, 213, 225) if ls >= 60 else ((192, 132, 252) if ls >= 45 else (248, 113, 113)))
        ls_s = str(ls)
        lbb = draw.textbbox((0, 0), ls_s, font=f_mdb)
        tbb = draw.textbbox((0, 0), r["luck_tag"], font=f_sm)
        draw.text((PAD + 266 - (lbb[2] - lbb[0]) / 2, top_y), ls_s, font=f_mdb, fill=l_fg)
        draw.text((PAD + 266 - (tbb[2] - tbb[0]) / 2, top_y + 23), r["luck_tag"], font=f_sm, fill=l_fg)

        # Right side: 2-line compact mistake cards (blank when 0 mistakes!)
        if lines:
            cy = ry + (row_h - (len(lines) * 54 + (len(lines) - 1) * 8)) // 2
            for ln in lines:
                cx = RIGHT_X + 6
                for m, cw in ln:
                    _draw_2line_card(draw, cx, cy, m, cw, f_mdb, f_smb, f_tile)
                    cx += cw + 8
                cy += 62

        ry += row_h

    draw.text((PAD + 6, ry + 11), "魂天道场 konten-dojo · Mortal-S42 复盘战报（红卡=重度恶手 Q≥1.8 · 橙卡=一般恶手 Q≥0.6）", font=f_sm, fill=(100, 116, 139))

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    if out_path is not None:
        out_path.write_bytes(png_bytes)
    return png_bytes


def review_paipu_to_png(raw_bytes: bytes, out_path: Optional[Path] = None, seat: Optional[int] = None, model: Optional[MortalModel] = None) -> Tuple[dict, bytes]:
    game = load_paipu_bytes(raw_bytes)
    report = evaluate_game(game, seat=seat, model=model)
    png_bytes = render_review_png(report, out_path=out_path)
    return report, png_bytes


def evaluate_all_seats(raw_bytes: bytes, model: Optional[MortalModel] = None) -> dict:
    """Evaluate all 4 seats of a Majsoul/Tenhou paipu for the Tampermonkey companion overlay."""
    game = load_paipu_bytes(raw_bytes)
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
        })
    seats_out.sort(key=lambda x: x["rank"])
    return {
        "source": game["source"],
        "room": game["room"],
        "num_rounds": len(game["rounds"]),
        "seats": seats_out,
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="雀魂 / 天凤牌谱 Mortal-S42 全自动复盘出图工具")
    parser.add_argument("input", type=Path, help="牌谱文件路径（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")
    parser.add_argument("-o", "--output", type=Path, default=None, help="输出 PNG 路径（默认同目录 复盘_<文件名>.png）")
    parser.add_argument("--seat", type=int, default=None, help="可选覆盖座位号 0-3（默认自动识别本家）")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"找不到牌谱文件: {args.input}", file=sys.stderr)
        return 1

    if args.output is not None:
        out_png = args.output
    elif args.input.parent.name == "牌谱":
        out_dir = args.input.parent / "复盘图"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_png = out_dir / f"复盘_{args.input.stem}.png"
    else:
        out_png = args.input.with_name(f"复盘_{args.input.stem}.png")
    report, _ = review_paipu_to_png(args.input.read_bytes(), out_path=out_png, seat=args.seat)
    mb_str = f" ({report['macro_tag']}{report['macro_bonus']:+d})" if report.get("macro_bonus") else ""
    print(
        f"复盘完成: {report['pov_name']} ({report['pov_rank']}位 {report['pov_score']}点) | "
        f"操作={report['overall_play']}分{mb_str} | 运气={report['overall_luck']}({report['overall_luck_tag']}) | "
        f"一致={report['match_rate']}% | 恶手={report['bad_moves']}/{report['decisions']}"
    )
    print(f"已生成高清复盘图: {out_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
