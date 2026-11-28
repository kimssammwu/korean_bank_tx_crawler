"""Conservative, offline HTML parser for a *proposed* IBK result format.

Supported formats are documented by synthetic fixtures, not by a successful live
account query. The parser accepts a single simple transaction table, including a
table nested inside legacy ``canvas`` markup. It never runs page JavaScript,
reads credentials from form fields, or treats an unrecognised page as zero rows.
``has_more=False`` alone is not evidence that a response is complete: callers
must verify account identity, the requested period, and a total count or other
independently established completion evidence before replacing stored data.
``has_more`` reflects visible pagination controls, not the difference between
the overall transaction count and this page's row count.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
import re
from typing import Iterator

from .errors import (
    AuthenticationError,
    BankUnavailable,
    IncompleteResult,
    ParseError,
    SecurityProgramRequired,
)
from .models import KST, Transaction


@dataclass(frozen=True)
class RealGridPage:
    """Observed accessibility window, separate from server pagination."""

    row_indices: tuple[int, ...]
    previous_enabled: bool
    next_enabled: bool
    terminal_empty: bool


@dataclass(frozen=True)
class ParsedPage:
    transactions: tuple[Transaction, ...]
    current_balance: int | None = None
    empty_confirmed: bool = False
    total_count: int | None = None
    has_more: bool = False
    account_number: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    realgrid: RealGridPage | None = None


_MAX_HTML_SIZE = 4 * 1024 * 1024
_MAX_NODES = 100_000
_MAX_DEPTH = 128
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
_IGNORED = frozenset({"script", "style", "noscript", "template", "input", "select", "textarea"})
_CONTEXT_SKIP = frozenset({"nav", "header", "footer"})


@dataclass(eq=False)
class _Node:
    tag: str
    attrs: dict[str, str | None] = field(default_factory=dict)
    parent: _Node | None = None
    parts: list[str | _Node] = field(default_factory=list)


class _Document(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("document")
        self.stack = [self.root]
        self.node_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.node_count += 1
        if self.node_count > _MAX_NODES or len(self.stack) > _MAX_DEPTH:
            raise ParseError("은행 응답 구조가 허용 범위를 넘었습니다.")
        node = _Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].parts.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].parts.append(data)


def _ancestors(node: _Node) -> Iterator[_Node]:
    while node is not None:
        yield node
        node = node.parent


def _hidden(node: _Node) -> bool:
    for ancestor in _ancestors(node):
        attrs = ancestor.attrs
        if "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true":
            return True
        if re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", attrs.get("style") or "", re.I):
            return True
    return False


def _walk(node: _Node) -> Iterator[_Node]:
    if node.tag in _IGNORED or _hidden(node):
        return
    yield node
    for part in node.parts:
        if isinstance(part, _Node):
            yield from _walk(part)


def _text(node: _Node, excluded: frozenset[_Node] = frozenset(), *, omit_context: bool = False) -> str:
    if node in excluded or node.tag in _IGNORED or _hidden(node) or (omit_context and node.tag in _CONTEXT_SKIP):
        return ""
    parts = [part if isinstance(part, str) else _text(part, excluded, omit_context=omit_context) for part in node.parts]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _compact(value: str) -> str:
    return re.sub(r"[\s\u200b\ufeff]+", "", value).strip(":：")


def _own_rows(table: _Node) -> list[_Node]:
    result = []
    for node in _walk(table):
        if node.tag != "tr":
            continue
        nearest = next((ancestor for ancestor in _ancestors(node.parent) if ancestor.tag == "table"), None)
        if nearest is table:
            result.append(node)
    return result


def _cells(row: _Node) -> list[_Node]:
    return [part for part in row.parts if isinstance(part, _Node) and part.tag in {"td", "th"} and not _hidden(part)]


_HEADERS = {
    "date": {"거래일시", "거래일자", "거래일", "일시", "일자", "기장일시", "기장일자"},
    "time": {"거래시간", "거래시각", "시간", "시각"},
    "deposit": {"입금액", "입금금액", "입금", "맡기신금액"},
    "withdrawal": {"출금액", "출금금액", "출금", "찾으신금액", "지급금액"},
    "balance": {"잔액", "거래후잔액"},
    "amount": {"거래금액", "금액"},
    "direction": {"입출금구분", "거래구분", "구분"},
}
_MEMO_HEADERS = ("기재내용", "거래내용", "거래처", "적요", "내용")


def _header(value: str) -> str:
    return re.sub(r"\((?:원|KRW)\)$", "", _compact(value), flags=re.I)


def _columns(cells: list[_Node]) -> dict[str, int] | None:
    roles: dict[str, int] = {}
    ambiguous = False
    for index, cell in enumerate(cells):
        name = _header(_text(cell))
        for role, names in _HEADERS.items():
            if name in names:
                if role in roles:
                    ambiguous = True
                roles[role] = index
        for memo in _MEMO_HEADERS:
            if name == memo:
                if memo in roles:
                    ambiguous = True
                roles[memo] = index
    has_split = "deposit" in roles and "withdrawal" in roles
    has_combined = "amount" in roles and "direction" in roles
    if "date" not in roles or "balance" not in roles or not (has_split or has_combined):
        return None
    if ambiguous or (has_split and has_combined):
        raise ParseError("거래내역 표의 컬럼 의미가 모호합니다.")
    if any((cell.attrs.get("colspan") or "1") != "1" or (cell.attrs.get("rowspan") or "1") != "1" for cell in cells):
        raise ParseError("여러 행이나 열을 합친 거래내역 헤더는 아직 지원하지 않습니다.")
    return roles


def _transaction_tables(root: _Node) -> list[tuple[_Node, list[_Node], int, dict[str, int]]]:
    found = []
    for table in (node for node in _walk(root) if node.tag == "table"):
        rows = _own_rows(table)
        for index, row in enumerate(rows[:10]):
            roles = _columns(_cells(row))
            if roles is not None:
                found.append((table, rows, index, roles))
                break
    return found


def _outside_texts(root: _Node, excluded: frozenset[_Node]) -> Iterator[tuple[str, bool]]:
    for node in _walk(root):
        if any(ancestor in excluded or ancestor.tag in _CONTEXT_SKIP for ancestor in _ancestors(node)):
            continue
        if node.tag not in {"title", "body", "h1", "h2", "h3", "p", "div", "section", "span", "td", "dd", "output"}:
            continue
        value = _text(node, excluded, omit_context=True)
        if not value or len(value) > 600:
            continue
        attrs = " ".join((node.attrs.get("id") or "", node.attrs.get("class") or ""))
        strong = node.tag in {"title", "h1", "h2", "h3"} or node.attrs.get("role") == "alert" or bool(re.search(r"(?:^|[\s_-])(?:error|alert|err)(?:$|[\s_-])", attrs, re.I))
        yield value, strong


def _raise_status(texts: list[tuple[str, bool]]) -> None:
    for value, strong in texts:
        value = _compact(value)
        if (strong and any(term in value for term in ("보안프로그램설치", "통합설치안내", "필수프로그램설치"))) or any(term in value for term in ("보안프로그램설치가필요합니다", "보안프로그램을설치해주세요", "보안프로그램을설치해주시기바랍니다", "보안프로그램을설치하여주시기바랍니다")):
            raise SecurityProgramRequired("은행 보안프로그램 설치가 요구됩니다.")
        if (strong and any(term in value for term in ("인증오류", "비밀번호오류", "계좌비밀번호오류", "생년월일오류"))) or any(term in value for term in ("비밀번호가일치하지않습니다", "입력하신비밀번호가올바르지않습니다", "입력하신생년월일이일치하지않습니다", "입력하신계좌정보가일치하지않습니다", "본인확인에실패했습니다", "인증에실패했습니다")):
            raise AuthenticationError("은행이 인증 오류를 반환했습니다.")
        if (strong and value.strip(".!。") in {"서비스점검", "시스템점검", "서비스일시중단", "시스템점검중"}) or any(term in value for term in ("서비스점검중입니다", "시스템점검중입니다", "서비스를일시중단합니다", "일시적으로거래를처리할수없습니다", "서비스이용이불가능합니다")):
            raise BankUnavailable("은행 서비스를 현재 이용할 수 없습니다.")


_EMPTY_MESSAGES = frozenset({
    "조회된내역이없습니다", "조회된거래내역이없습니다", "거래내역이없습니다",
    "조회내역이없습니다", "거래내역조회결과가없습니다", "해당기간의거래내역이없습니다",
    "조회하신기간의거래내역이없습니다",
})


def _empty_message(value: str) -> bool:
    return _compact(value).strip(".!。") in _EMPTY_MESSAGES


def _money(value: str, *, blank: int | None = None) -> int | None:
    text = _compact(value).replace("−", "-")
    if text in {"", "-", "—"}:
        return blank
    text = re.sub(r"^(?:₩|KRW)", "", text, flags=re.I)
    text = re.sub(r"(?:원|KRW)$", "", text, flags=re.I)
    parenthesised = text.startswith("(") and text.endswith(")")
    if parenthesised:
        text = "-" + text[1:-1]
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)", text):
        raise ParseError("금액 형식을 확인할 수 없습니다.")
    if len(text.replace(",", "").lstrip("+-")) > 18:
        raise ParseError("금액이 지원 범위를 넘었습니다.")
    return int(text.replace(",", ""))


def _calendar_date(value: str) -> date:
    value = _compact(value)
    match = re.fullmatch(r"(\d{4})(?:[./-]|년)(\d{2})(?:[./-]|월)(\d{2})(?:일)?", value)
    if not match:
        match = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", value)
    if not match:
        raise ParseError("조회 기간의 날짜 형식을 확인할 수 없습니다.")
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        raise ParseError("조회 기간의 날짜가 올바르지 않습니다.") from None


def _timestamp(value: str, time_value: str | None) -> tuple[datetime, str]:
    value = re.sub(r"\s+", " ", value).strip()
    if time_value:
        day = _calendar_date(value)
        clock = _compact(time_value)
        match = re.fullmatch(r"(\d{2}):(\d{2})(?::(\d{2}))?", clock)
        if not match:
            match = re.fullmatch(r"(\d{2})(\d{2})(\d{2})", clock)
        if not match:
            raise ParseError("거래시간 형식을 확인할 수 없습니다.")
        hour, minute, second = match.groups()
        try:
            return datetime(day.year, day.month, day.day, int(hour), int(minute), int(second or "0"), tzinfo=KST), "second" if second is not None else "minute"
        except ValueError:
            raise ParseError("거래시간 값이 올바르지 않습니다.") from None
    match = re.fullmatch(r"(\d{4})[./-](\d{2})[./-](\d{2})[ T]+(\d{2}):(\d{2})(?::(\d{2}))?", value)
    if not match:
        match = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", value)
    if match:
        year, month, day, hour, minute, second = match.groups()
        try:
            return datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or "0"), tzinfo=KST), "second" if second is not None else "minute"
        except ValueError:
            raise ParseError("거래일시 값이 올바르지 않습니다.") from None
    day = _calendar_date(value)
    return datetime(day.year, day.month, day.day, tzinfo=KST), "day"


def _parse_rows(rows: list[_Node], header_index: int, roles: dict[str, int], outside_empty: bool = False) -> tuple[tuple[Transaction, ...], bool]:
    transactions = []
    empty = outside_empty
    width = len(_cells(rows[header_index]))
    for row in rows[header_index + 1:]:
        cells = _cells(row)
        values = [_text(cell) for cell in cells]
        if not any(values):
            continue
        if any(ancestor.tag == "tfoot" for ancestor in _ancestors(row)):
            if _compact(next((value for value in values if value), "")) in {"합계", "총계"}:
                continue
            raise ParseError("거래내역 표의 합계 행을 확인할 수 없습니다.")
        if _empty_message(" ".join(values)):
            empty = True
            continue
        if _columns(cells) == roles:
            continue
        if len(cells) != width or any((cell.attrs.get("colspan") or "1") != "1" or (cell.attrs.get("rowspan") or "1") != "1" for cell in cells):
            raise ParseError("거래내역 행의 컬럼 수가 일치하지 않습니다.")
        when, precision = _timestamp(values[roles["date"]], values[roles["time"]] if "time" in roles else None)
        if "deposit" in roles:
            deposit = _money(values[roles["deposit"]])
            withdrawal = _money(values[roles["withdrawal"]])
            if deposit is None and withdrawal is None:
                raise ParseError("거래 금액이 표시되지 않았습니다.")
            deposit = deposit if deposit is not None else 0
            withdrawal = withdrawal if withdrawal is not None else 0
            if deposit < 0 or withdrawal < 0 or (deposit and withdrawal):
                raise ParseError("입금과 출금 금액을 명확히 구분할 수 없습니다.")
            amount = deposit - withdrawal
        else:
            magnitude = _money(values[roles["amount"]])
            direction = _compact(values[roles["direction"]])
            if magnitude is None or direction not in {"입금", "출금"} or (direction == "입금" and magnitude < 0):
                raise ParseError("입출금 구분을 확인할 수 없습니다.")
            amount = abs(magnitude) if direction == "입금" else -abs(magnitude)
        balance = _money(values[roles["balance"]])
        memo = next((values[roles[name]] for name in _MEMO_HEADERS if name in roles and values[roles[name]]), "")
        transactions.append(Transaction(date=when, amount=amount, balance=balance, transaction_by=memo, source_index=len(transactions), time_precision=precision))
    if empty and transactions:
        raise ParseError("거래내역과 빈 결과 표시가 서로 일치하지 않습니다.")
    if not transactions and not empty:
        raise ParseError("거래내역 결과의 정상 종료를 확인할 수 없습니다.")
    return tuple(transactions), empty


def _realgrid_context(table: _Node) -> bool:
    """Recognize the bank's canvas fallback by its result-area ancestry."""
    ancestors = list(_ancestors(table.parent))
    canvas = next((index for index, node in enumerate(ancestors) if node.tag == "canvas"), None)
    grid = next((index for index, node in enumerate(ancestors) if node.attrs.get("id") == "grid_area"), None)
    result = next((index for index, node in enumerate(ancestors) if node.attrs.get("id") == "result_area"), None)
    return canvas is not None and grid is not None and result is not None and canvas < grid < result


