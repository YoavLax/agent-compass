"""Render docs/img/demo.gif from a real analyzer run on a small sample repository.

    python -m pip install -e . pillow
    python scripts/make_demo_gif.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = (
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
)
SAMPLE = {
    "package.json": '{"scripts": {"test": "vitest", "lint": "eslint ."}}\n',
    ".github/copilot-instructions.md": "# Shop API\n\nA small REST service.\n\n## Guidelines\n\nWrite clean code.\n",
    ".github/skills/deploy/SKILL.md": "---\nname: deployer\ndescription: Deploys stuff.\n---\n\nRun scripts/deploy.sh.\n",
}
WIDTH, LINE, SIZE, ROWS = 1000, 22, 15, 19
COMMAND = "uvx agentcompass-cli ."


def _report() -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        for rel, text in SAMPLE.items():
            path = Path(tmp) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        out = subprocess.run(
            [sys.executable, "-c", "from airx.cli import _run; _run()", tmp, "--fail-on", "never"],
            capture_output=True, text=True, check=True,
        ).stdout.replace(str(Path(tmp).resolve()), "~/shop-api").replace(tmp, "~/shop-api")
    lines = out.splitlines()

    def section(title: str, count: int) -> list[str]:
        start = next(i for i, line in enumerate(lines) if line.startswith(title))
        return lines[start:start + count]

    start = next(i for i, line in enumerate(lines) if line.startswith("Overall score"))
    errors = [i for i, line in enumerate(lines) if line.lstrip().startswith("[error")]
    shown = lines[start:start + 3] + [""] + section("Findings", 1)
    for i in errors[:2]:
        shown += lines[i:i + 2]
    return shown + ["  ...", ""] + section("Top fixes", 7)


def main() -> None:
    font_path = next(p for p in FONTS if Path(p).exists())
    font = ImageFont.truetype(font_path, SIZE)
    max_chars = int((WIDTH - 40) // font.getlength("M"))

    def clip(text: str) -> str:
        return text if len(text) <= max_chars else text[: max_chars - 1] + "…"

    def colour(text: str) -> str:
        if text.startswith("$"):
            return "#ffffff"
        if "[error" in text:
            return "#ff7b72"
        if text.startswith("Overall"):
            return "#f2cc60"
        if text.lstrip()[:3] in ("1. ", "2. ", "3. "):
            return "#7ee787"
        return "#c9d1d9"

    def frame(lines: list[str]) -> Image.Image:
        image = Image.new("RGB", (WIDTH, ROWS * LINE + 40), "#0d1117")
        draw = ImageDraw.Draw(image)
        for row, text in enumerate(lines[-ROWS:]):
            draw.text((20, 20 + row * LINE), clip(text), font=font, fill=colour(text))
        return image

    frames = [frame([f"$ {COMMAND[:n]}"]) for n in range(0, len(COMMAND) + 1, 2)]
    durations = [90] * len(frames)
    shown = [f"$ {COMMAND}", ""]
    for line in _report():
        shown.append(line)
        frames.append(frame(shown))
        durations.append(160)
    durations[-1] = 6000
    frames[0].save(
        ROOT / "docs" / "img" / "demo.gif", save_all=True, append_images=frames[1:],
        duration=durations, loop=0, optimize=True,
    )


if __name__ == "__main__":
    main()
