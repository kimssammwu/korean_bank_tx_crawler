# 기업은행 개인계좌 API

상태: **실험적 구현, 실계좌 수집 미검증**. 현재 개발 버전은 `0.5.0a14`이며,
검토일은 2026-11-29입니다.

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

진단 안내문 옵션은 `0.5.0a2`, 브라우저 권한 진단과 프로필 준비는 `0.5.0a4`부터 제공됩니다.
입력 단계별 오류 정보와 클릭 후 입력란 상태 확인은 `0.5.0a5`부터 제공됩니다.
화면 이미지 기반 가상 키패드 입력은 `0.5.0a6`에서 `virtual_keypad=True`로 선택합니다.
`0.5.0a7`은 인식 오류와 비정수 이미지 배율 처리를 보완하고 키패드 실패 분류를 제공합니다.
`0.5.0a8`은 인증 없는 키패드 진단과 선택적 원본 PNG 저장, 일반 traceback의 실패 요약을 추가합니다.
`0.5.0a9`는 화면 밖으로 일부 잘린 키패드의 휠 스크롤 보정과 캡처 뒤 입력 상태 검사를 추가합니다.
`0.5.0a10`은 제공받은 이미지에서 확인한 얇은 숫자 `1` 모양을 기존 판정 기준으로 인식합니다.
`0.5.0a11`은 실제 조회 실패에 사용된 패널 PNG의 명시적 저장과 거부 셀의 검사 정보를 추가합니다.
`0.5.0a12`는 숫자 픽셀 수 하한을 기존 모양 판정 기준과 일치하도록 계산합니다.
`0.5.0a13`은 제출 이후 원래 실패 사유와 값·텍스트 없는 결과 화면 구조를 진단에 보존합니다.
`0.5.0a14`는 확인된 RealGrid의 canvas 접근성 표와 브라우저 내부 페이지 수집을 지원합니다.
기존 PyPI 배포본과 이 포크를 구분하세요.

Python 3.10 이상, Chrome/Chromium 및 맞는 ChromeDriver가 필요합니다.
Selenium Manager가 드라이버를 준비할 수 있으며, 별도로 설치한 드라이버도 지정할 수 있습니다.
GUI가 기본값이고, 공식 은행 보안프로그램이 동일 PC에서 정상 작동해야 합니다.
실제 조회에는 Permissions API에서 `loopback-network` 상태를 조회할 수 있는
Chrome/Chromium이 필요합니다. 지원하지 않거나 상태를 확인하지 못하면 인증정보를 입력하지 않습니다.
Python 코드의 OS별 처리를 분리했지만 Windows/macOS 은행 조회와 Linux headless 수집 성공은 검증하지 않았습니다.

### 전용 프로필 준비

처음에는 GUI를 사용할 수 있는 환경의 실제 터미널에서 실행합니다.

```bash
uv run python -m simple_bank_korea.ibk prepare-profile --profile-dir ~/.local/share/ibk-query/chrome
```

1. 빠른조회 화면을 표시한 Chrome 창을 유지합니다.
2. IBK 사이트가 **이 기기의 다른 앱 및 서비스에 액세스** 권한을 요청하면 사용자가 직접 허용합니다.
   이는 `loopback-network` 권한입니다. `local-network`까지 일괄 허용할 필요는 없습니다.
3. 계좌번호·생년월일·비밀번호를 입력하지 않고, 터미널로 돌아와 Enter를 누릅니다.
4. 준비 명령은 빠른조회 화면에 한 번 다시 진입해 상태를 진단하고 브라우저를 종료합니다.

결과는 진단 사전이며 `manual_step_completed`도 포함합니다. 이 값이 `True`이거나 CLI가
정상 종료됐다는 사실은 사용자 대기가 끝났다는 뜻일 뿐, 권한이 허용됐다는 뜻은 아닙니다.
`browser_permissions`와 실제 진단 상태를 확인하세요.
준비 결과의 `credentials_submitted=False`는 라이브러리가 인증정보를 제출하지 않았다는 뜻이며,
사용자가 GUI에서 직접 수행한 동작을 추적한 결과는 아닙니다.