def _realgrid_summary(row: _Node, header: list[_Node], roles: dict[str, int]) -> bool:
    """Only the public IBK footer shape is skipped, never arbitrary no-id rows."""
    cells = _cells(row)
    auxiliary = {"순번", "행상태", "선택"}
    prefix = 0
    while prefix < len(header) and _compact(_text(header[prefix])) in auxiliary:
        prefix += 1
    if roles["date"] != prefix or not cells:
        return False
    if any((cell.attrs.get("rowspan") or "1") != "1" for cell in cells):
        return False
    if prefix:
        if (_compact(_text(cells[0])) != "합계행"
                or (cells[0].attrs.get("colspan") or "1") != str(prefix)):
            return False
        rest = cells[1:]
        values = [""] * prefix + [_text(cell) for cell in rest]
    else:
        rest = cells
        values = [_text(cell) for cell in rest]
    if len(values) != len(header) or any((cell.attrs.get("colspan") or "1") != "1" for cell in rest):
        return False
    if _compact(values[roles["date"]]) != "소계금액":
        return False
    money_columns = {roles[name] for name in ("deposit", "withdrawal") if name in roles}
    for index, value in enumerate(values):
        if index == roles["date"] or not value:
            continue
        if index not in money_columns:
            return False
        try:
            _money(value)
        except ParseError:
            return False
    return True


