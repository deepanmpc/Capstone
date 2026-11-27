"""D3 synthetic data: Indian HSRP plate renderer, vehicle scenes and short video passes.

Used for (a) the demo / camera simulator, (b) the evaluation harness when no labelled
real data is uploaded, and (c) OCR fine-tuning data generation.  Synthetic images are
clearly *not* a substitute for real campus data - see docs/EVALUATION.md.
"""
from __future__ import annotations

import os
import random
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .grammar import STATES

_FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")
CONDITIONS = ["day", "night", "blur", "oblique", "two_row", "dirty"]

# rough registration-volume weights so common states dominate (long-tail as in reality)
_STATE_W = {"AP": 9, "TG": 7, "TS": 3, "KA": 8, "TN": 9, "KL": 7, "MH": 10, "DL": 6, "UP": 8, "GJ": 6,
            "RJ": 5, "HR": 4, "PB": 3, "WB": 4, "MP": 4, "BR": 3, "OD": 3, "CG": 2, "JH": 2, "UK": 2}
_SERIES_LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"  # I and O are not issued in series


def _font(size: int, mono: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSansMono-Bold.ttf" if mono else "DejaVuSans-Bold.ttf"
    try:
        return ImageFont.truetype(os.path.join(_FONT_DIR, name), size)
    except OSError:
        return ImageFont.load_default(size)


def random_plate(rng: random.Random | None = None, kind: str | None = None) -> str:
    rng = rng or random.Random()
    kind = kind or rng.choices(["standard", "bh", "delhi"], [0.86, 0.07, 0.07])[0]
    if kind == "bh":
        return f"{rng.randint(21, 26)}BH{rng.randint(0, 9999):04d}{''.join(rng.choices(_SERIES_LETTERS, k=rng.choice((1, 2))))}"
    if kind == "delhi":
        return (f"DL{rng.randint(1, 13)}{rng.choice('CSEPRTVY')}"
                f"{''.join(rng.choices(_SERIES_LETTERS, k=rng.choice((1, 2))))}{rng.randint(1, 9999):04d}")
    states = list(_STATE_W) + [s for s in STATES if s not in _STATE_W]
    weights = [_STATE_W.get(s, 0.4) for s in states]
    st = rng.choices(states, weights)[0]
    if st == "DL":
        return random_plate(rng, "delhi")
    ser = "".join(rng.choices(_SERIES_LETTERS, k=rng.choices((1, 2, 3), (0.25, 0.7, 0.05))[0]))
    return f"{st}{rng.randint(1, 99):02d}{ser}{rng.randint(1, 9999):04d}"


def _split_display(plate: str) -> list[str]:
    from .grammar import parse
    return parse(plate).display.split(" ")


def render_plate(plate: str, two_row: bool = False, style: str = "private") -> np.ndarray:
    """Render an HSRP-like plate. style: private | commercial | ev."""
    bg, fg = {"private": ((250, 250, 248), (15, 15, 15)), "commercial": ((248, 206, 40), (15, 15, 15)),
              "ev": ((24, 140, 70), (250, 250, 250))}[style]
    parts = _split_display(plate)
    if two_row:
        W, H = 340, 200
        top, bottom = " ".join(parts[:2]), " ".join(parts[2:])
        rows = [top, bottom]
        fsize = 74
    else:
        W, H = 520, 112
        rows = [" ".join(parts)]
        fsize = 78
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([3, 3, W - 4, H - 4], radius=12, outline=fg, width=5)
    # left HSRP strip: hologram chakra + vertical IND
    strip = 44 if not two_row else 40
    d.ellipse([10, 12, 10 + strip - 16, 12 + strip - 16], outline=(40, 70, 170), width=3)
    fi = _font(15)
    for i, ch in enumerate("IND"):
        d.text((18, H - 66 + i * 17), ch, fill=(40, 70, 170), font=fi)
    font = _font(fsize)
    x0 = strip + 8
    for r, text in enumerate(rows):
        bbox = d.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        avail = W - x0 - 14
        if tw > avail:
            f2 = _font(int(fsize * avail / tw))
            bbox = d.textbbox((0, 0), text, font=f2)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        else:
            f2 = font
        y = (H - th) // 2 - bbox[1] if not two_row else (12 + r * (H // 2 - 4)) - bbox[1] + (H // 2 - 16 - th) // 2
        d.text((x0 + (avail - tw) // 2, y), text, fill=fg, font=f2)
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


@dataclass
class Sample:
    image: np.ndarray        # BGR full scene
    plate: str               # ground truth (normalised)
    condition: str
    box: tuple[int, int, int, int]   # plate box in scene


def _background(rng: random.Random, W: int, H: int) -> np.ndarray:
    img = np.zeros((H, W, 3), np.uint8)
    sky = np.linspace(rng.randint(150, 210), rng.randint(90, 140), H // 2).astype(np.uint8)
    img[: H // 2] = sky[:, None, None]
    img[H // 2:] = rng.randint(70, 105)  # asphalt
    noise = np.random.default_rng(rng.randint(0, 1 << 30)).integers(-12, 12, (H, W, 1))
    img = np.clip(img.astype(int) + noise, 0, 255).astype(np.uint8)
    # lane marking + gate pillar for some context
    cv2.line(img, (W // 2, H // 2), (W // 2 - 60, H), (220, 220, 220), 6)
    cv2.rectangle(img, (20, 60), (70, H - 40), (120, 120, 130), -1)
    return img


def _vehicle(img: np.ndarray, rng: random.Random, cx: int, cy: int, scale: float, bike: bool) -> tuple[int, int, int, int]:
    color = tuple(int(c) for c in rng.choice([(40, 40, 160), (200, 200, 200), (30, 30, 30), (150, 80, 20),
                                               (230, 230, 230), (20, 90, 160), (90, 90, 90)]))
    if bike:
        w, h = int(170 * scale), int(260 * scale)
    else:
        w, h = int(520 * scale), int(330 * scale)
    x1, y1 = cx - w // 2, cy - h // 2
    cv2.rectangle(img, (x1, y1 + h // 3), (x1 + w, y1 + h), color, -1)
    if not bike:
        cv2.rectangle(img, (x1 + w // 8, y1), (x1 + w - w // 8, y1 + h // 3), color, -1)
        cv2.rectangle(img, (x1 + w // 6, y1 + h // 18), (x1 + w - w // 6, y1 + h // 3 - 4), (60, 50, 40), -1)
        for lx in (x1 + w // 14, x1 + w - w // 14 - w // 8):
            cv2.rectangle(img, (lx, y1 + h // 2), (lx + w // 8, y1 + h // 2 + h // 10), (30, 30, 200), -1)
    else:
        cv2.circle(img, (cx, y1 + h // 4), max(6, w // 4), (40, 40, 40), -1)
    return x1, y1, x1 + w, y1 + h


def _paste_plate(scene: np.ndarray, plate_img: np.ndarray, cx: int, cy: int, width: int,
                 oblique_deg: float = 0.0) -> tuple[int, int, int, int]:
    ph, pw = plate_img.shape[:2]
    h = int(width * ph / pw)
    src = np.float32([[0, 0], [pw, 0], [pw, ph], [0, ph]])
    k = np.tan(np.radians(abs(oblique_deg))) * 0.35
    w_eff = int(width * np.cos(np.radians(oblique_deg)))
    shrink = int(h * k)
    x1, y1 = cx - w_eff // 2, cy - h // 2
    if oblique_deg >= 0:
        dst = np.float32([[x1, y1], [x1 + w_eff, y1 + shrink], [x1 + w_eff, y1 + h - shrink], [x1, y1 + h]])
    else:
        dst = np.float32([[x1, y1 + shrink], [x1 + w_eff, y1], [x1 + w_eff, y1 + h], [x1, y1 + h - shrink]])
    M = cv2.getPerspectiveTransform(src, dst)
    H, W = scene.shape[:2]
    warped = cv2.warpPerspective(plate_img, M, (W, H))
    mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), M, (W, H))
    scene[mask > 0] = warped[mask > 0]
    return int(dst[:, 0].min()), int(dst[:, 1].min()), int(dst[:, 0].max()), int(dst[:, 1].max())


def _degrade(img: np.ndarray, condition: str, rng: random.Random) -> np.ndarray:
    nrng = np.random.default_rng(rng.randint(0, 1 << 30))
    out = img
    if condition == "night":
        out = (255 * ((out / 255.0) ** 2.3) * 0.75).astype(np.uint8)
        out = np.clip(out.astype(int) + nrng.normal(0, 14, out.shape), 0, 255).astype(np.uint8)
        out = cv2.GaussianBlur(out, (3, 3), 0.9)
        k = rng.randint(5, 9)
        kern = np.zeros((k, k)); kern[k // 2, :] = 1.0 / k
        out = cv2.filter2D(out, -1, kern)
    elif condition == "blur":
        k = rng.randint(7, 12)
        kern = np.zeros((k, k)); kern[k // 2, :] = 1.0 / k
        out = cv2.filter2D(out, -1, kern)
    elif condition == "dirty":
        pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil, "RGBA")
        for _ in range(rng.randint(15, 30)):
            x, y, r = rng.randint(0, pil.width), rng.randint(0, pil.height), rng.randint(3, 14)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(110, 85, 50, rng.randint(70, 150)))
        out = cv2.cvtColor(np.array(pil.filter(ImageFilter.GaussianBlur(0.8))), cv2.COLOR_RGB2BGR)
        out = cv2.convertScaleAbs(out, alpha=0.8, beta=20)
    if condition in ("day", "oblique", "two_row"):
        out = np.clip(out.astype(int) + nrng.normal(0, 4, out.shape), 0, 255).astype(np.uint8)
    return out


def make_sample(condition: str = "day", plate: str | None = None, rng: random.Random | None = None,
                size: tuple[int, int] = (960, 540), scale: float | None = None, center: tuple[int, int] | None = None,
                oblique: float | None = None) -> Sample:
    rng = rng or random.Random()
    W, H = size
    plate = plate or random_plate(rng)
    bike = condition == "two_row"
    style = rng.choices(["private", "commercial", "ev"], [0.75, 0.18, 0.07])[0]
    pimg = render_plate(plate, two_row=bike, style=style)
    scene = _background(rng, W, H)
    scale = scale if scale is not None else rng.uniform(0.85, 1.1)
    cx, cy = center or (W // 2 + rng.randint(-120, 120), int(H * 0.55) + rng.randint(-30, 30))
    _vehicle(scene, rng, cx, cy, scale, bike)
    pw = int((150 if bike else 250) * scale * rng.uniform(0.9, 1.1))
    ob = oblique if oblique is not None else (rng.choice([-1, 1]) * rng.uniform(28, 40) if condition == "oblique" else rng.uniform(-6, 6))
    box = _paste_plate(scene, pimg, cx, cy + int((60 if bike else 90) * scale), pw, ob)
    scene = _degrade(scene, condition, rng)
    return Sample(scene, plate, condition, box)


def make_pass(condition: str = "day", n_frames: int = 14, plate: str | None = None,
              rng: random.Random | None = None, size: tuple[int, int] = (960, 540)) -> tuple[list[np.ndarray], str]:
    """A vehicle approaching the camera across n frames (growing, moving down)."""
    rng = rng or random.Random()
    plate = plate or random_plate(rng)
    seed = rng.randint(0, 1 << 30)
    W, H = size
    frames = []
    x = W // 2 + rng.randint(-100, 100)
    ob = rng.choice([-1, 1]) * rng.uniform(25, 38) if condition == "oblique" else rng.uniform(-5, 5)
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        s = make_sample(condition, plate, random.Random(seed + i), size, scale=0.55 + 0.6 * t,
                        center=(x, int(H * 0.30 + H * 0.32 * t)), oblique=ob)
        frames.append(s.image)
    return frames, plate


def write_video(frames: list[np.ndarray], path: str, fps: int = 10) -> str:
    h, w = frames[0].shape[:2]
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in frames:
        vw.write(f)
    vw.release()
    return path
