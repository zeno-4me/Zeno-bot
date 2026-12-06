"""
محرك اربعة في صف (ملف مساعد، بدون ديسكورد، ما يضيف أوامر).
  • اللوحة: Bitboard (7 أعمدة × 6 صفوف).
  • easy       : عشوائي (يكمل فوز لو شافه بنسبة 50%).
  • normal     : بحث بعمق 4 + 12% غلطة عشوائية.
  • impossible : تعميق تدريجي (Iterative Deepening) + Alpha-Beta + جدول انتقالات + تقييم تهديدات،
                 والبوت يبدأ أول (الأول عنده أفضلية الفوز بالوسط). البحث يشتغل بحد زمني.
"""
import random
import time
from typing import List, Optional

W, H = 7, 6
H1 = H + 1
BOTTOM = sum(1 << (c * H1) for c in range(W))
BOARD = BOTTOM * ((1 << H) - 1)
ORDER = [3, 2, 4, 1, 5, 0, 6]          # ترتيب الأعمدة من الوسط للأطراف (يحسّن القص)
WIN = 1000


def _col_mask(c: int) -> int:
    return ((1 << H) - 1) << (c * H1)


COL_MASK = [_col_mask(c) for c in range(W)]
TOP_BIT = [1 << (H - 1 + c * H1) for c in range(W)]
BOT_BIT = [1 << (c * H1) for c in range(W)]


def has_four(p: int) -> bool:
    m = p & (p >> H1)
    if m & (m >> (2 * H1)):
        return True
    m = p & (p >> (H1 + 1))
    if m & (m >> (2 * (H1 + 1))):
        return True
    m = p & (p >> (H1 - 1))
    if m & (m >> (2 * (H1 - 1))):
        return True
    m = p & (p >> 1)
    return bool(m & (m >> 2))


def winning_pos(p: int, mask: int) -> int:
    """كل الخانات الفاضية اللي لو حطيت فيها حجر (للاعب p) تكمل أربعة."""
    r = (p << 1) & (p << 2) & (p << 3)
    for s in (H1, H1 + 1, H1 - 1):
        q = (p << s) & (p << (2 * s))
        r |= q & (p << (3 * s))
        r |= q & (p >> s)
        q = (p >> s) & (p >> (2 * s))
        r |= q & (p << s)
        r |= q & (p >> (3 * s))
    return r & (BOARD ^ mask)


def possible(mask: int) -> int:
    return (mask + BOTTOM) & BOARD


def non_losing(p: int, mask: int) -> int:
    """الحركات اللي ما تخلي الخصم يفوز فوراً."""
    poss = possible(mask)
    opp_win = winning_pos(p ^ mask, mask)
    forced = poss & opp_win
    if forced:
        if forced & (forced - 1):
            return 0                      # تهديدين: خسارة محتمة
        poss = forced
    return poss & ~(opp_win >> 1)


class Board:
    """p = أحجار اللاعب اللي عليه الدور، mask = كل الأحجار."""
    __slots__ = ("p", "mask", "moves", "history")

    def __init__(self):
        self.p = 0
        self.mask = 0
        self.moves = 0
        self.history: List[int] = []

    def can_play(self, c: int) -> bool:
        return (self.mask & TOP_BIT[c]) == 0

    def valid_moves(self) -> List[int]:
        return [c for c in range(W) if self.can_play(c)]

    def play(self, c: int) -> bool:
        """يلعب العمود c ويرجع True لو هذي النقلة فازت."""
        self.p ^= self.mask
        self.mask |= self.mask + BOT_BIT[c]
        self.moves += 1
        self.history.append(c)
        # بعد التبديل: أحجار اللي لعب = p ^ mask
        return has_four(self.p ^ self.mask)

    def full(self) -> bool:
        return self.moves >= W * H

    def cell(self, row: int, col: int) -> int:
        """0 فاضي، 1 = اللاعب الأول (يبدأ)، 2 = الثاني. row=0 فوق."""
        bit = 1 << ((H - 1 - row) + col * H1)
        if not self.mask & bit:
            return 0
        mine_now = bool(self.p & bit)               # حجر اللي عليه الدور حالياً
        first_to_move = (self.moves % 2 == 0)
        if mine_now:
            return 1 if first_to_move else 2
        return 2 if first_to_move else 1

    def winning_line_cells(self) -> set:
        """خانات الأربعة الفائزة (للتلوين) أو مجموعة فاضية."""
        out = set()
        for r in range(H):
            for c in range(W):
                v = self.cell(r, c)
                if not v:
                    continue
                for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    cells = [(r + dr * k, c + dc * k) for k in range(4)]
                    if all(0 <= rr < H and 0 <= cc < W and self.cell(rr, cc) == v for rr, cc in cells):
                        out.update(cells)
        return out