def _realgrid_rows(table: _Node, rows: list[_Node], header_index: int,
                   roles: dict[str, int]) -> tuple[list[_Node], RealGridPage]:
    """Validate the public ShadowDom table, including its non-transaction rows."""
    def invalid() -> ParseError:
        return ParseError("RealGrid 접근성 표의 구조를 확인할 수 없습니다.")

    grid = next(node for node in _ancestors(table.parent) if node.attrs.get("id") == "grid_area")
    canvases = [node for node in _walk(grid) if node.tag == "canvas"]
    if (len(canvases) != 1
            or [node for node in _walk(canvases[0]) if node.tag == "table"] != [table]):
        raise invalid()
    sections = {}
    for name in ("thead", "tbody", "tfoot"):
        found = [part for part in table.parts
                 if isinstance(part, _Node) and part.tag == name and not _hidden(part)]
        if len(found) != 1:
            raise invalid()
        sections[name] = found[0]
    header_rows = [node for node in _walk(sections["thead"]) if node.tag == "tr"]
    footer_rows = [node for node in _walk(sections["tfoot"]) if node.tag == "tr"]
    body_rows = [node for node in _walk(sections["tbody"]) if node.tag == "tr"]
    if (header_index != 0 or header_rows != [rows[0]] or len(footer_rows) != 1
            or rows != header_rows + body_rows + footer_rows):
        raise invalid()
    footer_cells = _cells(footer_rows[0])
    buttons = [node for node in _walk(sections["tfoot"]) if node.tag == "button"]
    if (len(footer_cells) != 1 or _text(footer_cells[0]) or len(buttons) != 2
            or sorted(node.attrs.get("title") or "" for node in buttons) != ["next page", "prev page"]):
        raise ParseError("RealGrid 접근성 표의 페이지 버튼을 확인할 수 없습니다.")
    previous = next(node for node in buttons if node.attrs.get("title") == "prev page")
    following = next(node for node in buttons if node.attrs.get("title") == "next page")
    previous_enabled, next_enabled = not _disabled(previous), not _disabled(following)
    header = _cells(rows[0])
    indicator_columns = [index for index, cell in enumerate(header) if _compact(_text(cell)) == "순번"]
    if len(indicator_columns) > 1:
        raise invalid()
    indices: list[int] = []
    data_rows: list[_Node] = []
    summary_seen = False
    terminal_empty = False
    for row in body_rows:
        identifier = row.attrs.get("id")
        if identifier is not None:
            if (not re.fullmatch(r"0|[1-9][0-9]{0,5}", identifier)
                    or int(identifier) > 100_000 or summary_seen or terminal_empty):
                raise ParseError("RealGrid 접근성 표의 행 순번을 확인할 수 없습니다.")
            index = int(identifier)
            if indices and index != indices[-1] + 1:
                raise ParseError("RealGrid 접근성 표의 행 순번을 확인할 수 없습니다.")
            cells = _cells(row)
            if len(cells) != len(header):
                raise invalid()
            indicator_cells = [position for position, cell in enumerate(cells)
                               if cell.attrs.get("id") == "indicator"]
            if indicator_cells != indicator_columns:
                raise ParseError("RealGrid 접근성 표의 행 순번을 확인할 수 없습니다.")
            if indicator_columns:
                indicator = cells[indicator_columns[0]]
                if _compact(_text(indicator)) != f"{index + 1}행":
                    raise ParseError("RealGrid 접근성 표의 행 순번을 확인할 수 없습니다.")
            indices.append(index)
            data_rows.append(row)
        else:
            cells = _cells(row)
            is_empty = (len(cells) == 1
                        and (cells[0].attrs.get("colspan") or "1") == str(len(header))
                        and (cells[0].attrs.get("rowspan") or "1") == "1"
                        and _compact(_text(cells[0])) == "데이터가존재하지않습니다.")
            if is_empty:
                if data_rows or summary_seen or terminal_empty or next_enabled:
                    raise invalid()
                terminal_empty = True
            elif (data_rows and not summary_seen and not terminal_empty
                  and _realgrid_summary(row, header, roles)):
                summary_seen = True
            else:
                raise invalid()
    if not data_rows and not terminal_empty:
        raise invalid()
    if indices and previous_enabled != (indices[0] > 0):
        raise ParseError("RealGrid 접근성 표의 페이지 상태와 행 순번이 일치하지 않습니다.")
    return [rows[0], *data_rows], RealGridPage(tuple(indices), previous_enabled, next_enabled, terminal_empty)