보안프로그램 설치 안내가 먼저 나오면 같은 PC에서
[IBK 공식 통합설치](https://mybank.ibk.co.kr/uib/jsp/common/install_vp.jsp)와
[IPinside 설치 안내](https://mybank.ibk.co.kr/uib/jsp/guest/gud/CGUD204005_i_01.jsp)를 확인합니다.
프로필 준비는 프로그램 설치·실행이나 권한 승인을 자동으로 수행하지 않습니다.

`--profile-dir`는 필수입니다. 기본 임시 프로필은 종료 후 정리되므로 이전 실행의 허용 결과를
다음 실행에서 재사용할 수 없습니다. 일상 브라우징용 프로필 대신 이 작업 전용 폴더를 사용하세요.
GUI가 없는 서버에서 `headless=True`로 준비하는 방식은 지원하지 않습니다.

Python에서도 인증정보 없이 준비할 수 있습니다.

```python
from pathlib import Path
from simple_bank_korea.ibk import prepare_profile

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
result = prepare_profile(profile_dir=profile_dir)
```

기본값은 터미널에서 Enter 입력을 기다립니다. 노트북·서비스처럼 대화형 터미널이 없는
호출 환경에서는 사용자의 수동 설정 완료를 기다리는 인자 없는 `wait_for_user` 콜백을 명시하거나,
위 CLI를 실제 터미널에서 실행하세요. 준비 단계에서 사용하는 Chrome 창의 권한을 직접
변경해야 하며, 콜백에는 WebDriver가 전달되지 않습니다. 콜백은 자동 승인 기능이 아닙니다.

`IBKClient(headless=False, profile_dir=profile_dir).prepare_profile()`도 제공합니다.
같은 사용자 데이터 디렉터리를 사용하는 Chrome은 동시에 실행할 수 없으므로,
준비가 끝나 브라우저가 종료된 뒤 다음 진단·조회로 넘어갑니다.

### 준비한 프로필로 진단하기

```python
import json
from pathlib import Path
from simple_bank_korea.ibk import diagnose

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
result = diagnose(headless=True, profile_dir=profile_dir, observe_seconds=15)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

`profile_mode="persistent"`와 `browser_permissions["loopback-network"]="granted"`를
확인합니다. `profile_mode`는 프로필 선택 방식이며, 권한이 영구적으로 보장된다는 뜻은 아닙니다.
프로필 설정 변경·초기화 등에 따라 권한은 달라질 수 있으므로 실제 조회에서도 다시 확인합니다.

**`status="form_visible"`는 세 입력란이 DOM에서 확인됐다는 뜻입니다.**
`readonly_fields=[]`나 권한 `granted`까지 확인돼도 Agent의 실통신, 인증, 거래내역 수집이
성공했다는 증거는 아닙니다. 권한창이 표시되는 동안에도 입력 폼은 보일 수 있습니다.
일반 창에서 준비한 뒤 headless에서도 같은 프로필로 진단해 두 실행을 구분합니다.

### 기존 거래 목록 인터페이스

```python
import os
from pathlib import Path
from simple_bank_korea import get_transactions

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
rows = get_transactions(
    "ibk",  # 기업, 기업은행, IBK기업은행도 허용
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
    headless=False,
    profile_dir=profile_dir,
    virtual_keypad=True,
)
```

이 예제는 환경변수에 이미 준비한 값을 읽습니다. 라이브러리가 `.env`를 자동으로 읽거나
비밀번호를 저장하지 않습니다. 값은 문자열이어야 하며, 계좌번호의 하이픈은 제거합니다.
정수로 넘긴 생년월일·비밀번호를 0으로 채워 추측하지 않습니다.
**준비·진단과 동일한 `profile_dir`를 실제 조회에도 전달해야 합니다.**
권한 확인 결과가 `granted`가 아니면 계좌정보 입력 전에 `BrowserPermissionRequired`로 중단합니다.
권한을 읽을 수 없는 브라우저를 위해 자동 허용하거나 보안 기능을 해제하는 대체 경로는 없습니다.

이 예제는 실험적 가상 키패드 입력을 선택하고 GUI를 표시합니다. `virtual_keypad`의 기본값은
`False`입니다. 처음에는 화면에서 진행 위치를 확인하고, headless 실행은 별도로 검증하세요.
옵션의 동작과 지원 범위는 [가상 키패드 입력](#가상-키패드-입력)을 참고하세요.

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
import os
from pathlib import Path
from simple_bank_korea.ibk import IBKClient

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
client = IBKClient(headless=False, profile_dir=profile_dir, virtual_keypad=True,
                   timeout=45, max_pages=100)
snapshot = client.get_snapshot(
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
)

assert snapshot.complete
print(snapshot.expected_count, snapshot.current_balance, snapshot.observed_at)
for transaction in snapshot.transactions:
    print(transaction.date, transaction.time_precision, transaction.amount)
```

날짜를 지정하려면 `start_date`와 `end_date`를 함께 전달합니다.
날짜 인자와 `days`를 동시에 지정하면 오류입니다.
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
| `headless` | `False` | 브라우저 화면 표시 여부. 프로필 준비는 GUI만 지원 |
| `virtual_keypad` | `False` | IBK 비밀번호·생년월일에 표시되는 가상 숫자판의 이미지 인식·포인터 입력 선택. 실험적 지원 |
| `profile_dir` | `None` | 호출마다 전용 임시 Chrome 프로필 생성·종료 후 정리 |
| `timeout` | `45` | 페이지 로딩·결과 대기별 제한 초. 전체 호출의 총 제한시간이 아님 |
| `chrome_binary` | `None` | 사용할 Chrome/Chromium 실행 파일 |
| `driver_path` | `None` | 지정하지 않으면 Selenium이 드라이버 선택 |
| `max_pages` | `100` | 첫 페이지와 RealGrid의 마지막 빈 종료 페이지를 포함한 최대 페이지 수, 허용 범위 1~100 |

수동으로 허용한 권한을 재사용하려면 준비·진단·조회 모두에 같은 `profile_dir`를 명시합니다.
일상 브라우징용 프로필과 공유하지 마세요. POSIX에서는 사용자 소유·권한 700인 전용 폴더를
요구하며, Windows에서는 OS 사용자 프로필의 접근 제어를 따릅니다. 선택한 영구 프로필은
라이브러리가 지우지 않습니다. 사이트 권한·쿠키 등 Chrome 데이터가 이 폴더에 남습니다.
같은 프로필을 여러 프로세스에서 동시에 사용하지 마세요.
동일 `IBKClient`의 겹치는 호출은 `RunAlreadyActive`로 거부합니다.

### 인증 없는 진단

```python
import json
from pathlib import Path
from simple_bank_korea.ibk import diagnose

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
result = diagnose(headless=True, profile_dir=profile_dir, observe_seconds=15)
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
| `browser_permissions` | 현재 문서에서 읽은 `loopback-network`·`local-network` 권한 상태 |
| `profile_mode` | `temporary` 또는 `persistent`. 이번 브라우저의 프로필 사용 방식 |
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
페이지 접근 실패나 은행 안내로 권한 조회에 도달하지 못하면 `browser_permissions`의 값은 `unknown`입니다.

#### 브라우저 권한 상태

`browser_permissions`는 `navigator.permissions.query()`로 두 권한을 각각 읽은 결과입니다.
이 조회는 권한을 요청·승인하거나 로컬 Agent에 시험 연결하지 않습니다. 기존 페이지의
스크립트가 권한창을 표시하는 동작과 구분하세요. 이전 이름인 `local-network-access`는
일부 Chrome에서 렌더러 종료 문제가 알려져 있어 조회하지 않습니다.

| 상태 | 의미 |
| --- | --- |
| `granted` | 현재 문서에서 해당 접근 권한이 허용됨. Agent 설치·실행·통신 성공을 뜻하지 않음 |
| `prompt` | 권한 허용이 필요함. 지금 권한창이 화면에 표시되는지까지 알려주는 값은 아님 |
| `denied` | 현재 문서에서 접근이 거부됨. 사용자의 차단 클릭이 원인이라고 단정할 수 없음 |
| `unsupported` | 현재 브라우저가 API 또는 해당 권한 이름 조회를 지원하지 않음 |
| `unknown` | 문서 전환, 브라우저 오류, 시간 초과 등으로 권한 상태를 확인하지 못함 |

수집 전에 필요한 조건은 **`loopback-network == "granted"`**입니다.
`prompt`, `denied`, `unsupported`, `unknown`이면 인증정보를 입력하지 않고 중단합니다.
`local-network`는 로컬 네트워크의 다른 기기에 관한 권한이며, 두 권한을 모두 허용하도록
요구하지 않습니다. 진단 결과의 권한 상태는 조회한 문서의 관측값이며 이후 상태가 바뀔 수 있습니다.

#### 안내문 원문이 필요한 경우

기본 진단은 안내문 원문을 숨깁니다. 원인 확인에 문구가 필요하면 **인증 없는 진단에만**
`include_alert_text=True`를 명시합니다.

```python
result = diagnose(headless=True, profile_dir=profile_dir, include_alert_text=True)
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
3. 같은 PC에서 `diagnose(headless=False, profile_dir=profile_dir, include_alert_text=True)`를 실행합니다.
   이때 [전용 프로필 준비](#전용-프로필-준비) 절차를 사용해 실제 조회에 쓸 프로필의 권한을
   설정합니다. 일반 Chrome의 평소 프로필에서 허용해도 매번 생성되는 임시 프로필에는 이어지지 않습니다.
4. 준비한 `profile_dir`로 화면 표시 모드의 진단을 확인한 뒤 같은 프로필의 `headless=True`와 비교합니다.
   `form_visible`은 인증·수집 성공을 뜻하지 않으며, 실제 조회는 별도로 검증해야 합니다.

[IBK의 Ubuntu 설치 안내](https://mybank.ibk.co.kr/uib/jsp/guest/gud/CGUD204005_i_01.jsp)는
패키지 설치 후 `Start IPinside` 실행 단계까지 안내합니다. 설치 완료와 Agent 실행 여부를
함께 확인하세요. 다른 보안프로그램의 필요 여부는 공식 통합설치 화면에서 별도로 확인합니다.

프로그램을 설치·실행했는데도 감지되지 않으면 Chrome의 해당 IBK 사이트 설정에서
루프백 접근 권한을 확인합니다. **이 기기의 다른 앱 및 서비스에 액세스** 권한창은
`loopback-network` 요청에 해당하며, `local-network`까지 일괄 허용하는 설정은 필요하지 않습니다.
[Chrome 공식 도움말](https://support.google.com/chrome/answer/114662?hl=ko)과
[로컬 접근 설명](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access)은
웹사이트에서 기기 내 서비스로 연결할 때 권한이 필요할 수 있음을 설명합니다.
다만 해당 권한이 없었다는 사실만으로 모든 Agent 감지 실패의 원인을 설명할 수는 없습니다.

공식 자료 확인일: 2026-11-28. 특정 Agent가 설치됐다는 사실만으로 조회 성공을 보장하지 않습니다.

### 입력 단계 오류 진단

계좌번호가 입력된 뒤 `BankUnavailable: 브라우저 실행 또는 통신에 실패했습니다`로
끝났다는 보고가 있었습니다. `0.5.0a4`까지는 브라우저를 관리하는 컨텍스트의 예외 처리가
입력 도중의 Selenium 오류까지 같은 문구로 바꿨기 때문에, 이 traceback만으로 어느 필드의
어떤 동작이 실패했는지 알 수 없었습니다. 계좌번호 다음 입력 대상은 비밀번호이지만,
사용자 화면에서 확인한 계좌번호와 일반 오류 문구만으로는 비밀번호 입력기가 원인인지 알 수 없었습니다.

`0.5.0a5`는 클릭 후 입력란을 다시 찾고 표시·활성·읽기 전용 상태를 확인합니다.
입력 도중 Selenium 오류에는 `BrowserInteractionError`와 단계 정보를 제공하며,
진단에는 입력값이나 원본 Selenium 오류 본문을 넣지 않습니다.
새 오류는 `BankUnavailable`의 하위 타입이므로 기존 `except BankUnavailable`에서도 잡힙니다.

#### 기존 main.py에서 상세 오류 확인

프로젝트 의존성을 갱신한 뒤, 기존 파일을 수정하지 않고 실행할 수 있습니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python - <<'PY'
import json
import runpy
from simple_bank_korea.ibk import IBKError

try:
    runpy.run_path("main.py", run_name="__main__")
except IBKError as error:
    print(json.dumps(error.diagnostic(), ensure_ascii=False, indent=2))
    raise SystemExit(error.exit_code)
PY
```

**이 명령은 `main.py`에 있는 실제 조회를 한 번 실행합니다.** 계좌정보를 넣지 않는
`diagnose()`와 다릅니다. 파일에 지정한 `profile_dir`, `headless`와 인증정보 준비 방식을
그대로 사용하며, 성공하면 원래 파일의 출력과 후속 동작도 실행됩니다.
라이브러리의 오류 정보만 구조화하므로 `main.py` 자체의 출력이나 로그는 별개입니다.

다음은 구조를 설명하기 위한 **합성 예시의 주요 필드**이며, 사용자 PC에서 관찰한 결과가 아닙니다.

```json
{
  "status": "browser_interaction_failed",
  "stage": "input.password.clear",
  "webdriver_error": "InvalidElementStateException",
  "field_state": {
    "displayed": true,
    "enabled": false,
    "readonly": true
  },
  "submission_attempted": false
}
```

| 필드 | 의미 |
| --- | --- |
| `stage` | 실패한 동작. 예를 들어 `input.password.clear`는 비밀번호 입력란을 비우는 단계 |
| `webdriver_error` | 표준 Selenium 예외 종류. 알 수 없는 Selenium 하위 타입은 `WebDriverException`, 그 외 예외는 `UnexpectedError`. 예외 없이 상태 검사에서 중단한 경우 생략 |
| `field_state.displayed` | 오류를 다룰 때 확인한 입력란 표시 여부. 확인할 수 없으면 `null` |
| `field_state.enabled` | 입력란 활성 여부. 확인할 수 없으면 `null` |
| `field_state.readonly` | 입력란 읽기 전용 여부. 확인할 수 없으면 `null` |
| `submission_attempted` | 라이브러리가 조회 버튼 클릭을 시도했는지 여부 |

입력 단계는 `input.account.*`, `input.password.*`, `input.birthday.*`로 구분합니다.
뒤의 동작은 `locate`, `inspect`, `focus`, `refind`, `inspect_after_focus`, `clear`,
`inspect_after_clear`, `type`입니다. 필드 상태는 해당 시점의 관측값이므로 이후 상태와 다를 수 있고,
DOM이 교체되거나 브라우저 연결이 끊기면 확인하지 못한 값은 `null`이 됩니다.

`submission_attempted=False`여도 이미 계좌번호 등이 입력란에 들어갔을 수 있습니다.
이 값은 라이브러리의 조회 버튼 클릭 시도를 나타내며, 은행 스크립트의 모든 통신을 감시하는
기능이 아닙니다. `True`여도 서버가 요청을 접수하거나 인증에 성공했다는 뜻은 아닙니다.

#### 클릭 전에는 정상이었는데 입력할 때 막히는 이유

IBK의 [빠른조회 페이지](https://mybank.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp)는
비밀번호와 생년월일 입력란에 `data-enc` 속성을 둡니다.
[공통 키보드 초기화 스크립트](https://mybank.ibk.co.kr/uib/js/common_cert.js?20260827)의
`initEncKey()`는 이 입력란의 포커스 이벤트에 `tk.onKeyboard()`를 연결합니다.
[TransKey 스크립트](https://mybank.ibk.co.kr/IBK/uib/sw/raon/Transkey/transkey.js?191107)의
`onKeyboard()`에는 가상 키패드를 사용하는 경우 입력란을 비활성·읽기 전용으로 바꾸는 분기가 있습니다.
따라서 진입 화면의 `readonly_fields=[]`와 클릭한 뒤의 입력 가능 여부는 다를 수 있습니다.
이후 사용자 진단에서 비밀번호 포커스 후 `enabled=False`, `readonly=True`가 실제로 확인됐습니다.
진단은 입력 불가 상태를 확인한 것이며, 은행 스크립트 내부의 모든 분기까지 추적하는 기능은 아닙니다.

`InvalidElementStateException`은 현재 입력란이 `clear()`·`send_keys()`가 요구하는
편집 가능 상태가 아닐 때 발생할 수 있고, `ElementClickInterceptedException`은 다른 요소가
클릭 위치를 가릴 때 발생할 수 있습니다. `StaleElementReferenceException`은 참조한 요소가
현재 DOM에서 유효하지 않은 경우입니다. [Selenium 입력 동작 설명](https://www.selenium.dev/documentation/webdriver/elements/interactions/)과
[Selenium 오류 안내](https://www.selenium.dev/documentation/webdriver/troubleshooting/errors/)를 참고하세요.

같은 TransKey 스크립트에는 Linux 사용자 에이전트에서 가상 키패드 사용을 설정하는 코드도 있습니다.
따라서 Linux에서 이 상태가 확인되면 단순히 대기 시간을 늘리거나 `headless` 설정을 바꾸는 것만으로
일반 키보드 입력이 가능해진다고 볼 수 없습니다. `0.5.0a5`까지는 가상 키패드 입력을 구현하지 않았고,
`0.5.0a6`부터 아래 옵션으로 실험적 지원을 선택할 수 있습니다.

### 가상 키패드 입력

`virtual_keypad=True`는 IBK의 **비밀번호와 생년월일**에 대한 화면 이미지 기반 입력 옵션입니다.
기본값은 `False`이므로 기존 호출은 직접 입력이 불가능한 상태에서 중단합니다.
계좌번호는 기존 일반 입력 방식을 사용합니다. 이 옵션을 켜도 직접 키보드 입력이 가능한
보호 입력란은 기존 경로로 처리합니다.

업데이트 후 기존 `main.py`의 `get_transactions()` 호출에 `virtual_keypad=True`를 추가합니다.
준비한 전용 프로필 경로를 유지하고, 처음에는 `headless=False`로 확인하세요.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python -c "from importlib.metadata import version; print(version('korean-bank-tx-crawler'))"
```

비정수 배율 처리는 `0.5.0a7` 이상, 아래 인증 없는 키패드 진단은 `0.5.0a8` 이상에서 제공합니다.
`IBKClient`를 쓰는 경우에는 조회 메서드가 아닌
클라이언트를 만들 때 옵션을 지정합니다.

```python
from pathlib import Path
from simple_bank_korea.ibk import IBKClient

client = IBKClient(
    headless=False,
    profile_dir=Path.home() / ".local/share/ibk-query/chrome",
    virtual_keypad=True,
)
```

편의 함수 `simple_bank_korea.ibk.get_snapshot()`과 `get_transactions()`, 공통
`get_transactions(bank_name="ibk", ...)`에도 같은 옵션을 전달할 수 있습니다.
인증 없는 `diagnose()`와 프로필 준비 명령은 숫자판 입력을 수행하지 않습니다.

#### 지원 동작과 중단 조건

확인된 숫자판은 249×193 CSS px 영역에 숫자 10개와 빈칸 역할의 로고 두 개를 표시하는
형태입니다. 라이브러리는 해당 필드에 연결된 보이는 키패드 영역을 캡처하고, 로컬 Pillow로
이미지를 분석합니다. 숫자 위치를 고정하거나 이전 필드의 배치를 재사용하지 않습니다.
`0.5.0a7`은 이미지의 가로·세로 배율이 일치하는지 확인하고 1~3배 사이의 비정수 배율도
기준 크기로 정규화합니다. 지원하지 않는 크기나 잘못된 종횡비는 거부합니다.

1. 해당 입력란의 숫자판이 실제로 표시됐는지 확인합니다.
2. 알려진 화면 형태와 숫자 0~9가 각각 하나씩 있는지 확인합니다.
3. 화면에서 찾은 숫자의 위치에 표준 포인터 클릭을 보냅니다.
4. 클릭마다 입력란의 표시 길이가 정확히 하나 증가했는지 확인합니다.
5. 입력 완료 후 키패드 닫힘과 최종 표시 길이를 확인합니다.
6. 조회 제출 직전에 두 입력란의 표시·활성 상태, 키패드 닫힘, 비밀번호 4자리·생년월일 6자리의 표시 길이를 재확인합니다.

비밀번호 네 자리에서는 은행 키패드가 자동으로 닫힐 수 있습니다. 개인 생년월일 여섯 자리에서는
화면의 제목을 정상 클릭해 키패드를 닫습니다. 정상 완료 후에도 은행 입력란의 `readonly=True`는
남을 수 있으므로, 이 값 하나만으로 완료를 실패로 판단하지 않습니다.

이미지를 읽지 못하거나, 숫자가 누락·중복되거나, 지원하지 않는 화면 형태이거나,
입력 중 키패드의 배치·위치·이미지 참조 변경을 감지하거나, 클릭 후 표시 길이가 맞지 않으면 중단합니다.
클릭 실패 뒤 같은 숫자를 다시 누르거나 입력을 지우고 처음부터 반복하지 않습니다.
다른 필드를 입력하는 동안 앞서 완료한 입력란이 초기화됐는지도 제출 직전 검사에서 확인합니다.
이 검사에서 완료 상태를 확인하지 못하면 조회 버튼을 누르지 않습니다.

키패드 처리의 실패 단계는 `input.password.keypad.*`, `input.birthday.keypad.*`로 구분하며,
`locate`, `recognize`, `click`, `verify`, `close` 단계 정보가 포함될 수 있습니다.
제출 직전 입력 유지 검증의 실패 단계는 `submission.verify_inputs`이며,
`submission_attempted=False`로 보고합니다.
[기존 main.py 상세 오류 출력](#기존-mainpy에서-상세-오류-확인) 명령으로 확인할 수 있습니다.

#### 인식 실패 진단

`0.5.0a7`부터 인식 오류의 `diagnostic()`에는 다음과 같은 `keypad_diagnostic`이 포함됩니다.
아래는 형식 예시이며 사용자 환경에서 얻은 이미지 정보가 아닙니다.

```json
{
  "keypad_diagnostic": {
    "reason": "cell_shape_unrecognized",
    "image_size": [249, 193],
    "image_format": "PNG"
  }
}
```

`unsupported_image_size`는 지원하지 않는 크기·비율, `cell_shape_unrecognized`는 셀 모양 불일치,
`digit_ambiguous`는 숫자 후보 구분 실패, `image_changed_during_capture`는 캡처 중 이미지 변경입니다.
이 정보에는 고정된 실패 분류와 크기·형식을 포함하며 이미지 URL·숫자 배치·입력값은 포함하지 않습니다.
`0.5.0a11`부터 셀 판독 실패에는 아래의 제한된 검사 정보도 추가합니다.

`0.5.0a8`부터는 `uv run main.py`처럼 일반 실행을 해도 예외 문구 끝에 요약이 붙습니다.
아래 역시 형식 예시이며 실제 사용자 결과가 아닙니다.

```text
숫자 키패드 화면을 확실히 판독하지 못했습니다. [keypad: cell_shape_unrecognized; image: 372x288 PNG]
```

사용자의 후속 관측에서는 비밀번호 입력을 완료한 뒤 생년월일 키패드의 첫 숫자 클릭 전에
실패한 것으로 확인됐습니다. 앞선 공개 캡처에서 별도로 재현한 인식기 거부는 로고 가장자리
색상 오인식이어서 `0.5.0a7`에서 수정했습니다.
이 로고 수정 당시에는 사용자가 실행한 원본 PNG를 확보하지 못했으므로 동일 원인인지 확정하지 않습니다.

#### 얇게 표시된 숫자 1

후속으로 받은 키패드 PNG는 371×288 RGB 이미지이며, `0.5.0a9`에서도 숫자 10개를 모두
올바르게 판독했습니다. 같은 시점에 보고된 오류의 크기는 249×193 PNG여서 첨부 파일과
실패한 캡처는 동일한 바이트가 아닙니다.

첨부 이미지를 249×193으로 BILINEAR 또는 NEAREST 축소하면 두 경우 모두 기존 인식기의
`cell_shape_unrecognized`를 재현합니다. 숫자 `1`의 어두운 픽셀이 25개로 줄어들며,
기존 기준 모양과의 오차가 약 0.2727로 허용값 0.27을 넘습니다. 나머지 아홉 숫자와
로고 두 셀은 통과합니다. 이 실험만으로 사용자 Chrome의 실제 축소 방식을 단정할 수는 없습니다.

`0.5.0a10`은 기존 LANCZOS 정규화 결과에서 관측한 26픽셀의 얇은 `1`을 추가 기준 모양으로
사용합니다. 각 숫자의 여러 기준 모양 중 최소 오차를 구한 뒤 **서로 다른 숫자**끼리 비교합니다.
모양 오차 한도 0.27, 다음 숫자 후보와의 차이 0.16, 셀 위치·크기·픽셀 수 검사와
숫자 0~9 각각 하나 및 로고 두 개의 배치 검사는 그대로입니다.

이 변경 당시 실제 실패한 249×193 PNG는 확보하지 못했습니다. 이후 실제 파일을 받아
확인한 결과는 다음 절에 기록합니다. 이미지 판독과 생년월일 입력·은행 조회 성공은 구분합니다.

#### 숫자의 어두운 픽셀 수 부족

2026-11-29에 받은 `library_version=0.5.0a11` 진단은 비밀번호 판독 단계의 셀 5에서
`digit_geometry`, `dark_pixels=24`, `blue_pixels=0`, `bbox=[11,6,19,19]`를 보고했습니다.
해당 셀의 폭 8·높이 13과 시작 위치는 모두 허용 범위입니다. 고정 최소 픽셀 수 25개에
24개가 미달해 숫자 모양을 비교하기 전에 거부된 조건은 이 수치만으로 확인할 수 있습니다.
이 진단을 받은 당시에는 원본 PNG가 없어 그 안의 숫자와 다음 모양 검사의 결과를
확정하지 않았습니다.

기존 공개 캡처의 숫자를 흰색과 혼합해 만든 검증 이미지에서도 같은 셀 번호·픽셀 수·경계를
재현했습니다. 이 이미지의 모양 오차는 약 0.2258로 기존 한도 0.27 안에 있지만,
고정 최소 25개 검사가 먼저 막고 있었습니다. 검증 이미지는 실제 실패 파일과 구분합니다.

모양 비교는 기준 픽셀 집합 `R`과 후보 집합 `C`의 Jaccard 거리입니다. 유사도는
`|C| / |R|`를 넘을 수 없으므로, 거리 한도 `t`를 통과하려면 후보의 픽셀 수가
최소 `(1-t) × |R|`이어야 합니다. 가장 작은 기준 모양은 26픽셀이므로 전역 하한은
`ceil((1-0.27) × 26) = 19`입니다. `0.5.0a12`는 고정값 25 대신 이 값을 계산합니다.

이 하한은 모양 비교까지 진행할 수 있는 필요조건입니다. 픽셀 수 상한 80, 셀 크기·위치,
모양 오차 한도 0.27, 다른 숫자와의 차이 0.16과 숫자 10개·로고 두 개의 배치 검사는
그대로입니다. 검증에서는 24·23픽셀의 올바른 모양은 통과하고, 같은 24픽셀·같은 경계의
다른 모양 및 과하게 희미해진 22픽셀 모양은 `digit_shape`로 거부했습니다.

이후 받은 249×193 PNG의 SHA256은
`b486ee14a3e2d97276f231cd22498739e6aaffa272270f3a99aacd06832d5255`로
기존 실패 로그와 일치했습니다. 이 원본에서 a11의 동일 거부를 재현했고, a12는 숫자 10개를
모두 올바르게 구분했습니다. 셀 5는 실제로 숫자 `1`이며 기준 모양과의 거리 약 0.148148,
다른 숫자와의 차이 약 0.551852로 기존 모양 기준도 통과합니다.
회귀 테스트에는 계좌 입력값·버튼·로고가 없는 21×22 숫자 셀만 넣었습니다.
이것은 실제 실패 파일의 판독 검증이며 은행 인증이나 거래내역 수집 성공 검증은 아닙니다.

#### 실제 조회 실패 이미지 저장

`0.5.0a11`을 배포하기 전에 받은 사용자 로그는 `input.password.keypad.recognize`, `submission_attempted=false`,
`249x193 PNG`를 보고했습니다. 이는 그 실행에서 비밀번호 키패드의 첫 숫자 클릭 전에
판독을 완료하지 못했다는 뜻입니다. 앞선 생년월일 단계 관측과 구분하며, 이 로그에는 설치
버전이 없으므로 `0.5.0a10`이 실행됐는지는 확정하지 않습니다.

독립 `diagnose-keypad`는 새 실행에서 새 숫자판을 관측합니다. 실제 조회에서 실패한 이미지와
같은 바이트인지 확인하려면 `0.5.0a11`의 `BrowserInteractionError.save_keypad_image(path)`를
사용합니다. 예외에 보존된 실패 패널만 저장하며 브라우저가 닫힌 뒤에도 사용할 수 있습니다.
이미지를 다시 캡처하거나 숫자 입력·조회를 재시도하지 않습니다.

기존 Git 의존성을 갱신한 뒤 프로젝트 디렉터리에서 실행합니다. 이 명령은 기존 `main.py`를
한 번 실행하므로 정상적으로 진행되면 원래의 조회도 수행합니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python - <<'PY'
import hashlib
import json
import runpy
import time
from importlib.metadata import version
from pathlib import Path

from simple_bank_korea.ibk import BrowserInteractionError, IBKError

library_version = version("korean-bank-tx-crawler")
print("library_version=" + library_version)

try:
    runpy.run_path("main.py", run_name="__main__")
except IBKError as error:
    report = {**error.diagnostic(), "library_version": library_version, "image_saved": False}
    if isinstance(error, BrowserInteractionError):
        target = Path(f"ibk-failed-keypad-{time.time_ns()}.png")
        try:
            report["image_saved"] = error.save_keypad_image(target)
            if report["image_saved"]:
                report["image_file"] = str(target)
                report["image_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        except IBKError as save_error:
            report["image_save_error"] = str(save_error)
        except OSError:
            report["image_save_error"] = "저장한 PNG를 다시 읽지 못했습니다."
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(error.exit_code)
PY
```

`library_version=0.5.0a11` 이상인지 확인하세요. `image_saved=true`이면 `image_file`에 표시된
파일이 해당 실패 판독의 원본입니다. 크기 조정 없이 파일 자체와 출력 JSON을 함께 확인하면
`image_sha256`으로 바이트가 같은지도 대조할 수 있습니다. 실제 계좌번호·비밀번호·생년월일은
이 진단 결과에 포함하지 않습니다.

저장할 현재 프레임이 없으면 메서드는 `False`를 반환합니다. 캡처 전에 실패하거나 마지막
재캡처가 실패한 경우 이전 프레임으로 대체하지 않습니다. 유효한 단일 PNG인지 확인한 뒤
새 파일에만 원본 바이트를 기록하고 POSIX 권한은 `0600`으로 설정합니다. 잘못된 경로나
기존 파일·저장 실패는 `ConfigurationError`이며 위 예제는 원래 판독 오류와 종료 코드를 유지합니다.

`keypad_diagnostic.cell`에는 다음 항목만 포함될 수 있습니다.

| 항목 | 의미 |
|---|---|
| `index` | 검사 순서에 따른 셀 번호 0~11. 위에서 아래로, 같은 줄에서는 왼쪽부터 |
| `check` | `empty`, `logo_foreign_dark`, `logo_geometry`, `logo_shape`, `digit_geometry`, `digit_shape`, `digit_ambiguous` 중 하나 |
| `dark_pixels`, `blue_pixels` | 해당 30×30 셀 영역의 어두운 픽셀 수와 파란 픽셀 수 |
| `bbox` | 셀 안에서 검사한 픽셀의 경계 `[left, top, right, bottom]`; 빈 셀은 `null` |
| `distance`, `margin` | 모양 비교까지 수행한 경우의 최소 오차와 다른 숫자 후보와의 차이. 숫자 후보 자체는 제외 |

여러 정규화 후보가 모두 실패하면 기존 실패 분류 우선순위를 유지하고, 그 분류 안에서
가장 뒤 셀까지 확인한 후보 하나의 정보를 제공합니다. 이 진단 기능이 추가된 `0.5.0a11`에서는
숫자 기준 모양·허용 오차·배치 검증을 `0.5.0a10`과 동일하게 유지했습니다.
진단 추가만으로 사용자 오류가 해결됐다고 판단하지 않습니다.

#### 인증 없는 키패드 진단

`0.5.0a8`의 `diagnose_keypad()`는 같은 환경의 실제 Selenium 캡처와 인식 결과를 확인합니다.
계좌번호·비밀번호·생년월일 값은 받지 않습니다. 기본 GUI 실행이며, 기존 조회와 같은
Chrome 실행 파일·드라이버·전용 프로필을 사용해야 환경 차이를 줄일 수 있습니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python -m simple_bank_korea.ibk diagnose-keypad \
  --profile-dir ~/.local/share/ibk-query/chrome \
  --save-image ibk-keypad-a8.png
```

`--profile-dir`는 기존 조회의 경로로 바꾸세요. 준비된 프로필이 없다면 먼저
[전용 프로필 준비](#전용-프로필-준비)를 진행합니다. `--field birthday`는 생년월일 입력란을
선택하는 옵션이며 생년월일 값을 전달하는 옵션이 아닙니다. `--headless`, `--chrome-binary`,
`--driver-path`, `--timeout`, `--observe-seconds`도 지정할 수 있습니다.

진단은 다음 범위만 실행합니다.

1. 빠른조회 진입 화면과 `loopback-network` 권한을 확인합니다.
2. 세 입력란이 모두 비었는지 확인하고 선택한 입력란을 클릭합니다.
3. 보이는 키패드 요소만 원본 PNG로 캡처하고 기존 인식기로 분석합니다. 숫자 키는 누르지 않습니다.
4. 선택 저장 전에도 입력란이 비었는지 확인하고 브라우저를 닫습니다. 조회 버튼은 누르지 않습니다.

`--save-image`를 지정하면 인식에 실패해도 유효한 패널 PNG를 저장할 수 있습니다.
기존 파일은 덮어쓰지 않으며, Linux/macOS에서는 소유자만 읽고 쓸 수 있는 권한으로 생성합니다.
화면이 준비되지 않았거나, 입력란이 비어 있지 않거나, 유효한 PNG를 얻지 못하면 저장하지 않습니다.
이미지 옵션을 생략하면 파일을 만들지 않습니다. PNG를 확인할 때는 변환·크기 조정하지 않은 원본을 사용하세요.

Python API도 같은 동작을 제공합니다.

```python
import json
from pathlib import Path
from simple_bank_korea.ibk import diagnose_keypad

result = diagnose_keypad(
    profile_dir=Path.home() / ".local/share/ibk-query/chrome",
    field="password",
    image_path="ibk-keypad-a8.png",  # 선택: 생략하면 저장하지 않음
)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

`IBKClient.diagnose_keypad()`에서도 사용할 수 있습니다. 동일 client의 작업 잠금을 사용하고
이전 인증 오류의 중지 상태를 해제하지 않습니다.

결과의 `scope="keypad_only"`, `credentials_submitted=false`, `submission_attempted=false`,
`key_clicks=0`은 라이브러리가 실행한 진단 범위를 나타냅니다. `image_saved`는 파일 생성 여부입니다.
`status="keypad_recognized"`, `recognized_digits=10`은 해당 이미지에서 숫자를 구분했다는 뜻이며,
실제 입력이나 인증·거래내역 수집을 검증한 결과는 아닙니다. CLI는 인식 성공 시 0,
진단 실패 상태 반환 시 20으로 종료하며 구성·저장 예외는 해당 오류의 종료 코드를 사용합니다.
원인을 파악하려면 출력 JSON과, `image_saved=true`일 때 생성된 키패드 PNG가 필요합니다.

#### 키패드 일부가 화면 밖으로 잘리는 경우

`숫자 키패드 전체가 화면 안에 표시되지 않았습니다.`는 `_capture()`가 전체 키패드의
화면 안 표시를 확인하지 못해 PNG를 얻기 전에 중단했다는 뜻입니다. 이때 `image_saved=false`이며,
이미지의 숫자나 로고 모양을 판독하는 단계에는 아직 도달하지 않았습니다.

사용자는 비밀번호 입력 완료 후 생년월일로 넘어갈 때 판독 실패를 보고했고, 별도로 실행한
`diagnose-keypad --field birthday`에서는 위 화면 경계 오류가 확인됐습니다. 두 오류는 코드상
다른 검사에서 발생하므로 같은 원인으로 단정하지 않습니다.

은행의 공개 TransKey 코드에서는 입력란이 내부 스크롤 영역에 있어도 키패드는 `body`에 별도로
추가합니다. 기존 `scroll_to_element()` 한 번으로 충분히 이동하지 않는 경우가 있어,
`0.5.0a9`에서는 다음 순서로 전체 표시를 확인합니다.

1. 이미 전체가 화면 안에 있으면 스크롤하지 않습니다.
2. 기존 요소 자동 스크롤을 수행하고 짧은 제한 시간 안에서 위치 안정화를 확인합니다.
3. 여전히 일부가 잘렸으면 보이는 영역의 안쪽 지점이 해당 키패드인지 hit-test로 확인합니다.
4. 부족한 거리와 작은 여유만큼 표준 WebDriver 휠 입력을 보내고 다시 확인합니다.
5. 보정은 최대 두 번이며, 위치가 움직이지 않거나 전체 표시를 확인하지 못하면 중단합니다.

키패드보다 작은 화면, 보이는 영역이 없거나 다른 요소에 가린 경우에는 추측한 위치로 휠을
보내지 않습니다. 캡처 전후 위치·이미지 참조와 숫자 클릭 직전 검증도 유지합니다.
실제 입력에서는 캡처 뒤에도 표시 길이와 보호 입력기 상태를 다시 확인하여, 스크롤 등의
화면 변화로 상태가 바뀌었으면 다음 숫자를 누르기 전에 중단합니다.

연결 브라우저에서 1280×720 viewport를 사용해 생년월일 패널이 약 `y=566`, 높이 `193`으로
하단 밖에 걸친 상태를 재현했습니다. 패널 위의 일반 휠 입력으로 문서가 약 100px 이동했고,
패널 전체가 화면 안에 들어오는 것을 확인했습니다. 계좌정보 입력·조회 제출은 하지 않았습니다.
이 확인은 연결 브라우저의 실제 UI 동작이며 Python 라이브러리의 Selenium 전체 실행 검증은 아닙니다.

업데이트한 뒤 같은 전용 프로필로 다시 검사할 수 있습니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python -m simple_bank_korea.ibk diagnose-keypad \
  --profile-dir ~/.local/share/ibk-query/chrome \
  --field birthday \
  --save-image ibk-birthday-keypad-a9.png
```

화면 경계를 통과한 뒤 인식에 실패하면 `keypad_diagnostic`와 저장된 패널 PNG로 별도 분석합니다.
`keypad_recognized`가 나와도 비밀번호 입력 이후의 전환·실계좌 조회 성공까지 확인된 것은 아닙니다.

#### 입력 정보와 검증 범위

일반 조회는 키패드 영역의 이미지와 숫자 배치를 메모리에서 사용하며 자동으로 파일을 만들지 않습니다.
인증 없는 `diagnose_keypad()`에서 이미지 저장을 명시하면 빈 입력 상태의 키패드 PNG를 저장합니다.
`0.5.0a11`부터 실제 조회의 판독 실패 예외에서 `save_keypad_image()`를 호출하면 해당 실패 패널의
원본 PNG도 저장할 수 있습니다. 이 경로는 실제 조회 중이므로 앞선 입력란에는 값이 있을 수 있지만,
이미지 범위는 해당 키패드 요소 영역으로 한정합니다. 전체 페이지나 입력값을 별도로 수집하지 않습니다.
전체 페이지나 입력값을 캡처해 저장하지 않으며 이미지·숫자 배치·클릭한 숫자를 오류 진단에 넣지 않습니다.
표시 길이는 브라우저 안에서 계산하고, 암호화된 내부값이나 숨겨진 숫자 매핑을 읽어 입력하지 않습니다.
키패드와 입력란의 `readonly`·`disabled` 속성을 해제하거나 은행 보안 함수를 직접 호출하지 않습니다.

이 옵션은 실험적입니다. 연결 브라우저에서 더미 입력과 조회 폼의 형식 검사 반응을 확인했지만,
**라이브러리의 실제 Selenium 전체 입력·은행 인증·결과 수집 성공은 아직 검증하지 않았습니다.**
headless 호환성도 추가 확인이 필요합니다.

## 실패 처리

```python
from simple_bank_korea.ibk import (
    AuthenticationError, BrowserPermissionRequired, QueryUnconfirmed,
    SecurityProgramRequired, IBKError,
)

try:
    snapshot = client.get_snapshot(account, birthday, password, days=7)
except (AuthenticationError, QueryUnconfirmed):
    # 예약 실행 앱이라면 중지 상태를 영속 저장하고 다음 예약도 건너뜁니다.
    # 은행에서 직접 원인을 확인한 후에만 client.resume_auth()로 재개합니다.
    raise
except BrowserPermissionRequired as error:
    # 인증정보 입력 전 중단입니다. 같은 전용 프로필을 GUI에서 준비한 뒤 재진단합니다.
    print(error.browser_permissions)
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
| `BrowserPermissionRequired` | 입력 전 `loopback-network` 권한을 확인하지 못함. `code="browser_permission_required"`, 종료 코드 `19`, `stage="probe"` |
| `AuthenticationError` | 식별 가능한 인증 오류 |
| `QueryUnconfirmed` | 최초 제출 후 정상 결과임을 판단하지 못함 |
| `AuthenticationPaused` | 동일 client가 이전 오류로 중지됨 |
| `IncompleteResult` | 총건수·페이지·계좌·기간 확인 실패 또는 일부 결과 |
| `ParseError` | 지원하지 않는 표, 부정확한 행, 날짜·금액 오류 |
| `BankUnavailable` | 브라우저 시작, 통신 또는 은행 페이지 접근 문제 |
| `BrowserInteractionError` | 브라우저 작업, 입력 상태 확인 또는 가상 키패드 인식·클릭 검증 실패. `BankUnavailable`의 하위 타입이며 `code="browser_interaction_failed"` |
| `BankNotice` | 지원 환경·점검·기타 은행 안내창. `BankUnavailable`의 하위 타입 |
| `RunAlreadyActive` | 동일 client의 겹치는 작업 |

`error.diagnostic()`으로 예외의 `status`, `message`와 제공된 `stage`, `alert`, `browser_permissions`,
`webdriver_error`, `field_state`, `submission_attempted` 정보를
사전 형태로 받을 수 있습니다. 일반 조회의 안내문 정보에는 종류와 식별값을 포함하며
원문은 포함하지 않습니다. `BankNotice`는 기존 `except BankUnavailable`에서도 잡힙니다.

`BrowserPermissionRequired`의 `browser_permissions`로 어떤 상태 때문에 중단됐는지
확인할 수 있습니다. 이 예외는 인증 제출 전의 환경 점검 실패이며 client의 인증 중지 상태를
새로 설정하지 않습니다. 프로필 준비와 진단도 이전 인증 오류 중지 상태를 해제하지 않습니다.

한 호출에서 최초 인증 제출은 한 번입니다. `AuthenticationError` 또는 `QueryUnconfirmed`를
받은 client는 메모리에서 중지되고, 이후 조회는 브라우저를 시작하기 전에 거부합니다.
`resume_auth()`는 중지 상태를 해제하며 은행에 접속하지 않습니다.

**중지 상태는 프로세스·인스턴스 사이에 자동 보존되지 않습니다.** 편의 함수는 매번 새 client를
생성합니다. 하루 1~2회 cron/systemd로 실행한다면 호출 앱에서 중지 상태를 저장해야 합니다.
같은 비밀번호를 자동으로 반복 제출하는 재시도 루프는 넣지 마세요.

### 제출 이후 원인 확인

`QueryUnconfirmed`는 조회 버튼 클릭을 시도한 뒤 첫 정상 결과를 확인하지 못한 상태입니다.
클릭 중 통신 실패도 이 예외가 될 수 있으므로, 은행이 요청을 받았거나 인증을 승인했다고
해석하면 안 됩니다. `0.5.0a12`까지는 원래 파싱·계좌·기간 오류를 공통 문구로 가렸습니다.
`0.5.0a13`부터 `error.diagnostic()`의 `cause`에 원래 오류의 고정된 분류와 단계를 남깁니다.
일반 traceback에도 원인과 단계를 붙입니다. 원문 WebDriver 메시지나 페이지 내용은 출력하지 않습니다.

| `cause.stage` | 확인 중이던 작업 |
| --- | --- |
| `submission.click` | 조회 버튼 클릭 |
| `result.read` | 은행 위치·안내창 확인 또는 결과 DOM 읽기 |
| `result.parse` | 거래 표·금액·날짜·건수 해석 |
| `result.context` | 결과 계좌번호와 조회기간 대조 |
| `result.completion` | 로딩·서버 종료·행 순번·전체 수집 완료 대조 |
| `pagination.realgrid.click` | 접근성 표의 내부 페이지 버튼 클릭 |
| `pagination.realgrid.read` | 내부 페이지 이동 후 화면 확인 |
| `result.wait` | 정상 결과 또는 다음 페이지로 바뀌기를 기다리다 시간 초과 |

예를 들어 `unsupported_result`는 지원하는 거래 표를 찾지 못한 경우이고,
`account_missing`, `account_mismatch`, `period_mismatch`는 각각 결과 계좌번호 미확인,
계좌번호 불일치, 조회기간 불일치입니다. `cause.message`는 라이브러리 안의 고정 문구이며
은행의 오류 문구를 그대로 복사한 값이 아닙니다.

결과 DOM을 읽은 뒤 파싱·대조에서 실패했다면, 그 실패에 사용한 HTML과 같은 순간의
`result_view`도 남습니다. 새 페이지를 열거나 화면을 다시 캡처하지 않습니다.
이 필드는 다음 boolean과 0~100000 사이의 개수만 포함합니다.

| 필드 | 의미 |
| --- | --- |
| `result_visible`, `grid_visible` | 알려진 결과 영역과 grid 영역의 표시 여부 |
| `empty_visible`, `notice_visible` | 알려진 빈 결과 영역·은행 안내 영역의 표시 여부 |
| `table_count`, `canvas_count` | 표시된 표·canvas 요소 개수 |
| `canvas_table_count`, `canvas_row_count` | 표시된 canvas 내부 fallback 표 개수·tbody 행 수 |
| `canvas_next_present`, `canvas_next_enabled` | fallback 표의 알려진 다음 페이지 버튼 존재·활성 여부 |
| `query_ready`, `continuation_ready` | 조회·서버 다음 조회 컨트롤이 로딩 완료 상태인지 여부 |
| `server_has_more`, `server_page` | 이름이 고정된 비인증용 페이지 상태에서 확인한 추가 조회 여부·서버 페이지 번호 |

이 구조 정보는 인증 성공, 정상 0건 또는 전체 거래 건수의 증거가 아닙니다.
예를 들어 canvas 내부 행 수는 그 순간 DOM에 있는 행 수일 뿐 전체 거래 수가 아닙니다.
알려진 영역이 없거나 새 구조로 바뀐 경우에는 `false`일 수 있습니다.
클릭·DOM 읽기 실패처럼 결과 구조를 확보하지 못한 경우 `result_view`를 생략합니다.
서버 상태 필드는 같은 조회 form의 `W_SRVR_DATA_DLPR_EN`이 정확히 Y/N이고
`pageIndex`가 1~100000의 정수인 경우에만 포함합니다. 계좌번호·비밀번호·생년월일이나
서버의 연속 조회 토큰을 읽거나 출력하는 기능은 아닙니다.

은행 안내와 조회 조건을 확인한 뒤 한 번의 수동 확인 실행이 필요할 때, 기존 프로젝트에서
다음 명령으로 설치 버전과 JSON을 출력할 수 있습니다. `main.py` 자체를 한 번 실행하므로
정상적으로 진행되면 원래 조회도 수행합니다. 이 명령에 자동 재시도는 없습니다.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python - <<'PY'
import json
import runpy
from importlib.metadata import version
from simple_bank_korea.ibk import IBKError

library_version = version("korean-bank-tx-crawler")
print("library_version=" + library_version)
try:
    runpy.run_path("main.py", run_name="__main__")
except IBKError as error:
    print(json.dumps({**error.diagnostic(), "library_version": library_version},
                     ensure_ascii=False, indent=2))
    raise SystemExit(error.exit_code)
PY
```

키패드 입력 이후의 실패이므로 `diagnose-keypad`를 다시 실행해도 이 결과 화면을 확인할 수 없습니다.
진단을 공유할 때 전체 HTML, 계좌번호, 비밀번호, 생년월일이나 거래내역을 보낼 필요는 없습니다.

## 완결성 판정

수집한 결과의 계좌번호와 조회기간을 요청값과 대조합니다. 입력 폼에 남은 값을 결과의
계좌·기간 증거로 사용하지 않습니다. 일반 HTML 표에서는 총건수와 누적 행 수가 맞아야 하고,
RealGrid에서는 아래의 처음부터 끝까지 연속된 행과 서버 종료 조건을 확인해야
`complete=True`를 반환합니다. 0건은 지원하는 정상 결과 안의 명시적 빈 내역 표시가 필요합니다.

반환 전에 개별 행의 KST 날짜가 기간 안인지, 관찰시각보다 미래가 아닌지,
원화 정수·시간 정밀도가 맞는지 검사합니다. 이 검증은 SQLite 없이 실행됩니다.
페이지를 읽는 도중 은행 원장이 변경되는 상황까지 원자적 스냅샷으로 보장하는 기능은 아닙니다.

보수적으로 중단하는 사례:

- 계좌번호가 마스킹되어 정확히 대조할 수 없음.
- 전체 건수나 검증된 처음·끝 경계로 수집 완료를 확인할 수 없음.
- 다음 페이지 이동을 확인할 수 없음. 일반 HTML 표의 연속 두 페이지 내용이 완전히 같은 경우도 포함.
- 그룹 헤더 또는 해석할 수 없는 표.
- 지원하지 않는 보안 입력기·가상 키패드 화면이나 확인된 접근성 표가 없는 canvas 결과.

### RealGrid 결과 수집

후속 사용자 a13 진단에서 결과·grid가 표시되고 canvas 내부 표 1개, tbody 11행,
활성화된 내부 다음 버튼이 확인됐습니다. 기존 추출기는 layout box가 없는 canvas 자식을
제거해 파서에 표를 전달하지 못했습니다. a14는 표시된 `#result_area #grid_area`의 단일
canvas 안에서 알려진 이전·다음 버튼을 가진 접근성 표만 보존합니다. 다른 숨겨진 표와
인증 입력 필드는 추출하지 않습니다.

공개 RealGridJS는 기본 10개 데이터 행 뒤에 합계 행을 **tbody**에 넣습니다. 숫자 ID가 없는
행은 `합계 행`, `소계금액`, 알려진 합계 열과 정확한 열 정렬이 일치할 때만 제외합니다.
11행이라는 진단 자체를 거래 11건이나 총 거래 건수로 사용하지 않습니다.

수집 완료에는 다음 조건이 모두 필요합니다.

1. 결과 계좌와 조회기간이 요청과 일치하고, 조회 컨트롤이 로딩 완료 상태입니다.
2. 서버 페이지가 1이고 추가 데이터 플래그가 N입니다. 값이 없거나 잘못된 타입이면 중단합니다.
3. 첫 거래 행 ID가 0이고 이전 버튼이 비활성입니다.
4. 각 페이지 안과 페이지 사이의 행 ID가 누락·중복·역행 없이 연속됩니다.
5. 내부 다음 버튼이 비활성인 마지막 데이터 페이지 또는 확인된 빈 종료 페이지에 도달합니다.
6. 수집 중 계좌·기간·현재잔액·표시된 총건수가 변하지 않고, 총건수가 있다면 누적 거래 수와 일치합니다.

공식 renderer는 정확히 10, 20, 30건인 경우 마지막 데이터 페이지에서도 다음 버튼을
활성화합니다. 한 번 더 이동해 나타나는 빈 페이지는 전체 0건으로 처리하지 않습니다.
거래 내용이 같은 페이지도 행 ID가 진행하면 각각의 거래를 보존하며, 거래 내용으로 중복 제거하지 않습니다.
명시적 총건수가 없는 경우에도 위의 전체 순번·로컬 종료·서버 종료를 확인한 뒤에만
수집 수를 `expected_count`로 확정합니다.

페이지 이동은 알려진 표의 DOM 버튼에 한 번의 click 이벤트를 보내는 방식입니다.
공개 widget의 버튼에 `type="button"`이 없어, 이 클릭에 한해서 기본 form 제출을 취소하고
정상 grid 클릭 핸들러는 그대로 실행합니다. 은행의 인증·보안 함수를 변경하거나 grid 내부
provider 배열에 접근하지 않습니다. 이동을 확인하지 못하면 재클릭하지 않고 중단합니다.

**서버 `더보기`는 별도이며 a14에서 자동 수행하지 않습니다.** 추가 플래그 Y 또는 외부 다음
제어가 남으면 `cause.reason="server_more_remaining"`으로 중단합니다. 서버 응답의 누적·교체
동작을 확인하지 못한 상태에서, 현재 브라우저에 로드된 일부 거래를 전체 내역으로 반환하지 않습니다.

이 구현의 파서·수집기에는 합성 HTML 회귀를, 실제 DOM 코드에는 합성 `data:` 페이지를 쓰는
Chrome CI 테스트를 추가했습니다. 실제 계좌 인증·조회 성공과 이 검증 범위는 구분합니다.

## 지금까지 확인한 범위

2026-11-28 일반 연결 브라우저에서 다음을 확인했습니다.

1. 앞선 공식 개인뱅킹 메뉴 진입은 보안프로그램 설치 안내로 전환됐습니다.
2. 이후 개인 빠른조회 URL 직접 재진입에서는 조회 폼이 유지됐습니다. 차이 원인은 미확인입니다.
3. `in_cus_acn`, `acnt_pwd`, `rnno`와 시작·종료일 여섯 선택란을 현재 DOM에서 확인했습니다.
4. 실제 인증정보 없이 날짜 선택 UI를 조작했습니다.

**실계좌 인증, 현재 성공 화면 파싱, Selenium 실조회, headless·예약 수집 성공은 아직 검증하지 않았습니다.**
일반 브라우저에서 입력 폼을 확인한 결과와 별도 WebDriver 실행을 구분합니다.
사용자가 제공한 Chrome 157 GUI에서는 기기 내 앱·서비스 접근 권한창과
`form_visible`, `readonly_fields=[]` 진단 결과를 확인했습니다. 이는 Agent 실통신이나
실계좌 조회 성공의 증거가 아닙니다. 영구 프로필과 권한 상태 확인도 그 성공을 보장하지 않습니다.
이후 사용자 환경에서 계좌번호 입력까지 진행한 뒤 일반 브라우저 오류가 발생한 보고를 받았습니다.
사용자의 후속 진단에서 `input.password.inspect_after_focus`, `enabled=False`, `readonly=True`,
`submission_attempted=False`를 확인했습니다. 비밀번호 입력란을 클릭한 뒤 직접 키보드 입력이
불가능해졌고, 라이브러리는 조회 버튼 클릭 전에 중단한 상태입니다.

같은 날 인증정보를 넣지 않은 공개 조회 화면에서 비밀번호·생년월일 숫자판의 서로 다른 배치를
확인했습니다. 한 숫자를 정상 포인터로 클릭했을 때 마스킹 기호 한 개가 표시됐고,
화면의 제목을 클릭했을 때 키패드가 닫히고 입력란이 다시 활성화되는 것을 확인했습니다.

후속 연결 브라우저 테스트에서는 더미 계좌번호 `12345689`를 일반 입력하고, 비밀번호 `1111`을
숫자판으로 네 번 클릭해 마스킹 문자 4개와 자동 닫힘을 확인했습니다. 생년월일 `123456`도 숫자판에서
여섯 번 클릭해 마스킹 문자 6개를 확인하고 제목 클릭으로 닫았습니다. 조회 버튼을 정확히 한 번
클릭한 뒤 은행 페이지에 `계좌번호는 10자리 또는 11자리 또는 14자리로 구성됩니다.`라는 안내가 표시됐습니다.
이는 조회 폼의 길이 검사 반응이며 인증 승인이나 거래내역 수집 결과가 아닙니다.

이 더미 값은 라이브러리 공개 API의 계좌번호 10~20자리·유효한 생년월일 검사도 통과하지 않습니다.
따라서 위 결과는 **연결 브라우저 UI 테스트**이며 라이브러리를 통한 전체 조회 성공으로 취급하지 않습니다.
별도 Chrome for Testing 158과 대응 드라이버로 시도한 Selenium 검증은 실행환경에서
`socket()`이 `Operation not permitted`로 실패해 브라우저 시작 전에 중단됐고, 은행 요청도 수행하지 못했습니다.

거래내역·인증정보 테스트 자료는 합성 데이터이며, 키패드 인식에는 계좌정보가 없는 공개 화면
자료를 사용합니다. 실제 계좌자료를 저장소에 넣지 않았습니다.

## 개발·검증

```bash
python -m pip install -e . build
python -m unittest discover -s tests_offline -v
python -m pip check
python -m build
```

설치된 Chrome과 ChromeDriver로 합성 DOM 회귀를 실행하려면 다음을 사용합니다.
이 테스트는 `data:` 페이지에서 production 표 추출과 내부 페이지 버튼 코드를 실행하며
은행에 접속하지 않습니다. 브라우저가 없으면 opt-in 실행은 실패하고, 일반 오프라인 수집은 건너뜁니다.

```bash
IBK_RUN_DOM_TESTS=1 python -m unittest tests_offline.test_ibk_realgrid_dom -v
```

실은행에 접속하는 루트의 과거 테스트 파일은 실행하지 않습니다. 기본 pytest 수집도
`tests_offline`으로 한정되어 있습니다. 기존 은행 호출 분기는 모의 함수로 검사하며,
이번 변경이 기존 은행 실조회까지 다시 검증했다는 의미는 아닙니다.

## 출처

- [IBK 공개 grid 초기화](https://mybank.ibk.co.kr/uib/js/realgrid_common.js?2017021016),
  [RealGridJS 구현](https://mybank.ibk.co.kr/IBK/uib/sw/realgrid/RealGridJs/scripts/realgridjs.1.1.23.min.js?2017041900): 접근성 표와 내부 페이지 구조 확인
- [기반 프로젝트의 공통 API](https://github.com/promet99/korean_bank_tx_crawler/blob/c77a1f7c1980be4a8867deb0fa63bdac3bb6905a/simple_bank_korea/__init__.py)
- [과거 IBK Selenium 예제](https://github.com/Alghost/maso-ibk-bank/blob/3d811251871b9828005d6d7f5180f697ba22f935/maso.py): 입력 이름과 경로 조사 단서, 구형 파서는 재사용하지 않음
- [IBK 개인 빠른조회](https://mybank.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp)
- [IBK 보안프로그램 안내](https://mybank.ibk.co.kr/uib/jsp/common/install_vp.jsp)
- [IBK IPinside 설치 안내](https://mybank.ibk.co.kr/uib/jsp/guest/gud/CGUD204005_i_01.jsp)
- [IBK 키보드보안 안내](https://mybank.ibk.co.kr/uib/jsp/guest/gud/CGUD204004_i.jsp)
- [IBK 공통 키보드 초기화](https://mybank.ibk.co.kr/uib/js/common_cert.js?20260827)
- [IBK TransKey 입력기](https://mybank.ibk.co.kr/IBK/uib/sw/raon/Transkey/transkey.js?191107)
- [Chrome 사이트 권한 설정](https://support.google.com/chrome/answer/114662?hl=ko)
- [Chrome 로컬·루프백 네트워크 권한](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access)
- [Chromium 권한 이름 정의](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/third_party/blink/renderer/modules/permissions/permission_descriptor.idl)
- [Chromium 권한창 문구](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/components/permissions_strings.grdp)
- [ChromeDriver 프로필 재사용](https://developer.chrome.com/docs/chromedriver/capabilities)
- [Chrome headless](https://developer.chrome.com/docs/automation-and-testing/headless)
- [Selenium Chrome](https://www.selenium.dev/documentation/webdriver/browsers/chrome/)
- [Selenium 입력 동작](https://www.selenium.dev/documentation/webdriver/elements/interactions/)
- [Selenium 오류 안내](https://www.selenium.dev/documentation/webdriver/troubleshooting/errors/)
- [Python zoneinfo](https://docs.python.org/3/library/zoneinfo.html)

원본 MIT 저작권과 LICENSE는 유지했습니다. 유료 중개 API나 별도 서버는 사용하지 않으며,
실행 PC의 전기·인터넷 비용과 화면 변경 유지보수는 별도로 고려해야 합니다.
