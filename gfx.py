"""Drawing helpers: text, blur, frosted-glass panels, soft shadows and the vector chess pieces."""
import math

import pygame

from pieces_data import SHAPES


# ------------------------------------------------------------------ small maths
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def ease_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = clamp(t, 0.0, 1.0)
    return 2 * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 2) / 2


def ease_out_back(t, s=1.70158):
    t = clamp(t, 0.0, 1.0) - 1
    return 1 + (s + 1) * t ** 3 + s * t ** 2


def anchor_pos(w, h, pos, anchor):
    x, y = pos
    if anchor == "center":
        return x - w // 2, y - h // 2
    if anchor == "midtop":
        return x - w // 2, y
    if anchor == "midbottom":
        return x - w // 2, y - h
    if anchor == "topright":
        return x - w, y
    if anchor == "midleft":
        return x, y - h // 2
    if anchor == "midright":
        return x - w, y - h // 2
    if anchor == "bottomleft":
        return x, y - h
    if anchor == "bottomright":
        return x - w, y - h
    return x, y


# ------------------------------------------------------------------------- text
class Text:
    """Font lookup plus a cache of rendered text, so drawing words every frame stays cheap."""

    NAMES = "inter,sfprodisplay,helveticaneue,segoeui,notosans,dejavusans,ubuntu,arial,liberationsans"

    def __init__(self):
        self.fonts = {}
        self.cache = {}
        try:
            self.path = pygame.font.match_font(self.NAMES)
            self.bold_path = pygame.font.match_font(self.NAMES, bold=True)
        except Exception:
            self.path = self.bold_path = None

    def font(self, size, bold=False):
        key = (size, bold)
        f = self.fonts.get(key)
        if f is None:
            path = (self.bold_path if bold and self.bold_path else self.path)
            try:
                f = pygame.font.Font(path, size)
            except Exception:
                f = pygame.font.Font(None, int(size * 1.15))
            if bold and not self.bold_path:
                try:
                    f.set_bold(True)
                except Exception:
                    pass
            self.fonts[key] = f
        return f

    def surf(self, text, size, color, bold=False):
        key = (text, size, tuple(color[:3]), bold)
        s = self.cache.get(key)
        if s is None:
            if len(self.cache) > 600:
                self.cache.clear()
            s = self.font(size, bold).render(text, True, tuple(color[:3]))
            self.cache[key] = s
        return s

    def width(self, text, size, bold=False):
        return self.font(size, bold).size(text)[0]

    def draw(self, dst, text, size, color, pos, anchor="topleft", alpha=255, bold=False):
        if not text:
            return 0
        s = self.surf(text, size, color, bold)
        x, y = anchor_pos(s.get_width(), s.get_height(), pos, anchor)
        if alpha < 255:
            s.set_alpha(int(clamp(alpha, 0, 255)))
            dst.blit(s, (x, y))
            s.set_alpha(255)
        else:
            dst.blit(s, (x, y))
        return s.get_width()

    def wrap(self, text, size, max_w, bold=False):
        words, lines, cur = text.split(), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if self.width(trial, size, bold) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines


# ---------------------------------------------------------------- shapes & glass
_cache = {}


def aa_rounded_rect(w, h, r, color, width=0):
    """Anti-aliased rounded rectangle (drawn big, then scaled down)."""
    key = ("rr", w, h, r, tuple(color), width)
    s = _cache.get(key)
    if s is not None:
        return s
    f = 4 if max(w, h) <= 320 else 2
    big = pygame.Surface((w * f, h * f), pygame.SRCALPHA)
    big.fill((color[0], color[1], color[2], 0))
    pygame.draw.rect(big, color, (0, 0, w * f, h * f), width * f if width else 0, border_radius=max(1, r * f))
    s = pygame.transform.smoothscale(big, (w, h))
    _cache[key] = s
    return s


