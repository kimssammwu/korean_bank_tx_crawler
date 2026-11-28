"""Opt-in input through the visible IBK numeric keypad.

Only the rendered keypad image and ordinary DOM geometry are observed. Input
uses WebDriver pointer events; no bank functions, hidden key maps, or encrypted
fields are accessed. Security attributes are never changed. Images stay in memory
unless the caller explicitly exports the failed panel from an exception.
"""
from __future__ import annotations

import hashlib
import math
import re
import time
from dataclasses import dataclass
from typing import Any

from .errors import BrowserInteractionError, ConfigurationError
from .keypad_image import KeypadRecognitionError, recognize_keypad


_FIELDS = {"acnt_pwd": ("password", 4), "rnno": ("birthday", 6)}


@dataclass(frozen=True)
class KeypadFrame:
    element: Any
    rect: tuple[float, float, float, float]
    png: bytes
    image_id: bytes


def _failure(message: str, *, keypad_diagnostic: dict | None = None,
             keypad_png: bytes | None = None) -> BrowserInteractionError:
    return BrowserInteractionError(message, keypad_diagnostic=keypad_diagnostic, keypad_png=keypad_png)


def _panel(driver, field_id: str):
    candidates = driver.find_elements("id", field_id + "_layoutSingle")
    visible = [element for element in candidates if element.is_displayed()]
    if len(candidates) != 1 or len(visible) != 1:
        raise _failure("입력란에 연결된 숫자 키패드 화면을 정확히 확인하지 못했습니다.")
    return visible[0]


def _geometry(driver, panel) -> tuple[tuple[float, float, float, float], bool]:
    result = driver.execute_script("""
      const e = arguments[0], r = e.getBoundingClientRect();
      const width = Math.min(window.innerWidth, document.documentElement.clientWidth);
      const height = Math.min(window.innerHeight, document.documentElement.clientHeight);
      return [r.x, r.y, r.width, r.height, width, height,
              e.isConnected && getComputedStyle(e).visibility !== 'hidden'];
    """, panel)
    if (not isinstance(result, list) or len(result) != 7 or result[6] is not True
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in result[:6])):
        raise _failure("숫자 키패드의 화면 위치를 확인하지 못했습니다.")
    x, y, width, height, viewport_width, viewport_height = result[:6]
    if abs(width - 249) > 0.5 or abs(height - 193) > 0.5:
        raise _failure("지원하는 숫자 키패드 화면 크기와 다릅니다.")
    in_view = x >= 0 and y >= 0 and x + width <= viewport_width and y + height <= viewport_height
    return (x, y, width, height), in_view


def _same_rect(first, second) -> bool:
    return all(abs(a - b) <= 0.5 for a, b in zip(first, second))


def _settled_geometry(driver, panel) -> tuple[tuple[float, float, float, float], bool]:
    """Wait briefly for a wheel operation to settle without issuing more input."""
    deadline = time.monotonic() + 0.6
    previous = None
    while True:
        rect, in_view = _geometry(driver, panel)
        if previous is not None and previous[1] == in_view and _same_rect(previous[0], rect):
            return rect, in_view
        if time.monotonic() >= deadline:
            raise _failure("스크롤 뒤 숫자 키패드의 화면 위치가 안정되지 않았습니다.")
        previous = rect, in_view
        time.sleep(min(0.05, max(0, deadline - time.monotonic())))


