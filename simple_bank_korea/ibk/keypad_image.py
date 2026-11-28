"""Recognize the observed IBK numeric keypad from its rendered pixels only.

This deliberately supports one 249 x 193 layout and 1x through 3x screenshots. It
does not read bank JavaScript state, hidden fields, or key-allocation responses.
Small masks below were transcribed from credential-free rendered key cells;
the full bank page and its central logo are not distributed with the library.
"""
from __future__ import annotations

from io import BytesIO
import math
import warnings

from PIL import Image, UnidentifiedImageError

from .errors import _safe_keypad_cell


_FAILURE = "숫자 키패드 화면을 확실하게 인식하지 못했습니다."
_REASONS = frozenset({
    "unrecognized_keypad", "image_decode_failed", "unsupported_image_format",
    "unsupported_image_size", "image_not_opaque", "cell_shape_unrecognized",
    "digit_ambiguous", "layout_incomplete", "layout_ambiguous",
    "image_changed_during_capture",
})
_FORMATS = frozenset({"PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "AVIF", "ICO", "OTHER"})


class KeypadRecognitionError(ValueError):
    """A fixed error message with only allowlisted, noncredential metadata."""

    def __init__(self, reason: str = "unrecognized_keypad", *,
                 image_size: tuple[int, int] | None = None, image_format: str | None = None,
                 cell: dict | None = None):
        super().__init__(_FAILURE)
        self.reason = reason if type(reason) is str and reason in _REASONS else "unrecognized_keypad"
        self.image_size = (tuple(image_size) if type(image_size) in (tuple, list)
                           and len(image_size) == 2
                           and all(type(value) is int and 1 <= value <= 1_000_000 for value in image_size)
                           else None)
        self.image_format = (None if image_format is None else
                             image_format if type(image_format) is str and image_format in _FORMATS else "OTHER")
        self.cell = _safe_keypad_cell(cell)

    def diagnostic(self) -> dict[str, object]:
        result = {"reason": self.reason,
                  "image_size": list(self.image_size) if self.image_size is not None else None,
                  "image_format": self.image_format}
        # Public metadata can be mutated by callers. Rebuild the fixed shape
        # on every read, including a fresh bbox list, without exposing pixels.
        cell = _safe_keypad_cell(self.cell)
        if cell is not None:
            result["cell"] = cell
        return result


_SIZE = (249, 193)
_CENTERS = (
    (64, 50), (105, 50), (146, 50), (187, 50),
    (64, 91), (187, 91), (64, 132), (187, 132),
    (64, 173), (105, 173), (146, 173), (187, 173),
)

# '#': a dark, approximately neutral pixel. These are small shape references,
# not a digit ordering: every captured keypad is recognized independently.
_GLYPH_ROWS = {
    "0": ("..####...", ".##..###.", "###....##", "##.....##", "##......#",
          "##......#", "##......#", "##......#", "##......#", "##.....##",
          "##.....##", ".##...##.", ".######.."),
    "1": ("...##..", ".####..", "...##..", "...##..", "...##..", "...##..",
          "...##..", "...##..", "...##..", "....#..", "...##..", "...##..", "#######"),
    "2": ("..####...", ".##..###.", "......##.", "......##.", ".......#.",
          "......##.", "......##.", ".....##..", "....###..", "...###...",
          "..###....", ".###.....", "#########"),
    "3": ("..####...", "###..###.", "......##.", "......##.", "......##.",
          ".....###.", "..#####..", "....####.", ".......##", "........#",
          "........#", "##....###", "########."),
    "4": ("......##..", ".....###..", ".....###..", "....####..", "...###.#..",
          "..###..#..", "..##...#..", ".##....#..", "##########", "......###.",
          "......##..", ".......#..", ".......#.."),
    "5": (".######.", ".##.....", ".##.....", ".##.....", ".##.....", "######..",
          ".##..###", "......##", ".......#", ".......#", ".......#", "##....##", "#######."),
    "6": ("...#####.", "..##...##", ".##......", ".#.......", "##.......",
          "##.####..", "###...###", "##.....##", "##......#", "##......#",
          ".#......#", ".##....##", "..######."),
    "7": ("########", ".....###", ".....##.", "....##..", "....##..", "...##...",
          "...##...", "...##...", "...##...", "...#....", "...#....", "..##....", "..##...."),
    "8": ("...###...", "..##.###.", ".##...##.", ".##....#.", ".##...##.",
          "..###.##.", "..#####..", ".##..###.", "##.....##", "##......#",
          "##......#", "###....##", ".#######."),
    "9": ("..####...", ".##..###.", "##....###", "##.....##", "##......#",
          "##.....##", "###...###", ".#####.##", ".......##", ".......##",
          ".......##", ".#....##.", ".######.."),
}

# A second observed rendering of 1 has a thinner, antialiased stem. These
# pixels come from the existing LANCZOS normalization of a 371 x 288 PNG;
# bilinear/nearest 249 x 193 copies can lose one more dark pixel and narrowly
# miss the original reference. Keep both shapes without widening thresholds.
_THIN_ONE_ROWS = (
    "..###..", ".####..", "...##..", "....#..", "....#..", "....#..",
    "....#..", "....#..", "....#..", "....#..", "....#..", "...##..", "#######",
)

# The two unused cells carry this small blue mark. A white/unknown cell must
# not be silently accepted as a blank: its visible mark must also match.
_BLANK_ROWS = (
    "....####..........", "...######.........", "..#########.......",
    "..###############.", "..###############.", "..################",
    ".#################", ".################.", "#################.",
    "#################.", "#################.", "################..",
    "################..", ".###############..", "..#############...",
    ".....##########...", "........#######...", "...........#......",
)


def _points(rows: tuple[str, ...]) -> frozenset[tuple[int, int]]:
    return frozenset((x, y) for y, row in enumerate(rows) for x, mark in enumerate(row) if mark == "#")


_GLYPHS = {digit: (_points(rows),) for digit, rows in _GLYPH_ROWS.items()}
_GLYPHS["1"] += (_points(_THIN_ONE_ROWS),)
_BLANK = _points(_BLANK_ROWS)

_MAX_DIGIT_DISTANCE = 0.27
# For candidate C and reference R, Jaccard similarity cannot exceed |C|/|R|.
# A candidate must therefore contain at least (1 - distance_limit) * |R|
# pixels to pass. Derive this necessary prefilter from the smallest reference
# (currently 26 pixels -> 19), rather than rejecting valid sparse shapes at 25.
# Every surviving cell must still pass geometry, shape, margin and layout checks.
_MIN_DARK_PIXELS = math.ceil(
    (1 - _MAX_DIGIT_DISTANCE) * min(len(shape) for variants in _GLYPHS.values() for shape in variants)
)


def _normalizations(data: bytes) -> tuple[tuple[Image.Image, ...], tuple[int, int], str]:
    if not isinstance(data, bytes) or not data or len(data) > 1_000_000:
        raise KeypadRecognitionError("image_decode_failed")
    image_size = None
    image_format = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                width, height = source.size
                image_size, image_format = source.size, source.format
                if source.format not in {"PNG", "JPEG"}:
                    raise KeypadRecognitionError("unsupported_image_format", image_size=image_size,
                                                 image_format=image_format)
                scale = next((factor for factor in (1, 2, 3)
                              if abs(width - _SIZE[0] * factor) <= 1
                              and abs(height - _SIZE[1] * factor) <= 1), None)
                # Fractional device scales must describe one common scale in
                # [1, 3], allowing only the half-pixel rounding of each size.
                # The existing integer edge-crop alternatives remain separate.
                lower = max(1.0, (width - 0.5) / _SIZE[0], (height - 0.5) / _SIZE[1])
                upper = min(3.0, (width + 0.5) / _SIZE[0], (height + 0.5) / _SIZE[1])
                if scale is None and lower > upper:
                    raise KeypadRecognitionError("unsupported_image_size", image_size=image_size,
                                                 image_format=image_format)
                rgba = source.convert("RGBA")
                if rgba.getchannel("A").getextrema() != (255, 255):
                    raise KeypadRecognitionError("image_not_opaque", image_size=image_size,
                                                 image_format=image_format)
                image = rgba.convert("RGB")
                if scale is None:
                    normalized = image.resize(_SIZE, getattr(Image, "Resampling", Image).LANCZOS)
                    return (normalized,), image_size, image_format
                # A one-pixel crop/rounding discrepancy must not stretch every
                # glyph. Pad/crop the outer edge before integer-DPR reduction.
                target = (_SIZE[0] * scale, _SIZE[1] * scale)
                x_offsets = (0,) if width == target[0] else (0, target[0] - width)
                y_offsets = (0,) if height == target[1] else (0, target[1] - height)
                normalized = []
                for x in x_offsets:
                    for y in y_offsets:
                        canvas = Image.new("RGB", target, "white")
                        canvas.paste(image, (x, y))
                        if scale != 1:
                            canvas = canvas.resize(_SIZE, getattr(Image, "Resampling", Image).LANCZOS)
                        normalized.append(canvas)
                return tuple(normalized), image_size, image_format
    except KeypadRecognitionError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        raise KeypadRecognitionError("image_decode_failed", image_size=image_size,
                                     image_format=image_format) from None


def _bounds(points: set[tuple[int, int]]) -> tuple[int, int, int, int]:
    if not points:
        raise KeypadRecognitionError("cell_shape_unrecognized")
    return (min(x for x, _ in points), min(y for _, y in points),
            max(x for x, _ in points) + 1, max(y for _, y in points) + 1)


def _at_origin(points: set[tuple[int, int]], box: tuple[int, int, int, int]) -> frozenset[tuple[int, int]]:
    return frozenset((x - box[0], y - box[1]) for x, y in points)


def _distance(reference: frozenset[tuple[int, int]], candidate: frozenset[tuple[int, int]]) -> float:
    # One-pixel translations absorb antialiasing/crop rounding, not rotations,
    # arbitrary font resizing, or changes to the arrangement of key cells.
    best = 1.0
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            shifted = frozenset((x + dx, y + dy) for x, y in candidate)
            score = len(reference ^ shifted) / len(reference | shifted)
            best = min(best, score)
    return best


def _recognize_cell(image: Image.Image, center: tuple[int, int], *,
                    cell_index: int | None = None) -> str | None:
    cx, cy = center
    cell = image.crop((cx - 15, cy - 15, cx + 15, cy + 15))
    dark: set[tuple[int, int]] = set()
    blue: set[tuple[int, int]] = set()
    for y in range(30):
        for x in range(30):
            r, g, b = cell.getpixel((x, y))
            if max(r, g, b) - min(r, g, b) <= 30 and max(r, g, b) < 180:
                dark.add((x, y))
            if b - r > 35 and g - r > 15 and b > 60:
                blue.add((x, y))

    def failure(check, box=None, *, reason="cell_shape_unrecognized", distance=None, margin=None):
        details = {"index": cell_index, "check": check, "dark_pixels": len(dark),
                   "blue_pixels": len(blue), "bbox": list(box) if box is not None else None}
        if distance is not None:
            details["distance"] = distance
        if margin is not None:
            details["margin"] = margin
        return KeypadRecognitionError(reason, cell=details)

    if blue:
        box = _bounds(blue)
        # Independent captures contain desaturated blue edge pixels such as
        # (152, 178, 179) and (148, 161, 177), also counted as neutral. Such
        # pixels are part of the blue mark only when immediately adjacent to
        # its blue mask. Genuine grey/black strokes remain disallowed, as do
        # blue pixels outside the mark. Numeric matching thresholds are intact.
        foreign_dark = set()
        for x, y in dark:
            r, g, b = cell.getpixel((x, y))
            blue_edge = (g > r and b - r >= 15
                         and any((x + dx, y + dy) in blue
                                 for dx in (-1, 0, 1) for dy in (-1, 0, 1)))
            if not blue_edge:
                foreign_dark.add((x, y))
        if foreign_dark:
            raise failure("logo_foreign_dark", box)
        if (not 180 <= len(blue) <= 270 or not 16 <= box[2] - box[0] <= 20
                or not 16 <= box[3] - box[1] <= 20
                or not 4 <= box[0] <= 9 or not 2 <= box[1] <= 7):
            raise failure("logo_geometry", box)
        distance = _distance(_BLANK, _at_origin(blue, box))
        if distance > 0.17:
            raise failure("logo_shape", box, distance=distance)
        return None

    if not dark:
        raise failure("empty")
    box = _bounds(dark)
    if (not _MIN_DARK_PIXELS <= len(dark) <= 80 or not 5 <= box[2] - box[0] <= 11
            or not 12 <= box[3] - box[1] <= 14
            or not 9 <= box[0] <= 14 or not 5 <= box[1] <= 9):
        raise failure("digit_geometry", box)
    shape = _at_origin(dark, box)
    # Alternate renderings of the same digit are one candidate; the confidence
    # margin below compares different digits, never two shapes of the same 1.
    scores = sorted((min(_distance(reference, shape) for reference in references), digit)
                    for digit, references in _GLYPHS.items())
    # Both absolute resemblance and separation from the next possibility are
    # required. Having a nearest neighbour alone never authorizes a key click.
    distance = scores[0][0]
    margin = scores[1][0] - distance
    if scores[0][0] > _MAX_DIGIT_DISTANCE:
        raise failure("digit_shape", box, distance=distance, margin=margin)
    if scores[1][0] - scores[0][0] < 0.16:
        raise failure("digit_ambiguous", box, reason="digit_ambiguous", distance=distance, margin=margin)
    return scores[0][1]


def _recognize_image(image: Image.Image) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    blanks = 0
    for index, center in enumerate(_CENTERS):
        digit = _recognize_cell(image, center, cell_index=index)
        if digit is None:
            blanks += 1
        elif digit in result:
            raise KeypadRecognitionError("layout_incomplete")
        else:
            result[digit] = center
    if set(result) != set("0123456789") or blanks != 2:
        raise KeypadRecognitionError("layout_incomplete")
    return result


def recognize_keypad(png: bytes) -> dict[str, tuple[int, int]]:
    """Return digit -> center in 249 x 193 CSS-local coordinates, or fail.

    Accepted images have the observed aspect ratio at 1x through 3x scale,
    including fractional device scales. Every digit must occur exactly once, and exactly two
    cells must match the observed blue blank symbol. Exceptions may describe
    one rejected cell using bounded counts, geometry and unlabeled scores;
    images, digit ordering and credentials are never included or written here.
    """
    images, image_size, image_format = _normalizations(png)
    matches = []
    errors = []
    for image in images:
        try:
            matches.append(_recognize_image(image))
        except KeypadRecognitionError as error:
            errors.append(error)
    if not matches:
        # A completed but invalid layout, or ambiguous glyph, is more specific
        # than a rejected crop candidate's cell position/shape.
        reason = next((value for value in ("layout_incomplete", "digit_ambiguous", "cell_shape_unrecognized")
                       if any(error.reason == value for error in errors)), "unrecognized_keypad")
        # Keep the first failure from the candidate that progressed furthest,
        # within that same reason. Ties retain the original normalization order.
        # Never combine a cell's measurements from different candidate images.
        cells = [error.diagnostic().get("cell") for error in errors if error.reason == reason]
        cell = max(cells, key=lambda value: value["index"] if value is not None else -1, default=None)
        raise KeypadRecognitionError(reason, image_size=image_size, image_format=image_format, cell=cell)
    if any(match != matches[0] for match in matches[1:]):
        raise KeypadRecognitionError("layout_ambiguous", image_size=image_size, image_format=image_format)
    return matches[0]
