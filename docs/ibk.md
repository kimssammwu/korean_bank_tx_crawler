# 기업은행 개인계좌 API

상태: **실험적 구현, 실계좌 수집 미검증**. 현재 개발 버전은 `0.5.0a3`이며,
검토일은 2026-11-28입니다.

이 모듈은 기존 `get_transactions()` 호출 방식으로 IBK 개인 원화계좌를 조회하기 위한
구현입니다. 유료 API 계약, DB, 설정 파일, 예약 실행기에 의존하지 않습니다.
IBK의 빠른조회 서비스에 등록한 본인 계좌를 대상으로 합니다.

## 설치와 API

```bash
python -m pip install --upgrade "git+https://github.com/kimssammwu/korean_bank_tx_crawler.git@feat/ibk-library"
```

**uv 프로젝트**에서는 프로젝트 디렉터리에서 이 Git 소스를 의존성으로 등록하거나 갱신합니다.

```bash
uv add --upgrade-package korean-bank-tx-crawler "git+https://github.com/kimssammwu/korean_bank_tx_crawler.git@feat/ibk-library"
```

이 Git 소스가 이미 프로젝트 의존성에 등록되어 있다면 다음 명령으로 갱신할 수 있습니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
```

`uv pip install`로만 설치한 경우에는 먼저 위의 `uv add`로 프로젝트 의존성에 등록하세요.
설치된 버전은 프로젝트 환경에서 확인합니다.

```bash
uv run python -c "from importlib.metadata import version; print(version('korean-bank-tx-crawler'))"
```

진단 안내문 옵션은 `0.5.0a2`부터 제공됩니다. 기존 PyPI 배포본과 이 포크를 구분하세요.

Python 3.10 이상, Chrome/Chromium 및 맞는 ChromeDriver가 필요합니다.
Selenium Manager가 드라이버를 준비할 수 있으며, 별도로 설치한 드라이버도 지정할 수 있습니다.
GUI가 기본값이고, 공식 은행 보안프로그램이 동일 PC에서 정상 작동해야 합니다.
Python 코드의 OS별 처리를 분리했지만 Windows/macOS 은행 조회와 Linux headless 수집 성공은 검증하지 않았습니다.

### 기존 거래 목록 인터페이스

```python
import os
from simple_bank_korea import get_transactions

rows = get_transactions(
    "ibk",  # 기업, 기업은행, IBK기업은행도 허용
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
    headless=False,
)
```

이 예제는 환경변수에 이미 준비한 값을 읽습니다. 라이브러리가 `.env`를 자동으로 읽거나
비밀번호를 저장하지 않습니다. 값은 문자열이어야 하며, 계좌번호의 하이픈은 제거합니다.
정수로 넘긴 생년월일·비밀번호를 0으로 채워 추측하지 않습니다.

각 행의 필드:

| 필드 | 의미 |
| --- | --- |
| `date` | 기존 API와 합쳐 쓰기 위한 naive 한국시간 datetime |
| `amount` | 원화 정수. 입금 양수, 출금 음수 |
| `balance` | 거래 후 잔액. 읽지 못하면 `None` |
| `transaction_by` | 적요 또는 기재 내용 |
| `time_precision` | `day`, `minute`, `second` |
| `source_index` | 이번 조회 안의 행 순서. 은행의 고유 거래 ID가 아님 |

알려진 거래시각을 기준으로 최신순 정렬합니다. 날짜만 제공된 행은 표현상 한국시간 자정과
`time_precision="day"`를 사용하므로 실제 자정 거래로 해석하면 안 됩니다.
같은 날짜 안에서 시각을 모르는 거래까지 초 단위 순서를 보장하지 않습니다.
시각이 같은 행은 원래 순서를 유지하고, 완전히 같은 거래행도 삭제하지 않습니다.

### 스냅샷과 반복 호출

```python
from datetime import date
from simple_bank_korea.ibk import IBKClient

client = IBKClient(headless=False, timeout=45, max_pages=100)
snapshot = client.get_snapshot(
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    start_date=date(2026, 11, 1),
    end_date=date(2026, 11, 28),
)

assert snapshot.complete
print(snapshot.expected_count, snapshot.current_balance, snapshot.observed_at)
for transaction in snapshot.transactions:
    print(transaction.date, transaction.time_precision, transaction.amount)
