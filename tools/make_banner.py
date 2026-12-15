"""Баннеры меню Веги в стиле аватарки: синий зернистый градиент, нарисованная от руки белая вспышка
(assets/burst_mask.png), надписи от руки: Amatic SC (заголовок) и Caveat (подписи), кривая «карандашная» линия.
У каждого раздела своё место, размер и поворот вспышки и свой центр градиента.
Запуск: .venv\\Scripts\\python -X utf8 tools\\make_banner.py  → assets/banners/*.png
Шрифты ищутся в assets/fonts, потом в пользовательских шрифтах Windows."""
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "banners"
MASK = ROOT / "assets" / "burst_mask.png"
W, H = 1280, 720

BANNERS = {  # ключ: (заголовок, номер, подпись под заголовком, подпись внизу)
    "home": ("ВЕГА", "01 / 08", "умная помощница старосты", "ищет, читает, помнит, делает документы"),
    "chat": ("НАСТРОЙКИ", "02 / 08", "как она ведёт себя в чате", "тишина, анти-спам, режим копирования"),
    "persona": ("ХАРАКТЕР", "03 / 08", "кто она такая", "острая на язык, без мата, держит позицию"),
    "rules": ("ПРАВИЛА", "04 / 08", "что выполнять всегда", "«если много пишут — пиши: тише»"),
    "notes": ("ЗАМЕТКИ", "05 / 08", "что помнить о группе", "пары, ссылки, контакты преподов"),
    "rem": ("НАПОМИНАНИЯ", "06 / 08", "чтобы никто не проспал", "«вега, напомни завтра в 8:30»"),
    "people": ("ЛЮДИ", "07 / 08", "кого она знает", "факты, обещания, кто кому должен"),
    "stats": ("СТАТИСТИКА", "08 / 08", "кто тут самый болтливый", "сообщения, топ, активность за сутки"),
}

WHITE = (255, 255, 255)
SOFT = (226, 233, 252)
TITLE_FONT = ["AmaticSC-Bold.ttf"]
TEXT_FONT = ["Caveat.ttf"]
# вспышка: центр x, y, размер, поворот; центр градиента u, v
LAYOUT = {
    "home": (930, 380, 820, 0, 0.42, 0.55),
    "chat": (1010, 560, 700, 35, 0.30, 0.35),
    "persona": (960, 200, 760, -25, 0.45, 0.70),
    "rules": (1100, 360, 900, 80, 0.35, 0.50),
    "notes": (900, 620, 640, 140, 0.50, 0.30),
    "rem": (1040, 160, 720, 200, 0.30, 0.65),
    "people": (950, 420, 600, -60, 0.48, 0.45),
    "stats": (1080, 520, 860, 110, 0.38, 0.60),
}


def font(names: list[str], size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    f = _font(names, size)
    try:
        f.set_variation_by_axes([700 if bold else 500])  # Caveat — переменный шрифт
    except Exception:
        pass
    return f


def _font(names: list[str], size: int) -> ImageFont.FreeTypeFont:
    dirs = [ROOT / "assets" / "fonts", Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts",
            Path("C:/Windows/Fonts")]
    for d in dirs:
        for n in names:
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    raise SystemExit(f"нет шрифта {names}")


def background(seed: int, cu: float = 0.42, cv: float = 0.55) -> np.ndarray:
    """Как на аватарке: глубокий синий слева, к правому краю светлеет; зерно."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H
    d = np.sqrt(((u - cu) / 0.62) ** 2 + ((v - cv) / 0.95) ** 2)
    t = np.clip(1.05 - d, 0, 1) ** 0.85
    img = np.array([214, 220, 234]) * (1 - t[..., None]) + np.array([18, 64, 205]) * t[..., None]
    return img + rng.normal(0, 10, (H, W, 1))


def burst(size: int, angle: float = 0) -> np.ndarray:
    m = Image.open(MASK).convert("L").rotate(angle, resample=Image.BICUBIC)
    m = m.resize((size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1))
    return np.clip((np.asarray(m, np.float32) / 255 - 0.35) / 0.3, 0, 1)


def paste(img: np.ndarray, mask: np.ndarray, cx: int, cy: int):
    s = mask.shape[0]
    x0, y0 = cx - s // 2, cy - s // 2
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(W, x0 + s), min(H, y0 + s)
    a = mask[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0][..., None]
    img[sy0:sy1, sx0:sx1] = img[sy0:sy1, sx0:sx1] * (1 - a) + 255 * a


def pencil_line(d: ImageDraw.ImageDraw, x0: int, x1: int, y: int, seed: int):
    """Кривая линия «от руки»: два чуть разных прохода с дрожанием."""
    rng = np.random.default_rng(seed)
    for k in range(2):
        pts = [(x, y + k * 2 + rng.normal(0, 1.4)) for x in range(x0, x1 + 1, 12)]
        d.line(pts, fill=SOFT, width=3 - k, joint="curve")


def make(key: str, title: str, num: str, sub: str, foot: str, seed: int):
    bx, by, bs, ang, cu, cv = LAYOUT[key]
    img = background(seed, cu, cv)
    paste(img, burst(bs, ang), bx, by)
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.text((72, 48), "VEGA", font=font(TITLE_FONT, 56), fill=WHITE)
    d.text((74, 108), num, font=font(TEXT_FONT, 30, False), fill=SOFT)
    size = 210
    big = font(TITLE_FONT, size)
    while d.textlength(title, font=big) > 560 and size > 100:  # длинные слова ужимаем, чтобы не залезать на вспышку
        size -= 8
        big = font(TITLE_FONT, size)
    d.text((64, 300 - size // 2), title, font=big, fill=WHITE)
    d.text((74, 300 + size // 2 + 14), sub, font=font(TEXT_FONT, 46), fill=WHITE)
    pencil_line(d, 72, 300, 612, seed)
    d.text((74, 626), foot, font=font(TEXT_FONT, 34, False), fill=SOFT)
    OUT.mkdir(parents=True, exist_ok=True)
    im.save(OUT / f"{key}.png", optimize=True)


if __name__ == "__main__":
    for i, (k, v) in enumerate(BANNERS.items()):
        make(k, *v, seed=i + 1)
        print("ok", k)