_META_LABELS = {
    "계좌번호": "account_number",
    "현재잔액": "current_balance",
    "조회시작일자": "period_start",
    "조회종료일자": "period_end",
    "조회시작일": "period_start",
    "조회종료일": "period_end",
    "총건수": "total_count",
    "총거래건수": "total_count",
    "총조회건수": "total_count",
}


def _metadata(root: _Node, excluded: frozenset[_Node], texts: list[tuple[str, bool]]) -> dict[str, object]:
    raw: dict[str, list[str]] = {}
    for table in (node for node in _walk(root) if node.tag == "table" and node not in excluded):
        if any(ancestor in excluded or ancestor.tag in _CONTEXT_SKIP for ancestor in _ancestors(table)):
            continue
        for row in _own_rows(table):
            cells = _cells(row)
            for index, cell in enumerate(cells[:-1]):
                key = _META_LABELS.get(_compact(_text(cell)))
                value = _text(cells[index + 1])
                if key and value:
                    raw.setdefault(key, []).append(value)
    for node in _walk(root):
        if node.tag != "dt" or any(ancestor in excluded or ancestor.tag in _CONTEXT_SKIP for ancestor in _ancestors(node)):
            continue
        key = _META_LABELS.get(_compact(_text(node)))
        siblings = [part for part in node.parent.parts if isinstance(part, _Node)]
        index = siblings.index(node)
        if key and index + 1 < len(siblings) and siblings[index + 1].tag == "dd":
            value = _text(siblings[index + 1])
            if value:
                raw.setdefault(key, []).append(value)
    for value, _ in texts:
        for match in re.finditer(r"(?<![가-힣])총\s*(?:거래\s*)?(?:건수\s*[:：]?\s*)?([0-9][0-9,]*)\s*건", value):
            raw.setdefault("total_count", []).append(match.group(1))

    result: dict[str, object] = {}
    for key, values in raw.items():
        converted = []
        for value in values:
            if key in {"period_start", "period_end"}:
                parsed = _calendar_date(value)
            elif key == "current_balance":
                parsed = _money(value)
            elif key == "total_count":
                cleaned = re.sub(r"건$", "", _compact(value))
                if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)", cleaned) or len(cleaned) > 10:
                    raise ParseError("총 거래 건수 형식을 확인할 수 없습니다.")
                parsed = int(cleaned.replace(",", ""))
            else:
                cleaned = _compact(value)
                if any(char in cleaned for char in "*●•"):
                    continue  # A masked account cannot establish account identity.
                if not re.fullmatch(r"[0-9-]+", cleaned) or not 10 <= len(cleaned.replace("-", "")) <= 20:
                    raise ParseError("결과 계좌번호 형식을 확인할 수 없습니다.")
                parsed = cleaned.replace("-", "")
            if parsed is not None:
                converted.append(parsed)
        if len(set(converted)) > 1:
            raise ParseError("조회 결과의 요약 정보가 서로 일치하지 않습니다.")
        if converted:
            result[key] = converted[0]
    if result.get("period_start") and result.get("period_end") and result["period_start"] > result["period_end"]:
        raise ParseError("조회 기간의 시작과 끝이 올바르지 않습니다.")
    return result


