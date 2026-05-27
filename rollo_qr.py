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
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageOps


PDF_SIZE_IN = 2
DPI = 600
CANVAS_PX = PDF_SIZE_IN * DPI
QR_TARGET_PX = 1120
QR_BORDER_MODULES = 4
MAX_DITHER_RATIO = 39


def cover_resize(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    width, height = image.size
    target_width, target_height = size
    scale = max(target_width / width, target_height / height)
    resized = image.resize(
        (round(width * scale), round(height * scale)),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - target_width) // 2
    top = (resized.height - target_height) // 2
    return resized.crop((left, top, left + target_width, top + target_height))


def choose_ratio(qr_size: int) -> int:
    output_modules = qr_size + QR_BORDER_MODULES * 2
    for ratio in range(MAX_DITHER_RATIO, 0, -2):
        if output_modules * ratio <= QR_TARGET_PX:
            return ratio
    return 1


def is_locked_position(x: int, y: int, size: int) -> bool:
    if x == 6 or y == 6:
        return True
    if x < 8 and y < 8:
        return True
    if x > size - 9 and y < 8:
        return True
    if y > size - 9 and x < 8:
        return True
    if size >= 25 and size - 10 < x < size - 4 and size - 10 < y < size - 4:
        return True
    return False


def bump_target(targets: list[list[float]], x: int, y: int, error: float) -> None:
    if y < 0 or y >= len(targets) or x < 0 or x >= len(targets[y]):
        return
    targets[y][x] = max(0.0, min(1.0, targets[y][x] - error))


def make_qr_matrix(data: str) -> list[list[bool]]:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=1,
        border=0,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr.get_matrix()


def make_plain_qr(data: str) -> Image.Image:
    matrix = make_qr_matrix(data)
    module_count = len(matrix)
    output_modules = module_count + QR_BORDER_MODULES * 2
    module_px = choose_ratio(module_count)
    image = Image.new(
        "RGB",
        (output_modules * module_px, output_modules * module_px),
        "white",
    )
    draw = ImageDraw.Draw(image)

    for row_index, row in enumerate(matrix):
        for col_index, is_dark in enumerate(row):
            if not is_dark:
                continue
            x0 = (col_index + QR_BORDER_MODULES) * module_px
            y0 = (row_index + QR_BORDER_MODULES) * module_px
            draw.rectangle((x0, y0, x0 + module_px - 1, y0 + module_px - 1), fill="black")

    return image


def make_dithered_qr(data: str, style_image_path: Path) -> Image.Image:
    matrix = make_qr_matrix(data)
    qr_size = len(matrix)
    ratio = choose_ratio(qr_size)
    big_size = qr_size * ratio
    center_offset = ratio // 2
    anchor_radius = max(1, round(ratio * 0.38))
    cells: list[list[dict[str, bool | str]]] = []

    for y in range(big_size):
        row = []
        qr_y = y // ratio
        sub_y = y % ratio
        for x in range(big_size):
            qr_x = x // ratio
            sub_x = x % ratio
            locked = is_locked_position(qr_x, qr_y, qr_size)
            if locked:
                cell_type = "locked"
            elif (
                abs(sub_x - center_offset) <= anchor_radius
                and abs(sub_y - center_offset) <= anchor_radius
            ):
                cell_type = "data"
            else:
                cell_type = "free"
            row.append({"black": matrix[qr_y][qr_x], "type": cell_type})
        cells.append(row)

    style_image = Image.open(style_image_path).convert("RGB")
    style_image = cover_resize(style_image, (big_size, big_size))
    style_image = ImageOps.autocontrast(style_image.convert("L"))
    targets: list[list[float]] = []
    for y in range(big_size):
        row = []
        for x in range(big_size):
            gray = style_image.getpixel((x, y)) / 255.0
            row.append(max(0.0, min(1.0, gray**2.2)))
        targets.append(row)

    for y in range(big_size):
        for x in range(big_size):
            cell = cells[y][x]
            if cell["type"] != "data":
                continue
            actual = 0.0 if cell["black"] else 1.0
            error = actual - targets[y][x]
            bump_target(targets, x + 1, y, error * 3.0 / 16.0)
            bump_target(targets, x - 1, y, error * 3.0 / 16.0)
            bump_target(targets, x, y + 1, error * 3.0 / 16.0)
            bump_target(targets, x, y - 1, error * 3.0 / 16.0)
            bump_target(targets, x + 1, y + 1, error * 1.0 / 16.0)
            bump_target(targets, x - 1, y + 1, error * 1.0 / 16.0)
            bump_target(targets, x + 1, y - 1, error * 1.0 / 16.0)
            bump_target(targets, x - 1, y - 1, error * 1.0 / 16.0)

    def is_free(x: int, y: int) -> bool:
        return 0 <= y < big_size and 0 <= x < big_size and cells[y][x]["type"] == "free"

    for y in range(big_size):
        for x in range(big_size):
            cell = cells[y][x]
            if cell["type"] != "free":
                continue
            new_black = targets[y][x] < 0.5
            cell["black"] = new_black
            actual = 0.0 if new_black else 1.0
            error = actual - targets[y][x]

            neighbors = [
                (x + 1, y, 7.0),
                (x - 1, y + 1, 3.0),
                (x, y + 1, 5.0),
                (x + 1, y + 1, 1.0),
            ]
            total = sum(weight for nx, ny, weight in neighbors if is_free(nx, ny))
            if total == 0:
                continue
            for nx, ny, weight in neighbors:
                if is_free(nx, ny):
                    bump_target(targets, nx, ny, error * weight / total)

    output_size = big_size + QR_BORDER_MODULES * ratio * 2
    image = Image.new("RGB", (output_size, output_size), "white")
    pixels = image.load()
    offset = QR_BORDER_MODULES * ratio
    for y, row in enumerate(cells):
        for x, cell in enumerate(row):
            pixels[x + offset, y + offset] = (0, 0, 0) if cell["black"] else (255, 255, 255)

    return image


def make_qr(data: str, style_image_path: Path | None = None) -> Image.Image:
    if style_image_path is None:
        return make_plain_qr(data)
    return make_dithered_qr(data, style_image_path)


def render_pdf(output_path: Path, qr_data: str, style_image_path: Path | None) -> None:
    canvas = Image.new("RGB", (CANVAS_PX, CANVAS_PX), "white")
    qr = make_qr(qr_data, style_image_path)

    qr_x = (CANVAS_PX - qr.width) // 2
    qr_y = (CANVAS_PX - qr.height) // 2

    canvas.paste(qr, (qr_x, qr_y))
    canvas.save(output_path, "PDF", resolution=DPI)


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be 1 or greater")
    return parsed


def existing_file(value: str) -> Path:
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"file does not exist: {value}")
    return path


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
        description='Create a 2" x 2" PDF with a QR code.'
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
        "-image",
        "--image",
        type=existing_file,
        help="Optional image to dither into the QR dark modules.",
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

    render_pdf(args.output, args.qr, args.image)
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