def _wheel_adjustment(driver, panel) -> tuple[int, int, int, int] | None:
    """Plan a real wheel movement over the visible part of this keypad only."""
    result = driver.execute_script("""
      // IBK keypad wheel observation: read-only geometry and hit testing.
      const e = arguments[0], r = e.getBoundingClientRect();
      const width = Math.min(window.innerWidth, document.documentElement.clientWidth);
      const height = Math.min(window.innerHeight, document.documentElement.clientHeight);
      const left = Math.max(0, r.left), right = Math.min(width, r.right);
      const top = Math.max(0, r.top), bottom = Math.min(height, r.bottom);
      if (!e.isConnected || right <= left || bottom <= top) return null;
      const x = Math.floor((left + right) / 2), y = Math.floor((top + bottom) / 2);
      const target = document.elementFromPoint(x, y);
      const unobstructed = !!target && (target === e ||
        (target.tagName === 'IMG' && target.id === 'imgSingle' && target.parentElement === e));
      return [r.x, r.y, r.width, r.height, width, height, x, y, unobstructed];
    """, panel)
    if result is None:
        return None
    if (not isinstance(result, list) or len(result) != 9 or type(result[8]) is not bool
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in result[:8])):
        raise _failure("숫자 키패드의 스크롤 위치를 확인하지 못했습니다.")
    x, y, width, height, viewport_width, viewport_height, origin_x, origin_y = result[:8]
    if abs(width - 249) > 0.5 or abs(height - 193) > 0.5:
        raise _failure("지원하는 숫자 키패드 화면 크기와 다릅니다.")
    if (viewport_width < width or viewport_height < height or not result[8]
            or not max(0, x) <= origin_x < min(viewport_width, x + width)
            or not max(0, y) <= origin_y < min(viewport_height, y + height)
            or int(origin_x) != origin_x or int(origin_y) != origin_y):
        return None

    def delta(start, size, limit):
        margin = min(8, max(0, (limit - size) / 2))
        if start < 0:
            return math.floor(start - margin)
        if start + size > limit:
            return math.ceil(start + size - limit + margin)
        return 0

    delta_x = delta(x, width, viewport_width)
    delta_y = delta(y, height, viewport_height)
    if not delta_x and not delta_y:
        return None
    return int(origin_x), int(origin_y), delta_x, delta_y


def _ensure_panel_visible(driver, panel) -> tuple[float, float, float, float]:
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.actions.wheel_input import ScrollOrigin

    rect, in_view = _geometry(driver, panel)
    if in_view:
        return rect
    ActionChains(driver).scroll_to_element(panel).perform()
    rect, in_view = _settled_geometry(driver, panel)
    if in_view:
        return rect
    # TransKey attaches its panel to body, outside the input's scroll container.
    # A zero-delta element-origin wheel can leave a partly visible panel clipped.
    # Use the observed panel as the wheel target, with actual bounded movement.
    for _ in range(2):
        adjustment = _wheel_adjustment(driver, panel)
        if adjustment is None:
            break
        origin_x, origin_y, delta_x, delta_y = adjustment
        previous = rect
        ActionChains(driver).scroll_from_origin(
            ScrollOrigin.from_viewport(origin_x, origin_y), delta_x, delta_y,
        ).perform()
        rect, in_view = _settled_geometry(driver, panel)
        if in_view:
            return rect
        if _same_rect(previous, rect):
            break
    raise _failure("숫자 키패드 전체가 화면 안에 표시되지 않았습니다.")


def _image_id(driver, panel) -> bytes:
    # This is the rendered CSS image reference, not a hidden key allocation.
    # Keep only its digest between observations; never log the source URL.
    source = driver.execute_script("""
      const e = arguments[0];
      return e.isConnected ? getComputedStyle(e).backgroundImage : null;
    """, panel)
    if type(source) is not str or not source or len(source) > 16384:
        raise _failure("숫자 키패드 이미지의 표시 상태를 확인하지 못했습니다.")
    return hashlib.sha256(source.encode("utf-8")).digest()


def _capture(driver, field_id: str) -> KeypadFrame:
    from .browser import _find_field

    field = _find_field(driver, field_id)
    if (field.get_attribute("type") != "password"
            or field.get_attribute("data-tk-kbdType") != "number"
            or field.get_attribute("readonly") is None or field.is_enabled()):
        raise _failure("확인된 숫자 보안 입력기 상태와 다릅니다.")
    panel = _panel(driver, field_id)
    associated = driver.execute_script("""
      const panel = arguments[0], field = arguments[1];
      return panel.id === field.id + '_layoutSingle' &&
        panel.parentElement && panel.parentElement.id === field.id + '_layout';
    """, panel, field)
    if associated is not True:
        raise _failure("숫자 키패드와 입력란의 연결을 확인하지 못했습니다.")
    rect = _ensure_panel_visible(driver, panel)
    image_id = _image_id(driver, panel)
    png = panel.screenshot_as_png
    after, in_view = _geometry(driver, panel)
    if not in_view or not _same_rect(rect, after):
        raise _failure("숫자 키패드를 확인하는 동안 화면 위치가 변경됐습니다.")
    if not isinstance(png, bytes) or not png:
        raise _failure("숫자 키패드 화면을 읽지 못했습니다.")
    if _image_id(driver, panel) != image_id:
        raise KeypadRecognitionError(reason="image_changed_during_capture")
    return KeypadFrame(panel, rect, png, image_id)


