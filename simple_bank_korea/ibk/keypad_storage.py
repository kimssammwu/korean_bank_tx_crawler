"""Explicit export of a captured keypad PNG; no browser or image conversion."""
from __future__ import annotations

import os
import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image

from .errors import ConfigurationError


_MAX_PNG_BYTES = 1_000_000
_MAX_PNG_DIMENSION = 4096
_MAX_PNG_PIXELS = 4_000_000
_SAVE_MESSAGE = "키패드 PNG를 안전하게 저장하지 못했습니다. 새 파일 경로와 디렉터리 권한을 확인하세요."


def _image_target(image_path: Path | str | None) -> Path | None:
    if image_path is None:
        return None
    if not isinstance(image_path, (str, Path)):
        raise ConfigurationError("키패드 이미지 경로는 새 PNG 파일의 문자열 또는 Path여야 합니다.")
    try:
        raw = str(image_path)
        if not raw.strip() or "\x00" in raw:
            raise ValueError
        target = Path(raw).expanduser().absolute()
        if target.suffix.lower() != ".png" or not target.parent.is_dir():
            raise ValueError
        # lexists also rejects a dangling symlink. O_EXCL checks again at write.
        if os.path.lexists(target):
            raise ConfigurationError("키패드 이미지 경로에 파일이 이미 있습니다. 새로운 PNG 파일 경로를 지정하세요.")
        return target
    except (OSError, TypeError, ValueError, RuntimeError):
        raise ConfigurationError("키패드 이미지를 저장할 기존 디렉터리와 새 PNG 파일 경로가 필요합니다.") from None


def _png_size(data: bytes) -> tuple[int, int]:
    """Validate an opt-in export without resizing or re-encoding its bytes."""
    try:
        if type(data) is not bytes or not data or len(data) > _MAX_PNG_BYTES:
            raise ValueError
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                width, height = source.size
                if (source.format != "PNG" or source.n_frames != 1
                        or not 1 <= width <= _MAX_PNG_DIMENSION
                        or not 1 <= height <= _MAX_PNG_DIMENSION
                        or width * height > _MAX_PNG_PIXELS):
                    raise ValueError
                source.verify()
                return width, height
    except Exception:
        raise ConfigurationError("캡처가 크기 제한 안의 유효한 단일 PNG가 아니어서 저장하지 않았습니다.") from None


def _save_png(target: Path, data: bytes) -> None:
    descriptor = None
    created = None
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        info = os.fstat(descriptor)
        created = (info.st_dev, info.st_ino)
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(data)
    except Exception:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if created is not None:
            try:
                current = target.lstat()
                if (current.st_dev, current.st_ino) == created:
                    target.unlink()
            except OSError:
                pass
        raise ConfigurationError(_SAVE_MESSAGE) from None
