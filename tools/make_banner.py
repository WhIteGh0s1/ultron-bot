"""Баннеры меню Веги в стиле аватарки: синий зернистый градиент, белая вспышка (assets/burst_mask.png),
заголовок капсом Benzin, мелкие подписи Inter.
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
TITLE_FONT = ["benzin-bold(1).otf", "benzin-bold.otf"]
TEXT_FONT = ["Inter-Bold.otf"]


def font(names: list[str], size: int) -> ImageFont.FreeTypeFont:
    dirs = [ROOT / "assets" / "fonts", Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts",
            Path("C:/Windows/Fonts")]
    for d in dirs:
        for n in names:
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    raise SystemExit(f"нет шрифта {names}")


def background(seed: int) -> np.ndarray:
    """Как на аватарке: глубокий синий слева, к правому краю светлеет; зерно."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H
    d = np.sqrt(((u - 0.42) / 0.62) ** 2 + ((v - 0.55) / 0.95) ** 2)
    t = np.clip(1.05 - d, 0, 1) ** 0.85
    img = np.array([214, 220, 234]) * (1 - t[..., None]) + np.array([18, 64, 205]) * t[..., None]
    return img + rng.normal(0, 10, (H, W, 1))


def burst(size: int) -> np.ndarray:
    m = Image.open(MASK).convert("L").resize((size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1))
    return np.clip((np.asarray(m, np.float32) / 255 - 0.35) / 0.3, 0, 1)


def paste(img: np.ndarray, mask: np.ndarray, cx: int, cy: int):
    s = mask.shape[0]
    x0, y0 = cx - s // 2, cy - s // 2
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(W, x0 + s), min(H, y0 + s)
    a = mask[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0][..., None]
    img[sy0:sy1, sx0:sx1] = img[sy0:sy1, sx0:sx1] * (1 - a) + 255 * a


def make(key: str, title: str, num: str, sub: str, foot: str, seed: int):
    img = background(seed)
    paste(img, burst(820), 930, 380)   # вспышка справа, лучи уходят за край
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    small = font(TEXT_FONT, 22)
    d.text((72, 60), "VEGA", font=font(TITLE_FONT, 26), fill=WHITE)
    d.text((72, 98), num, font=small, fill=SOFT)
    size = 120
    big = font(TITLE_FONT, size)
    while d.textlength(title, font=big) > 640 and size > 60:  # длинные слова ужимаем, чтобы не залезать на вспышку
        size -= 6
        big = font(TITLE_FONT, size)
    d.text((68, 300 - size // 2), title, font=big, fill=WHITE)
    d.text((72, 300 + size // 2 + 26), sub, font=font(TEXT_FONT, 30), fill=WHITE)
    d.line((72, 620, 272, 620), fill=SOFT, width=2)
    d.text((72, 636), foot, font=small, fill=SOFT)
    OUT.mkdir(parents=True, exist_ok=True)
    im.save(OUT / f"{key}.png", optimize=True)


if __name__ == "__main__":
    for i, (k, v) in enumerate(BANNERS.items()):
        make(k, *v, seed=i + 1)
        print("ok", k)