def _length(driver, field_id: str) -> int:
    from .browser import _find_field
    field = _find_field(driver, field_id)
    # The browser returns a count only, never a credential or masked string.
    length = driver.execute_script("return arguments[0].value.length;", field)
    if type(length) is not int or not 0 <= length <= 7:
        raise _failure("보안 입력란의 표시 글자 수를 확인하지 못했습니다.")
    return length


def _visible(driver, field_id: str) -> bool:
    candidates = driver.find_elements("id", field_id + "_layoutSingle")
    if len(candidates) > 1:
        raise _failure("숫자 키패드가 중복되어 입력 상태를 확인하지 못했습니다.")
    return bool(candidates and candidates[0].is_displayed())


def _click(driver, frame: KeypadFrame, point: tuple[int, int]) -> None:
    from selenium.webdriver.common.actions.action_builder import ActionBuilder
    rect, in_view = _geometry(driver, frame.element)
    if not in_view or not _same_rect(rect, frame.rect):
        raise _failure("숫자 키를 누르기 전에 키패드 위치가 변경됐습니다.")
    local_x, local_y = point
    if not (40 < local_x < 210 and 30 < local_y < 190):
        raise _failure("확인된 숫자 키 영역 밖의 위치입니다.")
    x, y = round(rect[0] + local_x), round(rect[1] + local_y)
    unobstructed = driver.execute_script("""
      const panel = arguments[0], target = document.elementFromPoint(arguments[1], arguments[2]);
      return !!target && (target === panel ||
        (target.tagName === 'IMG' && target.id === 'imgSingle' && target.parentElement === panel));
    """, frame.element, x, y)
    if unobstructed is not True:
        raise _failure("숫자 키패드의 클릭 위치가 다른 화면 요소에 가려져 있습니다.")
    if _image_id(driver, frame.element) != frame.image_id:
        raise _failure("숫자 키를 누르기 전에 키패드 이미지가 변경됐습니다.")
    actions = ActionBuilder(driver)
    actions.pointer_action.move_to_location(x, y)
    actions.pointer_action.click()
    actions.perform()  # Exactly one pointer click; never repeat after an error.
    if _image_id(driver, frame.element) != frame.image_id:
        raise _failure("숫자 키를 누르는 동안 키패드 이미지가 변경됐습니다.")


def _close(driver, field_id: str) -> None:
    # TransKey's normal outside-click handler closes the keypad. Clicking a
    # field label would focus it again and erase its input, so use the heading.
    headings = [element for element in driver.find_elements("css selector", "h3")
                if element.is_displayed() and element.is_enabled() and element.text.strip() == "계좌조회"]
    if len(headings) != 1:
        raise _failure("입력을 유지하면서 키패드를 닫을 화면 제목을 확인하지 못했습니다.")
    heading = headings[0]
    noninteractive = driver.execute_script("""
      const e = arguments[0];
      return e.tagName === 'H3' && !e.closest('a,button,[role="button"]') &&
        !e.hasAttribute('onclick') && !e.querySelector('a,button,input,[role="button"]');
    """, heading)
    if noninteractive is not True:
        raise _failure("키패드 닫기에 사용할 화면 제목이 예상한 구조와 다릅니다.")
    heading.click()


