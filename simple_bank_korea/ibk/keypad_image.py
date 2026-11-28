"""Recognize the observed IBK numeric keypad from its rendered pixels only.

This deliberately supports one 249 x 193 layout and its 2x screenshots. It
does not read bank JavaScript state, hidden fields, or key-allocation responses.
Small masks below were transcribed from credential-free rendered key cells;
the full bank page and its central logo are not distributed with the library.
"""
from __future__ import annotations

from io import BytesIO
import warnings

from PIL import Image, UnidentifiedImageError


class KeypadRecognitionError(ValueError):
    """The pixels do not unambiguously match the supported numeric layout."""


_FAILURE = "숫자 키패드 화면을 확실하게 인식하지 못했습니다."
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


_GLYPHS = {digit: _points(rows) for digit, rows in _GLYPH_ROWS.items()}
_BLANK = _points(_BLANK_ROWS)


def _normalizations(data: bytes) -> tuple[Image.Image, ...]:
    if not isinstance(data, bytes) or not data or len(data) > 1_000_000:
        raise KeypadRecognitionError(_FAILURE)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                width, height = source.size
                scale = next((factor for factor in (1, 2)
                              if abs(width - _SIZE[0] * factor) <= 1
                              and abs(height - _SIZE[1] * factor) <= 1), None)
                if source.format not in {"PNG", "JPEG"} or scale is None:
                    raise KeypadRecognitionError(_FAILURE)
                rgba = source.convert("RGBA")
                if rgba.getchannel("A").getextrema() != (255, 255):
                    raise KeypadRecognitionError(_FAILURE)
                image = rgba.convert("RGB")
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
                        if scale == 2:
                            canvas = canvas.resize(_SIZE, getattr(Image, "Resampling", Image).LANCZOS)
                        normalized.append(canvas)
                return tuple(normalized)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        raise KeypadRecognitionError(_FAILURE) from None


def _bounds(points: set[tuple[int, int]]) -> tuple[int, int, int, int]:
    if not points:
        raise KeypadRecognitionError(_FAILURE)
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


def _recognize_cell(image: Image.Image, center: tuple[int, int]) -> str | None:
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

    if blue:
        box = _bounds(blue)
        if (dark or not 180 <= len(blue) <= 270 or not 16 <= box[2] - box[0] <= 20
                or not 16 <= box[3] - box[1] <= 20
                or not 4 <= box[0] <= 9 or not 2 <= box[1] <= 7
                or _distance(_BLANK, _at_origin(blue, box)) > 0.17):
            raise KeypadRecognitionError(_FAILURE)
        return None

    box = _bounds(dark)
    if (not 25 <= len(dark) <= 80 or not 5 <= box[2] - box[0] <= 11
            or not 12 <= box[3] - box[1] <= 14
            or not 9 <= box[0] <= 14 or not 5 <= box[1] <= 9):
        raise KeypadRecognitionError(_FAILURE)
    shape = _at_origin(dark, box)
    scores = sorted((_distance(reference, shape), digit) for digit, reference in _GLYPHS.items())
    # Both absolute resemblance and separation from the next possibility are
    # required. Having a nearest neighbour alone never authorizes a key click.
    if scores[0][0] > 0.27 or scores[1][0] - scores[0][0] < 0.16:
        raise KeypadRecognitionError(_FAILURE)
    return scores[0][1]


def _recognize_image(image: Image.Image) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    blanks = 0
    for center in _CENTERS:
        digit = _recognize_cell(image, center)
        if digit is None:
            blanks += 1
        elif digit in result:
            raise KeypadRecognitionError(_FAILURE)
        else:
            result[digit] = center
    if set(result) != set("0123456789") or blanks != 2:
        raise KeypadRecognitionError(_FAILURE)
    return result


def recognize_keypad(png: bytes) -> dict[str, tuple[int, int]]:
    """Return digit -> center in 249 x 193 CSS-local coordinates, or fail.

    Accepted images have the observed size (optionally rounded by one pixel)
    or its 2x equivalent. Every digit must occur exactly once, and exactly two
    cells must match the observed blue blank symbol. No images, scores, digit
    ordering, or credentials are written to files or included in exceptions.
    """
    matches = []
    for image in _normalizations(png):
        try:
            matches.append(_recognize_image(image))
        except KeypadRecognitionError:
            continue
    if not matches or any(match != matches[0] for match in matches[1:]):
        raise KeypadRecognitionError(_FAILURE)
    return matches[0]
