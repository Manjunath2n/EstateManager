"""Generate demo files in sample_assets/ (run automatically on startup if missing).

- upi_receipt_b304.png  : clean UPI screenshot, Rs 22,000, UTR, B-304 in remarks
- blurry_receipt.png    : low-quality receipt with no flat number
- leak_photo.png        : stylised kitchen-sink leak photo
- ac_photo.png          : AC unit not cooling
- voice_note_b304.wav   : Hinglish voice note (Windows SAPI TTS when available, else a tone)
"""
from __future__ import annotations

import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ASSETS = Path(__file__).parent / "sample_assets"

VOICE_TEXT = (
    "Namaste, main Rajesh Sharma bol raha hoon, flat B 304 se. "
    "Kitchen sink ke neeche paani leak ho raha hai, pipe se lagataar paani tapak raha hai. "
    "Please jaldi plumber bhej dijiye. Dhanyavaad."
)


def _font(size: int, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except OSError:
                pass
    return ImageFont.load_default()


def make_upi_receipt(path: Path) -> None:
    w, h = 720, 1280
    img = Image.new("RGB", (w, h), "#ffffff")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 220], fill="#5f259f")
    d.text((40, 60), "PhonePe", font=_font(48, True), fill="white")
    d.text((40, 135), "Transaction Successful", font=_font(34), fill="#e8dcff")
    d.ellipse([w // 2 - 70, 270, w // 2 + 70, 410], fill="#1fa463")
    d.line([(w // 2 - 35, 340), (w // 2 - 8, 368), (w // 2 + 40, 312)], fill="white", width=12)
    d.text((w // 2, 470), "\u20b9 22,000", font=_font(76, True), fill="#111111", anchor="mm")
    d.text((w // 2, 545), "Rs. 22,000.00 paid", font=_font(30), fill="#555555", anchor="mm")
    rows = [
        ("Paid to", "Vikram Mehta"),
        ("UPI ID", "vikram.mehta@okhdfcbank"),
        ("From", "Rajesh Sharma"),
        ("Remarks", "Rent June B-304"),
        ("Date", "05 Jun 2026, 10:42 AM"),
        ("UTR", "415623789012"),
        ("Transaction ID", "T2606051042318823"),
    ]
    y = 620
    for k, v in rows:
        d.text((50, y), k, font=_font(28), fill="#777777")
        d.text((w - 50, y), v, font=_font(30, True), fill="#111111", anchor="ra")
        y += 80
        d.line([(50, y - 18), (w - 50, y - 18)], fill="#eeeeee", width=2)
    d.text((w // 2, h - 60), "Powered by UPI  |  HDFC Bank", font=_font(24), fill="#999999", anchor="mm")
    img.save(path)


def make_blurry_receipt(path: Path) -> None:
    w, h = 640, 900
    img = Image.new("RGB", (w, h), "#f3efe6")
    d = ImageDraw.Draw(img)
    d.text((w // 2, 80), "Payment Received", font=_font(44, True), fill="#333333", anchor="mm")
    d.text((w // 2, 220), "Rs 18,500", font=_font(70, True), fill="#222222", anchor="mm")
    lines = ["To: Owner", "Ref: 9912 4471 ...", "Date: 0? Jun 2026", "Note: rent"]
    y = 340
    for line in lines:
        d.text((60, y), line, font=_font(34), fill="#444444")
        y += 70
    img = img.rotate(7, expand=False, fillcolor="#d9d4c8")
    img = img.filter(ImageFilter.GaussianBlur(3.2))
    img = img.resize((w // 2, h // 2)).resize((w, h))
    img.save(path)


def make_leak_photo(path: Path) -> None:
    w, h = 900, 700
    img = Image.new("RGB", (w, h), "#cfd8dc")
    d = ImageDraw.Draw(img)
    # tiles
    for x in range(0, w, 90):
        d.line([(x, 0), (x, 330)], fill="#b0bec5", width=3)
    for y in range(0, 330, 90):
        d.line([(0, y), (w, y)], fill="#b0bec5", width=3)
    # counter + sink
    d.rectangle([0, 300, w, 360], fill="#6d4c41")
    d.rounded_rectangle([250, 250, 650, 330], radius=20, fill="#eceff1", outline="#90a4ae", width=4)
    d.rectangle([430, 160, 460, 260], fill="#90a4ae")
    d.rectangle([430, 160, 540, 185], fill="#90a4ae")
    # cabinet + pipe
    d.rectangle([0, 360, w, h], fill="#8d6e63")
    d.rectangle([300, 360, 340, 560], fill="#b0bec5")
    d.rectangle([300, 540, 520, 575], fill="#b0bec5")
    # leak drops + puddle
    for i, (x, y) in enumerate([(330, 590), (338, 620), (326, 648), (360, 600)]):
        d.ellipse([x - 7, y - 10, x + 7, y + 10], fill="#29b6f6")
    d.ellipse([200, 640, 560, 700], fill="#4fc3f7")
    d.rectangle([0, 0, w, 50], fill="#263238")
    d.text((20, 10), "Kitchen sink - B-304 - water leaking from pipe", font=_font(26, True), fill="white")
    img.filter(ImageFilter.SMOOTH).save(path)


def make_ac_photo(path: Path) -> None:
    w, h = 900, 600
    img = Image.new("RGB", (w, h), "#fff8e1")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([120, 120, 780, 330], radius=30, fill="#fafafa", outline="#bdbdbd", width=5)
    for y in range(270, 320, 12):
        d.line([(170, y), (730, y)], fill="#e0e0e0", width=4)
    d.ellipse([700, 150, 730, 180], fill="#e53935")
    d.text((w // 2, 420), "AC not cooling - C-102 bedroom", font=_font(36, True), fill="#5d4037", anchor="mm")
    d.text((w // 2, 480), "Display: 30\u00b0C  |  Error E4", font=_font(30), fill="#795548", anchor="mm")
    img.save(path)


def _tone_wav(path: Path) -> None:
    rate = 16000
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(rate * 2)
        )
        wf.writeframes(frames)


def make_voice_note(path: Path) -> None:
    """Use Windows SAPI TTS (offline) for a realistic spoken note; fall back to a tone."""
    if sys.platform == "win32":
        safe_text = VOICE_TEXT.replace("'", "''")
        safe_path = str(path).replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = -1; "
            f"$s.SetOutputToWaveFile('{safe_path}'); "
            f"$s.Speak('{safe_text}'); $s.Dispose()"
        )
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, timeout=60,
                           capture_output=True)
            if path.exists() and path.stat().st_size > 10000:
                return
        except Exception:
            pass
    _tone_wav(path)


def ensure_assets(force: bool = False) -> None:
    ASSETS.mkdir(exist_ok=True)
    makers = {
        "upi_receipt_b304.png": make_upi_receipt,
        "blurry_receipt.png": make_blurry_receipt,
        "leak_photo.png": make_leak_photo,
        "ac_photo.png": make_ac_photo,
        "voice_note_b304.wav": make_voice_note,
    }
    for name, fn in makers.items():
        p = ASSETS / name
        if force or not p.exists():
            fn(p)


if __name__ == "__main__":
    ensure_assets(force="--force" in sys.argv)
    print("Assets written to", ASSETS)