def _disabled(node: _Node) -> bool:
    return any("disabled" in ancestor.attrs or (ancestor.attrs.get("aria-disabled") or "").lower() == "true" or "disabled" in (ancestor.attrs.get("class") or "").lower().split() for ancestor in _ancestors(node))


def _has_more(root: _Node, excluded: frozenset[_Node]) -> bool:
    for node in _walk(root):
        if any(ancestor in excluded or ancestor.tag in {"header", "footer"} for ancestor in _ancestors(node)):
            continue
        in_pager = any(re.search(r"(?:pagination|paging|pager|page-nav)", " ".join((ancestor.attrs.get("id") or "", ancestor.attrs.get("class") or "")), re.I) for ancestor in _ancestors(node))
        if node.tag in {"a", "button"} and not _disabled(node):
            label = _compact(node.attrs.get("aria-label") or node.attrs.get("title") or _text(node))
            if "next" in (node.attrs.get("rel") or "").lower().split() or (in_pager and label in {"다음", "다음페이지", "다음목록", "더보기", "next", "Next", ">", "›", "»"}):
                return True
        if in_pager and node.tag in {"span", "p", "div"}:
            match = re.fullmatch(r"(?:페이지\s*)?(\d+)\s*/\s*(\d+)(?:\s*페이지)?", _text(node))
            if match:
                current, total = map(int, match.groups())
                if current < 1 or total < current:
                    raise ParseError("조회 결과의 페이지 정보를 확인할 수 없습니다.")
                if current < total:
                    return True
    return False