def fill_keypad(driver, field_id: str, value: str, *, timeout: float = 45) -> None:
    from .browser import _browser_step, _ensure_bank_page, _find_field

    if field_id not in _FIELDS:
        raise ConfigurationError("가상 키패드는 IBK 비밀번호와 개인 생년월일 입력에만 사용할 수 있습니다.")
    label, expected_size = _FIELDS[field_id]
    if type(value) is not str or re.fullmatch(r"[0-9]{" + str(expected_size) + r"}", value) is None:
        raise ConfigurationError("가상 키패드 입력 형식이 올바르지 않습니다.")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 1 <= timeout <= 180:
        raise ConfigurationError("가상 키패드 제한시간은 1~180초 사이여야 합니다.")

    prefix = "input." + label + ".keypad"
    deadline = time.monotonic() + timeout
    with _browser_step(driver, prefix + ".locate"):
        _ensure_bank_page(driver)
        if _length(driver, field_id) != 0:
            raise _failure("보안 입력란이 비어 있지 않아 가상 키패드 입력을 중단했습니다.")

    with _browser_step(driver, prefix + ".recognize"):
        image_deadline = min(deadline, time.monotonic() + 8)
        while True:
            frame = None  # Never attach a previous attempt if this capture fails.
            try:
                frame = _capture(driver, field_id)
                mapping = recognize_keypad(frame.png)
                break
            except KeypadRecognitionError as error:
                if time.monotonic() >= image_deadline:
                    raise _failure("숫자 키패드 화면을 확실히 판독하지 못했습니다.",
                                   keypad_diagnostic=error.diagnostic(),
                                   keypad_png=frame.png if frame is not None else None) from None
                # Only image readiness is retried, before any key is pressed.
                time.sleep(min(0.2, max(0, image_deadline - time.monotonic())))
                _ensure_bank_page(driver)
        image_id = frame.image_id

    for index, digit in enumerate(value):
        with _browser_step(driver, prefix + ".recognize"):
            _ensure_bank_page(driver)
            if time.monotonic() >= deadline or _length(driver, field_id) != index:
                raise _failure("가상 키패드의 입력 진행 상태를 확인하지 못했습니다.")
            frame = None
            try:
                frame = _capture(driver, field_id)
                current_mapping = recognize_keypad(frame.png)
            except KeypadRecognitionError as error:
                raise _failure("입력 중 숫자 키패드 화면을 확실히 판독하지 못했습니다.",
                               keypad_diagnostic=error.diagnostic(),
                               keypad_png=frame.png if frame is not None else None) from None
            field = _find_field(driver, field_id)
            if (_length(driver, field_id) != index or not field.is_displayed()
                    or field.is_enabled() or field.get_attribute("readonly") is None):
                raise _failure("키패드 화면을 확인하는 동안 입력 상태가 변경됐습니다.")
            if frame.image_id != image_id or current_mapping != mapping:
                raise _failure("입력 중 숫자 키패드 배치가 변경됐습니다.")

        with _browser_step(driver, prefix + ".click"):
            _click(driver, frame, mapping[digit])

        with _browser_step(driver, prefix + ".verify"):
            click_deadline = min(deadline, time.monotonic() + 2)
            while True:
                _ensure_bank_page(driver)
                length = _length(driver, field_id)
                if length == index + 1:
                    break
                if length != index or time.monotonic() >= click_deadline:
                    raise _failure("숫자 키 클릭 후 예상한 입력 글자 수를 확인하지 못했습니다.")
                time.sleep(min(0.05, max(0, click_deadline - time.monotonic())))

    with _browser_step(driver, prefix + ".close"):
        _ensure_bank_page(driver)
        if _visible(driver, field_id):
            _close(driver, field_id)
        _ensure_bank_page(driver)
        field = _find_field(driver, field_id)
        if _visible(driver, field_id) or not field.is_enabled() or _length(driver, field_id) != expected_size:
            raise _failure("키패드를 닫은 뒤 입력 완료 상태를 확인하지 못했습니다.")
        # readonly remains true after normal TransKey completion; that is valid.


def verify_completed_inputs(driver) -> None:
    """Check masked input completion once more immediately before submission."""
    from .browser import _ensure_bank_page, _find_field

    _ensure_bank_page(driver)
    for field_id, (_, expected_size) in _FIELDS.items():
        field = _find_field(driver, field_id)
        if (not field.is_displayed() or not field.is_enabled()
                or _visible(driver, field_id) or _length(driver, field_id) != expected_size):
            raise _failure("조회 직전에 비밀번호·생년월일 입력 완료 상태를 확인하지 못했습니다.")
