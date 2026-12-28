"""Built-in chess bots and external UCI engine (Stockfish / custom) integration."""
import os
import platform
import random
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

from engine import (Position, WHITE, BLACK, PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING, uci)

LEVEL_NAMES = {
    1: "Novice",
    2: "Casual",
    3: "Club",
    4: "Strong",
    5: "Master",
}


@dataclass(frozen=True)
class Bot:
    id: str
    name: str
    level: int
    tagline: str
    color: tuple
    kind: str  # "builtin" or "stockfish"


BOTS = [
    Bot("pip", "Pip", 1, "Plays fast and happily leaves pieces hanging.", (122, 232, 206), "builtin"),
    Bot("milo", "Milo", 2, "Grabs free material and knows simple tactics.", (102, 196, 255), "builtin"),
    Bot("aria", "Aria", 3, "Balanced positional play with careful tactics.", (172, 138, 255), "builtin"),
    Bot("kora", "Kora", 4, "Searches deeper and punishes loose moves.", (255, 190, 102), "builtin"),
    Bot("nova", "Nova", 5, "Sharp alpha-beta search with endgame sense.", (255, 128, 152), "builtin"),
    Bot("sf_easy", "Breeze", 3, "External UCI engine tuned for friendly games.", (110, 224, 160), "stockfish"),
    Bot("sf_mid", "Pulse", 4, "Strong external engine at club-level strength.", (92, 214, 240), "stockfish"),
    Bot("sf_max", "Apex", 5, "Full-strength external engine calculation.", (255, 108, 128), "stockfish"),
]

_BOT_BY_ID = {b.id: b for b in BOTS}

# ------------------------------------------------------------------ UCI support
IS_ANDROID = ("ANDROID_ARGUMENT" in os.environ) or ("ANDROID_PRIVATE" in os.environ)

_COMMON_SF_PATHS = (
    "/usr/games/stockfish",
    "/usr/local/bin/stockfish",
    "/usr/bin/stockfish",
    "/opt/homebrew/bin/stockfish",
    "/snap/bin/stockfish",
)


