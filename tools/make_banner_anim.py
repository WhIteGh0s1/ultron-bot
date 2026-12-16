"""Живые баннеры меню Веги (MP4 без звука, бесшовный цикл):
- вспышка: каждый луч сам по себе вытягивается/укорачивается (волна по кругу), всё чуть поворачивается и «кипит» по контуру;
- надписи: буквы заголовка покачиваются по одной, подписи плавают, контур дрожит как у рисунка от руки (12 к/с);
- цвет: градиент переливается синий → фиолетовый → голубой и плавает по кадру.
Запуск: python -X utf8 tools\\make_banner_anim.py [ключ ...]  → assets/banners/<ключ>.mp4"""
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_banner as mb  # noqa: E402

W, H, FPS, SECONDS = mb.W, mb.H, 24, 12  # медленно: один цикл за 12 с
N = FPS * SECONDS
BOIL_EVERY = 2     # контуры меняются раз в 2 кадра — 12 к/с, как в рисованной анимации
DEEP = [np.array(c, np.float32) for c in ((18, 64, 205), (70, 42, 200), (12, 104, 214))]  # синий, фиолетовый, голубой


DEEP = np.array((18, 64, 205), np.float32)   # один синий — без переливов цвета
PALE = np.array((214, 220, 234), np.float32)
YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)


def blob(cu: float, cv: float, ru: float, rv: float) -> np.ndarray:
    d = np.sqrt(((XX / W - cu) / ru) ** 2 + ((YY / H - cv) / rv) ** 2)
    return np.clip(1.05 - d, 0, 1) ** 0.85


def background(grain: np.ndarray, cu: float, cv: float, ph: float, seed: int) -> np.ndarray:
    """Синее размытое пятно ходит туда-обратно, второе (светлее) — навстречу; у каждого баннера своя траектория."""
    rng = np.random.default_rng(seed)
    ax, ay, bx, by = rng.uniform(0.10, 0.18), rng.uniform(0.06, 0.12), rng.uniform(0.12, 0.2), rng.uniform(0.08, 0.14)
    t1 = blob(cu + ax * math.sin(ph), cv + ay * math.sin(2 * ph + 0.7), 0.62, 0.95)
    t2 = 0.45 * blob(1 - cu - bx * math.sin(ph + 1.9), 1 - cv + by * math.cos(ph), 0.42, 0.6)
    t = np.clip(t1 + t2, 0, 1)[..., None]
    return PALE * (1 - t) + DEEP * t + grain


class Burst:
    """Вспышка, нарисованная кодом луч за лучом: неровные «карандашные» края, утолщения, скруглённые кончики.
    Каждый луч живёт сам: плавно укорачивается и возвращается в своём темпе; контур слегка «кипит»."""
    SS = 2  # рисуем в 2 раза крупнее и уменьшаем — гладкие края

    def __init__(self, size: int, seed: int):
        self.size = size
        rng = np.random.default_rng(seed + 100)
        n = int(rng.integers(13, 16))
        base = np.sort((np.arange(n) / n * 2 * math.pi + rng.normal(0, 0.12, n)) % (2 * math.pi))
        kind = rng.permutation(np.r_[np.full(3, 0.66), np.full(n - 7, 0.44), np.full(4, 0.27)][:n])  # длинные/средние/короткие
        self.rays = []
        for i in range(n):
            self.rays.append(dict(
                ang=float(base[i]), length=float(kind[i] * size * rng.uniform(0.9, 1.1)),
                w0=float(rng.uniform(15, 22)), w1=float(rng.uniform(9, 14)),
                bulge=(float(rng.uniform(0.2, 0.7)), float(rng.uniform(4, 10))),   # где и насколько утолщение
                phase=float(rng.uniform(0, 2 * math.pi)), speed=int(rng.choice([1, 1, 2])),
                noise=[rng.normal(0, 1, 12) for _ in range(3)]))                   # «дрожь» края на 3 кадра
        self.core = float(size * 0.065)

    @staticmethod
    def smooth(v: np.ndarray, u: np.ndarray) -> np.ndarray:
        x = u * (len(v) - 1)
        i = np.clip(x.astype(int), 0, len(v) - 2)
        f = x - i
        f = f * f * (3 - 2 * f)
        return v[i] * (1 - f) + v[i + 1] * f

    def frame(self, ph: float, rot: float, boil_i: int) -> np.ndarray:
        S = self.SS
        im = Image.new("L", (self.size * S, self.size * S), 0)
        d = ImageDraw.Draw(im)
        c = self.size * S / 2
        for r in self.rays:
            k = 1 - 0.3 * (0.5 - 0.5 * math.cos(r["speed"] * ph + r["phase"]))   # 1 → 0.7 → 1
            L = r["length"] * k * S
            a = r["ang"] + rot
            u = np.linspace(0, 1, 48)
            bu, bw = r["bulge"]
            half = (r["w0"] * (1 - u) + r["w1"] * u + bw * np.exp(-((u - bu) / 0.08) ** 2)) * S / 2
            nz = self.smooth(r["noise"][boil_i], u) * 1.3 * S                      # неровный край
            ca, sa = math.cos(a), math.sin(a)
            px, py = -sa, ca
            dist = self.core * S * 0.6 + u * L
            left = [(c + ca * t + px * (h + e), c + sa * t + py * (h + e)) for t, h, e in zip(dist, half, nz)]
            right = [(c + ca * t - px * (h - e * 0.7), c + sa * t - py * (h - e * 0.7)) for t, h, e in zip(dist, half, nz)]
            d.polygon(left + right[::-1], fill=255)
            tx, ty = c + ca * dist[-1], c + sa * dist[-1]
            tr = half[-1]
            d.ellipse((tx - tr, ty - tr, tx + tr, ty + tr), fill=255)                # скруглённый кончик
        cr = self.core * S * (1 + 0.04 * math.sin(2 * ph))
        d.ellipse((c - cr, c - cr, c + cr, c + cr), fill=255)
        im = im.resize((self.size, self.size), Image.LANCZOS)
        return np.asarray(im, np.float32) / 255