class _Timeout(Exception):
    pass


class Searcher:
    def __init__(self, time_limit: float, tt: Optional[dict] = None):
        self.deadline = time.monotonic() + time_limit
        self.nodes = 0
        self.tt = tt if tt is not None else {}
        self.last_depth = 0

    def _heur(self, p: int, mask: int) -> int:
        me = winning_pos(p, mask)
        op = winning_pos(p ^ mask, mask)
        s = bin(me).count("1") - bin(op).count("1")
        center = bin(p & COL_MASK[3]).count("1") * 3 - bin((p ^ mask) & COL_MASK[3]).count("1") * 3
        return max(-90, min(90, s * 8 + center))

    def _neg(self, p: int, mask: int, moves: int, depth: int, alpha: int, beta: int) -> int:
        self.nodes += 1
        if (self.nodes & 2047) == 0 and time.monotonic() > self.deadline:
            raise _Timeout()
        if moves >= W * H:
            return 0
        # أقدر أفوز الحين؟
        if winning_pos(p, mask) & possible(mask):
            return WIN - moves
        nl = non_losing(p, mask)
        if nl == 0:
            return -(WIN - (moves + 1))
        if moves >= W * H - 2:
            return 0
        key = p + mask
        ent = self.tt.get(key)
        if ent is not None:
            ed, flag, val = ent
            if ed >= depth:
                if flag == 0:
                    return val
                if flag == 1 and val > alpha:
                    alpha = val
                elif flag == 2 and val < beta:
                    beta = val
                if alpha >= beta:
                    return val
        if depth == 0:
            return self._heur(p, mask)
        a0 = alpha
        best = -10 ** 9
        for c in ORDER:
            mv = nl & COL_MASK[c]
            if not mv:
                continue
            val = -self._neg(p ^ mask, mask | mv, moves + 1, depth - 1, -beta, -alpha)
            if val > best:
                best = val
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        flag = 0
        if best <= a0:
            flag = 2          # حد أعلى
        elif best >= beta:
            flag = 1          # حد أدنى
        if len(self.tt) < 1_500_000:
            self.tt[key] = (depth, flag, best)
        return best

    def best_move(self, b: Board, max_depth: int = 42) -> int:
        p, mask, moves = b.p, b.mask, b.moves
        legal = b.valid_moves()
        # فوز فوري؟
        for c in ORDER:
            if c in legal and has_four((p) | ((mask + BOT_BIT[c]) & COL_MASK[c])):
                return c
        nl = non_losing(p, mask)
        cands = [c for c in ORDER if nl & COL_MASK[c]] or [c for c in ORDER if c in legal]
        best_c = cands[0]
        for depth in range(1, max_depth + 1):
            try:
                scores = {}
                alpha = -10 ** 9
                for c in cands:
                    mv = nl & COL_MASK[c] if nl else (mask + BOT_BIT[c]) & COL_MASK[c]
                    val = -self._neg(p ^ mask, mask | mv, moves + 1, depth - 1, -10 ** 9, -alpha)
                    scores[c] = val
                    if val > alpha:
                        alpha = val
            except _Timeout:
                break
            self.last_depth = depth
            top = max(scores.values())
            best_c = next(c for c in cands if scores[c] == top)
            cands.sort(key=lambda c: -scores[c])          # أفضل نقلة أول بالدورة الجاية
            if top >= WIN - 60 or top <= -(WIN - 60):     # انحلت (فوز/خسارة مؤكدة)
                break
        return best_c


def _immediate(b: Board, who_is_me: bool = True) -> Optional[int]:
    """عمود يفوز فوراً للي عليه الدور."""
    for c in ORDER:
        if b.can_play(c) and has_four(b.p | ((b.mask + BOT_BIT[c]) & COL_MASK[c])):
            return c
    return None


def choose_move(b: Board, level: str, tt: Optional[dict] = None) -> int:
    legal = b.valid_moves()
    if level == "easy":
        win = _immediate(b)
        if win is not None and random.random() < 0.5:
            return win
        return random.choice(legal)
    if level == "normal":
        if random.random() < 0.12:
            return random.choice(legal)
        return Searcher(1.2).best_move(b, max_depth=4)
    # impossible
    if b.moves == 0:
        return 3
    return Searcher(4.0, tt).best_move(b)


async def setup(bot):
    """ملف مساعد فقط، لا يضيف أوامر."""
    pass