```

예시 날짜는 실행일에 맞게 변경합니다. 날짜 인자와 `days`를 동시에 지정하면 오류입니다.
인자를 생략하면 오늘을 포함한 30일이며, `days=7`은 오늘을 포함한 7일입니다.
명시적 기간은 `datetime.date`로 전달하고, 실제 조회 시점에서 최근 6개월 안이어야 합니다.

`Snapshot`과 각 `Transaction`은 불변 dataclass입니다. 거래 목록은 tuple이며 은행에서
읽은 순서를 유지합니다. 거래시각과 `observed_at`에는 시간대 정보가 포함됩니다.
`get_transactions()`의 호환용 naive datetime과 구분하세요.

`current_balance`는 화면의 현재 잔액을 별도로 읽습니다. 거래행의 마지막 `balance`를
현재 잔액으로 대체하지 않습니다. 관찰하지 못하면 `None`이며 0으로 채우지 않습니다.

편의 함수 `simple_bank_korea.ibk.get_snapshot()`도 동일한 결과를 반환합니다.
반복 호출 시에는 하나의 `IBKClient`를 유지하는 편이 인증 오류 후 중지 상태를 관리하기 쉽습니다.

### 브라우저 옵션

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `headless` | `False` | 우선 화면을 표시하는 방식으로 실계좌 검증 |
| `profile_dir` | `None` | 호출마다 전용 임시 Chrome 프로필 생성·종료 후 정리 |
| `timeout` | `45` | 페이지 로딩·결과 대기별 제한 초. 전체 호출의 총 제한시간이 아님 |
| `chrome_binary` | `None` | 사용할 Chrome/Chromium 실행 파일 |
| `driver_path` | `None` | 지정하지 않으면 Selenium이 드라이버 선택 |
| `max_pages` | `100` | 첫 페이지를 포함한 최대 페이지 수, 허용 범위 1~100 |

은행 환경이 프로필 유지에 의존한다면 별도의 `profile_dir`를 명시할 수 있습니다.
일상 브라우징용 프로필과 공유하지 마세요. POSIX에서는 사용자 소유·권한 700인 전용 폴더를
요구하며, Windows에서는 OS 사용자 프로필의 접근 제어를 따릅니다. 선택한 영구 프로필은
라이브러리가 지우지 않습니다. 같은 프로필을 여러 프로세스에서 동시에 사용하지 마세요.
동일 `IBKClient`의 겹치는 호출은 `RunAlreadyActive`로 거부합니다.

### 인증 없는 진단

```python
import json
from simple_bank_korea.ibk import diagnose

result = diagnose(headless=True, observe_seconds=15)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

계좌정보 없이 페이지를 열고 기본 15초간 지연된 보안프로그램 안내를 관찰합니다.
진단은 입력란 속성을 바꾸거나 인증정보를 입력·제출하지 않습니다. 오류가 발생했던 실행의
`headless` 값을 유지해 먼저 진단하세요. **`BankUnavailable`만으로 headless가 원인이라고
판단할 수 없습니다.** 화면 표시 모드와의 비교도 인증 없는 진단으로 할 수 있습니다.

| 필드 | 의미 |
| --- | --- |
| `scope` | 항상 `entry_page_only`. 진입 화면만 확인한 결과 |
| `credentials_submitted` | 항상 `False`. 진단에서 인증정보를 제출하지 않음 |
| `status` | 입력 폼, 설치 요구, 은행 안내 또는 접근 실패 상태 |
| `stage` | `browser_start`, `navigation`, `probe` 중 관찰·오류 발생 단계 |
| `alert.kind` | 안내창이 있을 때 문구에서 분류한 종류 |
| `alert.id` | 안내문 비교용 식별값. 은행이 제공한 오류 코드는 아님 |
| `alert.text` | 명시적으로 요청한 경우에만 포함하는 안내문 |
| `readonly_fields` | 정상 키보드 입력을 허용하지 않는 입력란 목록 |
| `browser_version`, `headless` | 진단에 사용한 브라우저 버전과 실행 모드 |

주요 `status`는 다음과 같습니다.

- `form_visible`: 세 입력란을 확인함. **인증·거래조회 성공을 뜻하지 않음**.
- `security_program_required`: 보안프로그램 설치 페이지 또는 관련 안내를 확인함.
- `not_ready`: 지원하는 입력 구조를 확인하지 못함.
- `bank_notice`: 지원 환경·점검 또는 분류되지 않은 은행 안내창이 표시됨.
- `authentication_failed`: 인증 관련 문구의 안내창이 표시됨. 이 진단이 인증정보를 제출했다는 뜻은 아님.
- `bank_unavailable`: 브라우저 시작, 통신 또는 예상한 은행 페이지 접근에 실패함.