def parse_page(html: str) -> ParsedPage:
    """Parse supported result markup without assuming identity or completeness.

    Unknown pages, malformed rows, contradictory metadata and ambiguous tables
    raise a fixed-message ``IBKError``. Successful output still requires the
    collector's identity, period and completion checks before it can be saved.
    """
    if not isinstance(html, str) or not html.strip() or len(html) > _MAX_HTML_SIZE:
        raise ParseError("은행 응답이 비어 있거나 지원 범위를 넘었습니다.")
    document = _Document()
    try:
        document.feed(html)
        document.close()
    except ParseError:
        raise
    except (ValueError, RecursionError):
        raise ParseError("은행 응답의 HTML 구조를 확인할 수 없습니다.") from None
    tables = _transaction_tables(document.root)
    excluded = frozenset(item[0] for item in tables)
    texts = list(_outside_texts(document.root, excluded))
    _raise_status(texts)
    outside_empty = any(_empty_message(value) for value, _ in texts)
    if len(tables) > 1:
        raise ParseError("여러 거래내역 표를 하나의 결과로 확정할 수 없습니다.")
    realgrid = None
    if tables:
        table, rows, header_index, roles = tables[0]
        if _realgrid_context(table):
            rows, realgrid = _realgrid_rows(table, rows, header_index, roles)
            if realgrid.terminal_empty:
                transactions, empty = (), not realgrid.previous_enabled
            else:
                transactions, empty = _parse_rows(rows, 0, roles, outside_empty)
        else:
            transactions, empty = _parse_rows(rows, header_index, roles, outside_empty)
    else:
        raise ParseError("지원하는 거래내역 결과를 찾을 수 없습니다.")
    metadata = _metadata(document.root, excluded, texts)
    count = metadata.get("total_count")
    has_more = _has_more(document.root, excluded)
    if isinstance(count, int):
        if (count < len(transactions) or (empty and count != 0)
                or (realgrid is not None and realgrid.terminal_empty and realgrid.previous_enabled and count == 0)):
            raise IncompleteResult("총 거래 건수와 수집 결과가 일치하지 않습니다.")
    if empty and has_more:
        raise IncompleteResult("빈 결과의 조회 완료 여부를 확인할 수 없습니다.")
    return ParsedPage(transactions=transactions, empty_confirmed=empty, has_more=has_more,
                      realgrid=realgrid, **metadata)