def text_layer(title: str, num: str, sub: str, foot: str, seed: int, ph: float, boil_i: int) -> Image.Image:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = np.random.default_rng(seed * 31 + boil_i)
    j = lambda a=0: 0.0  # noqa: E731 — текст не дрожит, только плавно ходит вверх-вниз
    d.text((72 + j(), 48 + j()), "VEGA", font=mb.font(mb.TITLE_FONT, 56), fill=mb.WHITE)
    d.text((74 + j(), 108 + j()), num, font=mb.font(mb.TEXT_FONT, 30, False), fill=mb.SOFT)
    size = 210
    big = mb.font(mb.TITLE_FONT, size)
    while d.textlength(title, font=big) > 560 and size > 100:
        size -= 8
        big = mb.font(mb.TITLE_FONT, size)
    x = 64.0
    for i, ch in enumerate(title):  # каждая буква покачивается со своим сдвигом фазы
        dy = 9 * math.sin(ph + i * 0.5)  # медленная волна по буквам: один цикл за весь ролик
        d.text((x + j(0.8), 300 - size // 2 + dy + j(0.8)), ch, font=big, fill=mb.WHITE)
        x += d.textlength(ch, font=big)
    d.text((74 + j(), 300 + size // 2 + 14 + 4 * math.sin(ph + 1.3)), sub, font=mb.font(mb.TEXT_FONT, 46), fill=mb.WHITE)
    mb.pencil_line(d, 72, 300, 612, seed * 5)
    d.text((74 + j(), 626 + 3 * math.sin(ph + 2.4)), foot, font=mb.font(mb.TEXT_FONT, 34, False), fill=mb.SOFT)
    return im


def make(key: str, title: str, num: str, sub: str, foot: str, seed: int):
    bx, by, bs, ang, cu, cv = mb.LAYOUT[key]
    burst = Burst(bs, seed)
    grain = np.random.default_rng(seed).normal(0, 9, (H, W, 1)).astype(np.float32)
    out = mb.OUT / f"{key}.mp4"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "30",
                           "-preset", "slow", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    txt = None
    for f in range(N):
        t = f / N
        ph = 2 * math.pi * t
        bi = (f // BOIL_EVERY) % 3
        img = background(grain, cu, cv, ph, seed)
        mask = burst.frame(ph, math.radians(-ang) + math.radians(3) * math.sin(ph), bi)
        # звезда плавно ходит туда-сюда (по горизонтали шире, по вертикали чуть-чуть)
        mb.paste(img, mask, int(bx + 38 * math.sin(ph)), int(by + 14 * math.sin(2 * ph)))
        if True:  # текст — каждый кадр, чтобы движение было плавным
            layer = text_layer(title, num, sub, foot, seed, ph, bi)
            txt = (np.asarray(layer.split()[3], np.float32)[..., None] / 255, np.asarray(layer.convert("RGB"), np.float32))
        a, rgb = txt
        img = img * (1 - a) + rgb * a
        ff.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    ff.stdin.close()
    ff.wait()
    print("ok", key, f"{out.stat().st_size / 1e6:.2f} МБ")


if __name__ == "__main__":
    keys = sys.argv[1:] or list(mb.BANNERS)
    for i, (k, v) in enumerate(mb.BANNERS.items()):
        if k in keys:
            make(k, *v, seed=i + 1)
