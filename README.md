# Korean Bank Tx Crawler [![PyPI version](https://badge.fury.io/py/korean-bank-tx-crawler.svg)](https://badge.fury.io/py/korean-bank-tx-crawler)

한국 은행의 `빠른조회` 페이지를 자동으로 열어서
거래내역을 가져오는 파이썬 라이브러리입니다.

원본 프로젝트: [beomi/simple_bank_korea](https://github.com/beomi/simple_bank_korea)

이 저장소는 [promet99/korean_bank_tx_crawler](https://github.com/promet99/korean_bank_tx_crawler)를
포크하여 **기업은행 개인계좌 조회를 실험적으로 추가한 버전**입니다.
IBK의 실제 계좌 인증·수집과 headless 무인 수집 성공은 아직 검증하지 않았습니다.
연결 브라우저에서 가상 키패드의 더미 입력과 조회 폼의 형식 검사 반응을 확인했고, 라이브러리 코드는 오프라인 테스트로 검증했습니다.

## 지원 은행

- `kb` : KB국민은행
- `hana` : 하나은행
- `woori` : 우리은행
- `ibk` : IBK기업은행 개인 원화계좌 — 실험적 지원, 실계좌 수집 미검증

## 설치

```bash
python -m pip install --upgrade "git+https://github.com/kimssammwu/korean_bank_tx_crawler.git@feat/ibk-library"
```

현재 개발 버전은 `0.5.0a14`이며 Python 3.10 이상이 필요합니다.
이 포크의 IBK 기능은 기존 PyPI 배포본에 포함되지 않습니다.
개발 시에는 저장소를 clone한 뒤 `python -m pip install -e .`로 설치합니다.

uv 프로젝트에서 이 Git 소스를 의존성으로 등록하거나 갱신하려면:

```bash
uv add --upgrade-package korean-bank-tx-crawler "git+https://github.com/kimssammwu/korean_bank_tx_crawler.git@feat/ibk-library"
```

이 Git 소스가 이미 프로젝트 의존성에 등록되어 있다면:

```bash
uv sync --upgrade-package korean-bank-tx-crawler
```

`uv pip install`로만 설치한 경우에는 먼저 `uv add`로 의존성에 등록하세요.

## 필요한 것

1. 계좌가 해당 은행의 `빠른조회` 서비스에 등록되어 있어야 합니다.
2. PC에 `Chrome` 또는 `Brave Browser`가 설치되어 있어야 합니다.
3. 계좌번호, 생년월일 6자리, 계좌 비밀번호 4자리가 필요합니다.

## 바로 사용하기

```python
from simple_bank_korea import get_transactions

transactions = get_transactions(
    bank_name='hana',
    bank_num='12345678901234',
    birthday='900101',
    password='1234',
    days=30,
    headless=True,
)

for tx in transactions:
    print(tx['date'], tx['amount'], tx['transaction_by'], tx['balance'])
```

## 인자 설명

- `bank_name`
  - `kb`, `kookmin`, `국민`, `국민은행`
  - `hana`, `hanabank`, `하나`, `하나은행`
  - `woori`, `wooribank`, `우리`, `우리은행`
  - `ibk`, `기업`, `기업은행`, `IBK기업은행`
- `bank_num`: 계좌번호 문자열
- `birthday`: 생년월일 6자리 문자열. 예: `900101`
- `password`: 계좌 비밀번호 4자리 문자열
- `days`: 최근 몇 일 거래내역을 가져올지. 기본값 `30`
- `headless`: 브라우저 화면 없이 실행할지 여부. 하나·우리은행 기본값 `True`, IBK 기본값 `False`

## 기업은행 사용하기

### 1. 전용 Chrome 프로필 준비

처음에는 실제 터미널에서 다음 명령을 실행합니다. Chrome 창이 열려 있는 동안
IBK의 **이 기기의 다른 앱 및 서비스에 액세스** 권한을 직접 허용하고,
터미널로 돌아와 Enter를 누릅니다. 이 명령은 계좌정보를 입력하거나 권한을 자동 승인하지 않습니다.

```bash
uv run python -m simple_bank_korea.ibk prepare-profile --profile-dir ~/.local/share/ibk-query/chrome
```

Enter를 누르면 빠른조회 화면에 한 번 다시 진입해 진단한 뒤 브라우저를 종료합니다.
명령이 끝났다는 사실만으로 권한 허용이 확인되지는 않으므로 다음 진단 결과를 확인합니다.
보안프로그램 설치 안내가 나오면 같은 PC에서
[IBK 공식 설치 안내](https://mybank.ibk.co.kr/uib/jsp/common/install_vp.jsp)를 먼저 확인합니다.
GUI를 표시할 수 있는 환경이 필요하며, `prepare-profile`은 headless 준비를 지원하지 않습니다.

### 2. 같은 프로필로 인증 없이 진단

```python
import json
from pathlib import Path
from simple_bank_korea.ibk import diagnose

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
result = diagnose(headless=True, profile_dir=profile_dir)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

`browser_permissions["loopback-network"]`가 `granted`인지 확인합니다.
`local-network`는 다른 기기로의 접근 권한이며, 함께 허용할 필요는 없습니다.
`profile_mode="persistent"`는 지정한 프로필을 사용했다는 뜻입니다.
**`form_visible`, 빈 `readonly_fields`, 권한 `granted`만으로 Agent 통신이나 실계좌 조회 성공을
확인한 것은 아닙니다.** 진단은 계좌정보를 입력·제출하지 않습니다.

기본 `profile_dir=None`은 호출마다 새 임시 프로필을 만듭니다. 이 경우 앞서 허용한 권한을
다음 실행에서 재사용할 수 없으므로 **준비·진단·실제 조회에 같은 `profile_dir`를 전달**하세요.
한 프로필을 사용하는 Chrome을 동시에 여러 개 실행하지 마세요.

### 3. 같은 프로필로 거래 조회

계좌번호·생년월일·비밀번호는 문자열로 전달합니다. 앞자리 0을 잃은 정수 값을 추측해서
은행에 제출하지 않도록 IBK는 정수 인증정보를 거부합니다.

```python
import os
from pathlib import Path
from simple_bank_korea import get_transactions

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
transactions = get_transactions(
    bank_name="ibk",
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
    headless=False,
    profile_dir=profile_dir,
    virtual_keypad=True,
)
```

위 예제는 환경변수에 이미 준비한 값을 읽으며 인증정보를 코드에 적지 않습니다.
수집기는 인증정보 입력 전에 `loopback-network` 권한을 다시 확인합니다.
`prompt`, `denied`, `unsupported`, `unknown`이면 `BrowserPermissionRequired`로 중단합니다.
권한을 조회할 수 있는 최신 Chrome/Chromium이 필요하며, 권한 자동 부여나 보안 기능 해제는 하지 않습니다.

`virtual_keypad=True`는 `0.5.0a6`부터 제공하는 **실험적 가상 키패드 입력**을 선택합니다.
비밀번호·생년월일 입력란을 클릭한 뒤 보안 숫자판이 열리면, 표시된 이미지의 숫자를 인식해
정상 마우스 클릭으로 입력합니다. 직접 키보드 입력이 가능한 필드는 기존 방식을 사용합니다.
기본값은 `False`이며 계좌번호 입력 방식은 바뀌지 않습니다.
처음에는 위 예제처럼 화면을 표시해 진행 위치를 확인하세요. headless 수집 성공은 아직 미검증입니다.

기존 라이브러리와 같은 `list[dict]`를 최신 거래순으로 반환합니다.
IBK의 `date`는 호환성을 위해 시간대 표시가 없는 한국시간이며,
`time_precision`으로 날짜·분·초 중 원문이 제공한 정밀도를 구분합니다.
알 수 없는 잔액은 `None`이고, 내용이 같은 거래도 모두 보존합니다.

현재 잔액과 시간대가 포함된 거래시각이 필요하면 `get_snapshot()`을 사용합니다.

```python
import os
from pathlib import Path
from simple_bank_korea.ibk import IBKClient

profile_dir = Path("~/.local/share/ibk-query/chrome").expanduser()
client = IBKClient(headless=False, profile_dir=profile_dir, virtual_keypad=True)
snapshot = client.get_snapshot(
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
)
print(snapshot.current_balance)  # 거래행의 마지막 잔액과 별도로 관찰
print(snapshot.observed_at)      # 시간대 정보 포함
```

이 라이브러리는 인증정보·거래내역을 파일에 저장하거나 예약 실행을 등록하지 않습니다.
지정한 Chrome 프로필에는 사이트 권한·쿠키 등 브라우저 데이터가 남습니다.
`IBKClient`는 인증 오류나 최초 제출 후 응답 미확인 시 **동일 인스턴스의 다음 조회를 중지**합니다.
새 인스턴스나 새 프로세스에는 상태가 이어지지 않으므로, 예약 작업에서는 호출 앱이 중지 상태를
보존해야 합니다. 단순 함수 `get_transactions()`는 호출마다 새 인스턴스를 만듭니다.

안내문 원문이 필요하면 같은 프로필에서 인증 없는 진단을 실행합니다.

```python
result = diagnose(headless=True, profile_dir=profile_dir, include_alert_text=True)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

진단 결과에는 `status`, `stage`, `scope="entry_page_only"`, `credentials_submitted=False`가
포함됩니다. 안내창이 있으면 `alert.kind`와 문구 비교용 `alert.id`도 제공합니다.
기본값은 안내문 원문을 숨기며, `include_alert_text=True`를 명시할 때만 원문을 포함합니다.

`include_alert_text=True`는 **개인정보 마스킹이 아닙니다**. 일부 제어문자를 제거하고
2,000자로 제한할 뿐이므로 출력 내용을 공유하기 전에 직접 확인하세요.
오류가 발생했던 `headless` 값으로 먼저 진단하며, `BankUnavailable`만으로
headless가 원인이라고 단정할 수 없습니다.

필수 보안프로그램, 읽기 전용 보안 입력기, 미지원 결과 구조는 추가 환경 확인이 필요합니다.
진단은 같은 `IBKClient`의 인증 오류 중지 상태를 해제하지 않습니다.

### 입력 도중 실패하는 경우

계좌번호가 입력된 뒤 `브라우저 실행 또는 통신에 실패했습니다`로 끝났다면,
`0.5.0a4`까지의 예외 처리가 입력 도중의 Selenium 오류를 같은 문구로 바꿨을 수 있습니다.
`0.5.0a5`부터 입력란을 클릭한 뒤 다시 찾아 상태를 확인하고, 오류의 단계·Selenium 예외 종류·
입력란의 표시/활성/읽기 전용 상태를 `error.diagnostic()`으로 구분합니다.

기존 `main.py`를 고치지 않고 해당 실행의 오류 정보를 확인하려면 프로젝트 디렉터리에서:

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

이 명령은 **`main.py`의 실제 조회를 실행**하며, 인증 없는 `diagnose()`와 다릅니다.
`main.py`에 지정한 전용 프로필과 `headless` 설정을 그대로 사용합니다.
오류가 없으면 기존 `main.py`의 동작과 출력이 이어집니다.

`stage="input.password.clear"`라면 비밀번호 입력란을 비우는 단계에서 실패했다는 뜻입니다.
`submission_attempted=False`는 라이브러리가 조회 버튼 클릭을 시도하기 전이라는 뜻이며,
계좌정보를 입력란에 전혀 넣지 않았다는 뜻은 아닙니다.
IBK 공개 키보드 스크립트에는 포커스 시 입력란을 비활성·읽기 전용으로 바꾸는 분기가 있어,
앞선 `readonly_fields=[]`만으로 이후 입력 가능 여부를 확정할 수 없습니다.
오류의 원인과 확인 방법은 [입력 단계 오류 진단](docs/ibk.md#입력-단계-오류-진단)에 설명합니다.

사용자 환경에서 `input.password.inspect_after_focus`, `enabled=False`, `readonly=True`가
확인됐습니다. 이 경우에는 기존 `main.py`의 `get_transactions()` 호출에
`virtual_keypad=True`를 추가하고, 준비한 `profile_dir`와 `headless=False`를 유지해 실행할 수 있습니다.

가상 키패드는 확인된 249×193 CSS px 숫자판 형태를 대상으로 합니다.
숫자 0~9를 각각 구분하지 못하거나, 입력 후 표시 길이가 예상과 다르거나, 입력 중 키패드의
배치·위치·이미지 참조 변경을 감지하면 조회 버튼을 누르기 전에 중단합니다. 제출 직전에도
두 입력란의 표시·활성 상태, 키패드 닫힘, 비밀번호 4자리·생년월일 6자리의 표시 길이를
재확인합니다. 이 검증에 실패하면 `submission.verify_inputs` 단계로 중단합니다.
`0.5.0a7`은 새 공개 캡처에서 확인한 로고 가장자리 색상 오인식을 수정하고,
1~3배 사이의 비정수 이미지 배율도 정규화합니다. 인식 실패 시 `keypad_diagnostic`에
고정된 `reason`, `image_size`, `image_format`을 제공해 크기·형식·문자 판독 실패를 구분합니다.
이 로고 수정 당시에는 사용자의 원본 캡처를 확인하지 못했으므로 같은 원인이라고 단정하지 않습니다.
일반 조회는 키패드 영역만 메모리에서 분석하며 이미지·숫자 배치·입력값을 JSON 진단에 넣거나 자동 저장하지 않습니다.
`0.5.0a11`부터 실패 예외의 `save_keypad_image()`를 명시적으로 호출하면 해당 실패에 사용된 패널 PNG를 저장할 수 있습니다. 자세한 범위는
[가상 키패드 입력](docs/ibk.md#가상-키패드-입력)에 설명합니다.

### 키패드 인식이 계속 실패하는 경우

`0.5.0a12`는 숫자 모양 판정 전에 적용하던 고정 최소 픽셀 수를 수정합니다. 사용자의
`0.5.0a11` 진단에서는 셀의 크기·위치가 허용 범위인데도 어두운 픽셀이 24개라서 최소 25개
검사에서 거부됐습니다. 하한은 기존 기준 모양과 오차 한도에서 계산하며 현재 값은 19개입니다.
이 수를 넘더라도 기존 모양 오차·후보 구분·전체 숫자 배치 검사를 모두 통과해야 합니다.
이후 전달받은 실제 실패 PNG의 SHA256이 기존 진단과 일치함을 확인했습니다.
기존 a11에서 같은 거부를 재현했고, a12에서 해당 파일의 숫자 10개를 모두 올바르게 인식했습니다.
거부됐던 셀은 숫자 `1`이며 그 작은 셀만 회귀 자료에 추가했습니다. 자세한 내용은
[숫자의 어두운 픽셀 수 부족](docs/ibk.md#숫자의-어두운-픽셀-수-부족)에 있습니다.

`0.5.0a11`은 인식 기준을 바꾸지 않고, 실패한 셀의 검사 항목·픽셀 수·모양 오차를
`keypad_diagnostic.cell`에 추가합니다. 실제 조회 중 발생한 `BrowserInteractionError`의
`save_keypad_image(path)`는 바로 그 판독에 사용한 원본 패널 PNG를 저장합니다.
새 브라우저를 열거나 다시 캡처하지 않으며 기존 `main.py`를 수정할 필요가 없습니다.
설치 버전·파일 해시와 함께 확인하는 실행 명령은
[실제 조회 실패 이미지 저장](docs/ibk.md#실제-조회-실패-이미지-저장)에 있습니다.
이 변경은 실제 실패 자료를 확보하기 위한 진단이며 사용자 환경의 판독 오류 해결을 의미하지 않습니다.

`0.5.0a10`은 실제로 전달받은 키패드 이미지에서 확인한 얇은 숫자 `1` 모양을 추가로 인식합니다.
첨부 PNG 자체는 371×288이며 이전 인식기에서도 통과했지만, 이를 249×193으로 BILINEAR·NEAREST
축소하면 `1`의 획 차이로 `cell_shape_unrecognized`가 재현됐습니다. 숫자별 승인 기준과 후보 간
구분 기준은 유지합니다. 사용자 오류에 기록된 249×193 PNG와 첨부 파일은 크기가 다르므로,
이 재현을 사용자 실행의 정확한 실패 원인이나 전체 조회 성공으로 취급하지 않습니다.

`0.5.0a8`은 일반 traceback에도 인식 실패 분류와 이미지 크기·형식을 표시합니다.
원본 이미지를 확인하려면 `main.py` 대신 다음 인증 없는 진단을 실행합니다.
`--profile-dir`는 기존 조회에 사용한 전용 프로필 경로로 맞추세요.

```bash
uv sync --upgrade-package korean-bank-tx-crawler
uv run python -m simple_bank_korea.ibk diagnose-keypad \
  --profile-dir ~/.local/share/ibk-query/chrome \
  --save-image ibk-keypad-a8.png
```

이 명령은 세 입력란이 모두 비었는지 확인한 뒤 비밀번호 입력란을 클릭해 키패드만 검사합니다.
숫자 입력이나 조회를 하지 않습니다. `--field birthday`로 생년월일 키패드를 선택할 수도 있습니다.
`--save-image`를 지정하면 유효한 키패드 PNG를 인식 실패 때도 저장하고, 이미 있는 파일은 덮어쓰지 않습니다.
전체 페이지나 계좌정보는 캡처하지 않으며 옵션을 생략하면 파일을 만들지 않습니다.

JSON의 `status="keypad_recognized"`는 키패드 이미지에서 숫자 10개를 구분했다는 뜻입니다.
실제 숫자 클릭·은행 인증·거래내역 수집 성공을 뜻하지 않습니다. 실패 시에는 JSON과,
`image_saved=true`일 때 생성된 원본 PNG로 실제 Selenium 캡처를 확인할 수 있습니다.
자세한 API와 결과 범위는 [인증 없는 키패드 진단](docs/ibk.md#인증-없는-키패드-진단)에 있습니다.

`숫자 키패드 전체가 화면 안에 표시되지 않았습니다.`는 이미지 판독 전 화면 배치 검사에서
중단된 것입니다. `0.5.0a9`는 기존 자동 스크롤 후에도 키패드가 일부 잘려 있으면,
실제로 보이는 키패드 위에서 부족한 거리만큼 휠을 움직이고 위치가 안정된 뒤 다시 확인합니다.
끝내 전체가 보이지 않으면 캡처·숫자 입력 전에 중단합니다. 생년월일 키패드는 다음처럼 진단합니다.

```bash
uv run python -m simple_bank_korea.ibk diagnose-keypad \
  --profile-dir ~/.local/share/ibk-query/chrome \
  --field birthday \
  --save-image ibk-birthday-keypad-a9.png
```

이 독립 진단은 비밀번호 입력 후 생년월일로 넘어가는 상태까지 재현하지 않습니다.
화면 배치가 해결돼도 별도의 이미지 판독 오류가 남을 수 있으므로 JSON과 원본 PNG로 구분합니다.

### 조회 제출 이후 `QueryUnconfirmed`가 발생하는 경우

이 예외는 조회 버튼 클릭을 시도했으나 정상 결과를 확인하지 못했다는 뜻입니다.
은행의 인증 승인이나 거래내역 수신 성공을 뜻하지 않습니다. `0.5.0a13`부터 원래 오류를
`cause.status`, `cause.reason`, `cause.message`, `cause.stage`에 보존하며, 일반 traceback에도
`[cause: unsupported_result; stage: result.parse]`처럼 고정된 분류를 표시합니다.
결과 화면을 읽었다면 같은 순간의 표·canvas·안내 영역 존재 여부와 개수만 `result_view`에
포함합니다. 계좌번호, 입력값, 거래 내용, 원문 HTML이나 전체 화면 이미지는 포함하지 않습니다.

기존 `main.py`를 한 번 실행하면서 JSON을 출력하는 명령과 각 분류의 의미는
[제출 이후 원인 확인](docs/ibk.md#제출-이후-원인-확인)에 있습니다.
동일 client의 인증 중지와 한 호출당 한 번의 제출은 유지합니다.

`0.5.0a14`는 사용자 진단으로 확인된 **canvas 내부 RealGrid 표**를 읽습니다.
표시된 결과 grid의 접근성 표만 보존하고, `tbody`의 합계 행을 거래에서 제외합니다.
숫자 행 번호가 0부터 연속되는지 확인하며 내부 다음 페이지를 끝까지 읽으므로,
내용이 같은 거래도 모두 유지하고 10건 단위의 마지막 빈 페이지를 전체 0건으로 오인하지 않습니다.
계좌·기간 대조와 로딩 완료, 서버의 추가 내역 없음 상태도 함께 확인합니다.

이 버전은 브라우저에 로드된 grid의 내부 페이지를 지원합니다. 은행 서버의 별도 `더보기`가
남아 있으면 `server_more_remaining`으로 중단합니다. 해당 응답의 누적·교체 동작을 확인하기
전에는 일부 거래를 전체 성공으로 반환하지 않습니다. 자세한 조건은
[RealGrid 결과 수집](docs/ibk.md#realgrid-결과-수집)에 있습니다.

상세 API·예외·검증 범위는 [기업은행 안내](docs/ibk.md)에 있습니다.
실행 예제는 [examples/ibk_query.py](examples/ibk_query.py)이며,
`--query`를 지정할 때만 인증정보를 입력받아 조회합니다. `--include-alert-text`는
인증 없는 진단 전용이며 `--query`와 함께 지정하면 브라우저 시작·인증정보 입력 전에 오류로 종료합니다.

## 반환값

리스트를 반환합니다.
각 원소는 아래 형태의 딕셔너리입니다.

```python
{
    'date': datetime.datetime(2026, 6, 10, 9, 30, 0),
    'amount': -10000,
    'balance': 250000,
    'transaction_by': '카카오페이'
}
```

- `amount`
  - 입금: 양수
  - 출금: 음수

## 개발 환경 설정

저장소를 clone한 후, `.env`나 디버그용 HTML이 실수로 커밋되는 것을 막는
pre-commit 훅을 한 번 설치하세요.

```bash
./scripts/install-hooks.sh
```

## `.env`로 테스트하기

예시:

```env
HANA_ACCOUNT=12345678901234
HANA_BIRTHDAY=900101
HANA_PASSWORD=1234
```

실행:

```bash
./venv/bin/python run_usage_hana.py
```

## 오프라인 테스트

```bash
python -m pip install -e .
python -m unittest discover -s tests_offline -v
```

이 경로의 테스트는 합성 HTML, 모의 드라이버와 계좌정보가 없는 키패드 이미지 자료를 사용합니다.
실제 은행 요청과 인증정보가 필요하지 않습니다. GitHub Actions도 이 경로만 실행합니다.

루트의 기존 `test_hana_submit.py`, `test_woori_submit.py`, `test_woori_debug.py`, `tests.py`는
실은행에 접속하는 수동 점검 스크립트입니다. 오프라인 테스트에 포함하지 마세요.
`pytest.ini`는 기본 수집 경로를 `tests_offline`으로 제한합니다.

## 주의

- 이 라이브러리는 은행 웹페이지 구조가 바뀌면 바로 깨질 수 있습니다.
- 하나은행, 우리은행은 가상 키패드를 사용하므로 Selenium 브라우저 자동화에 의존합니다.
- 계좌가 `빠른조회` 대상이 아니면 은행에서 조회를 거절합니다.
- 민감한 정보는 로컬 환경에서만 다루세요.

## 변경 이력 (Changelog)

### `0.5.0a14` — RealGrid 결과 표와 내부 페이지 수집

- 표시된 결과 grid의 canvas 접근성 표를 보존해 `unsupported_result` 원인인 추출 누락 수정
- 확인된 tbody 합계 행 제외, 숫자 행 순번·이전/다음 버튼 구조 검증
- 첫 행부터 연속된 내부 페이지를 수집하고 정확히 10건 단위인 결과의 빈 종료 페이지 처리
- 페이지 내용이 같아도 순번으로 이동을 확인하여 동일 거래 보존
- 내부 페이지 버튼의 기본 form 제출만 취소해 초기 조회를 다시 제출하지 않음
- 계좌·기간·현재잔액 일관성과 로딩·서버 종료 상태를 확인; 서버 `더보기`는 미지원으로 명확히 중단
- 합성 파서·수집기 회귀 및 실제 Chrome에서 production DOM 코드를 실행하는 CI 테스트 추가

### `0.5.0a13` — 제출 이후 원인 보존과 실제 실패 PNG 회귀

- `QueryUnconfirmed`에 원래 실패의 고정 분류·메시지와 클릭·읽기·파싱·계좌/기간 확인 단계를 보존
- 결과 HTML과 같은 순간에 수집한 구조 정보만 진단에 추가; 원문·인증정보·거래 내용은 제외
- 일반 traceback에도 원인·단계를 표시하고, 기존 예외 코드·한 번 제출·client 중지 동작 유지
- 실제 실패 PNG의 해시 일치, a11 거부와 a12 정상 판독을 확인하고 입력값 없는 작은 숫자 셀 회귀 추가
- 실제 조회 실패 원인과 성공 결과 구조는 아직 미확인; 미지원 표를 정상 0건이나 일부 성공으로 반환하지 않음

### `0.5.0a12` — 숫자 픽셀 수 하한 수정

- 사용자 a11 진단에서 크기·위치는 통과하지만 24개 픽셀이 고정 최소 25개에 걸리는 조건 확인
- 기준 모양의 최소 픽셀 수와 기존 모양 오차 한도에서 필요한 하한을 계산하도록 수정
- 모양 오차 0.27·다른 숫자와의 차이 0.16·픽셀 수 상한·크기·위치·전체 배치 검증 유지
- 기존 캡처에서 파생한 24·23픽셀 숫자 통과와 같은 24픽셀의 다른 모양 거부를 포함한 회귀 추가
- 배포 당시 실제 실패 PNG는 미확보; 이후 파일 판독 확인은 a13 이력 참고. 실계좌 조회 성공은 미검증

### `0.5.0a11` — 실제 실패 이미지와 셀별 진단

- 일반 조회의 판독 실패 예외에 바로 그 패널 PNG를 메모리로 보존하고 명시적 메서드 호출로만 저장
- 마지막 캡처가 실패했을 때 앞선 시도나 이전 숫자 입력의 이미지를 저장하지 않도록 분리
- 원본 바이트·소유자 전용 권한·기존 파일 보호를 유지하며 이미지·입력값은 JSON 진단에서 제외
- 거부 셀의 위치 번호, 고정된 검사 분류와 제한된 수치만 추가; 인식 기준과 클릭 동작 유지
- 설치 버전·원본 PNG 해시를 함께 확인하는 기존 `main.py` 실행 명령 제공

### `0.5.0a10` — 얇게 표시된 숫자 1 인식

- 제공받은 키패드 PNG를 일부 방식으로 축소했을 때 숫자 `1`에서 발생하는 모양 거부를 재현
- 확인된 얇은 `1`의 작은 기준 모양을 추가하고, 같은 숫자의 여러 모양을 하나의 후보로 비교
- 기존 모양 오차·다른 숫자와의 구분 기준, 숫자 10개와 로고 두 개의 전체 배치 검증 유지
- 입력값이 없는 작은 숫자 셀만 회귀 자료로 사용하며, 첨부 원본과 다른 크기의 실제 실패 PNG는 미확보

### `0.5.0a9` — 화면 밖으로 잘린 키패드 스크롤 보정

- 기존 자동 스크롤로 전체가 보이지 않으면 키패드의 보이는 영역에서 실제 휠 이동으로 보정
- 휠 입력 위치가 해당 키패드인지 확인하고, 제한된 보정과 위치 안정화 후에만 캡처
- 화면 전체 표시·캡처 전후 위치·이미지 참조 검사 유지, 캡처 뒤 입력 상태가 바뀌면 다음 숫자 전 중단
- 연결 브라우저의 1280×720 화면에서 생년월일 키패드 하단 잘림과 휠 이동 후 전체 표시 확인
- 사용자 Selenium의 이미지 판독·실계좌 수집 성공은 추가 확인 필요

### `0.5.0a8` — 인증 없는 키패드 진단

- `diagnose_keypad()`와 `diagnose-keypad` CLI 추가: 빈 화면에서 키패드만 검사하고 숫자 입력·조회는 수행하지 않음
- `--save-image`로 실제 Selenium 키패드 PNG만 선택 저장; 빈 입력란 확인 및 기존 파일 덮어쓰기 방지
- 일반 traceback에도 허용된 실패 분류와 이미지 크기·형식 표시
- 이미지 인식 기준은 유지; 사용자 환경의 원본 PNG 없이 판독 실패가 해결됐다고 판단하지 않음

### `0.5.0a7` — IBK 키패드 인식과 실패 진단 보완

- 새 공개 캡처에서 발견한 로고 가장자리 색상 오인식을 수정하고 1~3배 비정수 이미지 배율 지원
- 인식 실패에 고정 분류·이미지 크기·형식만 제공하는 `keypad_diagnostic` 추가
- 스크롤바를 제외한 화면 경계까지 확인하고, 각 키패드의 최초 인식 실패에서는 해당 필드의 숫자 입력·조회 전에 중단
- 연결 브라우저에서 더미 비밀번호 4자리·생년월일 6자리 입력과 조회 클릭 후 계좌번호 길이 검사 안내 확인
- 별도 Selenium 검증은 실행환경의 소켓 권한 문제로 시작 전에 중단; 라이브러리 전체 조회·실계좌 수집·headless 성공은 미검증

### `0.5.0a6` — IBK 가상 키패드 입력 실험 지원

- `virtual_keypad=True`로 비밀번호·생년월일의 가상 숫자판 입력 선택; 기본값은 `False`
- 표시된 숫자판 이미지에서 숫자를 인식하고 정상 포인터 클릭으로 입력
- 각 클릭 후 표시 길이 증가와 입력 완료·키패드 닫힘 확인; 모호한 인식이나 부분 입력 오류에서 중단
- 조회 제출 직전에 두 입력란의 완료 상태가 유지되는지 재확인하고, 실패 시 `submission.verify_inputs` 단계로 중단
- 공개 조회 화면에서 두 필드의 숫자판 표시, 단일 클릭의 마스킹 표시, 키패드 바깥 클릭으로 닫기를 확인
- 라이브러리의 실제 Selenium 입력·전체 인증정보 입력·실계좌 수집·headless 성공은 검증 대기 중

### `0.5.0a5` — 입력 단계 오류 진단

- 브라우저 시작 실패와 입력 도중의 Selenium 오류를 구분하는 `BrowserInteractionError` 추가
- 클릭 후 입력란을 다시 찾아 표시·활성·읽기 전용 상태를 확인
- 실패 단계, Selenium 예외 종류, 입력란 상태와 조회 버튼 클릭 시도 여부를 구조화된 진단으로 제공
- 계좌번호·비밀번호·생년월일 값이나 원본 Selenium 오류 본문은 진단에 포함하지 않음
- 기존 `main.py`를 그대로 실행하면서 오류 정보를 확인하는 절차 추가; 실계좌 수집 성공은 검증 대기 중

### `0.5.0a4` — 브라우저 권한 진단과 프로필 준비

- 인증 없는 진단에 `loopback-network`·`local-network` 상태와 프로필 사용 방식 추가
- GUI에서 사용자가 권한을 허용할 때까지 기다리는 `prepare_profile()`·`prepare-profile` CLI 추가
- 실제 조회는 `loopback-network`가 `granted`일 때만 인증정보를 입력하며, 그 외에는 `BrowserPermissionRequired`로 중단
- 준비·진단·조회에서 같은 전용 프로필을 재사용하는 절차 문서화
- 권한 자동 승인·보안 기능 해제 없음, Agent 실통신·실계좌 수집·headless 무인 수집은 검증 대기 중

### `0.5.0a3` — Agent 설치 안내 분류

- `Agent가 설치되어 있지 않습니다`와 같은 명시적 설치 요구를 보안프로그램 관련 안내로 분류
- 공식 빠른조회 스크립트에서 해당 안내를 IPinside LWS 설치 감지 실패로 확인
- 실제 미설치·실행/연동 실패를 구분하도록 Ubuntu 공식 설치·실행 및 모드 비교 절차 추가

### `0.5.0a2` — 은행 안내창 진단 개선

- 인증 없는 `diagnose()`에 단계, 안내문 분류·식별값과 `credentials_submitted=False` 추가
- 안내문 원문은 기본 숨김, `include_alert_text=True`로 진단에서만 확인 가능
- 지원 환경·점검·미분류 안내를 `BankNotice`로 구분하며 기존 `BankUnavailable` 처리와 호환
- 실행 예제에 `--include-alert-text` 추가, 실계좌 `--query`와 동시 사용 금지
- 실제 은행 조회 성공이나 headless 오류 원인이 확인됐다는 의미는 아님

### `0.5.0a1` — IBK 실험적 지원

- 공통 `get_transactions()`에 기업은행 별칭 추가, 기존 은행 import를 호출 시점으로 이동
- `simple_bank_korea.ibk`의 `IBKClient`, `get_snapshot()`, `diagnose()` 추가
- 결과 계좌·기간·총건수·페이지와 개별 거래의 날짜·금액·정밀도 검증
- 정상 0건과 실패 구분, 동일 거래 보존, 인증·응답 미확인 후 인스턴스 조회 일시정지
- 임시 브라우저 프로필 기본값, 인증정보·DB 저장과 독립된 라이브러리 구조
- Python 3.10 이상 명시, 오프라인 테스트·패키지 빌드 CI 추가
- 실제 IBK 계좌 수집과 무인 실행은 검증 대기 중

### `0.4.1` — 2026-06-11
- **타입 힌트 추가** (PEP 561): 모든 크롤러 함수에 완전한 타입 어노테이션 적용
- `Transaction` TypedDict 공개 익스포트 — IDE 자동완성 및 mypy/pyright 지원
- `py.typed` 마커 파일 포함으로 패키지가 typed 패키지임을 선언
- `typing_extensions>=4.0.0` 의존성 추가
- PyPI 프로젝트 링크에 GitHub 저장소 URL 등록

### `0.3.9`
- 우리은행 크롤러 안정성 개선: 날짜 필드·조회 버튼·테이블 선택자를 다중 fallback으로 변경
- 인증 오류 페이지 즉시 감지 로직 추가
- pre-commit 훅으로 `.env` / 토큰 실수 커밋 방지

### `0.3.8`
- 하나은행 XHR 캡처 방식으로 거래내역 파싱 로직 전면 개선
- `_parse_transactions_html`: 헤더 기반 컬럼 매핑으로 컬럼 순서 변경에 강건
- ChromeDriverManager 통합으로 드라이버 자동 설치

### `0.3.6`
- 하나은행 빠른조회 지원 추가
- 하나은행 가상 키패드 입력 자동화 추가
- 패키지에 하나은행 키패드 템플릿 포함

## 면책

이 프로젝트는 학습 및 개인 자동화 용도입니다.
은행 이용약관이나 관련 규정을 위반할 수 있습니다.
사용으로 인해 발생하는 문제는 사용자 책임입니다.
