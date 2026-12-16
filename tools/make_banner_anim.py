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

W, H, FPS, SECONDS = mb.W, mb.H, 24, 6
N = FPS * SECONDS
BOIL_EVERY = 2     # контуры меняются раз в 2 кадра — 12 к/с, как в рисованной анимации
DEEP = [np.array(c, np.float32) for c in ((18, 64, 205), (70, 42, 200), (12, 104, 214))]  # синий, фиолетовый, голубой


def deep_color(t: float) -> np.ndarray:
    """Плавный цикл по трём оттенкам."""
    x = (t % 1) * len(DEEP)
    i = int(x)
    a = (1 - math.cos((x - i) * math.pi)) / 2
    return DEEP[i] * (1 - a) + DEEP[(i + 1) % len(DEEP)] * a


def background(grain: np.ndarray, cu: float, cv: float, deep: np.ndarray) -> np.ndarray:
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((x / W - cu) / 0.62) ** 2 + ((y / H - cv) / 0.95) ** 2)
    t = np.clip(1.05 - d, 0, 1)[..., None] ** 0.85
    return np.array([214, 220, 234], np.float32) * (1 - t) + deep * t + grain


class Burst:
    """Вспышка в полярных координатах: радиальное растяжение зависит от угла — так лучи растут по-разному."""

    def __init__(self, size: int, seed: int):
        m = Image.open(mb.MASK).convert("L").resize((size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1))
        self.m = np.asarray(m, np.float32) / 255
        self.size = size
        c = (size - 1) / 2
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        dx, dy = xx - c, yy - c
        self.r = np.sqrt(dx ** 2 + dy ** 2)
        self.th = np.arctan2(dy, dx)
        self.c = c
        rng = np.random.default_rng(seed)
        self.k = [(int(rng.integers(3, 7)), rng.uniform(0, 2 * math.pi), rng.uniform(0.08, 0.16)) for _ in range(3)]
        self.boil = [self.noise(seed * 7 + i) for i in range(3)]

    def noise(self, seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed)
        small = Image.fromarray((rng.random((28, 28)) * 255).astype(np.uint8))
        return np.asarray(small.resize((self.size, self.size), Image.BICUBIC), np.float32) / 255 - 0.5

    def frame(self, ph: float, rot: float, boil_i: int) -> np.ndarray:
        th = self.th - rot
        s = np.ones_like(th)
        for n, p0, amp in self.k:  # несколько волн по углу, бегущих во времени: лучи растут и сжимаются по очереди
            s += amp * np.sin(n * th + p0 + ph * (1 if n % 2 else -1))
        core = np.clip((self.r - 40) / 60, 0, 1)  # центр не тянем
        s = 1 + (s - 1) * core
        src_r = self.r / s
        sx = self.c + src_r * np.cos(th)
        sy = self.c + src_r * np.sin(th)
        x0 = np.clip(np.floor(sx).astype(np.int32), 0, self.size - 2)
        y0 = np.clip(np.floor(sy).astype(np.int32), 0, self.size - 2)
        fx, fy = np.clip(sx - x0, 0, 1), np.clip(sy - y0, 0, 1)
        m = self.m
        v = (m[y0, x0] * (1 - fx) * (1 - fy) + m[y0, x0 + 1] * fx * (1 - fy)
             + m[y0 + 1, x0] * (1 - fx) * fy + m[y0 + 1, x0 + 1] * fx * fy)
        v = np.where((sx < 0) | (sy < 0) | (sx > self.size - 1) | (sy > self.size - 1), 0, v)
        return np.clip((v - 0.35 + 0.2 * self.boil[boil_i] * (v > 0.05)) / 0.3, 0, 1)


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
        img = background(grain, cu + 0.05 * math.cos(ph), cv + 0.06 * math.sin(ph), deep_color(t))
        mask = burst.frame(ph, math.radians(-ang) + math.radians(4) * math.sin(ph), bi)
        mb.paste(img, mask, bx, by)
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