안내창이 있을 때 `alert.kind`는 `authentication`, `security_program`,
`unsupported_environment`, `maintenance`, `unknown` 중 하나입니다. 문구에 따른 분류이므로
실제 원인을 확정하는 값은 아닙니다. 안내창이 없으면 `alert` 필드도 없을 수 있습니다.
옵션 형식이나 로컬 구성 문제 등은 `ConfigurationError` 예외로 전달될 수 있습니다.

#### 안내문 원문이 필요한 경우

기본 진단은 안내문 원문을 숨깁니다. 원인 확인에 문구가 필요하면 **인증 없는 진단에만**
`include_alert_text=True`를 명시합니다.

```python
result = diagnose(headless=True, include_alert_text=True)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

**이 옵션은 개인정보 마스킹 기능이 아닙니다.** `alert.text`에는 일부 제어문자를 제거하고
최대 2,000자로 제한한 안내문이 들어갑니다. 개인정보나 식별 정보가 남을 수 있으므로,
채팅·이슈 등에 결과를 공유하기 전에 내용을 직접 확인하세요. 일반 거래 조회에서는
`include_alert_text`를 받지 않으며, 원문을 예외 메시지에 넣지 않습니다.

저장소의 실행 예제에서도 진단과 조회를 구분합니다.

```bash
# 인증 없는 진단: 기본값은 안내문 원문 숨김
python examples/ibk_query.py --headless

# 인증 없는 진단: 안내문 원문 포함
python examples/ibk_query.py --headless --include-alert-text
```

`--query`와 `--include-alert-text`를 함께 지정하면 인자 처리 단계에서 오류로 종료합니다.
이 경우 브라우저를 생성하거나 인증정보를 입력받지 않습니다.

같은 client가 인증 오류로 중지돼 있어도 `client.diagnose()`로 진입 화면을 점검할 수 있습니다.
**진단은 인증 중지 상태를 해제하지 않습니다.** `form_visible`이 나와도 조회를 자동 재개하지
않으며, 원인을 확인한 호출자가 명시적으로 `client.resume_auth()`를 호출해야 합니다.

### `Agent가 설치되어 있지 않습니다` 안내

IBK가 배포하는 [IPinside 공통 스크립트](https://mybank.ibk.co.kr/IBK/uib/sw/interezen/js/IPinside_v6_common.js)의
`IPinside_FDS_Init_Qcs()` 설치 확인 콜백에서 이 정확한 문구를 확인했습니다.
이후 설치 페이지의 `P_name`을 `IPinsideLWS`로 지정합니다.
따라서 이 빠른조회 안내는 **IPinside LWS의 설치 상태를 정상으로 감지하지 못했다**는 의미입니다.

[설치 확인 엔진](https://mybank.ibk.co.kr/IBK/uib/sw/interezen/js/IPinside_v6_engine.js)은
응답이 없거나 정상 설치·업데이트 필요 상태가 아닌 응답도 같은 미설치 상태로 처리합니다.
실제 미설치인지, 실행·브라우저 연동 실패인지, headless가 영향을 줬는지는
알림만으로 확정할 수 없습니다. `stage="probe"`이고 `credentials_submitted=False`이면
인증정보를 제출하기 전에 중단한 진단입니다.

`0.5.0a3`부터 명시적인 Agent 설치 요구는 `status="security_program_required"`,
`alert.kind="security_program"`으로 반환합니다. 이 변경은 오류 분류를 바로잡으며,
Agent 설치·실행이나 브라우저 권한 설정을 자동으로 바꾸지 않습니다.

다음 순서로 확인합니다.

1. 크롤러를 실행하는 PC의 일반 Chrome에서
   [IBK 공식 프로그램 통합설치](https://mybank.ibk.co.kr/uib/jsp/common/install_vp.jsp)를 열고,
   현재 OS에 필요한 항목과 설치 상태를 확인합니다. 페이지에는 Ubuntu·Fedora용 다운로드가
   있지만, 이 목록 자체가 최신 배포판·Chrome 또는 headless의 호환성을 검증한 것은 아닙니다.
2. 필요한 프로그램은 공식 페이지의 설치·실행 안내를 따릅니다. 일반 Chrome에서
   [빠른조회 화면](https://mybank.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp)을
   열어 같은 Agent 안내가 사라지는지 확인합니다. 이 단계에는 계좌정보를 입력하지 않습니다.
3. 같은 PC에서 `diagnose(headless=False, include_alert_text=True)`를 실행합니다.
   일반 Chrome에서는 되지만 이 진단에서 실패하면 별도 Chrome 프로필의 설정·권한이나
   브라우저와 Agent의 연동 차이를 확인할 단계입니다. 기본값은 매번 새 임시 프로필입니다.
4. 화면 표시 모드에서 입력 폼이 확인된 뒤 `headless=True`로 비교합니다.
   `form_visible`은 인증·수집 성공을 뜻하지 않으며, 실제 조회는 별도로 검증해야 합니다.

[IBK의 Ubuntu 설치 안내](https://mybank.ibk.co.kr/uib/jsp/guest/gud/CGUD204005_i_01.jsp)는
패키지 설치 후 `Start IPinside` 실행 단계까지 안내합니다. 설치 완료와 Agent 실행 여부를
함께 확인하세요. 다른 보안프로그램의 필요 여부는 공식 통합설치 화면에서 별도로 확인합니다.

프로그램을 설치·실행했는데도 감지되지 않으면 Chrome의 해당 IBK 사이트 설정에서
로컬 네트워크·루프백 네트워크 관련 권한도 확인할 수 있습니다.
[Chrome 공식 도움말](https://support.google.com/chrome/answer/114662?hl=ko)과
[로컬 접근 설명](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access)은
웹사이트에서 기기 내 서비스로 연결할 때 권한이 필요할 수 있음을 설명합니다.
실제 Agent의 통신 방식이나 차단 여부가 확인되지 않았다면 이는 점검 후보입니다.

공식 자료 확인일: 2026-11-28. 특정 Agent가 설치됐다는 사실만으로 조회 성공을 보장하지 않습니다.

## 실패 처리

```python
from simple_bank_korea.ibk import (
    AuthenticationError, QueryUnconfirmed, SecurityProgramRequired, IBKError,
)

