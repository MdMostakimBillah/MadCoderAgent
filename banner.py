#!/usr/bin/env python3
"""MadCoder terminal welcome banner."""
import getpass
import os
import shutil
import socket
import sys
from datetime import datetime

# ── Config ───────────────────────────────────────────────────────────────
NAME_COLORS = [(128, 128, 128), (255, 255, 255)]   # Mad (#808080) -> Coder (#ffffff)
TAGLINE = "Build. Break. Fix. Repeat."
CENTER = False                                    # True = center in terminal

LOGO_GLYPHS = {
    "M": ["G...G", "GG.GG", "G.G.G", "GgGgG", "GgggG", "GgggG"],
    "a": ["....",  "GGGG",  "...G",  "GGGG",  "G..G",  "GGGG"],
    "d_gray": ["...G", "GGGG", "G..G", "GggG", "GggG", "GGGG"],
    "C": ["WWWW",  "W...",  "Wwww",  "Wwww",  "Wwww",  "WWWW"],
    "o": ["....",  "WWWW",  "W..W",  "WwwW",  "WwwW",  "WWWW"],
    "d_white": ["...W", "WWWW", "W..W", "WwwW", "WwwW", "WWWW"],
    "e": ["....",  "WWWW",  "W..W",  "WWWW",  "Wwww",  "WWWW"],
    "r": ["....",  "WWW.",  "W..W",  "Www.",  "W...",  "W..."],
}
LOGO_GRID = [
    ".".join(LOGO_GLYPHS[k][row] for k in ("M", "a", "d_gray", "C", "o", "d_white", "e", "r"))
    for row in range(6)
]
LOGO_RGB = {
    "G": (128, 128, 128),
    "g": (44, 44, 44),
    "W": (255, 255, 255),
    "w": (74, 74, 74),
}

MAD = [
    "█▄ ▄█ ▄▄▄   █",
    "█ ▀ █ █▄█ ▄▀█",
    "█   █ █▀█ █▄█",
]
CODER = [
    " █▀▀ ▄▄▄   █ ▄▄▄ ▄▄ ",
    " █   █ █ ▄▀█ █▄█ █ ▀",
    " █▄▄ █▄█ █▄█ █▄▄ █  ",
]

# ── Color helpers ────────────────────────────────────────────────────────
USE_COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ
TRUECOLOR = os.environ.get("COLORTERM", "") in ("truecolor", "24bit")
RESET, DIM, BOLD = "\033[0m", "\033[2m", "\033[1m"

def rgb_to_256(r, g, b):
    q = lambda v: round(v / 255 * 5)
    return 16 + 36 * q(r) + 6 * q(g) + q(b)

def fg(rgb):
    if not USE_COLOR:
        return ""
    if TRUECOLOR:
        return "\033[38;2;%d;%d;%dm" % rgb
    return "\033[38;5;%dm" % rgb_to_256(*rgb)

def bg(rgb):
    if not USE_COLOR:
        return ""
    if TRUECOLOR:
        return "\033[48;2;%d;%d;%dm" % rgb
    return "\033[48;5;%dm" % rgb_to_256(*rgb)

def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def gradient_line(text, width):
    """Color each character along a left-to-right gradient."""
    out = []
    for i, ch in enumerate(text):
        if ch == " ":
            out.append(ch)
        else:
            out.append(fg(lerp(NAME_COLORS[0], NAME_COLORS[1], i / max(width - 1, 1))) + ch)
    return "".join(out) + (RESET if USE_COLOR else "")

def render_block_logo_lines():
    """Renders OpenCode-style half-block lines with fg/bg shadow tones."""
    lines = []
    width = len(LOGO_GRID[0])
    for pair_idx in range(0, len(LOGO_GRID), 2):
        top_row = LOGO_GRID[pair_idx]
        bot_row = LOGO_GRID[pair_idx + 1] if pair_idx + 1 < len(LOGO_GRID) else "." * width
        buf = []
        for top_code, bot_code in zip(top_row, bot_row):
            top_c = LOGO_RGB.get(top_code)
            bot_c = LOGO_RGB.get(bot_code)
            if top_c is None and bot_c is None:
                buf.append(" ")
            elif top_c == bot_c:
                buf.append(f"{fg(top_c)}█{RESET if USE_COLOR else ''}")
            elif top_c is not None and bot_c is None:
                buf.append(f"{fg(top_c)}▀{RESET if USE_COLOR else ''}")
            elif top_c is None and bot_c is not None:
                buf.append(f"{fg(bot_c)}▄{RESET if USE_COLOR else ''}")
            else:
                buf.append(f"{fg(top_c)}{bg(bot_c)}▀{RESET if USE_COLOR else ''}")
        lines.append("".join(buf))
    return lines, width

def style(code, text):
    return f"{code}{text}{RESET}" if USE_COLOR else text

# ── Content ──────────────────────────────────────────────────────────────
def greeting():
    h = datetime.now().hour
    part = "morning" if h < 12 else "afternoon" if h < 18 else "evening"
    return f"Good {part}"

def build(center: bool = CENTER):
    logo_lines, width = render_block_logo_lines()
    lines = [""]
    lines += logo_lines
    lines.append("")
    lines.append(style(DIM, "─" * width))
    lines.append(
        f"{style(BOLD, greeting() + ', ' + getpass.getuser())}"
        f"  {style(DIM, '·')}  {style(DIM, TAGLINE)}"
    )
    lines.append(style(
        DIM,
        f"{getpass.getuser()}@{socket.gethostname()}  ·  "
        f"{datetime.now().strftime('%a %d %b %Y, %H:%M')}"
    ))
    lines.append("")
    pad = ""
    if center:
        cols = shutil.get_terminal_size((80, 24)).columns
        pad = " " * max((cols - width) // 2, 0)
    return [pad + l if l else l for l in lines], width

def get_banner_text(center: bool = False) -> str:
    lines, _ = build(center=center)
    return "\n".join(lines)

def main():
    lines, _ = build(center=CENTER)
    print("\n".join(lines))

if __name__ == "__main__":
    main()
