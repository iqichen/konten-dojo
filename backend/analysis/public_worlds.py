"""Build synthetic full deals from the public decision prefix only."""
from collections import Counter
from dataclasses import dataclass
from random import Random

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.engine.seat_history import public_history, visible_tile_counts
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka, tile136_to_mjai
from backend.analysis.public_context import open_meld_count, safe_tiles


def _open_tenpai_prob(open_melds: int, opp_turn: int) -> float:
    """Conservative proposal probability for multi-meld non-riichi opponents."""
    late = max(0, opp_turn - 4)
    if open_melds >= 4:
        return 1.0
    if open_melds == 3:
        return min(0.75, max(0.45, 0.45 + 0.04 * late))
    if open_melds == 2:
        return min(0.55, max(0.12, 0.12 + 0.045 * late))
    return 0.0


def unseen_tiles(history, seat):
    seen = visible_tile_counts(history, seat)
    result = []
    for tile in TILE_NAMES_37:
        n = (1 if tile.endswith("r") else 3 if tile.startswith("5") else 4) - seen[tile]
        if n < 0:
            raise ValueError("牌张不足")
        result.extend([tile]*n)
    return result


@dataclass
class PublicPosition:
    events: list
    seat: int
    board: dict
    pool: list
    forbidden: dict
    open_threats: dict

    @classmethod
    def from_events(cls, events, seat):
        if not events or seat not in range(4) or events[0]["type"] != "start_kyoku":
            raise ValueError("缺少四人局起手")
        h = public_history(events, seat)
        response = h[-1]["type"] == "dahai" and h[-1]["actor"] != seat
        if not response and (h[-1]["type"] not in ("tsumo","chi","pon") or h[-1]["actor"] != seat):
            raise ValueError("缺少公开决策时点")
        if any(e.get("actor") not in (None,0,1,2,3) for e in h):
            raise ValueError("座位异常")
        known = h[0]["tehais"][seat] + [e["pai"] for e in h if e["type"] == "tsumo" and e["actor"] == seat]
        if len(h[0]["tehais"][seat]) != 13 or any(t not in TILE_NAMES_37 for t in known):
            raise ValueError("本家手牌或摸牌不完整")
        board = rotate_kyoku_state(reconstruct_kyoku_state(h), seat)
        # A masked "?" cannot be removed by tile name. Infer *counts* at an
        # own draw from the number of fixed groups, never from a hidden hand.
        board["opp_hand_counts"] = [len(board["human_hand"])] + [
            13 - 3*len(calls) for calls in board["melds"][1:]]
        forbidden = {}
        open_threats = {}
        # A pending discard is visible, but other seats have not passed it yet.
        settled = board
        pending_actor = None
        if response:
            pending_actor = (h[-1]["actor"] - seat) % 4
            rivers = list(board["discards"])
            rivers[pending_actor] = rivers[pending_actor][:-1]
            settled = dict(board, discards=rivers)
        for i in (1,2,3):
            abs_seat = (seat+i)%4
            if board["riichi_declared"][i]:
                if any(m["type"]!="ankan" for m in board["melds"][i]) or not board["reach_offsets"][i]:
                    raise ValueError("立直手存在副露或缺少立直成立时序")
                history = board if i == pending_actor else settled
                forbidden[abs_seat] = set(safe_tiles(history, i))
            else:
                open_n = open_meld_count(board["melds"][i])
                if open_n >= 2:
                    history = board if i == pending_actor else settled
                    own_river = {mjai_to_deaka(d["pai"]) for d in history["discards"][i]}
                    open_threats[abs_seat] = (open_n, len(history["discards"][i]), own_river)
        if board["riichi_declared"][0]:
            raise ValueError("本家已立直")
        return cls(h,seat,board,unseen_tiles(h,seat),forbidden,open_threats)

    def propose(self, rng: Random):
        """Assign every consumed tile to a private origin before filling survivors."""
        from backend.analysis.public_tenpai import sample_tenpai
        h = [dict(e) for e in self.events]
        hands = h[0]["tehais"] = [list(hand) for hand in self.events[0]["tehais"]]
        slots = {p:[(0,i) for i in range(13)] for p in range(4) if p != self.seat}

        def assign(p, index, tile):
            event, pos = slots[p].pop(index)
            if event:
                h[event]["pai"] = tile
            else:
                hands[p][pos] = tile

        for i,e in enumerate(h):
            p = e.get("actor")
            if p not in slots:
                continue
            kind = e["type"]
            if kind == "tsumo":
                slots[p].append((i,None))
            elif kind == "dahai":
                prev = i-1
                while prev > 0 and h[prev]["type"] in ("reach","dora"):
                    prev -= 1
                fresh = slots[p] and slots[p][-1][0] == prev and prev > 0
                if e["tsumogiri"]:
                    if not fresh:
                        raise ValueError("摸切没有对应摸牌")
                    assign(p,-1,e["pai"])
                else:
                    # Hand discards cannot spend the very tile just drawn.
                    assign(p,rng.randrange(len(slots[p])-int(fresh)),e["pai"])
            elif kind in ("chi","pon","daiminkan","ankan","kakan"):
                used = [e["pai"]] if kind == "kakan" else e["consumed"]
                for tile in used:
                    assign(p,rng.randrange(len(slots[p])),tile)

        pool = list(self.pool)
        declared = list(self.forbidden)
        rng.shuffle(declared)
        for p in declared:
            groups = len(self.board["melds"][(p-self.seat)%4])
            if len(slots[p]) != 13-3*groups:
                raise ValueError("立直手张数异常")
            chosen = sample_tenpai(pool, self.forbidden[p], rng, fixed=groups)
            if not chosen:
                raise ValueError("未找到符合立直与通过牌约束的听牌")
            for tile in chosen:
                pool.remove(tile)
                assign(p,rng.randrange(len(slots[p])),tile)

        # Condition multi-meld non-riichi threats on a turn-scaled tenpai prior,
        # falling back cleanly to uniform draws if the pool cannot support tenpai.
        sampled_open = set()
        open_seats = list(self.open_threats)
        if open_seats:
            rng.shuffle(open_seats)
            for p in open_seats:
                open_n, opp_turn, own_river = self.open_threats[p]
                groups = len(self.board["melds"][(p-self.seat)%4])
                if len(slots[p]) != 13-3*groups:
                    raise ValueError("副露手张数异常")
                if rng.random() >= _open_tenpai_prob(open_n, opp_turn):
                    continue
                # Allow ~10% natural furiten while favoring non-furiten ron-capable hands.
                block = own_river if rng.random() < 0.9 else set()
                chosen = sample_tenpai(pool, block, rng, fixed=groups, attempts=80)
                if not chosen:
                    continue
                for tile in chosen:
                    pool.remove(tile)
                    assign(p,rng.randrange(len(slots[p])),tile)
                sampled_open.add(p)

        # For remaining seats without a sampled tenpai hand, draw unseen copies
        # uniformly without replacement. Replay and public action scoring follow.
        rng.shuffle(pool)
        remaining = [p for p in slots if p not in self.forbidden and p not in sampled_open]
        rng.shuffle(remaining)
        for p in remaining:
            count = len(slots[p])
            if count != self.board["opp_hand_counts"][(p-self.seat)%4] or len(pool) < count:
                raise ValueError("暗手张数无法对齐")
            for _ in range(count):
                assign(p,-1,pool.pop())
        if public_history(h,self.seat) != self.events:
            raise ValueError("公开记录发生变化")
        if any("?" in hand for hand in hands) or any(e.get("pai") == "?" for e in h):
            raise ValueError("仍有未分配的牌")
        return h

    def sample(self, seed, attempts=12):
        from backend.analysis.public_replay import replay_public_world
        rng = Random(seed)
        reason = "未能重建"
        for attempt in range(1,attempts+1):
            try:
                h = self.propose(rng)
                env = replay_public_world(h,self.seat,rng)
                unknown = list(env.wall)
                for p, hand in enumerate(env.hands):
                    if p != self.seat:
                        unknown.extend(hand)
                for marker in env.dora_indicators:
                    unknown.remove(marker)
                if len(set(unknown)) != len(unknown) or Counter(map(tile136_to_mjai,unknown)) != Counter(self.pool):
                    raise ValueError("未见牌池不守恒")
                return env, h, attempt
            except ValueError as exc:
                reason = str(exc)
        raise ValueError("公开信息约束下样本不足。" + reason)

