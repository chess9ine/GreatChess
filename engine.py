"""Pure-Python chess engine: board state, move generation, SAN/UCI, FEN, hashing, and outcomes.

Board layout:
  Square index sq = file + rank * 8  (a1 = 0, h1 = 7, a8 = 56, h8 = 63).
  Empty square = 0, White pieces = +1..+6, Black pieces = -1..-6.

Move encoding (int):
  frm   = m & 63
  to    = (m >> 6) & 63
  promo = m >> 12        (0 or KNIGHT..QUEEN)
"""
import random

WHITE, BLACK = 1, -1
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = 1, 2, 3, 4, 5, 6

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

# Castling right bitflags
WK_CASTLE, WQ_CASTLE, BK_CASTLE, BQ_CASTLE = 1, 2, 4, 8

_PIECE_FROM_CHAR = {"p": PAWN, "n": KNIGHT, "b": BISHOP, "r": ROOK, "q": QUEEN, "k": KING}
_CHAR_FROM_PIECE = {PAWN: "p", KNIGHT: "n", BISHOP: "b", ROOK: "r", QUEEN: "q", KING: "k"}
_SAN_CHAR = {PAWN: "", KNIGHT: "N", BISHOP: "B", ROOK: "R", QUEEN: "Q", KING: "K"}
_PROMO_TYPES = (QUEEN, ROOK, BISHOP, KNIGHT)

# Precomputed knight & king offsets (df, dr)
_KNIGHT_DIRS = ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1))
_KING_DIRS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
_BISHOP_DIRS = ((-1, -1), (-1, 1), (1, -1), (1, 1))
_ROOK_DIRS = ((-1, 0), (1, 0), (0, -1), (0, 1))
_QUEEN_DIRS = _BISHOP_DIRS + _ROOK_DIRS

_KNIGHT_MOVES = [[] for _ in range(64)]
_KING_MOVES = [[] for _ in range(64)]
for _sq in range(64):
    _f, _r = _sq & 7, _sq >> 3
    for _df, _dr in _KNIGHT_DIRS:
        _nf, _nr = _f + _df, _r + _dr
        if 0 <= _nf < 8 and 0 <= _nr < 8:
            _KNIGHT_MOVES[_sq].append(_nf + _nr * 8)
    for _df, _dr in _KING_DIRS:
        _nf, _nr = _f + _df, _r + _dr
        if 0 <= _nf < 8 and 0 <= _nr < 8:
            _KING_MOVES[_sq].append(_nf + _nr * 8)

# Precomputed castling-right masks when a square is moved from or captured on
_CASTLE_MASK = [0xF] * 64
_CASTLE_MASK[0] &= ~WQ_CASTLE
_CASTLE_MASK[4] &= ~(WK_CASTLE | WQ_CASTLE)
_CASTLE_MASK[7] &= ~WK_CASTLE
_CASTLE_MASK[56] &= ~BQ_CASTLE
_CASTLE_MASK[60] &= ~(BK_CASTLE | BQ_CASTLE)
_CASTLE_MASK[63] &= ~BK_CASTLE

# Deterministic Zobrist keys (stable across spawned worker processes)
_rng = random.Random(0xC4E55A11)
_Z_PIECE = [[[_rng.getrandbits(64) for _ in range(64)] for _ in range(7)] for _ in range(2)]
_Z_TURN = _rng.getrandbits(64)
_Z_CASTLE = [_rng.getrandbits(64) for _ in range(16)]
_Z_EP = [_rng.getrandbits(64) for _ in range(8)]


def sq_name(sq):
    return "abcdefgh"[sq & 7] + "12345678"[sq >> 3]


def parse_sq(name):
    if len(name) != 2:
        return None
    f = ord(name[0]) - 97
    r = ord(name[1]) - 49
    if 0 <= f < 8 and 0 <= r < 8:
        return f + r * 8
    return None


def encode_move(frm, to, promo=0):
    return frm | (to << 6) | (promo << 12)


def uci(m):
    s = sq_name(m & 63) + sq_name((m >> 6) & 63)
    promo = m >> 12
    if promo:
        s += _CHAR_FROM_PIECE[promo]
    return s


def _has_ep_capturer(board, ep, turn):
    """True when the side to move has a pawn adjacent to the en passant target's captured pawn."""
    if ep == -1:
        return False
    f = ep & 7
    pr = (ep >> 3) - turn
    if not (0 <= pr < 8):
        return False
    pawn = turn * PAWN
    if f > 0 and board[(f - 1) + pr * 8] == pawn:
        return True
    if f < 7 and board[(f + 1) + pr * 8] == pawn:
        return True
    return False


