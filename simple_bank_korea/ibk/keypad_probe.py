"""Credential-free observation of one visible numeric keypad.

The diagnostic focuses one empty field, captures only its associated keypad,
and never presses a digit or submits the form. An original panel PNG is written
only when explicitly requested and all credential fields remain empty.
"""
from __future__ import annotations

import math
import os
import re
import time
import warnings
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image

from .browser import (BrowserOptions, FIELD_NAMES, _browser_step, _ensure_bank_page,
                      _find_field, _navigate, _require_loopback_permission,
                      open_browser, probe_page, validate_options)
from .errors import BrowserInteractionError, ConfigurationError, IBKError
from .keypad import KeypadFrame, _capture
from .keypad_image import KeypadRecognitionError, recognize_keypad
from .models import KST


_MAX_PNG_BYTES = 1_000_000
_MAX_PNG_DIMENSION = 4096
_MAX_PNG_PIXELS = 4_000_000
_EMPTY_MESSAGE = "계좌·비밀번호·생년월일 입력란이 모두 비어 있지 않아 키패드 진단을 중단했습니다."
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


def _require_empty(driver) -> None:
    fields = [_find_field(driver, name) for name in FIELD_NAMES.values()]
    # Return only one boolean, never a value, masked string, or input length.
    empty = driver.execute_script("""
      return arguments.length === 3 && Array.from(arguments).every(e =>
        e && e.isConnected && typeof e.value === 'string' && e.value.length === 0);
    """, *fields)
    if empty is not True:
        raise BrowserInteractionError(_EMPTY_MESSAGE, submission_attempted=False)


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


def _frame_metadata(driver, frame: KeypadFrame) -> dict:
    size = None
    try:
        size = list(_png_size(frame.png))
    except ConfigurationError:
        # Keep the recognition failure available when no export was requested.
        pass
    rect = frame.rect
    panel_size = (list(rect[2:4]) if len(rect) == 4
                  and all(type(value) in (int, float) and math.isfinite(value)
                          and 0 < value <= 4096 for value in rect[2:4]) else None)
    ratio = driver.execute_script("return window.devicePixelRatio;")
    if type(ratio) not in (int, float) or not math.isfinite(ratio) or not 0 < ratio <= 16:
        ratio = None
    return {"image_size": size, "panel_size": panel_size, "device_pixel_ratio": ratio}


def _observe_keypad(driver, options: BrowserOptions, *, field: str,
                    observe_seconds: float, target: Path | None) -> dict:
    prefix = "keypad_probe." + field
    with _browser_step(driver, prefix + ".navigation"):
        _navigate(driver)
    with _browser_step(driver, prefix + ".probe"):
        probe = probe_page(driver, seconds=observe_seconds)
        if probe.get("status") != "form_visible":
            return {**probe, "stage": probe.get("stage", prefix + ".probe")}
        _require_loopback_permission(probe)
    with _browser_step(driver, prefix + ".focus"):
        _ensure_bank_page(driver)
        _require_empty(driver)
        selected = _find_field(driver, FIELD_NAMES[field])
        selected.click()  # Exactly one ordinary focus click; never a numeric key.

    frame = None
    stage = prefix + ".recognize"
    with _browser_step(driver, stage):
        deadline = time.monotonic() + min(options.timeout, 8.0)
        while True:
            frame = None  # A failed recapture must not export an older frame.
            _ensure_bank_page(driver)
            _require_empty(driver)
            try:
                frame = _capture(driver, FIELD_NAMES[field])
                _ensure_bank_page(driver)
                _require_empty(driver)
                mapping = recognize_keypad(frame.png)
                if set(mapping) != set("0123456789"):
                    raise KeypadRecognitionError("layout_incomplete")
                result = {"status": "keypad_recognized", "recognized_digits": 10, "stage": stage}
                break
            except KeypadRecognitionError as error:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    result = BrowserInteractionError(
                        "숫자 키패드 화면을 확실히 판독하지 못했습니다.", stage=stage,
                        keypad_diagnostic=error.diagnostic(), submission_attempted=False,
                    ).diagnostic()
                    break
                # This reobserves image readiness only, before any input.
                time.sleep(min(0.2, remaining))

        if frame is not None:
            result.update(_frame_metadata(driver, frame))

    if frame is not None and target is not None:
        with _browser_step(driver, prefix + ".save_image"):
            _png_size(frame.png)
            _ensure_bank_page(driver)
            _require_empty(driver)  # Recheck immediately before any file write.
            _save_png(target, frame.png)
        result["image_saved"] = True
    return result


def inspect_keypad(options: BrowserOptions, *, field: str = "password",
                   observe_seconds: float = 15, image_path: Path | str | None = None) -> dict:
    """Inspect an empty keypad and optionally save its original cropped PNG.

    No credential arguments are accepted. Recognition failure is returned as a
    structured diagnostic; invalid configuration and export errors raise IBKError.
    """
    if not isinstance(options, BrowserOptions):
        raise ConfigurationError("키패드 진단에 올바른 브라우저 설정이 필요합니다.")
    validate_options(options)
    if type(field) is not str or field not in {"password", "birthday"}:
        raise ConfigurationError("키패드 진단 입력란은 password 또는 birthday여야 합니다.")
    if (type(observe_seconds) not in (int, float) or not math.isfinite(observe_seconds)
            or not 1 <= observe_seconds <= 60):
        raise ConfigurationError("관찰 시간은 1~60초 사이여야 합니다.")
    target = _image_target(image_path)
    version = "unknown"
    try:
        with open_browser(options) as driver:
            with _browser_step(driver, "keypad_probe." + field + ".metadata"):
                candidate = driver.capabilities.get("browserVersion")
                if (type(candidate) is str and len(candidate) <= 40
                        and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}", candidate)):
                    version = candidate
            result = _observe_keypad(driver, options, field=field,
                                     observe_seconds=observe_seconds, target=target)
    except ConfigurationError:
        raise
    except IBKError as error:
        result = error.diagnostic()
    return {"image_saved": False, **result, "scope": "keypad_only", "field": field,
            "credentials_submitted": False, "submission_attempted": False, "key_clicks": 0,
            "browser_version": version, "checked_at": datetime.now(KST).isoformat(),
            "headless": options.headless,
            "profile_mode": "persistent" if options.profile_dir is not None else "temporary"}
