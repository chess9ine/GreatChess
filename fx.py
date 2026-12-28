"""Visual particles and synthesized sound effects (no external assets required)."""
import array
import math
import random

import pygame


class _Particle:
    __slots__ = ("kind", "x", "y", "vx", "vy", "size", "color", "age", "life", "gravity", "drag",
                 "angle", "spin", "aspect")

    def __init__(self, kind, x, y, vx, vy, size, color, life, gravity=0.0, drag=1.0,
                 angle=0.0, spin=0.0, aspect=1.0):
        self.kind = kind
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.size = size
        self.color = color
        self.age = 0.0
        self.life = life
        self.gravity = gravity
        self.drag = drag
        self.angle = angle
        self.spin = spin
        self.aspect = aspect


class Particles:
    """Lightweight particle system for captures, checkmate shatters, sparks, and confetti."""

    CONFETTI_COLORS = (
        (255, 214, 102),
        (122, 232, 206),
        (255, 118, 168),
        (114, 168, 255),
        (188, 146, 255),
        (255, 248, 224),
    )

    def __init__(self):
        self.items = []

    def clear(self):
        self.items.clear()

    def puff(self, cx, cy, color, count=12):
        col = tuple(color[:3])
        for _ in range(count):
            a = random.uniform(0.0, math.tau)
            spd = random.uniform(35.0, 140.0)
            size = random.uniform(3.0, 7.5)
            life = random.uniform(0.28, 0.56)
            self.items.append(_Particle(
                "dot", cx, cy, math.cos(a) * spd, math.sin(a) * spd, size, col, life,
                gravity=40.0, drag=0.08,
            ))

    def shards(self, cx, cy, count=40, color=(236, 240, 255)):
        base = tuple(color[:3])
        for _ in range(count):
            a = random.uniform(0.0, math.tau)
            spd = random.uniform(110.0, 420.0)
            jitter = random.randint(-20, 20)
            col = tuple(max(0, min(255, c + jitter)) for c in base)
            size = random.uniform(4.5, 11.0)
            life = random.uniform(0.75, 1.5)
            self.items.append(_Particle(
                "shard", cx, cy, math.cos(a) * spd, math.sin(a) * spd - random.uniform(40.0, 160.0),
                size, col, life, gravity=640.0, drag=0.35,
                angle=random.uniform(0.0, math.tau), spin=random.uniform(-11.0, 11.0),
                aspect=random.uniform(0.45, 1.0),
            ))

    def sparks(self, cx, cy, color=(255, 214, 102), count=24):
        col = tuple(color[:3])
        for _ in range(count):
            a = random.uniform(0.0, math.tau)
            spd = random.uniform(140.0, 520.0)
            size = random.uniform(2.0, 4.2)
            life = random.uniform(0.32, 0.72)
            self.items.append(_Particle(
                "spark", cx, cy, math.cos(a) * spd, math.sin(a) * spd - random.uniform(0.0, 90.0),
                size, col, life, gravity=480.0, drag=0.18,
            ))

    def confetti(self, x, y, count=40, angle=-1.57, spread=0.7, speed=600.0):
        for _ in range(count):
            a = angle + random.uniform(-spread * 0.5, spread * 0.5)
            spd = speed * random.uniform(0.42, 1.08)
            col = random.choice(self.CONFETTI_COLORS)
            size = random.uniform(5.0, 9.0)
            life = random.uniform(1.6, 3.2)
            self.items.append(_Particle(
                "confetti", x + random.uniform(-12, 12), y + random.uniform(-8, 8),
                math.cos(a) * spd, math.sin(a) * spd, size, col, life,
                gravity=420.0, drag=0.45, angle=random.uniform(0.0, math.tau),
                spin=random.uniform(-9.0, 9.0), aspect=random.uniform(0.4, 0.65),
            ))

    def update(self, dt):
        alive = []
        for p in self.items:
            p.age += dt
            if p.age >= p.life:
                continue
            damp = p.drag ** dt
            p.vx *= damp
            p.vy = p.vy * damp + p.gravity * dt
            if p.kind == "confetti":
                p.vx += math.sin(p.age * 7.5 + p.angle) * 28.0 * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.angle += p.spin * dt
            alive.append(p)
        self.items = alive

    def draw(self, dst, max_h=800):
        if not self.items:
            return
        w = dst.get_width()
        for p in self.items:
            if p.y > max_h + 30 or p.y < -60 or p.x < -40 or p.x > w + 40:
                continue
            k = 1.0 - p.age / p.life
            alpha = max(0, min(255, int(255 * (k ** 0.7))))
            if alpha <= 2:
                continue
            if p.kind == "dot":
                r = max(1, int(p.size * (0.6 + 0.5 * (1.0 - k))))
                s = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
                pygame.draw.circle(s, p.color + (alpha,), (r + 1, r + 1), r)
                dst.blit(s, (int(p.x) - r - 1, int(p.y) - r - 1))
            elif p.kind == "spark":
                x2 = p.x - p.vx * 0.028
                y2 = p.y - p.vy * 0.028
                x0 = int(min(p.x, x2)) - 3
                y0 = int(min(p.y, y2)) - 3
                sw = int(abs(p.x - x2)) + 6
                sh = int(abs(p.y - y2)) + 6
                s = pygame.Surface((sw, sh), pygame.SRCALPHA)
                pygame.draw.line(s, p.color + (alpha,), (int(p.x) - x0, int(p.y) - y0),
                                 (int(x2) - x0, int(y2) - y0), max(1, int(p.size)))
                dst.blit(s, (x0, y0))
            elif p.kind == "shard":
                c, sn = math.cos(p.angle), math.sin(p.angle)
                hw = p.size
                hh = p.size * p.aspect
                pts = [
                    (hw, 0.0),
                    (-hw * 0.4, hh),
                    (-hw, -hh * 0.3),
                    (hw * 0.2, -hh),
                ]
                rot = [(p.x + px * c - py * sn, p.y + px * sn + py * c) for px, py in pts]
                min_x = int(min(pt[0] for pt in rot)) - 2
                min_y = int(min(pt[1] for pt in rot)) - 2
                max_x = int(max(pt[0] for pt in rot)) + 2
                max_y = int(max(pt[1] for pt in rot)) + 2
                s = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)
                pygame.draw.polygon(s, p.color + (alpha,), [(px - min_x, py - min_y) for px, py in rot])
                dst.blit(s, (min_x, min_y))
            else:  # confetti
                c, sn = math.cos(p.angle), math.sin(p.angle)
                hw = p.size * 0.65
                hh = p.size * p.aspect * (0.25 + 0.75 * abs(math.cos(p.age * 9.0 + p.angle)))
                pts = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
                rot = [(p.x + px * c - py * sn, p.y + px * sn + py * c) for px, py in pts]
                min_x = int(min(pt[0] for pt in rot)) - 2
                min_y = int(min(pt[1] for pt in rot)) - 2
                max_x = int(max(pt[0] for pt in rot)) + 2
                max_y = int(max(pt[1] for pt in rot)) + 2
                s = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)
                pygame.draw.polygon(s, p.color + (alpha,), [(px - min_x, py - min_y) for px, py in rot])
                dst.blit(s, (min_x, min_y))