def _popen_kwargs():
    """Extra subprocess.Popen kwargs (hide console flash on Windows)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _is_executable_file(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _android_native_lib_dir():
    """Return Android nativeLibraryDir (where libstockfish.so is executable on API 29+)."""
    if not IS_ANDROID:
        return None
    try:
        from jnius import autoclass
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        if activity is not None:
            return activity.getApplicationInfo().nativeLibraryDir
    except Exception:
        pass
    return None


def _bundled_stockfish_candidates():
    """Return candidate paths for a Stockfish binary bundled with this app."""
    cands = []
    names = ("stockfish.exe", "stockfish") if os.name == "nt" else ("stockfish", "libstockfish.so", "stockfish.exe")

    if IS_ANDROID:
        native_dir = _android_native_lib_dir()
        if native_dir:
            cands.append(os.path.join(native_dir, "libstockfish.so"))
            cands.append(os.path.join(native_dir, "stockfish"))
        private = os.environ.get("ANDROID_PRIVATE")
        if private:
            for n in ("libstockfish.so", "stockfish"):
                cands.append(os.path.join(private, n))
                cands.append(os.path.join(private, "app", n))

    # PyInstaller onefile / onedir extraction directory
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        for n in names:
            cands.append(os.path.join(meipass, n))
            cands.append(os.path.join(meipass, "stockfish", n))

    # Next to frozen executable
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        for n in names:
            cands.append(os.path.join(exe_dir, n))
            cands.append(os.path.join(exe_dir, "stockfish", n))

    # Source / dev layout: assets/stockfish/<platform>/stockfish[.exe]
    base_dir = os.path.dirname(os.path.abspath(__file__))
    mach = (platform.machine() or "").lower()
    if sys.platform == "win32":
        plat_dirs = ("windows-x86_64", "windows-arm64") if "arm" not in mach else ("windows-arm64", "windows-x86_64")
    elif sys.platform == "darwin":
        plat_dirs = ("macos-universal", "macos-arm64", "macos-x86_64")
    elif IS_ANDROID:
        plat_dirs = ("android-arm64", "linux-arm64")
    else:
        if "aarch64" in mach or "arm64" in mach:
            plat_dirs = ("linux-arm64",)
        else:
            plat_dirs = ("linux-x86_64",)

    for pd in plat_dirs:
        for n in names:
            cands.append(os.path.join(base_dir, "assets", "stockfish", pd, n))
    for n in names:
        cands.append(os.path.join(base_dir, "assets", "stockfish", n))

    return cands


def find_stockfish(custom_path=None):
    """Return a usable UCI engine executable path (custom_path > bundled > PATH > common), or None."""
    if custom_path:
        expanded = os.path.expanduser(str(custom_path).strip())
        if _is_executable_file(expanded):
            return expanded
        found = shutil.which(expanded)
        if found:
            return found
        return None
    for path in _bundled_stockfish_candidates():
        if _is_executable_file(path):
            return path
    found = shutil.which("stockfish")
    if found:
        return found
    for path in _COMMON_SF_PATHS:
        if _is_executable_file(path):
            return path
    return None


class _LineReader:
    """Deadline-aware line reader over an unbuffered binary pipe (avoids TextIOWrapper + select stalls)."""

    def __init__(self, stream):
        self.stream = stream
        self.buf = bytearray()
        self.eof = False

    def readline(self, deadline):
        if self.stream is None:
            return None
        try:
            import select
            has_select = hasattr(select, "select")
        except Exception:
            has_select = False
            select = None

        while True:
            nl = self.buf.find(b"\n")
            if nl != -1:
                line = bytes(self.buf[:nl + 1])
                del self.buf[:nl + 1]
                return line.decode("utf-8", errors="replace")
            if self.eof:
                if self.buf:
                    line = bytes(self.buf)
                    self.buf.clear()
                    return line.decode("utf-8", errors="replace")
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if has_select:
                try:
                    ready, _, _ = select.select([self.stream], [], [], remaining)
                    if not ready:
                        return None
                except Exception:
                    pass
            try:
                chunk = os.read(self.stream.fileno(), 4096)
            except Exception:
                return None
            if not chunk:
                self.eof = True
                continue
            self.buf.extend(chunk)


def _send_line(proc, cmd):
    proc.stdin.write((cmd + "\n").encode("utf-8"))
    proc.stdin.flush()


def _shutdown_proc(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None and proc.stdin is not None:
            _send_line(proc, "quit")
    except Exception:
        pass
    try:
        proc.wait(timeout=0.4)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=0.4)
        except Exception:
            pass


def validate_uci_engine(path, timeout=4.0):
    """Test whether `path` is a working UCI chess engine.

    Returns (ok: bool, engine_name: str, error: str).
    """
    expanded = os.path.expanduser(str(path).strip().strip('"').strip("'"))
    if not expanded:
        return False, "", "Please enter a path to an engine binary."
    resolved = expanded if os.path.isfile(expanded) else shutil.which(expanded)
    if not resolved:
        return False, "", "File not found."
    if not os.access(resolved, os.X_OK):
        return False, "", "File is not executable (try chmod +x)."

    proc = None
    try:
        proc = subprocess.Popen(
            [resolved],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            **_popen_kwargs(),
        )
        reader = _LineReader(proc.stdout)
        _send_line(proc, "uci")
        deadline = time.monotonic() + timeout
        name = os.path.basename(resolved)
        got_ok = False
        while time.monotonic() < deadline:
            line = reader.readline(deadline)
            if line is None:
                break
            s = line.strip()
            if s.startswith("id name "):
                parsed = s[8:].strip()
                if parsed:
                    name = parsed
            elif s == "uciok":
                got_ok = True
                break
        if not got_ok:
            return False, "", "Engine did not respond with 'uciok'."
        return True, name, ""
    except PermissionError:
        return False, "", "Permission denied."
    except OSError as exc:
        return False, "", f"Could not launch engine: {exc}"
    finally:
        _shutdown_proc(proc)


_UCI_PROFILES = {
    "sf_easy": {"skill": 2, "elo": 1350, "movetime": 180, "depth": 5},
    "sf_mid": {"skill": 10, "elo": 1850, "movetime": 450, "depth": 10},
    "sf_max": {"skill": 20, "elo": None, "movetime": 900, "depth": None},
}


def _uci_choose_move(fen, bot_id, sf_path):
    if not sf_path:
        return None
    profile = _UCI_PROFILES.get(bot_id, _UCI_PROFILES["sf_mid"])
    movetime = profile["movetime"]
    proc = None
    try:
        proc = subprocess.Popen(
            [sf_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            **_popen_kwargs(),
        )
        reader = _LineReader(proc.stdout)
        send = lambda cmd: _send_line(proc, cmd)

        send("uci")
        deadline = time.monotonic() + 5.0
        options = set()
        got_uci = False
        while time.monotonic() < deadline:
            line = reader.readline(deadline)
            if line is None:
                return None
            s = line.strip()
            if s.startswith("option name "):
                name_part = s[12:].split(" type ", 1)[0].strip().lower()
                options.add(name_part)
            elif s == "uciok":
                got_uci = True
                break
        if not got_uci:
            return None

        if profile["elo"] is not None and "uci_limitstrength" in options and "uci_elo" in options:
            send("setoption name UCI_LimitStrength value true")
            send(f"setoption name UCI_Elo value {profile['elo']}")
        elif "skill level" in options:
            send(f"setoption name Skill Level value {profile['skill']}")

        send("isready")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            line = reader.readline(deadline)
            if line is None:
                return None
            if line.strip() == "readyok":
                break

        send(f"position fen {fen}")
        if profile["depth"] is not None:
            send(f"go movetime {movetime} depth {profile['depth']}")
        else:
            send(f"go movetime {movetime}")

        deadline = time.monotonic() + max(6.0, movetime / 1000.0 + 5.0)
        while time.monotonic() < deadline:
            line = reader.readline(deadline)
            if line is None:
                return None
            s = line.strip()
            if s.startswith("bestmove "):
                parts = s.split()
                if len(parts) >= 2 and parts[1] not in ("(none)", "0000"):
                    return parts[1]
                return None
        return None
    except Exception:
        return None
    finally:
        _shutdown_proc(proc)


# --------------------------------------------------------------- built-in bot
_VAL = {0: 0, PAWN: 100, KNIGHT: 320, BISHOP: 330, ROOK: 500, QUEEN: 900, KING: 20000}

# Piece-square tables from White's perspective (index 0 = a1, 56 = a8).
_PST_PAWN = [
    0,  0,  0,  0,  0,  0,  0,  0,
    5, 10, 10, -20, -20, 10, 10,  5,
    5, -5, -10,  0,  0, -10, -5,  5,
    0,  0,  0, 22, 22,  0,  0,  0,
    5,  5, 10, 27, 27, 10,  5,  5,
    10, 10, 20, 32, 32, 20, 10, 10,
    50, 50, 50, 50, 50, 50, 50, 50,
    0,  0,  0,  0,  0,  0,  0,  0,
]

_PST_KNIGHT = [
    -50, -40, -30, -30, -30, -30, -40, -50,
    -40, -20,   0,   5,   5,   0, -20, -40,
    -30,   5,  12,  16,  16,  12,   5, -30,
    -30,   5,  16,  22,  22,  16,   5, -30,
    -30,   0,  16,  22,  22,  16,   0, -30,
    -30,   5,  12,  16,  16,  12,   5, -30,
    -40, -20,   0,   0,   0,   0, -20, -40,
    -50, -40, -30, -30, -30, -30, -40, -50,
]

_PST_BISHOP = [
    -20, -10, -10, -10, -10, -10, -10, -20,
    -10,   5,   0,   0,   0,   0,   5, -10,
    -10,  10,  10,  10,  10,  10,  10, -10,
    -10,   0,  10,  12,  12,  10,   0, -10,
    -10,   5,   5,  12,  12,   5,   5, -10,
    -10,   0,   5,  10,  10,   5,   0, -10,
    -10,   0,   0,   0,   0,   0,   0, -10,
    -20, -10, -10, -10, -10, -10, -10, -20,
]

_PST_ROOK = [
    0,  0,  4,  8,  8,  4,  0,  0,
    -5, 0,  0,  0,  0,  0,  0, -5,
    -5, 0,  0,  0,  0,  0,  0, -5,
    -5, 0,  0,  0,  0,  0,  0, -5,
    -5, 0,  0,  0,  0,  0,  0, -5,
    -5, 0,  0,  0,  0,  0,  0, -5,
    5, 10, 10, 10, 10, 10, 10,  5,
    0,  0,  0,  0,  0,  0,  0,  0,
]

_PST_QUEEN = [
    -20, -10, -10, -5, -5, -10, -10, -20,
    -10,   0,   5,  0,  0,   0,   0, -10,
    -10,   5,   5,  5,  5,   5,   0, -10,
    0,     0,   5,  5,  5,   5,   0,  -5,
    -5,    0,   5,  5,  5,   5,   0,  -5,
    -10,   0,   5,  5,  5,   5,   0, -10,
    -10,   0,   0,  0,  0,   0,   0, -10,
    -20, -10, -10, -5, -5, -10, -10, -20,
]

_PST_KING_MG = [
    20,  30,  10,   0,   0,  10,  30,  20,
    20,  20,   0,   0,   0,   0,  20,  20,
    -10, -20, -20, -20, -20, -20, -20, -10,
    -20, -30, -30, -40, -40, -30, -30, -20,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
]

_PST_KING_EG = [
    -50, -30, -30, -30, -30, -30, -30, -50,
    -30, -20,   0,   0,   0,   0, -20, -30,
    -30, -10,  20,  30,  30,  20, -10, -30,
    -30, -10,  30,  40,  40,  30, -10, -30,
    -30, -10,  30,  40,  40,  30, -10, -30,
    -30, -10,  20,  30,  30,  20, -10, -30,
    -30, -20, -10,   0,   0, -10, -20, -30,
    -50, -40, -30, -20, -20, -30, -40, -50,
]

_PST = {
    PAWN: _PST_PAWN,
    KNIGHT: _PST_KNIGHT,
    BISHOP: _PST_BISHOP,
    ROOK: _PST_ROOK,
    QUEEN: _PST_QUEEN,
}

# Small safe opening book keyed by placement + turn + castling
_OPENING_BOOK = {
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq": ("e2e4", "d2d4", "c2c4", "g1f3"),
    "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq": ("e7e5", "c7c5", "e7e6", "c7c6"),
    "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq": ("d7d5", "g8f6", "e7e6"),
    "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq": ("g1f3", "b1c3", "f1c4"),
    "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq": ("b8c6", "g8f6"),
    "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq": ("f1b5", "f1c4", "d2d4"),
    "rnbqkbnr/ppp1pppp/8/3p4/3P4/8/PPP1PPPP/RNBQKBNR w KQkq": ("c2c4", "g1f3", "c1f4"),
    "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq": ("g1f3", "b1c3"),
}

_MATE_SCORE = 30000


def _evaluate(pos):
    board = pos.board
    score = 0
    phase = 0
    wb = 0
    bb = 0
    w_king_mg = 0
    w_king_eg = 0
    b_king_mg = 0
    b_king_eg = 0
    for sq in range(64):
        p = board[sq]
        if not p:
            continue
        pt = abs(p)
        val = _VAL[pt]
        if p > 0:
            if pt == KING:
                w_king_mg = _PST_KING_MG[sq]
                w_king_eg = _PST_KING_EG[sq]
            else:
                score += val + _PST[pt][sq]
                if pt == BISHOP:
                    wb += 1
                    phase += 1
                elif pt == KNIGHT:
                    phase += 1
                elif pt == ROOK:
                    phase += 2
                elif pt == QUEEN:
                    phase += 4
        else:
            msq = sq ^ 56  # mirror rank for Black
            if pt == KING:
                b_king_mg = _PST_KING_MG[msq]
                b_king_eg = _PST_KING_EG[msq]
            else:
                score -= val + _PST[pt][msq]
                if pt == BISHOP:
                    bb += 1
                    phase += 1
                elif pt == KNIGHT:
                    phase += 1
                elif pt == ROOK:
                    phase += 2
                elif pt == QUEEN:
                    phase += 4
    if wb >= 2:
        score += 28
    if bb >= 2:
        score -= 28
    mg_w = min(24, phase)
    eg_w = 24 - mg_w
    score += ((w_king_mg - b_king_mg) * mg_w + (w_king_eg - b_king_eg) * eg_w) // 24
    return score if pos.turn == WHITE else -score


class _SearchTimeout(Exception):
    pass


class _Searcher:
    def __init__(self, deadline, rep_counts):
        self.deadline = deadline
        self.rep_counts = rep_counts
        self.nodes = 0
        self.killers = {}

    def _check_time(self):
        self.nodes += 1
        if (self.nodes & 1023) == 0 and time.monotonic() >= self.deadline:
            raise _SearchTimeout()

    def _order(self, pos, moves, ply):
        board = pos.board
        k1, k2 = self.killers.get(ply, (0, 0))
        scored = []
        for m in moves:
            frm = m & 63
            to = (m >> 6) & 63
            promo = m >> 12
            s = 0
            cap = board[to]
            if cap:
                s += 10000 + _VAL[abs(cap)] * 10 - _VAL[abs(board[frm])]
            elif abs(board[frm]) == PAWN and (frm & 7) != (to & 7):
                s += 10900  # en passant capture
            if promo:
                s += 9000 + _VAL[promo] * 4
            if m == k1:
                s += 8000
            elif m == k2:
                s += 7500
            scored.append((s, m))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [m for _, m in scored]

    def qsearch(self, pos, alpha, beta, depth=3):
        self._check_time()
        stand = _evaluate(pos)
        if stand >= beta:
            return beta
        if stand > alpha:
            alpha = stand
        if depth <= 0:
            return alpha
        caps = pos.legal_moves(captures_only=True)
        for m in self._order(pos, caps, -1):
            pos.make(m)
            score = -self.qsearch(pos, -beta, -alpha, depth - 1)
            pos.unmake()
            if score >= beta:
                return beta
            if score > alpha:
                alpha = score
        return alpha

    def negamax(self, pos, depth, alpha, beta, ply):
        self._check_time()
        if ply > 0:
            if pos.halfmove >= 100 or pos.is_insufficient_material():
                return 0
            if self.rep_counts.get(pos.hash, 0) >= 2:
                return 0

        in_chk = pos.in_check()
        if depth <= 0 and not in_chk:
            return self.qsearch(pos, alpha, beta)

        moves = pos.legal_moves()
        if not moves:
            if in_chk:
                return -_MATE_SCORE + ply
            return 0

        if depth <= 0:
            depth = 1

        self.rep_counts[pos.hash] = self.rep_counts.get(pos.hash, 0) + 1
        try:
            best = -_MATE_SCORE - 1
            for m in self._order(pos, moves, ply):
                is_quiet = pos.board[(m >> 6) & 63] == 0 and (m >> 12) == 0
                pos.make(m)
                score = -self.negamax(pos, depth - 1, -beta, -alpha, ply + 1)
                pos.unmake()
                if score > best:
                    best = score
                if score > alpha:
                    alpha = score
                    if alpha >= beta:
                        if is_quiet:
                            prev = self.killers.get(ply, (0, 0))
                            if prev[0] != m:
                                self.killers[ply] = (m, prev[0])
                        break
            return best
        finally:
            self.rep_counts[pos.hash] -= 1
            if self.rep_counts[pos.hash] <= 0:
                del self.rep_counts[pos.hash]

    def search_root(self, pos, max_depth):
        moves = pos.legal_moves()
        if not moves:
            return []
        ordered = self._order(pos, moves, 0)
        best_results = [(0, m) for m in ordered]
        self.rep_counts[pos.hash] = self.rep_counts.get(pos.hash, 0) + 1
        try:
            for d in range(1, max_depth + 1):
                cur = []
                alpha = -_MATE_SCORE - 1
                beta = _MATE_SCORE + 1
                try:
                    for m in ordered:
                        pos.make(m)
                        sc = -self.negamax(pos, d - 1, -beta, -alpha, 1)
                        pos.unmake()
                        cur.append((sc, m))
                        if sc > alpha:
                            alpha = sc
                except _SearchTimeout:
                    break
                cur.sort(key=lambda x: x[0], reverse=True)
                best_results = cur
                ordered = [m for _, m in cur]
                if best_results[0][0] >= _MATE_SCORE - 20:
                    break
        finally:
            self.rep_counts[pos.hash] -= 1
            if self.rep_counts[pos.hash] <= 0:
                del self.rep_counts[pos.hash]
        return best_results


_BUILTIN_PROFILES = {
    "pip":  {"depth": 1, "time": 0.15, "jitter": 140, "blunder": 0.30, "book": False},
    "milo": {"depth": 2, "time": 0.35, "jitter": 55,  "blunder": 0.10, "book": True},
    "aria": {"depth": 3, "time": 0.70, "jitter": 18,  "blunder": 0.00, "book": True},
    "kora": {"depth": 3, "time": 1.10, "jitter": 6,   "blunder": 0.00, "book": True},
    "nova": {"depth": 4, "time": 1.60, "jitter": 0,   "blunder": 0.00, "book": True},
}


def _builtin_choose_move(pos, hashes, bot_id, seed):
    rng = random.Random(seed)
    legal = pos.legal_moves()
    if not legal:
        return None
    if len(legal) == 1:
        return uci(legal[0])

    cfg = _BUILTIN_PROFILES.get(bot_id, _BUILTIN_PROFILES["aria"])

    # Opening book for variety
    if cfg["book"] and pos.fullmove <= 4:
        parts = pos.fen().split()
        key = " ".join(parts[:3])
        cands = _OPENING_BOOK.get(key)
        if cands:
            valid = [pos.parse_uci(c) for c in cands]
            valid = [m for m in valid if m is not None]
            if valid:
                return uci(rng.choice(valid))

    if cfg["blunder"] > 0 and rng.random() < cfg["blunder"]:
        return uci(rng.choice(legal))

    rep_counts = {}
    for h in (hashes or ()):
        rep_counts[h] = rep_counts.get(h, 0) + 1

    searcher = _Searcher(time.monotonic() + cfg["time"], rep_counts)
    results = searcher.search_root(pos, cfg["depth"])
    if not results:
        return uci(rng.choice(legal))

    if cfg["jitter"] > 0 and len(results) > 1:
        top_score = results[0][0]
        if top_score < _MATE_SCORE - 50:
            near = [m for sc, m in results if sc >= top_score - cfg["jitter"]]
            if near:
                return uci(rng.choice(near[:4]))
    return uci(results[0][1])


def warmup():
    """Called in worker processes to preload modules cleanly."""
    return True


def choose_move(fen, hashes, bot_id, seed, sf=None):
    """Return a UCI move string for `bot_id` from `fen`, or None."""
    bot = _BOT_BY_ID.get(bot_id)
    if bot is not None and bot.kind == "stockfish":
        mv = _uci_choose_move(fen, bot_id, sf or find_stockfish())
        if mv:
            pos = Position(fen)
            if pos.parse_uci(mv) is not None:
                return mv
        return None
    pos = Position(fen)
    return _builtin_choose_move(pos, hashes, bot_id, seed)