class Position:
    __slots__ = ("board", "turn", "castling", "ep", "halfmove", "fullmove", "king", "hash", "hashes", "_stack")

    def __init__(self, fen=START_FEN):
        self.board = [0] * 64
        self.turn = WHITE
        self.castling = 0
        self.ep = -1
        self.halfmove = 0
        self.fullmove = 1
        self.king = [4, 60]
        self.hash = 0
        self.hashes = []
        self._stack = []
        self.set_fen(fen if fen else START_FEN)

    def copy(self):
        p = Position.__new__(Position)
        p.board = self.board[:]
        p.turn = self.turn
        p.castling = self.castling
        p.ep = self.ep
        p.halfmove = self.halfmove
        p.fullmove = self.fullmove
        p.king = [self.king[0], self.king[1]]
        p.hash = self.hash
        p.hashes = self.hashes[:]
        p._stack = []
        return p

    # ------------------------------------------------------------------ FEN
    def set_fen(self, fen):
        parts = fen.strip().split()
        if len(parts) < 4:
            raise ValueError(f"Invalid FEN: {fen!r}")
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise ValueError(f"Invalid FEN board: {fen!r}")
        board = [0] * 64
        king = [-1, -1]
        for r_idx, row in enumerate(rows):
            rank = 7 - r_idx
            file = 0
            for ch in row:
                if ch.isdigit():
                    file += int(ch)
                else:
                    lower = ch.lower()
                    pt = _PIECE_FROM_CHAR.get(lower)
                    if pt is None or file >= 8:
                        raise ValueError(f"Invalid FEN char {ch!r} in {fen!r}")
                    color = WHITE if ch.isupper() else BLACK
                    sq = file + rank * 8
                    board[sq] = color * pt
                    if pt == KING:
                        king[0 if color == WHITE else 1] = sq
                    file += 1
            if file != 8:
                raise ValueError(f"Invalid FEN rank width in {fen!r}")
        self.board = board
        self.king = king
        self.turn = WHITE if parts[1] == "w" else BLACK
        c = 0
        cs = parts[2]
        if "K" in cs:
            c |= WK_CASTLE
        if "Q" in cs:
            c |= WQ_CASTLE
        if "k" in cs:
            c |= BK_CASTLE
        if "q" in cs:
            c |= BQ_CASTLE
        self.castling = c
        self.ep = -1 if parts[3] == "-" else (parse_sq(parts[3]) if parse_sq(parts[3]) is not None else -1)
        self.halfmove = int(parts[4]) if len(parts) > 4 else 0
        self.fullmove = int(parts[5]) if len(parts) > 5 else 1
        self.hash = self._compute_hash()
        self.hashes = [self.hash]
        self._stack = []

    def fen(self):
        rows = []
        board = self.board
        for rank in range(7, -1, -1):
            empty = 0
            row = []
            base = rank * 8
            for file in range(8):
                p = board[base + file]
                if p == 0:
                    empty += 1
                else:
                    if empty:
                        row.append(str(empty))
                        empty = 0
                    ch = _CHAR_FROM_PIECE[abs(p)]
                    row.append(ch.upper() if p > 0 else ch)
            if empty:
                row.append(str(empty))
            rows.append("".join(row))
        cs = ""
        if self.castling & WK_CASTLE:
            cs += "K"
        if self.castling & WQ_CASTLE:
            cs += "Q"
        if self.castling & BK_CASTLE:
            cs += "k"
        if self.castling & BQ_CASTLE:
            cs += "q"
        if not cs:
            cs = "-"
        ep = sq_name(self.ep) if self.ep != -1 else "-"
        turn = "w" if self.turn == WHITE else "b"
        return f"{'/'.join(rows)} {turn} {cs} {ep} {self.halfmove} {self.fullmove}"

    def _compute_hash(self):
        h = 0
        board = self.board
        for sq in range(64):
            p = board[sq]
            if p:
                ci = 0 if p > 0 else 1
                h ^= _Z_PIECE[ci][abs(p)][sq]
        if self.turn == BLACK:
            h ^= _Z_TURN
        h ^= _Z_CASTLE[self.castling]
        if _has_ep_capturer(board, self.ep, self.turn):
            h ^= _Z_EP[self.ep & 7]
        return h

    # -------------------------------------------------------------- attacks
    def is_attacked(self, sq, by_color):
        board = self.board
        f, r = sq & 7, sq >> 3

        # Pawns
        pr = r - by_color
        if 0 <= pr < 8:
            ep = by_color * PAWN
            base = pr * 8
            if f > 0 and board[base + f - 1] == ep:
                return True
            if f < 7 and board[base + f + 1] == ep:
                return True

        # Knights
        en = by_color * KNIGHT
        for nsq in _KNIGHT_MOVES[sq]:
            if board[nsq] == en:
                return True

        # King
        ek = by_color * KING
        for ksq in _KING_MOVES[sq]:
            if board[ksq] == ek:
                return True

        # Diagonals (bishop / queen)
        eb = by_color * BISHOP
        eq = by_color * QUEEN
        for df, dr in _BISHOP_DIRS:
            nf, nr = f + df, r + dr
            while 0 <= nf < 8 and 0 <= nr < 8:
                p = board[nf + nr * 8]
                if p:
                    if p == eb or p == eq:
                        return True
                    break
                nf += df
                nr += dr

        # Orthogonals (rook / queen)
        er = by_color * ROOK
        for df, dr in _ROOK_DIRS:
            nf, nr = f + df, r + dr
            while 0 <= nf < 8 and 0 <= nr < 8:
                p = board[nf + nr * 8]
                if p:
                    if p == er or p == eq:
                        return True
                    break
                nf += df
                nr += dr

        return False

    def in_check(self, color=None):
        us = self.turn if color is None else color
        ksq = self.king[0 if us == WHITE else 1]
        if ksq < 0:
            return False
        return self.is_attacked(ksq, -us)

    # -------------------------------------------------------------- movegen
    def _pseudo_legal(self, captures_only=False):
        moves = []
        board = self.board
        us = self.turn
        them = -us
        ep = self.ep
        add = moves.append

        for sq in range(64):
            p = board[sq]
            if p * us <= 0:
                continue
            pt = abs(p)
            f, r = sq & 7, sq >> 3

            if pt == PAWN:
                nr = r + us
                if 0 <= nr < 8:
                    promo_rank = (us == WHITE and nr == 7) or (us == BLACK and nr == 0)
                    # Captures (including en passant)
                    for df in (-1, 1):
                        nf = f + df
                        if 0 <= nf < 8:
                            to = nf + nr * 8
                            tp = board[to]
                            if tp * them > 0:
                                if promo_rank:
                                    for pr in _PROMO_TYPES:
                                        add(sq | (to << 6) | (pr << 12))
                                else:
                                    add(sq | (to << 6))
                            elif to == ep:
                                add(sq | (to << 6))
                    # Forward pushes
                    one = f + nr * 8
                    if board[one] == 0:
                        if promo_rank:
                            for pr in _PROMO_TYPES:
                                add(sq | (one << 6) | (pr << 12))
                        elif not captures_only:
                            add(sq | (one << 6))
                            start_rank = 1 if us == WHITE else 6
                            if r == start_rank:
                                two = f + (nr + us) * 8
                                if board[two] == 0:
                                    add(sq | (two << 6))

            elif pt == KNIGHT:
                for to in _KNIGHT_MOVES[sq]:
                    tp = board[to]
                    if tp * us <= 0:
                        if not captures_only or tp != 0:
                            add(sq | (to << 6))

            elif pt == KING:
                for to in _KING_MOVES[sq]:
                    tp = board[to]
                    if tp * us <= 0:
                        if not captures_only or tp != 0:
                            add(sq | (to << 6))
                if not captures_only:
                    if us == WHITE and sq == 4:
                        if (self.castling & WK_CASTLE) and board[5] == 0 and board[6] == 0 and board[7] == ROOK:
                            if not self.is_attacked(4, BLACK) and not self.is_attacked(5, BLACK) and not self.is_attacked(6, BLACK):
                                add(4 | (6 << 6))
                        if (self.castling & WQ_CASTLE) and board[3] == 0 and board[2] == 0 and board[1] == 0 and board[0] == ROOK:
                            if not self.is_attacked(4, BLACK) and not self.is_attacked(3, BLACK) and not self.is_attacked(2, BLACK):
                                add(4 | (2 << 6))
                    elif us == BLACK and sq == 60:
                        if (self.castling & BK_CASTLE) and board[61] == 0 and board[62] == 0 and board[63] == -ROOK:
                            if not self.is_attacked(60, WHITE) and not self.is_attacked(61, WHITE) and not self.is_attacked(62, WHITE):
                                add(60 | (62 << 6))
                        if (self.castling & BQ_CASTLE) and board[59] == 0 and board[58] == 0 and board[57] == 0 and board[56] == -ROOK:
                            if not self.is_attacked(60, WHITE) and not self.is_attacked(59, WHITE) and not self.is_attacked(58, WHITE):
                                add(60 | (58 << 6))

            else:
                dirs = _BISHOP_DIRS if pt == BISHOP else (_ROOK_DIRS if pt == ROOK else _QUEEN_DIRS)
                for df, dr in dirs:
                    nf, nr = f + df, r + dr
                    while 0 <= nf < 8 and 0 <= nr < 8:
                        to = nf + nr * 8
                        tp = board[to]
                        if tp == 0:
                            if not captures_only:
                                add(sq | (to << 6))
                        else:
                            if tp * them > 0:
                                add(sq | (to << 6))
                            break
                        nf += df
                        nr += dr

        return moves

    def legal_moves(self, captures_only=False):
        us = self.turn
        out = []
        for m in self._pseudo_legal(captures_only):
            self.make(m)
            if not self.in_check(us):
                out.append(m)
            self.unmake()
        return out

    def has_legal_move(self):
        us = self.turn
        for m in self._pseudo_legal(False):
            self.make(m)
            ok = not self.in_check(us)
            self.unmake()
            if ok:
                return True
        return False

    # --------------------------------------------------------- make / unmake
    def make(self, m):
        board = self.board
        us = self.turn
        ci = 0 if us == WHITE else 1
        ei = 1 - ci
        frm = m & 63
        to = (m >> 6) & 63
        promo = m >> 12
        piece = board[frm]
        pt = abs(piece)
        cap = board[to]
        ep_cap_sq = -1

        old_castling = self.castling
        old_ep = self.ep
        old_half = self.halfmove
        old_full = self.fullmove
        old_hash = self.hash
        old_king = self.king[ci]

        self._stack.append((m, piece, cap, ep_cap_sq, old_castling, old_ep, old_half, old_full, old_hash, old_king))

        h = old_hash
        if _has_ep_capturer(board, old_ep, us):
            h ^= _Z_EP[old_ep & 7]
        h ^= _Z_CASTLE[old_castling]

        # Remove moving piece from origin
        h ^= _Z_PIECE[ci][pt][frm]
        board[frm] = 0

        # Remove captured piece
        if cap:
            h ^= _Z_PIECE[ei][abs(cap)][to]
        elif pt == PAWN and to == old_ep:
            ep_cap_sq = to - 8 * us
            cap = board[ep_cap_sq]
            board[ep_cap_sq] = 0
            h ^= _Z_PIECE[ei][PAWN][ep_cap_sq]
            # Update undo record with en passant capture square & piece
            self._stack[-1] = (m, piece, cap, ep_cap_sq, old_castling, old_ep, old_half, old_full, old_hash, old_king)

        # Place moving/promoted piece on destination
        placed_pt = promo if promo else pt
        board[to] = us * placed_pt
        h ^= _Z_PIECE[ci][placed_pt][to]

        # King & castling rook handling
        if pt == KING:
            self.king[ci] = to
            if abs(to - frm) == 2:
                if to > frm:
                    rf, rt = frm + 3, frm + 1
                else:
                    rf, rt = frm - 4, frm - 1
                rook = board[rf]
                board[rf] = 0
                board[rt] = rook
                h ^= _Z_PIECE[ci][ROOK][rf] ^ _Z_PIECE[ci][ROOK][rt]

        # Update castling rights
        self.castling = old_castling & _CASTLE_MASK[frm] & _CASTLE_MASK[to]
        h ^= _Z_CASTLE[self.castling]

        # Update en passant square
        if pt == PAWN and abs(to - frm) == 16:
            self.ep = (frm + to) >> 1
        else:
            self.ep = -1

        # Update clocks & turn
        if pt == PAWN or cap:
            self.halfmove = 0
        else:
            self.halfmove = old_half + 1
        if us == BLACK:
            self.fullmove = old_full + 1
        self.turn = -us
        h ^= _Z_TURN
        if _has_ep_capturer(board, self.ep, self.turn):
            h ^= _Z_EP[self.ep & 7]

        self.hash = h
        self.hashes.append(h)

    def unmake(self):
        m, piece, cap, ep_cap_sq, old_castling, old_ep, old_half, old_full, old_hash, old_king = self._stack.pop()
        board = self.board
        self.turn = -self.turn
        us = self.turn
        ci = 0 if us == WHITE else 1
        frm = m & 63
        to = (m >> 6) & 63
        pt = abs(piece)

        board[frm] = piece
        if ep_cap_sq != -1:
            board[to] = 0
            board[ep_cap_sq] = cap
        else:
            board[to] = cap

        if pt == KING:
            self.king[ci] = old_king
            if abs(to - frm) == 2:
                if to > frm:
                    rf, rt = frm + 3, frm + 1
                else:
                    rf, rt = frm - 4, frm - 1
                board[rf] = board[rt]
                board[rt] = 0

        self.castling = old_castling
        self.ep = old_ep
        self.halfmove = old_half
        self.fullmove = old_full
        self.hash = old_hash
        self.hashes.pop()

    # -------------------------------------------------------- move lookup/SAN
    def find_move(self, frm, to, promo=0):
        for m in self.legal_moves():
            if (m & 63) == frm and ((m >> 6) & 63) == to and (m >> 12) == promo:
                return m
        return None

    def parse_uci(self, text):
        if not text:
            return None
        s = text.strip().lower()
        if len(s) not in (4, 5):
            return None
        frm = parse_sq(s[0:2])
        to = parse_sq(s[2:4])
        if frm is None or to is None:
            return None
        promo = 0
        if len(s) == 5:
            promo = _PIECE_FROM_CHAR.get(s[4], 0)
            if promo not in _PROMO_TYPES:
                return None
        return self.find_move(frm, to, promo)

    def san(self, m):
        frm = m & 63
        to = (m >> 6) & 63
        promo = m >> 12
        piece = self.board[frm]
        pt = abs(piece)
        is_ep = pt == PAWN and (frm & 7) != (to & 7) and self.board[to] == 0
        is_cap = self.board[to] != 0 or is_ep

        if pt == KING and abs(to - frm) == 2:
            base = "O-O" if to > frm else "O-O-O"
        elif pt == PAWN:
            if is_cap:
                base = "abcdefgh"[frm & 7] + "x" + sq_name(to)
            else:
                base = sq_name(to)
            if promo:
                base += "=" + _SAN_CHAR[promo]
        else:
            disambig = ""
            same_file = False
            same_rank = False
            other_found = False
            for o in self.legal_moves():
                if o == m:
                    continue
                ofrm = o & 63
                oto = (o >> 6) & 63
                if oto == to and self.board[ofrm] == piece:
                    other_found = True
                    if (ofrm & 7) == (frm & 7):
                        same_file = True
                    if (ofrm >> 3) == (frm >> 3):
                        same_rank = True
            if other_found:
                if not same_file:
                    disambig = "abcdefgh"[frm & 7]
                elif not same_rank:
                    disambig = "12345678"[frm >> 3]
                else:
                    disambig = sq_name(frm)
            base = _SAN_CHAR[pt] + disambig + ("x" if is_cap else "") + sq_name(to)

        self.make(m)
        chk = self.in_check()
        mate = chk and not self.has_legal_move()
        self.unmake()
        if mate:
            return base + "#"
        if chk:
            return base + "+"
        return base

    # -------------------------------------------------------------- outcomes
    def is_insufficient_material(self):
        board = self.board
        minors = []
        for sq in range(64):
            p = board[sq]
            if not p:
                continue
            pt = abs(p)
            if pt == PAWN or pt == ROOK or pt == QUEEN:
                return False
            if pt == BISHOP or pt == KNIGHT:
                minors.append((pt, p > 0, ((sq & 7) + (sq >> 3)) & 1))
        if len(minors) <= 1:
            return True
        if len(minors) == 2:
            # K+B vs K+B on same-colored squares
            (t1, _, c1), (t2, _, c2) = minors
            if t1 == BISHOP and t2 == BISHOP and c1 == c2:
                return True
        return False

    def is_repetition(self, count=3):
        cur = self.hash
        hashes = self.hashes
        # Only need to check positions since the last irreversible move
        stop = max(0, len(hashes) - 1 - self.halfmove)
        hits = 1
        # Same side to move appears every 2 plies
        for i in range(len(hashes) - 3, stop - 1, -2):
            if hashes[i] == cur:
                hits += 1
                if hits >= count:
                    return True
        return False

    def outcome(self):
        if not self.has_legal_move():
            if self.in_check():
                return ("checkmate", -self.turn)
            return ("stalemate", 0)
        if self.halfmove >= 100:
            return ("50-move rule", 0)
        if self.is_repetition(3):
            return ("threefold repetition", 0)
        if self.is_insufficient_material():
            return ("insufficient material", 0)
        return None
