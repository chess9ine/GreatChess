"""The interface: menu, game screen, frosted-glass panels and the win / lose / draw effects."""
import json
import math
import multiprocessing
import os
import random
import shutil
import subprocess
import sys
import threading
from concurrent.futures import Future, ProcessPoolExecutor

import pygame

import bots
from engine import (Position, WHITE, BLACK, PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING)
from fx import Particles, Sounds
from gfx import (Background, Glass, PieceSet, Text, aa_circle, aa_rounded_rect, clamp, ease_in_out, ease_out_back,
                 ease_out_cubic, lerp, mix, radial_glow, vignette)

W, H = 1280, 800
SQ = 76
BX, BY = 336, 96                      # top-left corner of the 8x8 board
INK = (236, 241, 255)
MUTED = (164, 174, 200)
GOLD = (255, 214, 102)

IS_ANDROID = ("ANDROID_ARGUMENT" in os.environ) or ("ANDROID_PRIVATE" in os.environ)

if IS_ANDROID:
    SETTINGS_PATH = os.path.join(os.environ.get("ANDROID_PRIVATE", os.path.expanduser("~")), "settings.json")
else:
    SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".config", "minimal-chess", "settings.json")


def resource_path(rel_path):
    """Resolve bundled asset path in both development and PyInstaller builds."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def load_settings():
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except Exception:
        pass


# --------------------------------------------------------------------- bot runner
class BotRunner:
    """Runs bot searches off the main thread (in a separate process when possible)."""

    def __init__(self, use_processes=True, custom_engine=None):
        self.pool = None
        self.current = None
        self.token = 0
        self.custom_engine = custom_engine or None
        self.sf = bots.find_stockfish(self.custom_engine)
        if use_processes:
            try:
                ctx = multiprocessing.get_context("spawn")
                self.pool = ProcessPoolExecutor(max_workers=2, mp_context=ctx)
                self.pool.submit(bots.warmup)
            except Exception:
                self.pool = None

    def set_engine_path(self, custom_path=None):
        self.custom_engine = custom_path or None
        self.sf = bots.find_stockfish(self.custom_engine)
        return self.sf

    def submit(self, fen, hashes, bot_id):
        self.token += 1
        tok = self.token
        seed = random.randrange(1 << 30)
        fut = None
        if self.pool is not None:
            try:
                fut = self.pool.submit(bots.choose_move, fen, hashes, bot_id, seed, self.sf)
            except Exception:
                self.pool = None
        if fut is None:
            fut = Future()

            def work():
                try:
                    fut.set_result(bots.choose_move(fen, hashes, bot_id, seed, self.sf))
                except Exception as exc:      # pragma: no cover
                    fut.set_exception(exc)
            threading.Thread(target=work, daemon=True).start()
        self.current = (tok, fut)
        return tok

    def poll(self):
        """(token, uci-or-None) once the current search has finished, else None."""
        if self.current and self.current[1].done():
            tok, fut = self.current
            self.current = None
            try:
                return tok, fut.result()
            except Exception:
                return tok, None
        return None

    def cancel(self):
        self.current = None

    def shutdown(self):
        if self.pool is not None:
            try:
                self.pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass


# ------------------------------------------------------------------------ widgets
class Button:
    def __init__(self, rect, label, callback, kind="glass", size=17):
        self.rect = pygame.Rect(rect)
        self.label = label
        self.callback = callback
        self.kind = kind                  # "glass", "accent" or "seg"
        self.size = size
        self.enabled = True
        self.visible = True
        self.selected = False
        self.hover = 0.0
        self.accent = (255, 255, 255)

    def update(self, dt, mouse):
        target = 1.0 if (self.visible and self.enabled and self.rect.collidepoint(mouse)) else 0.0
        self.hover += (target - self.hover) * min(1.0, dt * 14)

    def hit(self, pos):
        return self.visible and self.enabled and self.rect.collidepoint(pos)

    def draw(self, dst, text, alpha=255):
        if not self.visible:
            return
        r = self.rect
        lvl = int(self.hover * 5 + 0.5)
        radius = r.h // 2
        if self.kind == "accent":
            col = self.accent
            fill = (col[0], col[1], col[2], 205 + lvl * 10)
            ink = (18, 22, 40)
            ring = (255, 255, 255, 90)
        elif self.kind == "seg" and self.selected:
            col = self.accent
            fill = (col[0], col[1], col[2], 70 + lvl * 8)
            ink = INK
            ring = (col[0], col[1], col[2], 220)
        else:
            fill = (255, 255, 255, 20 + lvl * 13)
            ink = INK
            ring = (255, 255, 255, 62 + lvl * 16)
        if not self.enabled:
            fill = (fill[0], fill[1], fill[2], max(8, fill[3] // 3))
            ink = MUTED
            ring = (ring[0], ring[1], ring[2], 28)
        y = r.y - (1 if lvl >= 3 else 0)
        body = aa_rounded_rect(r.w, r.h, radius, fill)
        edge = aa_rounded_rect(r.w, r.h, radius, ring, 1)
        if alpha < 255:
            body.set_alpha(alpha)
            edge.set_alpha(alpha)
        dst.blit(body, (r.x, y))
        dst.blit(edge, (r.x, y))
        if alpha < 255:
            body.set_alpha(255)
            edge.set_alpha(255)
        text.draw(dst, self.label, self.size, ink, (r.centerx, y + r.h // 2), "center", alpha, bold=self.kind == "accent")


class IconButton:
    """Round glass button with a tiny drawn icon (sound / fullscreen)."""

    def __init__(self, center, kind, callback):
        self.rect = pygame.Rect(center[0] - 19, center[1] - 19, 38, 38)
        self.kind = kind
        self.callback = callback
        self.hover = 0.0
        self.off = False

    def update(self, dt, mouse):
        target = 1.0 if self.rect.collidepoint(mouse) else 0.0
        self.hover += (target - self.hover) * min(1.0, dt * 14)

    def hit(self, pos):
        return self.rect.collidepoint(pos)

    def draw(self, dst):
        r = self.rect
        lvl = int(self.hover * 4 + 0.5)
        dst.blit(aa_circle(19, (255, 255, 255, 20 + lvl * 14)), (r.x, r.y))
        dst.blit(aa_circle(19, (255, 255, 255, 60 + lvl * 16), 1), (r.x, r.y))
        cx, cy = r.center
        c = INK if not self.off else MUTED
        if self.kind == "sound":
            pygame.draw.polygon(dst, c, [(cx - 8, cy - 3), (cx - 3, cy - 3), (cx + 2, cy - 8), (cx + 2, cy + 8),
                                         (cx - 3, cy + 3), (cx - 8, cy + 3)])
            if self.off:
                pygame.draw.line(dst, c, (cx + 5, cy - 4), (cx + 11, cy + 4), 2)
                pygame.draw.line(dst, c, (cx + 11, cy - 4), (cx + 5, cy + 4), 2)
            else:
                pygame.draw.line(dst, c, (cx + 6, cy - 4), (cx + 8, cy - 1), 2)
                pygame.draw.line(dst, c, (cx + 8, cy - 1), (cx + 8, cy + 1), 2)
                pygame.draw.line(dst, c, (cx + 8, cy + 1), (cx + 6, cy + 4), 2)
        else:
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                x, y = cx + sx * 8, cy + sy * 8
                pygame.draw.line(dst, c, (x, y), (x - sx * 5, y), 2)
                pygame.draw.line(dst, c, (x, y), (x, y - sy * 5), 2)


def draw_avatar(dst, center, radius, color):
    """A little glowing orb for a bot avatar."""
    x, y = center
    glow = radial_glow(radius * 4, color, 110)
    dst.blit(glow, (x - glow.get_width() // 2, y - glow.get_height() // 2))
    dst.blit(aa_circle(radius, color + (255,)), (x - radius, y - radius))
    dst.blit(aa_circle(radius, (255, 255, 255, 120), 2), (x - radius, y - radius))
    hl = int(radius * 0.42)
    dst.blit(aa_circle(hl, (255, 255, 255, 70)), (x - int(radius * 0.55), y - int(radius * 0.62)))


def _pick_engine_file():
    """Try an OS file dialog if available; return selected path, '' if cancelled, or None if unavailable."""
    if IS_ANDROID:
        return None
    if shutil.which("zenity"):
        try:
            res = subprocess.run(["zenity", "--file-selection", "--title=Select UCI Chess Engine"],
                                 capture_output=True, text=True, timeout=60)
            return res.stdout.strip() if res.returncode == 0 else ""
        except Exception:
            pass
    if shutil.which("kdialog"):
        try:
            res = subprocess.run(["kdialog", "--getopenfilename", ".", "*|All files"],
                                 capture_output=True, text=True, timeout=60)
            return res.stdout.strip() if res.returncode == 0 else ""
        except Exception:
            pass
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        picked = filedialog.askopenfilename(title="Select UCI Chess Engine")
        root.destroy()
        return picked or ""
    except Exception:
        return None


# ------------------------------------------------------------------------- scenes
class MenuScene:
    COLS, CW, CH, GAP = 4, 262, 176, 24

    def __init__(self, app):
        self.app = app
        s = app.settings
        ids = [b.id for b in bots.BOTS]
        self.sel = ids.index(s.get("bot")) if s.get("bot") in ids else 2
        self.color_choice = s.get("color", "white") if s.get("color") in ("white", "black", "random") else "white"
        self.t = 0.0
        x0 = (W - (self.COLS * self.CW + (self.COLS - 1) * self.GAP)) // 2
        self.rects, self.glass, self.lift = [], [], []
        for i, _ in enumerate(bots.BOTS):
            col, row = i % self.COLS, i // self.COLS
            r = pygame.Rect(x0 + col * (self.CW + self.GAP), 236 + row * (self.CH + self.GAP), self.CW, self.CH)
            self.rects.append(r)
            self.glass.append(Glass(r, 22, (255, 255, 255, 24)))
            self.lift.append(0.0)
        self.buttons = []
        labels = [("white", "White"), ("black", "Black"), ("random", "Random")]
        for i, (key, label) in enumerate(labels):
            b = Button((W // 2 - 230 + i * 160, 640, 140, 42), label, (lambda k=key: self.set_color(k)), "seg", 16)
            b.key = key
            self.buttons.append(b)
        self.play = Button((W // 2 - 120, 706, 240, 54), "Play", self.start, "accent", 20)
        self.buttons.append(self.play)
        self.b_engine = Button((40, 22, 232, 36), "", self.open_engine_modal, "glass", 14)
        self.icon_sound = IconButton((1196, 38) if not IS_ANDROID else (1240, 38), "sound", app.toggle_sound)
        self.icon_full = IconButton((1240, 38), "full", app.toggle_fullscreen)
        self.icons = [self.icon_sound] if IS_ANDROID else [self.icon_sound, self.icon_full]

        # External UCI engine import modal
        self.modal_open = False
        self.modal_glass = Glass(pygame.Rect(W // 2 - 310, 245, 620, 290), 26, (20, 24, 48, 120))
        self.modal_input_rect = pygame.Rect(W // 2 - 270, 344, 434, 44)
        self.modal_text = s.get("engine_path", "") or ""
        self.modal_msg = ""
        self.modal_ok = False
        self.mb_browse = Button((W // 2 + 174, 344, 96, 44), "Browse", self.browse_engine, "glass", 15)
        self.mb_save = Button((W // 2 - 270, 456, 172, 44), "Save & Test", self.save_engine, "accent", 16)
        self.mb_auto = Button((W // 2 - 84, 456, 172, 44), "Auto-detect", self.auto_engine, "glass", 16)
        self.mb_cancel = Button((W // 2 + 102, 456, 168, 44), "Cancel", self.close_engine_modal, "glass", 16)
        self.modal_buttons = [self.mb_browse, self.mb_save, self.mb_auto, self.mb_cancel]

        self.sf_missing = app.runner.sf is None
        self.refresh_engine_label()
        self.apply_selection()

    # ---------------------------------------------------------------- helpers
    def refresh_engine_label(self):
        self.sf_missing = self.app.runner.sf is None
        if self.sf_missing:
            self.b_engine.label = "Import engine…"
        else:
            name = self.app.settings.get("engine_name") or os.path.basename(self.app.runner.sf)
            short = name if len(name) <= 18 else name[:17] + "…"
            self.b_engine.label = f"Engine: {short}"

    def open_engine_modal(self):
        self.app.sounds.play("click")
        self.modal_open = True
        self.modal_text = self.app.settings.get("engine_path", "") or ""
        if self.app.runner.sf:
            cur_name = self.app.settings.get("engine_name") or os.path.basename(self.app.runner.sf)
            self.modal_msg = f"Active: {cur_name} ({self.app.runner.sf})"
            self.modal_ok = True
        else:
            self.modal_msg = "No external engine detected yet."
            self.modal_ok = False
        try:
            pygame.key.start_text_input()
        except Exception:
            pass

    def close_engine_modal(self):
        self.app.sounds.play("click")
        self.modal_open = False
        try:
            pygame.key.stop_text_input()
        except Exception:
            pass

    def browse_engine(self):
        self.app.sounds.play("click")
        picked = _pick_engine_file()
        if picked is None:
            self.modal_msg = "No system file dialog available — type or paste the path."
            self.modal_ok = False
        elif picked:
            self.modal_text = picked
            self.modal_msg = "Path selected. Click Save & Test to validate."
            self.modal_ok = True

    def save_engine(self):
        raw = self.modal_text.strip().strip('"').strip("'")
        ok, name, err = bots.validate_uci_engine(raw)
        if not ok:
            self.modal_msg = err
            self.modal_ok = False
            self.app.sounds.play("click")
            return
        expanded = os.path.expanduser(raw)
        resolved = expanded if os.path.isfile(expanded) else (shutil.which(expanded) or expanded)
        self.app.runner.set_engine_path(resolved)
        self.app.settings["engine_path"] = resolved
        self.app.settings["engine_name"] = name
        save_settings(self.app.settings)
        self.refresh_engine_label()
        self.apply_selection()
        self.app.sounds.play("check")
        self.modal_msg = f"Loaded: {name}"
        self.modal_ok = True
        self.close_engine_modal()

    def auto_engine(self):
        self.app.sounds.play("click")
        self.app.settings.pop("engine_path", None)
        self.app.settings.pop("engine_name", None)
        save_settings(self.app.settings)
        sf = self.app.runner.set_engine_path(None)
        self.modal_text = ""
        self.refresh_engine_label()
        self.apply_selection()
        if sf:
            self.modal_msg = f"Auto-detected: {sf}"
            self.modal_ok = True
        else:
            self.modal_msg = "No Stockfish found on PATH. Enter a custom UCI path."
            self.modal_ok = False

    def locked(self, i):
        return bots.BOTS[i].kind == "stockfish" and self.sf_missing

    def apply_selection(self):
        bot = bots.BOTS[self.sel]
        self.app.bg.set_accent(bot.color)
        for b in self.buttons + [self.b_engine] + self.modal_buttons:
            b.accent = bot.color
            if b.kind == "seg":
                b.selected = (b.key == self.color_choice)
        self.play.enabled = not self.locked(self.sel)

    def set_color(self, key):
        self.color_choice = key
        self.app.sounds.play("click")
        self.apply_selection()

    def select(self, i):
        if i != self.sel:
            self.sel = i
            self.app.sounds.play("click")
            self.apply_selection()

    def start(self):
        if self.locked(self.sel):
            return
        bot = bots.BOTS[self.sel]
        choice = self.color_choice
        color = random.choice((WHITE, BLACK)) if choice == "random" else (WHITE if choice == "white" else BLACK)
        self.app.settings.update({"bot": bot.id, "color": choice})
        save_settings(self.app.settings)
        self.app.sounds.play("click")
        self.app.goto(lambda: GameScene(self.app, bot, color, choice))

    # ------------------------------------------------------------------ events
    def handle(self, e):
        if e.type == pygame.FINGERDOWN:
            self._handle_press(self.app.touch_pos(e))
            return
        if self.modal_open:
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                self._handle_press(e.pos)
            elif e.type == pygame.TEXTINPUT:
                self.modal_text += e.text
            elif e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, getattr(pygame, "K_AC_BACK", pygame.K_ESCAPE)):
                    self.close_engine_modal()
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.save_engine()
                elif e.key == pygame.K_BACKSPACE:
                    self.modal_text = self.modal_text[:-1]
                elif e.key == pygame.K_v and (e.mod & (pygame.KMOD_CTRL | pygame.KMOD_META)):
                    try:
                        if not pygame.scrap.get_init():
                            pygame.scrap.init()
                        data = pygame.scrap.get(pygame.SCRAP_TEXT)
                        if data:
                            pasted = data.decode("utf-8", errors="ignore").replace("\x00", "").strip()
                            self.modal_text += pasted
                    except Exception:
                        pass
            return
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self._handle_press(e.pos)
        elif e.type == pygame.KEYDOWN:
            n = len(bots.BOTS)
            if e.key == pygame.K_RIGHT:
                self.select((self.sel + 1) % n)
            elif e.key == pygame.K_LEFT:
                self.select((self.sel - 1) % n)
            elif e.key == pygame.K_DOWN:
                self.select((self.sel + self.COLS) % n)
            elif e.key == pygame.K_UP:
                self.select((self.sel - self.COLS) % n)
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self.start()
            elif e.key == getattr(pygame, "K_AC_BACK", -1):
                self.app.running = False

    def _handle_press(self, pos):
        if self.modal_open:
            for b in self.modal_buttons:
                if b.hit(pos):
                    b.callback()
                    return
            if not self.modal_glass.rect.collidepoint(pos):
                self.close_engine_modal()
            return
        for ib in self.icons:
            if ib.hit(pos):
                ib.callback()
                return
        if self.b_engine.hit(pos):
            self.b_engine.callback()
            return
        for i, r in enumerate(self.rects):
            if r.collidepoint(pos):
                self.select(i)
                return
        for b in self.buttons:
            if b.hit(pos):
                b.callback()
                return

    def update(self, dt):
        self.t += dt
        mouse = self.app.pointer_pos
        self.icon_sound.off = self.app.sounds.muted
        if self.modal_open:
            for b in self.modal_buttons:
                b.update(dt, mouse)
            self.app.hand = any(b.hit(mouse) for b in self.modal_buttons)
            return
        for b in self.buttons + [self.b_engine]:
            b.update(dt, mouse)
        for ib in self.icons:
            ib.update(dt, mouse)
        for i, r in enumerate(self.rects):
            target = 1.0 if r.collidepoint(mouse) else 0.0
            self.lift[i] += (target - self.lift[i]) * min(1.0, dt * 12)
        self.app.hand = (any(r.collidepoint(mouse) for r in self.rects)
                         or any(b.hit(mouse) for b in self.buttons + [self.b_engine])
                         or any(ib.hit(mouse) for ib in self.icons))

    # -------------------------------------------------------------------- draw
    def draw(self, dst):
        text = self.app.text
        bg = self.app.bg
        dst.blit(bg.crisp, (0, 0))
        self.b_engine.draw(dst, text)
        for ib in self.icons:
            ib.draw(dst)
        text.draw(dst, "chess", 92, INK, (W // 2, 60), "midtop")
        text.draw(dst, "Choose your opponent", 18, MUTED, (W // 2, 176), "midtop")
        ext_badge = self.app.settings.get("engine_name") or "Stockfish"
        if len(ext_badge) > 16:
            ext_badge = ext_badge[:15] + "…"
        for i, bot in enumerate(bots.BOTS):
            r = self.rects[i]
            lift = self.lift[i]
            dy = -int(4 * lift)
            selected = i == self.sel
            locked = self.locked(i)
            g = self.glass[i]
            g.tint = (255, 255, 255, 36 if selected else 22 + int(10 * lift))
            g.draw(dst, bg, 0, dy)
            if selected:
                dst.blit(aa_rounded_rect(r.w, r.h, 22, bot.color + (235,), 2), (r.x, r.y + dy))
            a = 120 if locked else 255
            draw_avatar(dst, (r.x + 52, r.y + 52 + dy), 28, bot.color)
            text.draw(dst, bot.name[0], 28, (18, 22, 40), (r.x + 52, r.y + 51 + dy), "center", a, bold=True)
            text.draw(dst, bot.name, 24, INK, (r.x + 96, r.y + 26 + dy), "topleft", a, bold=True)
            text.draw(dst, bots.LEVEL_NAMES[bot.level], 14, MUTED, (r.x + 96, r.y + 58 + dy), "topleft", a)
            for k, line in enumerate(text.wrap(bot.tagline, 14, r.w - 48)[:2]):
                text.draw(dst, line, 14, MUTED, (r.x + 24, r.y + 98 + k * 20 + dy), "topleft", a)
            for d in range(5):
                col = bot.color if d < bot.level else (255, 255, 255)
                dst.blit(aa_circle(5, col + ((255 if d < bot.level else 60) * (0 if locked else 1) or 40,)),
                         (r.x + 24 + d * 16, r.y + r.h - 28 + dy))
            if bot.kind == "stockfish":
                label = "Not installed" if locked else ext_badge
                text.draw(dst, label, 12, MUTED, (r.right - 20, r.y + r.h - 24 + dy), "topright", 200)
        for b in self.buttons:
            b.draw(dst, text)
        text.draw(dst, "You play", 13, MUTED, (W // 2 - 160, 618), "midtop")
        if self.sf_missing:
            text.draw(dst, "Click 'Import engine…' (top-left) to load Stockfish or any UCI engine.", 13, MUTED,
                      (W // 2, 776), "midtop")
        else:
            text.draw(dst, "Use the arrow keys and Enter, or click.", 13, MUTED, (W // 2, 776), "midtop")
        if self.modal_open:
            self.draw_engine_modal(dst, text, bg)

    def draw_engine_modal(self, dst, text, bg):
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((6, 8, 20, 155))
        dst.blit(shade, (0, 0))
        self.modal_glass.draw(dst, bg)
        r = self.modal_glass.rect
        text.draw(dst, "External UCI Engine", 24, INK, (r.x + 40, r.y + 30), "topleft", bold=True)
        text.draw(dst, "Enter the path to Stockfish or any UCI chess engine binary:", 14, MUTED,
                  (r.x + 40, r.y + 66), "topleft")
        ir = self.modal_input_rect
        dst.blit(aa_rounded_rect(ir.w, ir.h, 12, (12, 16, 34, 195)), ir.topleft)
        dst.blit(aa_rounded_rect(ir.w, ir.h, 12, (255, 255, 255, 95), 1), ir.topleft)
        shown = self.modal_text
        max_w = ir.w - 30
        while shown and text.width(shown, 15) > max_w:
            shown = shown[1:]
        if shown:
            tx_w = text.draw(dst, shown, 15, INK, (ir.x + 14, ir.centery), "midleft")
        else:
            tx_w = 0
            text.draw(dst, "/usr/games/stockfish", 15, (120, 130, 158), (ir.x + 14, ir.centery), "midleft")
        if int(self.t * 2) % 2 == 0:
            cx = ir.x + 14 + tx_w + 2
            pygame.draw.line(dst, INK, (cx, ir.y + 11), (cx, ir.bottom - 11), 2)
        if self.modal_msg:
            msg_col = (122, 232, 176) if self.modal_ok else (255, 134, 140)
            for k, line in enumerate(text.wrap(self.modal_msg, 13, r.w - 80)[:2]):
                text.draw(dst, line, 13, msg_col, (r.x + 40, ir.bottom + 14 + k * 18), "topleft")
        for b in self.modal_buttons:
            b.draw(dst, text)


class Anim:
    __slots__ = ("piece", "x0", "y0", "x1", "y1", "t0", "dur", "sq", "burst")

    def __init__(self, piece, p0, p1, t0, dur, sq, burst=None):
        self.piece, self.t0, self.dur, self.sq, self.burst = piece, t0, dur, sq, burst
        self.x0, self.y0 = p0
        self.x1, self.y1 = p1


class GameScene:
    SLAB = pygame.Rect(320, 80, 640, 640)
    LEFT = pygame.Rect(40, 80, 256, 640)
    RIGHT = pygame.Rect(984, 80, 256, 640)
    LIGHT_SQ = (238, 243, 255, 50)
    DARK_SQ = (62, 82, 158, 112)
    VALUES = {PAWN: 1, KNIGHT: 3, BISHOP: 3, ROOK: 5, QUEEN: 9}

    def __init__(self, app, bot, human, choice="white"):
        self.app = app
        self.bot = bot
        self.human = human
        self.choice = choice
        self.pos = Position()
        self.flipped = human == BLACK
        self.time = 0.0
        self.history = []                      # dicts: move, san, cap, mover
        self.last = None
        self.legal = self.pos.legal_moves()
        self.anims, self.ghosts, self.hidden = [], [], set()
        self.selected, self.targets = None, []
        self.drag = None                       # (piece, from_sq) while a piece is held
        self.mouse_down_at = None
        self.promo = None
        self.over = None
        self.check_t0 = -10.0
        self.in_check = False
        self.king_gone = None
        self.particles = Particles()
        self.pending, self.ready, self.pending_t0 = None, None, 0.0
        self.scroll = 0
        self.resign_armed = 0.0
        self.shake = (0, 0)
        self.board_cache = {}
        self.sweep = None

        self.glass_slab = Glass(self.SLAB, 30, (255, 255, 255, 16))
        self.glass_left = Glass(self.LEFT, 26, (255, 255, 255, 20))
        self.glass_right = Glass(self.RIGHT, 26, (255, 255, 255, 20))
        self.card = Glass(pygame.Rect(W // 2 - 240, 400, 480, 196), 28, (255, 255, 255, 30))
        self.canvas = pygame.Surface((W, H))

        bx = self.LEFT.x + 20
        bw = self.LEFT.w - 40
        self.b_new = Button((bx, 468, bw, 42), "New game", self.new_game)
        self.b_undo = Button((bx, 520, bw, 42), "Undo", self.undo)
        self.b_flip = Button((bx, 572, bw, 42), "Flip board", self.flip)
        self.b_resign = Button((bx, 624, bw, 42), "Resign", self.resign)
        rx = self.RIGHT.x + 20
        self.b_menu = Button((rx, 664, self.RIGHT.w - 40, 40), "Menu", self.to_menu)
        self.b_again = Button((W // 2 - 214, 520, 204, 48), "Play again", self.new_game, "accent", 18)
        self.b_change = Button((W // 2 + 10, 520, 204, 48), "Change opponent", self.to_menu, "glass", 17)
        self.buttons = [self.b_new, self.b_undo, self.b_flip, self.b_resign, self.b_menu]
        self.card_buttons = [self.b_again, self.b_change]
        for b in self.buttons + self.card_buttons:
            b.accent = bot.color
        self.b_again.visible = self.b_change.visible = False
        self.icon_sound = IconButton((1196, 38) if not IS_ANDROID else (1240, 38), "sound", app.toggle_sound)
        self.icon_full = IconButton((1240, 38), "full", app.toggle_fullscreen)
        self.icons = [self.icon_sound] if IS_ANDROID else [self.icon_sound, self.icon_full]
        self._touch_scroll_y = None

        app.bg.set_accent(bot.color)
        if self.pos.turn != self.human:
            self.request_bot()

    # --------------------------------------------------------------- geometry
    def sq_origin(self, sq):
        f, r = sq & 7, sq >> 3
        if self.flipped:
            return BX + (7 - f) * SQ, BY + r * SQ
        return BX + f * SQ, BY + (7 - r) * SQ

    def sq_center(self, sq):
        x, y = self.sq_origin(sq)
        return x + SQ // 2, y + SQ // 2

    def sq_at(self, pos):
        x, y = pos[0] - BX, pos[1] - BY
        if not (0 <= x < 8 * SQ and 0 <= y < 8 * SQ):
            return None
        f, r = x // SQ, y // SQ
        return (7 - f) + r * 8 if self.flipped else f + (7 - r) * 8

    def board_surface(self):
        key = self.flipped
        s = self.board_cache.get(key)
        if s is None:
            s = pygame.Surface((8 * SQ, 8 * SQ), pygame.SRCALPHA)
            s.fill((0, 0, 0, 0))
            for sq in range(64):
                f, r = sq & 7, sq >> 3
                col = self.LIGHT_SQ if (f + r) % 2 == 1 else self.DARK_SQ
                x, y = self.sq_origin(sq)
                s.fill(col, (x - BX, y - BY, SQ, SQ))
            text = self.app.text
            for k in range(8):
                f = (7 - k) if self.flipped else k
                r = k if self.flipped else 7 - k
                text.draw(s, "abcdefgh"[f], 12, (214, 222, 246), (k * SQ + SQ - 7, 8 * SQ - 6), "bottomright", 150)
                text.draw(s, str(r + 1), 12, (214, 222, 246), (6, k * SQ + 5), "topleft", 150)
            self.board_cache[key] = s
        return s

    # ---------------------------------------------------------------- bot flow
    def human_turn(self):
        return self.over is None and self.pos.turn == self.human and not self.anims_blocking()

    def anims_blocking(self):
        return False

    def request_bot(self):
        self.ready = None
        self.pending = self.app.runner.submit(self.pos.fen(), self.pos.hashes[:-1], self.bot.id)
        self.pending_t0 = self.time

    def poll_bot(self):
        if self.pending is None:
            return
        res = self.app.runner.poll()
        if res is not None:
            tok, mv = res
            if tok == self.pending:
                self.ready = (mv,)
        waited = self.time - self.pending_t0
        if self.ready is not None and waited >= 0.6:
            mv = self.ready[0]
            self.pending, self.ready = None, None
            m = self.pos.parse_uci(mv) if mv else None
            if m is None and self.legal:
                m = random.choice(self.legal)
            if m is not None:
                self.play(m)
        elif self.ready is None and waited > 40:      # a bot that never answers should not freeze the game
            self.pending = None
            if self.legal:
                self.play(random.choice(self.legal))

    # ------------------------------------------------------------------ moves
    def play(self, m):
        pos = self.pos
        frm, to, promo = m & 63, (m >> 6) & 63, m >> 12
        us = pos.turn
        piece = pos.board[frm]
        cap, cap_sq = pos.board[to], to
        if abs(piece) == PAWN and (frm & 7) != (to & 7) and cap == 0:
            cap_sq = to - 8 * us
            cap = pos.board[cap_sq]
        san = pos.san(m)
        shown = us * promo if promo else piece
        dist = max(abs((frm & 7) - (to & 7)), abs((frm >> 3) - (to >> 3)))
        dur = 0.15 + 0.035 * dist
        landing = self.sq_center(to)
        self.anims.append(Anim(shown, self.sq_origin(frm), self.sq_origin(to), self.time, dur, to,
                               (landing, cap) if cap else None))
        self.hidden.add(to)
        if abs(piece) == KING and abs(to - frm) == 2:
            rf, rt = (frm + 3, frm + 1) if to > frm else (frm - 4, frm - 1)
            self.anims.append(Anim(pos.board[rf], self.sq_origin(rf), self.sq_origin(rt), self.time, dur, rt))
            self.hidden.add(rt)
        if cap:
            self.ghosts.append((cap, cap_sq, self.time, 0.32))
        pos.make(m)
        self.history.append({"move": m, "san": san, "cap": cap, "mover": us})
        self.last = (frm, to)
        self.selected, self.targets, self.drag, self.promo = None, [], None, None
        self.legal = pos.legal_moves()
        self.in_check = pos.in_check()
        self.scroll = 10 ** 6
        self.app.sounds.play("capture" if cap else "move")
        result = pos.outcome()
        if result:
            reason, winner = result
            self.finish(reason, winner)
            return
        if self.in_check:
            self.check_t0 = self.time
            self.app.sounds.play("check")
        if pos.turn != self.human:
            self.request_bot()

    def finish(self, reason, winner, resigned=False):
        if winner == 0:
            kind = "draw"
        else:
            kind = "win" if winner == self.human else "lose"
        self.resign_armed = 0.0
        self.over = {"reason": reason, "winner": winner, "kind": kind, "t0": self.time, "fx": False,
                     "next": 0.0, "dismissed": False, "resigned": resigned}
        self.app.runner.cancel()
        self.pending = self.ready = None
        self.selected, self.targets, self.drag, self.promo = None, [], None, None
        self.app.sounds.play({"win": "win", "lose": "lose", "draw": "draw"}[kind])

    def attempt(self, frm, to):
        options = [m for m in self.legal if (m & 63) == frm and ((m >> 6) & 63) == to]
        if not options:
            return False
        if options[0] >> 12:
            self.promo = (frm, to)
            self.selected, self.targets = None, []
            return True
        self.play(options[0])
        return True

    def select(self, sq):
        self.selected = sq
        self.targets = [(m >> 6) & 63 for m in self.legal if (m & 63) == sq]

    # ---------------------------------------------------------------- commands
    def new_game(self):
        self.app.sounds.play("click")
        self.app.runner.cancel()
        color = self.human
        if self.choice == "random":
            color = random.choice((WHITE, BLACK))
        self.app.goto(lambda: GameScene(self.app, self.bot, color, self.choice))

    def to_menu(self):
        self.app.sounds.play("click")
        self.app.runner.cancel()
        self.app.goto(lambda: MenuScene(self.app))

    def flip(self):
        self.flipped = not self.flipped
        self.anims, self.hidden, self.ghosts = [], set(), []
        self.app.sounds.play("click")

    def undo(self):
        if not self.history:
            return
        self.app.runner.cancel()
        self.pending = self.ready = None
        popped = 0
        while self.history and (popped == 0 or self.pos.turn != self.human):
            self.history.pop()
            self.pos.unmake()
            popped += 1
        self.legal = self.pos.legal_moves()
        self.in_check = self.pos.in_check()
        self.last = None
        if self.history:
            m = self.history[-1]["move"]
            self.last = (m & 63, (m >> 6) & 63)
        self.anims, self.ghosts, self.hidden = [], [], set()
        self.selected, self.targets, self.drag, self.promo = None, [], None, None
        self.over, self.king_gone, self.shake = None, None, (0, 0)
        self.resign_armed = 0.0
        self.particles.clear()
        self.app.sounds.play("click")
        if self.pos.turn != self.human:
            self.request_bot()

    def resign(self):
        if self.over is not None:
            return
        if self.resign_armed > 0:
            self.resign_armed = 0
            self.finish("resignation", -self.human, resigned=True)
        else:
            self.resign_armed = 2.6

    # ------------------------------------------------------------------ events
    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN:
            if e.button == 1:
                self.on_press(e.pos)
            elif e.button == 3:
                self.selected, self.targets, self.drag = None, [], None
        elif e.type == pygame.FINGERDOWN:
            pos = self.app.touch_pos(e)
            if self.RIGHT.collidepoint(pos) and not self.b_menu.hit(pos):
                self._touch_scroll_y = pos[1]
            else:
                self.on_press(pos)
        elif e.type == pygame.FINGERMOTION:
            pos = self.app.touch_pos(e)
            if self._touch_scroll_y is not None:
                dy = pos[1] - self._touch_scroll_y
                self._touch_scroll_y = pos[1]
                self.scroll = max(0, self.scroll - dy)
        elif e.type == pygame.FINGERUP:
            self._touch_scroll_y = None
            self.on_release(self.app.touch_pos(e))
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            self.on_release(e.pos)
        elif e.type == pygame.MOUSEWHEEL:
            if self.RIGHT.collidepoint(self.app.pointer_pos):
                self.scroll = max(0, self.scroll - e.y * 40)
        elif e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_ESCAPE, getattr(pygame, "K_AC_BACK", pygame.K_ESCAPE)):
                if self.over and not self.over["dismissed"]:
                    self.over["dismissed"] = True
                elif self.promo or self.selected is not None or self.drag is not None:
                    self.selected, self.targets, self.drag, self.promo = None, [], None, None
                elif e.key == getattr(pygame, "K_AC_BACK", -1):
                    self.to_menu()
            elif e.key == pygame.K_u:
                self.undo()
            elif e.key == pygame.K_n:
                self.new_game()
            elif e.key == pygame.K_f:
                self.flip()

    def on_press(self, pos):
        for ib in self.icons:
            if ib.hit(pos):
                ib.callback()
                return
        if self.over and not self.over["dismissed"] and self.card_visible():
            if pygame.Rect(self.card.rect.right - 46, self.card.rect.y + 12, 34, 34).collidepoint(pos):
                self.over["dismissed"] = True
                return
            for b in self.card_buttons:
                if b.hit(pos):
                    b.callback()
                    return
            return
        for b in self.buttons:
            if b.hit(pos):
                b.callback()
                return
        if self.promo:
            self.press_promo(pos)
            return
        if not self.human_turn():
            return
        sq = self.sq_at(pos)
        if sq is None:
            self.selected, self.targets = None, []
            return
        piece = self.pos.board[sq]
        if self.selected is not None and sq in self.targets:
            self.attempt(self.selected, sq)
            return
        if piece * self.human > 0:
            self.select(sq)
            self.drag = (piece, sq)
            self.mouse_down_at = pos
        else:
            self.selected, self.targets = None, []

    def on_release(self, pos):
        if self.drag is None:
            return
        piece, frm = self.drag
        self.drag = None
        sq = self.sq_at(pos)
        moved = self.mouse_down_at is not None and (abs(pos[0] - self.mouse_down_at[0]) > 6 or
                                                    abs(pos[1] - self.mouse_down_at[1]) > 6)
        if moved and sq is not None and sq != frm and sq in self.targets:
            self.attempt(frm, sq)
        elif moved:
            self.selected, self.targets = (frm, self.targets) if sq == frm else (None, [])

    def promo_rects(self):
        frm, to = self.promo
        x, y = self.sq_origin(to)
        down = (y < BY + 4 * SQ)
        rects = []
        for i in range(4):
            yy = y + i * SQ if down else y - i * SQ
            rects.append(pygame.Rect(x, yy, SQ, SQ))
        return rects

    def press_promo(self, pos):
        frm, to = self.promo
        for r, t in zip(self.promo_rects(), (QUEEN, ROOK, BISHOP, KNIGHT)):
            if r.collidepoint(pos):
                m = self.pos.find_move(frm, to, t)
                self.promo = None
                if m is not None:
                    self.play(m)
                return
        self.promo = None

    # ------------------------------------------------------------------ update
    def card_visible(self):
        return self.over is not None and (self.time - self.over["t0"]) > 1.25

    def update(self, dt):
        self.time += dt
        mouse = self.app.pointer_pos
        if self.resign_armed > 0:
            self.resign_armed = max(0.0, self.resign_armed - dt)
        self.b_resign.label = "Sure? Click again" if self.resign_armed > 0 else "Resign"
        self.b_undo.enabled = bool(self.history)
        self.b_resign.enabled = self.over is None and bool(self.history or self.pos.turn == self.human)
        show_card = self.over is not None and not self.over["dismissed"] and self.card_visible()
        self.b_again.visible = self.b_change.visible = show_card
        for b in self.buttons + self.card_buttons:
            b.update(dt, mouse)
        for ib in self.icons:
            ib.update(dt, mouse)
        self.icon_sound.off = self.app.sounds.muted

        # animations
        for a in list(self.anims):
            if self.time - a.t0 >= a.dur:
                self.anims.remove(a)
                self.hidden.discard(a.sq)
                if a.burst:
                    (cx, cy), cap = a.burst
                    col = (255, 255, 255) if cap < 0 else (120, 140, 200)
                    self.particles.puff(cx, cy, col, 12)
        self.ghosts = [g for g in self.ghosts if self.time - g[2] < g[3]]
        self.poll_bot()
        self.update_over(dt)
        self.particles.update(dt)

        hand = any(b.hit(mouse) for b in self.buttons + self.card_buttons) or any(i.hit(mouse) for i in self.icons)
        sq = self.sq_at(mouse)
        if sq is not None and self.over is None and self.pos.turn == self.human and not self.promo:
            hand = hand or self.pos.board[sq] * self.human > 0 or sq in self.targets
        self.app.hand = hand

    def update_over(self, dt):
        o = self.over
        if not o:
            self.shake = (0, 0)
            return
        t = self.time - o["t0"]
        mate = o["reason"] == "checkmate"
        if not o["fx"] and t >= 0.4:
            o["fx"] = True
            loser = -o["winner"]
            if mate:
                ksq = self.pos.king[0 if loser == WHITE else 1]
                self.king_gone = ksq
                cx, cy = self.sq_center(ksq)
                self.particles.shards(cx, cy, 46, (236, 240, 255) if loser == WHITE else (96, 104, 140))
                self.particles.sparks(cx, cy, GOLD if o["kind"] == "win" else (255, 110, 110), 26)
            if o["kind"] == "win":
                self.particles.confetti(self.SLAB.x + 30, self.SLAB.y + 40, 70, -0.9, 0.5, 880)
                self.particles.confetti(self.SLAB.right - 30, self.SLAB.y + 40, 70, -2.25, 0.5, 880)
                o["next"] = t + 0.7
        if o["kind"] == "win" and o["fx"] and t < 4.2 and t >= o["next"]:
            o["next"] = t + 0.65
            self.particles.confetti(random.randint(self.SLAB.x, self.SLAB.right), self.SLAB.y - 10, 34, 1.57, 1.1, 260)
        if o["kind"] == "lose" and 0.4 <= t < 1.7:
            amp = 13 * math.exp(-4.2 * (t - 0.4))
            self.shake = (int(math.sin(t * 71) * amp), int(math.cos(t * 59) * amp))
        else:
            self.shake = (0, 0)

    # -------------------------------------------------------------------- draw
    def draw(self, dst):
        shake = self.shake != (0, 0)
        target = self.canvas if shake else dst
        self.draw_scene(target)
        if shake:
            dst.fill((10, 8, 18))
            dst.blit(self.canvas, self.shake)

    def draw_scene(self, dst):
        app, text, bg = self.app, self.app.text, self.app.bg
        dst.blit(bg.crisp, (0, 0))
        self.glass_left.draw(dst, bg)
        self.glass_right.draw(dst, bg)
        self.glass_slab.draw(dst, bg)
        text.draw(dst, "chess", 30, INK, (40, 24), "topleft")
        for ib in self.icons:
            ib.draw(dst)
        self.draw_left(dst)
        self.draw_right(dst)
        self.draw_board(dst)
        self.draw_status(dst)
        self.draw_over(dst)

    # ..................................................................... left
    def captured_lists(self):
        mine, theirs = [], []
        for h in self.history:
            if h["cap"]:
                (mine if h["mover"] == self.human else theirs).append(h["cap"])
        key = lambda p: -self.VALUES.get(abs(p), 0)
        return sorted(mine, key=key), sorted(theirs, key=key)

    def draw_left(self, dst):
        text, bot, L = self.app.text, self.bot, self.LEFT
        draw_avatar(dst, (L.x + 56, L.y + 62), 30, bot.color)
        text.draw(dst, bot.name[0], 30, (18, 22, 40), (L.x + 56, L.y + 61), "center", bold=True)
        text.draw(dst, bot.name, 26, INK, (L.x + 100, L.y + 36), "topleft", bold=True)
        text.draw(dst, bots.LEVEL_NAMES[bot.level], 14, MUTED, (L.x + 100, L.y + 68), "topleft")
        for k, line in enumerate(text.wrap(bot.tagline, 14, L.w - 48)[:3]):
            text.draw(dst, line, 14, MUTED, (L.x + 24, L.y + 112 + k * 20), "topleft")

        mine, theirs = self.captured_lists()
        diff = sum(self.VALUES.get(abs(p), 0) for p in mine) - sum(self.VALUES.get(abs(p), 0) for p in theirs)
        text.draw(dst, "CAPTURED", 11, MUTED, (L.x + 24, L.y + 196), "topleft")
        rows = [("You", mine, diff), (bot.name, theirs, -diff)]
        for i, (name, pieces, d) in enumerate(rows):
            y = L.y + 222 + i * 70
            text.draw(dst, name, 15, INK, (L.x + 24, y), "topleft")
            if d > 0:
                text.draw(dst, "+%d" % d, 15, bot.color if i == 1 else GOLD, (L.right - 24, y), "topright", bold=True)
            x = L.x + 24
            for p in pieces:
                dst.blit(self.app.pieces.tiny(p, 26), (x, y + 24))
                x += 17
        for b in self.buttons[:4]:
            b.draw(dst, text)

    # .................................................................... right
    def draw_right(self, dst):
        text, R = self.app.text, self.RIGHT
        text.draw(dst, "MOVES", 11, MUTED, (R.x + 24, R.y + 24), "topleft")
        area = pygame.Rect(R.x + 20, R.y + 48, R.w - 40, 490)
        rows = (len(self.history) + 1) // 2
        row_h = 30
        max_scroll = max(0, rows * row_h - area.h)
        self.scroll = int(clamp(self.scroll, 0, max_scroll))
        dst.set_clip(area)
        for i in range(rows):
            y = area.y + i * row_h - self.scroll
            if y < area.y - row_h or y > area.bottom:
                continue
            text.draw(dst, "%d." % (i + 1), 14, MUTED, (area.x + 4, y + 5), "topleft")
            for j in range(2):
                idx = i * 2 + j
                if idx >= len(self.history):
                    break
                x = area.x + 44 + j * 80
                if idx == len(self.history) - 1:
                    dst.blit(aa_rounded_rect(74, 26, 13, (255, 255, 255, 40)), (x - 8, y + 1))
                text.draw(dst, self.history[idx]["san"], 15, INK, (x, y + 4), "topleft")
        dst.set_clip(None)
        if not self.history:
            text.draw(dst, "No moves yet", 14, MUTED, (R.centerx, R.y + 92), "midtop", 160)
        self.b_menu.draw(dst, text)

    # .................................................................... board
    def draw_board(self, dst):
        pos, text = self.pos, self.app.text
        pieces = self.app.pieces
        dst.blit(self.board_surface(), (BX, BY))
        tone = lambda c, a: self.app.overlay(c, a)
        if self.last:
            for sq in self.last:
                x, y = self.sq_origin(sq)
                dst.blit(tone(GOLD, 78), (x, y))
        if self.selected is not None:
            x, y = self.sq_origin(self.selected)
            dst.blit(tone((255, 255, 255), 90), (x, y))
        # check glow
        o = self.over
        if self.in_check and not (o and self.king_gone is not None):
            ksq = pos.king[0 if pos.turn == WHITE else 1]
            cx, cy = self.sq_center(ksq)
            pulse = 0.55 + 0.45 * math.sin((self.time - self.check_t0) * 6.0)
            glow = radial_glow(180, (255, 70, 80), 200)
            glow.set_alpha(int(255 * pulse))
            dst.blit(glow, (cx - 90, cy - 90))
            glow.set_alpha(255)
        # legal move hints
        if self.selected is not None and self.over is None:
            dot = aa_circle(10, (255, 255, 255, 120))
            ring = aa_circle(35, (255, 255, 255, 120), 5)
            for sq in self.targets:
                x, y = self.sq_center(sq)
                if pos.board[sq] or (abs(pos.board[self.selected]) == PAWN and (sq & 7) != (self.selected & 7)):
                    dst.blit(ring, (x - 35, y - 35))
                else:
                    dst.blit(dot, (x - 10, y - 10))
        # pieces at rest
        ps = pieces.size
        off = (SQ - ps) // 2
        for sq in range(64):
            p = pos.board[sq]
            if not p or sq in self.hidden or sq == self.king_gone:
                continue
            x, y = self.sq_origin(sq)
            surf = pieces.get(p)
            if self.drag and self.drag[1] == sq:
                surf.set_alpha(90)
                dst.blit(surf, (x + off, y + off))
                surf.set_alpha(255)
                continue
            lift = 0
            if self.over and self.over["kind"] == "win" and p == KING * self.human and self.king_gone is None:
                lift = int(3 * math.sin(self.time * 4))
            dst.blit(surf, (x + off, y + off - lift))
        # captured pieces fading away
        for piece, sq, t0, dur in self.ghosts:
            k = (self.time - t0) / dur
            x, y = self.sq_origin(sq)
            surf = pieces.get(piece)
            surf.set_alpha(int(255 * (1 - ease_out_cubic(k))))
            dst.blit(surf, (x + off, y + off - int(10 * k)))
            surf.set_alpha(255)
        # moving pieces
        for a in self.anims:
            k = ease_out_cubic((self.time - a.t0) / a.dur)
            x = lerp(a.x0, a.x1, k)
            y = lerp(a.y0, a.y1, k)
            dst.blit(pieces.get(a.piece), (int(x + off), int(y + off - 8 * math.sin(k * math.pi))))
        # held piece
        if self.drag:
            mx, my = self.app.pointer_pos
            surf = pieces.get(self.drag[0])
            dst.blit(surf, (mx - ps // 2, my - ps // 2 - 6))
        self.particles.draw(dst, H)
        if self.promo:
            self.draw_promo(dst)

    def draw_promo(self, dst):
        shade = pygame.Surface((8 * SQ, 8 * SQ), pygame.SRCALPHA)
        shade.fill((8, 10, 24, 150))
        dst.blit(shade, (BX, BY))
        mouse = self.app.pointer_pos
        for r, t in zip(self.promo_rects(), (QUEEN, ROOK, BISHOP, KNIGHT)):
            hot = r.collidepoint(mouse)
            dst.blit(aa_rounded_rect(r.w - 6, r.h - 6, 18, (255, 255, 255, 70 if hot else 38)), (r.x + 3, r.y + 3))
            dst.blit(aa_rounded_rect(r.w - 6, r.h - 6, 18, (255, 255, 255, 140 if hot else 80), 1), (r.x + 3, r.y + 3))
            surf = self.app.pieces.get(t * self.human)
            dst.blit(surf, (r.x + (SQ - surf.get_width()) // 2, r.y + (SQ - surf.get_height()) // 2))

    # .................................................................... status
    def status_text(self):
        o = self.over
        if o:
            who = {"win": "You won", "lose": "%s won" % self.bot.name, "draw": "Draw"}[o["kind"]]
            return "%s  ·  %s" % (who, o["reason"])
        if self.pos.turn != self.human:
            dots = "." * (1 + int(self.time * 3) % 3)
            return "%s is thinking%s" % (self.bot.name, dots)
        return "Check. Your move" if self.in_check else "Your move"

    def draw_status(self, dst):
        txt = self.status_text()
        self.app.text.draw(dst, txt, 16, INK if self.over is None else GOLD, (self.SLAB.centerx, 736), "midtop")

    # ................................................................ game over
    def draw_over(self, dst):
        o = self.over
        if not o:
            return
        text = self.app.text
        t = self.time - o["t0"]
        kind = o["kind"]
        dismissed = o["dismissed"]
        slab = self.SLAB
        if kind == "lose":
            a = ease_in_out(t / 1.4) * (0.35 if dismissed else 1.0)
            vig = vignette(W, H, (150, 10, 34), 255)
            vig.set_alpha(int(235 * a))
            dst.blit(vig, (0, 0))
            vig.set_alpha(255)
        elif kind == "win":
            if t < 1.1:
                self.draw_sweep(dst, t / 1.1)
            if self.king_gone is None:
                ksq = self.pos.king[0 if self.human == WHITE else 1]
                cx, cy = self.sq_center(ksq)
                glow = radial_glow(280, GOLD, 190)
                glow.set_alpha(int(150 + 90 * math.sin(self.time * 3)))
                dst.blit(glow, (cx - 140, cy - 140))
                glow.set_alpha(255)
        elif kind == "draw":
            self.draw_ripples(dst, t)
        if dismissed or t < 0.35:
            return

        dim = pygame.Surface((slab.w, slab.h), pygame.SRCALPHA)
        dim.fill((6, 8, 20, int(120 * clamp((t - 0.3) / 0.6, 0, 1))))
        dst.blit(dim, slab.topleft)

        title = {"win": "Victory", "lose": "Defeat", "draw": "Draw"}[kind]
        if o["resigned"]:
            title = "Resigned"
        color = {"win": GOLD, "lose": (255, 120, 126), "draw": (200, 212, 240)}[kind]
        k = ease_out_back((t - 0.35) / 0.55)
        size = max(8, int(round(104 * clamp(k, 0.05, 1.12) / 4)) * 4)
        a = int(255 * clamp((t - 0.35) / 0.3, 0, 1))
        cx = slab.centerx
        text.draw(dst, title, size, (0, 0, 0), (cx + 3, 292 + 4), "center", int(a * 0.35), bold=True)
        text.draw(dst, title, size, color, (cx, 292), "center", a, bold=True)
        sub = {"win": "You beat %s" % self.bot.name, "lose": "%s wins" % self.bot.name,
               "draw": "A fair result"}[kind]
        text.draw(dst, sub, 20, INK, (cx, 360), "center", a)

        if t >= 1.25:
            ca = clamp((t - 1.25) / 0.45, 0, 1)
            slide = int((1 - ease_out_cubic(ca)) * 26)
            alpha = int(255 * ca)
            self.card.draw(dst, self.app.bg, 0, slide, alpha)
            r = self.card.rect
            text.draw(dst, o["reason"].capitalize(), 16, MUTED, (r.centerx, r.y + 30 + slide), "midtop", alpha)
            moves = (len(self.history) + 1) // 2
            text.draw(dst, "%d moves" % moves, 14, MUTED, (r.centerx, r.y + 62 + slide), "midtop", alpha)
            for b in self.card_buttons:
                b.rect.y = 520 + slide
                b.draw(dst, text, alpha)
            cx2, cy2 = r.right - 29, r.y + 29 + slide
            text.draw(dst, "×", 26, MUTED, (cx2, cy2 - 2), "center", alpha)

    def draw_sweep(self, dst, k):
        slab = self.SLAB
        if self.sweep is None:
            band = pygame.Surface((160, slab.h), pygame.SRCALPHA)
            for x in range(160):
                a = int(95 * (1 - abs(x - 80) / 80.0) ** 2)
                band.fill((255, 244, 214, a), (x, 0, 1, slab.h))
            self.sweep = band
        x = int(lerp(slab.x - 160, slab.right, ease_in_out(k)))
        dst.set_clip(slab)
        dst.blit(self.sweep, (x, slab.y))
        dst.set_clip(None)

    def draw_ripples(self, dst, t):
        slab = self.SLAB
        layer = pygame.Surface((slab.w, slab.h), pygame.SRCALPHA)
        layer.fill((0, 0, 0, 0))
        for i in range(3):
            k = (t - i * 0.4) / 2.0
            if 0 < k < 1:
                radius = int(30 + 420 * ease_out_cubic(k))
                pygame.draw.circle(layer, (255, 255, 255, int(120 * (1 - k))), (slab.w // 2, slab.h // 2), radius, 3)
        dst.blit(layer, slab.topleft)


# ------------------------------------------------------------------------- app
class App:
    def __init__(self, use_processes=None):
        if use_processes is None:
            use_processes = not IS_ANDROID
        pygame.init()
        pygame.display.set_caption("GreatChess")
        flags = (pygame.FULLSCREEN | pygame.SCALED) if IS_ANDROID else (pygame.SCALED | pygame.RESIZABLE)
        try:
            self.screen = pygame.display.set_mode((W, H), flags)
        except Exception:
            try:
                self.screen = pygame.display.set_mode((W, H), pygame.FULLSCREEN if IS_ANDROID else 0)
            except Exception:
                self.screen = pygame.display.set_mode((W, H))
        self.clock = pygame.time.Clock()
        self.settings = load_settings()
        self.text = Text()
        self.bg = Background(W, H)
        self.pieces = PieceSet(70)
        self.sounds = Sounds(bool(self.settings.get("muted", False)))
        self.runner = BotRunner(use_processes, custom_engine=self.settings.get("engine_path"))
        self.overlays = {}
        self.hand = False
        self.hand_on = False
        self.pointer_pos = (-100, -100) if IS_ANDROID else pygame.mouse.get_pos()
        self.running = True
        self.scene = MenuScene(self)
        self.next_scene = None
        self.fade = 0.0
        self.fade_dir = 0
        self.fade_surf = pygame.Surface((W, H))
        self.fade_surf.fill((8, 8, 16))
        try:
            icon_file = resource_path(os.path.join("assets", "icon.png"))
            if os.path.isfile(icon_file):
                pygame.display.set_icon(pygame.image.load(icon_file))
            else:
                pygame.display.set_icon(self.pieces.tiny(KNIGHT * WHITE, 32))
        except Exception:
            pass

    @staticmethod
    def touch_pos(e):
        return int(e.x * W), int(e.y * H)

    def overlay(self, color, alpha):
        key = (tuple(color), alpha)
        s = self.overlays.get(key)
        if s is None:
            s = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
            s.fill((color[0], color[1], color[2], alpha))
            self.overlays[key] = s
        return s

    def goto(self, factory):
        if self.next_scene is None:
            self.next_scene = factory
            self.fade_dir = 1

    def toggle_sound(self):
        self.sounds.muted = not self.sounds.muted
        self.settings["muted"] = self.sounds.muted
        save_settings(self.settings)

    def toggle_fullscreen(self):
        try:
            pygame.display.toggle_fullscreen()
        except Exception:
            pass

    def set_cursor(self):
        if IS_ANDROID:
            return
        if self.hand != self.hand_on:
            self.hand_on = self.hand
            try:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if self.hand else pygame.SYSTEM_CURSOR_ARROW)
            except Exception:
                pass

    def step(self, dt, events):
        for e in events:
            if e.type == pygame.QUIT:
                self.running = False
                continue
            # Ignore SDL-synthesized mouse events from touch so FINGER* doesn't double-fire.
            if e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
                if getattr(e, "touch", False):
                    continue
                self.pointer_pos = e.pos
            elif e.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
                self.pointer_pos = self.touch_pos(e)
            if e.type == pygame.KEYDOWN and e.key == pygame.K_F11:
                self.toggle_fullscreen()
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_m:
                self.toggle_sound()
            elif self.fade_dir == 0:
                self.scene.handle(e)
        self.bg.update(dt)
        self.scene.update(dt)
        # scene transitions: quick fade out, swap, fade in
        if self.fade_dir == 1:
            self.fade = min(1.0, self.fade + dt / 0.18)
            if self.fade >= 1.0:
                self.scene = self.next_scene()
                self.next_scene = None
                self.fade_dir = -1
        elif self.fade_dir == -1:
            self.fade = max(0.0, self.fade - dt / 0.22)
            if self.fade <= 0.0:
                self.fade_dir = 0
        self.set_cursor()

    def render(self):
        self.scene.draw(self.screen)
        if self.fade > 0:
            self.fade_surf.set_alpha(int(255 * self.fade))
            self.screen.blit(self.fade_surf, (0, 0))
        pygame.display.flip()

    def run(self):
        try:
            while self.running:
                dt = min(self.clock.tick(60) / 1000.0, 0.05)
                self.step(dt, pygame.event.get())
                self.render()
        finally:
            self.runner.shutdown()
            pygame.quit()