def aa_circle(radius, color, width=0):
    key = ("circ", radius, tuple(color), width)
    s = _cache.get(key)
    if s is not None:
        return s
    f = 4
    d = radius * 2
    big = pygame.Surface((d * f, d * f), pygame.SRCALPHA)
    big.fill((color[0], color[1], color[2], 0))
    pygame.draw.circle(big, color, (radius * f, radius * f), radius * f, width * f if width else 0)
    s = pygame.transform.smoothscale(big, (d, d))
    _cache[key] = s
    return s


def radial_glow(size, color, max_alpha):
    key = ("glow", size, tuple(color), max_alpha)
    s = _cache.get(key)
    if s is not None:
        return s
    s = pygame.Surface((size, size), pygame.SRCALPHA)
    s.fill((color[0], color[1], color[2], 0))
    c = size // 2
    for r in range(c, 0, -2):
        a = int(max_alpha * (1 - r / c) ** 2)
        pygame.draw.circle(s, (color[0], color[1], color[2], a), (c, c), r)
    _cache[key] = s
    return s


def vignette(w, h, color, max_alpha):
    key = ("vig", w, h, tuple(color), max_alpha)
    s = _cache.get(key)
    if s is not None:
        return s
    sw, sh = 64, 40
    small = pygame.Surface((sw, sh), pygame.SRCALPHA)
    cx, cy = sw / 2, sh / 2
    for y in range(sh):
        for x in range(sw):
            d = math.hypot((x - cx) / cx, (y - cy) / cy) / 1.25
            a = int(max_alpha * clamp((d - 0.35) / 0.65, 0, 1) ** 1.6)
            small.set_at((x, y), (color[0], color[1], color[2], a))
    s = pygame.transform.smoothscale(small, (w, h))
    _cache[key] = s
    return s


