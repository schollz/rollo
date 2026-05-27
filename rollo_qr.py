#!/usr/bin/env -S uv --quiet run --script
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "pillow>=10.0",
#     "qrcode[pil]>=8.0",
# ]
# ///

from __future__ import annotations

import argparse
import subprocess
import sys
import urllib.request
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont


PDF_SIZE_IN = 2
DPI = 300
CANVAS_PX = PDF_SIZE_IN * DPI
QR_TARGET_PX = 360
LABEL = "guide"
FONT_URL = (
    "https://raw.githubusercontent.com/google/fonts/main/"
    "ofl/robotomono/RobotoMono%5Bwght%5D.ttf"
)


def find_roboto_mono() -> Path:
    candidates = [
        Path.home() / ".cache" / "zeptocore" / "RobotoMono[wght].ttf",
        Path("/Library/Fonts/RobotoMono-Regular.ttf"),
        Path("/Library/Fonts/Roboto Mono Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/RobotoMono-Regular.ttf"),
        Path("/usr/share/fonts/truetype/roboto/RobotoMono-Regular.ttf"),
        Path("/usr/share/fonts/truetype/roboto/unhinted/RobotoMono-Regular.ttf"),
        Path("/usr/local/share/fonts/RobotoMono-Regular.ttf"),
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    try:
        fc_match = subprocess.run(
            ["fc-match", "-f", "%{file}", "Roboto Mono"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        if fc_match.returncode == 0:
            matched = Path(fc_match.stdout.strip())
            if matched.exists() and "Roboto" in matched.name and "Mono" in matched.name:
                return matched
    except FileNotFoundError:
        pass

    cache_path = candidates[0]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(FONT_URL, cache_path)
    return cache_path


def make_qr(data: str) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=16,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    return image.resize((QR_TARGET_PX, QR_TARGET_PX), Image.Resampling.NEAREST)


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return right - left, bottom - top


def render_pdf(output_path: Path, qr_data: str) -> None:
    canvas = Image.new("RGB", (CANVAS_PX, CANVAS_PX), "white")
    draw = ImageDraw.Draw(canvas)
    qr = make_qr(qr_data)

    font_path = find_roboto_mono()
    font = ImageFont.truetype(str(font_path), size=44)
    text_w, text_h = text_size(draw, LABEL, font)

    gap = 28
    total_h = qr.height + gap + text_h
    qr_x = (CANVAS_PX - qr.width) // 2
    qr_y = (CANVAS_PX - total_h) // 2
    text_x = (CANVAS_PX - text_w) // 2
    text_y = qr_y + qr.height + gap

    canvas.paste(qr, (qr_x, qr_y))
    draw.text((text_x, text_y), LABEL, fill="black", font=font)
    canvas.save(output_path, "PDF", resolution=DPI)


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be 1 or greater")
    return parsed


def print_pdf(pdf_path: Path, printer: str, copies: int) -> str:
    command = [
        "lp",
        "-d",
        printer,
        "-n",
        str(copies),
        "-o",
        f"PageSize=Custom.{PDF_SIZE_IN}x{PDF_SIZE_IN}in",
        "-o",
        "fit-to-page",
        str(pdf_path),
    ]
    result = subprocess.run(
        command,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "lp failed"
        raise RuntimeError(message)
    return result.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(
        description='Create a 2" x 2" PDF with a QR code and guide label.'
    )
    parser.add_argument(
        "-qr",
        "--qr",
        required=True,
        help="Required QR code payload, for example: zeptocore.com/diy",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("guide_qr.pdf"),
        help="Output PDF path. Defaults to guide_qr.pdf.",
    )
    parser.add_argument(
        "-print",
        "--print",
        dest="print_copies",
        nargs="?",
        const=1,
        default=0,
        type=positive_int,
        metavar="COPIES",
        help='Print COPIES of the generated PDF to the ROLLO printer as 2" x 2" labels. Defaults to 1.',
    )
    parser.add_argument(
        "--printer",
        default="ROLLO",
        help="Printer queue to use with -print. Defaults to ROLLO.",
    )
    args = parser.parse_args()

    render_pdf(args.output, args.qr)
    print(args.output)
    if args.print_copies:
        try:
            print(print_pdf(args.output, args.printer, args.print_copies))
        except RuntimeError as error:
            print(f"print failed: {error}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