try:
    snapshot = client.get_snapshot(account, birthday, password, days=7)
except (AuthenticationError, QueryUnconfirmed):
    # 예약 실행 앱이라면 중지 상태를 영속 저장하고 다음 예약도 건너뜁니다.
    # 은행에서 직접 원인을 확인한 후에만 client.resume_auth()로 재개합니다.
    raise
except SecurityProgramRequired:
    # 해당 PC의 은행 공식 설치 절차를 확인합니다.
    raise
except IBKError:
    # 부분 결과나 미지원 화면을 정상 0건으로 저장하지 않습니다.
    raise
```

이 코드는 호출자가 예외를 구분할 위치를 보여주는 예시입니다. `account`, `birthday`,
`password`는 호출 앱이 메모리에 준비한 문자열입니다. 예약 실행이나 파일 저장은 예시에 포함하지 않습니다.

| 예외 | 의미 |
| --- | --- |
| `ConfigurationError` | 인증정보 형식, 날짜, 옵션 또는 프로필 경로 문제 |
| `SecurityProgramRequired` | 은행 보안프로그램 요구 |
| `AuthenticationError` | 식별 가능한 인증 오류 |
| `QueryUnconfirmed` | 최초 제출 후 정상 결과임을 판단하지 못함 |
| `AuthenticationPaused` | 동일 client가 이전 오류로 중지됨 |
| `IncompleteResult` | 총건수·페이지·계좌·기간 확인 실패 또는 일부 결과 |
| `ParseError` | 지원하지 않는 표, 부정확한 행, 날짜·금액 오류 |
| `BankUnavailable` | 브라우저 시작, 통신 또는 은행 페이지 접근 문제 |
| `BankNotice` | 지원 환경·점검·기타 은행 안내창. `BankUnavailable`의 하위 타입 |
| `RunAlreadyActive` | 동일 client의 겹치는 작업 |

`error.diagnostic()`으로 예외의 `status`, `message`와 제공된 `stage`, `alert` 정보를
사전 형태로 받을 수 있습니다. 일반 조회의 안내문 정보에는 종류와 식별값을 포함하며
원문은 포함하지 않습니다. `BankNotice`는 기존 `except BankUnavailable`에서도 잡힙니다.

한 호출에서 최초 인증 제출은 한 번입니다. `AuthenticationError` 또는 `QueryUnconfirmed`를
받은 client는 메모리에서 중지되고, 이후 조회는 브라우저를 시작하기 전에 거부합니다.
`resume_auth()`는 중지 상태를 해제하며 은행에 접속하지 않습니다.

**중지 상태는 프로세스·인스턴스 사이에 자동 보존되지 않습니다.** 편의 함수는 매번 새 client를
생성합니다. 하루 1~2회 cron/systemd로 실행한다면 호출 앱에서 중지 상태를 저장해야 합니다.
같은 비밀번호를 자동으로 반복 제출하는 재시도 루프는 넣지 마세요.

## 완결성 판정

수집한 결과의 계좌번호와 조회기간을 요청값과 대조합니다. 입력 폼에 남은 값을 결과의
증거로 사용하지 않습니다. 총건수와 누적 행 수가 맞고 페이지 상태가 모순되지 않아야
`complete=True`를 반환합니다. 0건은 지원하는 정상 결과 안의 명시적 빈 내역 표시가 필요합니다.

반환 전에 개별 행의 KST 날짜가 기간 안인지, 관찰시각보다 미래가 아닌지,
원화 정수·시간 정밀도가 맞는지 검사합니다. 이 검증은 SQLite 없이 실행됩니다.
페이지를 읽는 도중 은행 원장이 변경되는 상황까지 원자적 스냅샷으로 보장하는 기능은 아닙니다.

보수적으로 중단하는 사례:

- 계좌번호가 마스킹되어 정확히 대조할 수 없음.
- 전체 건수와 현재 페이지 건수를 구분할 수 없음.
- 다음 페이지 이동을 확인할 수 없음. 연속 두 페이지 내용이 완전히 같은 경우도 포함.
- 그룹 헤더 또는 해석할 수 없는 표.
- 읽기 전용 보안 입력기나 캔버스 그림 형태의 결과.

파서에는 합성 HTML의 canvas 내부 표 테스트가 있으나, 실제 브라우저에서 렌더링되지 않는
canvas fallback 표는 추출 단계에서 제외될 수 있습니다. 실제 IBK canvas 결과 지원을
검증했다는 뜻이 아닙니다. 실제 결과 화면을 확인한 뒤 필요한 구조를 추가해야 합니다.

## 지금까지 확인한 범위

2026-11-28 일반 연결 브라우저에서 다음을 확인했습니다.

1. 앞선 공식 개인뱅킹 메뉴 진입은 보안프로그램 설치 안내로 전환됐습니다.
2. 이후 개인 빠른조회 URL 직접 재진입에서는 조회 폼이 유지됐습니다. 차이 원인은 미확인입니다.
3. `in_cus_acn`, `acnt_pwd`, `rnno`와 시작·종료일 여섯 선택란을 현재 DOM에서 확인했습니다.
4. 실제 인증정보 없이 날짜 선택 UI를 조작했습니다.

**실계좌 인증, 현재 성공 화면 파싱, Selenium 실조회, headless·예약 수집 성공은 아직 검증하지 않았습니다.**
일반 브라우저에서 입력 폼을 확인한 결과와 별도 WebDriver 실행을 구분합니다.
오프라인 테스트의 fixture는 전부 합성 데이터이며 실제 계좌자료를 저장소에 넣지 않았습니다.

## 개발·검증

```bash
python -m pip install -e . build
python -m unittest discover -s tests_offline -v
python -m pip check
python -m build
```

실은행에 접속하는 루트의 과거 테스트 파일은 실행하지 않습니다. 기본 pytest 수집도
`tests_offline`으로 한정되어 있습니다. 기존 은행 호출 분기는 모의 함수로 검사하며,
이번 변경이 기존 은행 실조회까지 다시 검증했다는 의미는 아닙니다.

## 출처

- [기반 프로젝트의 공통 API](https://github.com/promet99/korean_bank_tx_crawler/blob/c77a1f7c1980be4a8867deb0fa63bdac3bb6905a/simple_bank_korea/__init__.py)
- [과거 IBK Selenium 예제](https://github.com/Alghost/maso-ibk-bank/blob/3d811251871b9828005d6d7f5180f697ba22f935/maso.py): 입력 이름과 경로 조사 단서, 구형 파서는 재사용하지 않음
- [IBK 개인 빠른조회](https://mybank.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp)
- [IBK 보안프로그램 안내](https://mybank.ibk.co.kr/uib/jsp/common/install_vp.jsp)
- [Selenium Chrome](https://www.selenium.dev/documentation/webdriver/browsers/chrome/)
- [Python zoneinfo](https://docs.python.org/3/library/zoneinfo.html)

원본 MIT 저작권과 LICENSE는 유지했습니다. 유료 중개 API나 별도 서버는 사용하지 않으며,
실행 PC의 전기·인터넷 비용과 화면 변경 유지보수는 별도로 고려해야 합니다.