def _tone(sample_rate, duration, fn, volume=0.35):
    n = max(1, int(sample_rate * duration))
    buf = array.array("h")
    scale = 32767.0 * volume
    for i in range(n):
        t = i / sample_rate
        val = fn(t, duration)
        if val > 1.0:
            val = 1.0
        elif val < -1.0:
            val = -1.0
        buf.append(int(val * scale))
    return buf.tobytes()


class Sounds:
    """Synthesizes subtle, crisp UI and board sound effects using pygame.mixer."""

    RATE = 22050

    def __init__(self, muted=False):
        self.muted = bool(muted)
        self._sounds = {}
        self._ok = False
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=self.RATE, size=-16, channels=1, buffer=512)
            self._ok = True
            self._build()
        except Exception:
            self._ok = False

    def _make(self, name, duration, fn, volume=0.32):
        raw = _tone(self.RATE, duration, fn, volume)
        self._sounds[name] = pygame.mixer.Sound(buffer=raw)

    def _build(self):
        rng = random.Random(42)
        noise = [rng.uniform(-1.0, 1.0) for _ in range(int(self.RATE * 0.12))]

        def n_at(t):
            idx = int(t * self.RATE)
            return noise[idx] if 0 <= idx < len(noise) else 0.0

        # Subtle glassy click
        self._make(
            "click", 0.045,
            lambda t, d: math.exp(-t * 95.0) * (0.75 * math.sin(math.tau * 980.0 * t) + 0.25 * math.sin(math.tau * 1850.0 * t)),
            volume=0.18,
        )
        # Warm wooden piece move
        self._make(
            "move", 0.095,
            lambda t, d: (
                math.exp(-t * 48.0) * math.sin(math.tau * (230.0 - 90.0 * t / d) * t) * 0.85
                + math.exp(-t * 140.0) * n_at(t) * 0.35
            ),
            volume=0.34,
        )
        # Punchier capture sound
        self._make(
            "capture", 0.14,
            lambda t, d: (
                math.exp(-t * 34.0) * math.sin(math.tau * (185.0 - 70.0 * t / d) * t) * 0.85
                + math.exp(-t * 90.0) * n_at(t) * 0.55
                + (math.exp(-(t - 0.025) * 60.0) * math.sin(math.tau * 390.0 * (t - 0.025)) * 0.4 if t >= 0.025 else 0.0)
            ),
            volume=0.38,
        )
        # Crisp two-tone check alert
        self._make(
            "check", 0.24,
            lambda t, d: (
                math.exp(-t * 14.0) * math.sin(math.tau * 660.0 * t) * 0.65
                + (math.exp(-(t - 0.07) * 16.0) * math.sin(math.tau * 880.0 * (t - 0.07)) * 0.7 if t >= 0.07 else 0.0)
            ),
            volume=0.25,
        )
        # Victory arpeggio (C5 - E5 - G5 - C6)
        win_notes = ((0.00, 523.25), (0.09, 659.25), (0.18, 783.99), (0.28, 1046.50))
        self._make(
            "win", 0.75,
            lambda t, d: sum(
                math.exp(-(t - st) * 5.5) * math.sin(math.tau * f * (t - st)) * 0.42
                for st, f in win_notes if t >= st
            ),
            volume=0.28,
        )
        # Soft defeat cadence (A4 - F4 - D4)
        lose_notes = ((0.00, 440.00), (0.14, 349.23), (0.28, 293.66))
        self._make(
            "lose", 0.8,
            lambda t, d: sum(
                math.exp(-(t - st) * 4.8) * math.sin(math.tau * f * (t - st)) * 0.45
                for st, f in lose_notes if t >= st
            ),
            volume=0.26,
        )
        # Gentle draw fifth chord (C5 - G5)
        self._make(
            "draw", 0.58,
            lambda t, d: (
                math.exp(-t * 4.8) * (0.5 * math.sin(math.tau * 523.25 * t) + 0.45 * math.sin(math.tau * 783.99 * t))
            ),
            volume=0.22,
        )

    def play(self, name):
        if self.muted or not self._ok:
            return
        snd = self._sounds.get(name)
        if snd is not None:
            try:
                snd.play()
            except Exception:
                pass