def soft_shadow(w, h, r, blur=22, alpha=95):
    key = ("shadow", w, h, r, blur, alpha)
    s = _cache.get(key)
    if s is not None:
        return s
    pad = blur * 2
    big = pygame.Surface((w + 2 * pad, h + 2 * pad), pygame.SRCALPHA)
    big.fill((0, 0, 0, 0))
    pygame.draw.rect(big, (0, 0, 0, alpha), (pad, pad, w, h), border_radius=r)
    bw, bh = big.get_size()
    small = pygame.transform.smoothscale(big, (max(1, bw // 5), max(1, bh // 5)))
    s = pygame.transform.smoothscale(small, (bw, bh))
    _cache[key] = s
    return s


def blur(surface, down=12):
    w, h = surface.get_size()
    small = pygame.transform.smoothscale(surface, (max(1, w // down), max(1, h // down)))
    return pygame.transform.smoothscale(small, (w, h))


def sheen(w, h):
    key = ("sheen", w, h)
    s = _cache.get(key)
    if s is not None:
        return s
    s = pygame.Surface((w, h), pygame.SRCALPHA)
    s.fill((255, 255, 255, 0))
    rows = int(h * 0.6)
    for y in range(rows):
        a = int(34 * (1 - y / rows) ** 1.5)
        s.fill((255, 255, 255, a), (0, y, w, 1))
    _cache[key] = s
    return s


def make_glass(backdrop, rect, radius, tint=(255, 255, 255, 26), border=70):
    """A frosted panel: the blurred backdrop under the rectangle, a milky tint, a sheen and a thin rim."""
    x, y, w, h = rect
    patch = pygame.Surface((w, h), pygame.SRCALPHA)
    patch.blit(backdrop, (0, 0), pygame.Rect(x, y, w, h))
    veil = pygame.Surface((w, h), pygame.SRCALPHA)
    veil.fill(tint)
    patch.blit(veil, (0, 0))
    patch.blit(sheen(w, h), (0, 0))
    patch.blit(aa_rounded_rect(w, h, radius, (255, 255, 255, 255)), (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    patch.blit(aa_rounded_rect(w, h, radius, (255, 255, 255, border), 1), (0, 0))
    return patch


class Glass:
    """A glass panel that refreshes itself whenever the animated background changes."""

    def __init__(self, rect, radius=24, tint=(255, 255, 255, 26), border=70, shadow=True):
        self.rect = pygame.Rect(rect)
        self.radius = radius
        self.tint = tint
        self.border = border
        self.shadow = shadow
        self.surf = None
        self.version = -1
        self._last_tint = None

    def draw(self, dst, bg, dx=0, dy=0, alpha=255):
        if self.surf is None or self.version != bg.version or self._last_tint != self.tint:
            self.surf = make_glass(bg.blurred, self.rect, self.radius, self.tint, self.border)
            self.version = bg.version
            self._last_tint = self.tint
        r = self.rect
        if self.shadow:
            sh = soft_shadow(r.w, r.h, self.radius)
            pad = (sh.get_width() - r.w) // 2
            if alpha < 255:
                sh.set_alpha(alpha)
            dst.blit(sh, (r.x - pad + dx, r.y - pad + 10 + dy))
            sh.set_alpha(255)
        if alpha < 255:
            self.surf.set_alpha(alpha)
            dst.blit(self.surf, (r.x + dx, r.y + dy))
            self.surf.set_alpha(255)
        else:
            dst.blit(self.surf, (r.x + dx, r.y + dy))


# ------------------------------------------------------------------- background
class Background:
    """Slowly drifting colour orbs. `crisp` is the sharp picture, `blurred` is what frosted glass shows."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.base = self._gradient(w, h)
        self.crisp = pygame.Surface((w, h))
        self.blurred = pygame.Surface((w, h))
        self.version = 0
        self.t = 0.0
        self.since = 99.0
        self.accent = (122, 232, 206)
        self.shown_accent = None
        self.orb_cache = {}
        self.orbs = [
            # (x, y, radius, colour, drift speed, phase)
            (0.18, 0.28, 250, (96, 104, 255), 0.11, 0.0),
            (0.82, 0.22, 200, (255, 96, 176), 0.09, 1.9),
            (0.70, 0.82, 280, None, 0.07, 3.4),            # None = the accent colour
            (0.30, 0.86, 170, (70, 200, 230), 0.13, 5.1),
            (0.52, 0.45, 120, (255, 190, 120), 0.10, 2.4),
        ]
        self.render()

    @staticmethod
    def _gradient(w, h):
        s = pygame.Surface((w, h))
        top, bot = (16, 20, 44), (30, 14, 46)
        for y in range(h):
            t = y / max(1, h - 1)
            s.fill(mix(top, bot, t), (0, y, w, 1))
        return s

    def orb_surface(self, radius, color):
        key = (radius, color)
        s = self.orb_cache.get(key)
        if s is None:
            d = radius * 2
            f = 2
            big = pygame.Surface((d * f, d * f), pygame.SRCALPHA)
            big.fill((color[0], color[1], color[2], 0))
            pygame.draw.circle(big, (color[0], color[1], color[2], 150), (radius * f, radius * f), radius * f)
            pygame.draw.circle(big, (255, 255, 255, 70), (radius * f, radius * f), radius * f, 3 * f)
            pygame.draw.circle(big, (color[0], color[1], color[2], 70), (radius * f, radius * f), int(radius * f * 0.62))
            s = pygame.transform.smoothscale(big, (d, d))
            self.orb_cache[key] = s
            if len(self.orb_cache) > 24:
                self.orb_cache.pop(next(iter(self.orb_cache)))
        return s

    def set_accent(self, color):
        self.accent = tuple(color)

    def update(self, dt):
        self.t += dt
        self.since += dt
        # ease towards the accent so scene changes shift the mood gently
        cur = self.shown_accent or self.accent
        self.shown_accent = tuple(int(lerp(cur[i], self.accent[i], min(1.0, dt * 2.5))) for i in range(3))
        if self.since >= 1 / 20:
            self.render()

    def render(self):
        self.since = 0.0
        self.crisp.blit(self.base, (0, 0))
        accent = self.shown_accent or self.accent
        q = tuple((c // 8) * 8 for c in accent)         # quantised so the orb cache stays small
        for (fx, fy, r, col, speed, phase) in self.orbs:
            x = fx * self.w + math.sin(self.t * speed + phase) * 90
            y = fy * self.h + math.cos(self.t * speed * 1.3 + phase) * 60
            orb = self.orb_surface(r, col if col is not None else q)
            self.crisp.blit(orb, (int(x - r), int(y - r)))
        self.blurred = blur(self.crisp, 12)
        self.version += 1


# ----------------------------------------------------------------------- pieces
def _draw_shapes(surf, shapes, s, color):
    for sh in shapes:
        k = sh[0]
        if k == "poly":
            pygame.draw.polygon(surf, color, [(x * s, y * s) for x, y in sh[1]])
        elif k == "circle":
            _, cx, cy, r = sh
            pygame.draw.circle(surf, color, (cx * s, cy * s), r * s)
        elif k == "ellipse":
            _, cx, cy, rx, ry = sh
            pygame.draw.ellipse(surf, color, (int((cx - rx) * s), int((cy - ry) * s), int(rx * 2 * s), int(ry * 2 * s)))


class PieceSet:
    """All twelve pieces, rendered once at the requested size (with a soft drop shadow)."""

    FILL = {1: (247, 249, 253), -1: (38, 42, 62)}
    EDGE = {1: (116, 128, 158), -1: (206, 215, 238)}
    DETAIL = {1: (150, 160, 186), -1: (160, 170, 200)}

    def __init__(self, size):
        self.size = size
        self.surfs = {}
        self.small = {}
        for color in (1, -1):
            for t in range(1, 7):
                self.surfs[color * t] = self._build(t, color, size)

    def _build(self, t, color, size):
        ss = 4
        big_size = size * ss
        s = big_size / 100.0
        shapes = SHAPES[t]
        fill, edge, detail = self.FILL[color], self.EDGE[color], self.DETAIL[color]
        out = pygame.Surface((big_size, big_size), pygame.SRCALPHA)
        out.fill((edge[0], edge[1], edge[2], 0))
        sil = pygame.Surface((big_size, big_size), pygame.SRCALPHA)
        sil.fill((edge[0], edge[1], edge[2], 0))
        _draw_shapes(sil, shapes, s, edge + (255,))
        d = 2.0 * s
        for i in range(16):
            a = i / 16 * 2 * math.pi
            out.blit(sil, (int(round(math.cos(a) * d)), int(round(math.sin(a) * d))))
        _draw_shapes(out, shapes, s, fill + (255,))
        for sh in shapes:
            if sh[0] == "line":
                pygame.draw.line(out, detail + (255,), (sh[1][0] * s, sh[1][1] * s), (sh[2][0] * s, sh[2][1] * s),
                                 max(1, int(1.6 * s)))
            elif sh[0] == "detail_circle":
                _, cx, cy, r = sh
                pygame.draw.circle(out, detail + (255,), (cx * s, cy * s), max(1, int(r * s)))
        piece = pygame.transform.smoothscale(out, (size, size))

        shadow = piece.copy()
        shadow.fill((0, 0, 0, 255), special_flags=pygame.BLEND_RGBA_MULT)
        shadow.fill((255, 255, 255, 110), special_flags=pygame.BLEND_RGBA_MULT)
        shadow = blur(shadow, 3)
        final = pygame.Surface((size, size), pygame.SRCALPHA)
        final.fill((0, 0, 0, 0))
        final.blit(shadow, (0, max(2, size // 22)))
        final.blit(piece, (0, 0))
        return final

    def get(self, piece):
        return self.surfs[piece]

    def tiny(self, piece, size):
        key = (piece, size)
        s = self.small.get(key)
        if s is None:
            s = pygame.transform.smoothscale(self.surfs[piece], (size, size))
            self.small[key] = s
        return s
