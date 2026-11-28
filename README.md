# Korean Bank Tx Crawler [![PyPI version](https://badge.fury.io/py/korean-bank-tx-crawler.svg)](https://badge.fury.io/py/korean-bank-tx-crawler)

한국 은행의 `빠른조회` 페이지를 자동으로 열어서
거래내역을 가져오는 파이썬 라이브러리입니다.

원본 프로젝트: [beomi/simple_bank_korea](https://github.com/beomi/simple_bank_korea)

이 저장소는 [promet99/korean_bank_tx_crawler](https://github.com/promet99/korean_bank_tx_crawler)를
포크하여 **기업은행 개인계좌 조회를 실험적으로 추가한 버전**입니다.
IBK의 실제 계좌 인증·수집과 headless 무인 수집 성공은 아직 검증하지 않았습니다.
현재 조회 입력 화면 확인과 합성 데이터 기반 오프라인 검증을 완료했습니다.

## 지원 은행

- `kb` : KB국민은행
- `hana` : 하나은행
- `woori` : 우리은행
- `ibk` : IBK기업은행 개인 원화계좌 — 실험적 지원, 실계좌 수집 미검증

## 설치

```bash
python -m pip install --upgrade "git+https://github.com/kimssammwu/korean_bank_tx_crawler.git@feat/ibk-library"
```

현재 개발 버전은 `0.5.0a3`이며 Python 3.10 이상이 필요합니다.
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

계좌번호·생년월일·비밀번호는 문자열로 전달합니다. 앞자리 0을 잃은 정수 값을 추측해서
은행에 제출하지 않도록 IBK는 정수 인증정보를 거부합니다.

```python
import os
from simple_bank_korea import get_transactions

transactions = get_transactions(
    bank_name="ibk",
    bank_num=os.environ["IBK_ACCOUNT"],
    birthday=os.environ["IBK_BIRTHDAY"],
    password=os.environ["IBK_PASSWORD"],
    days=7,
    headless=False,
)
```

기존 라이브러리와 같은 `list[dict]`를 최신 거래순으로 반환합니다.
IBK의 `date`는 호환성을 위해 시간대 표시가 없는 한국시간이며,
`time_precision`으로 날짜·분·초 중 원문이 제공한 정밀도를 구분합니다.
알 수 없는 잔액은 `None`이고, 내용이 같은 거래도 모두 보존합니다.

현재 잔액과 시간대가 포함된 거래시각이 필요하면 `get_snapshot()`을 사용합니다.

```python
from simple_bank_korea.ibk import IBKClient

client = IBKClient(headless=False)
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
`IBKClient`는 인증 오류나 최초 제출 후 응답 미확인 시 **동일 인스턴스의 다음 조회를 중지**합니다.
새 인스턴스나 새 프로세스에는 상태가 이어지지 않으므로, 예약 작업에서는 호출 앱이 중지 상태를
보존해야 합니다. 단순 함수 `get_transactions()`는 호출마다 새 인스턴스를 만듭니다.

인증 없이 진입 화면만 점검하려면:

```python
import json
from simple_bank_korea.ibk import diagnose

result = diagnose(headless=True)
print(json.dumps(result, ensure_ascii=False, indent=2))
```

진단 결과에는 `status`, `stage`, `scope="entry_page_only"`, `credentials_submitted=False`가
포함됩니다. 안내창이 있으면 `alert.kind`와 문구 비교용 `alert.id`도 제공합니다.
기본값은 안내문 원문을 숨기며, 원인이 불분명하면 `diagnose(headless=True,
include_alert_text=True)`로 인증정보 없이 문구를 확인할 수 있습니다.

`include_alert_text=True`는 **개인정보 마스킹이 아닙니다**. 일부 제어문자를 제거하고
2,000자로 제한할 뿐이므로 출력 내용을 공유하기 전에 직접 확인하세요.
오류가 발생했던 `headless` 값으로 먼저 진단하며, `BankUnavailable`만으로
headless가 원인이라고 단정할 수 없습니다.

`form_visible`은 입력 폼 확인을 의미하며 인증·수집 성공을 뜻하지 않습니다.
필수 보안프로그램, 읽기 전용 보안 입력기, 미지원 결과 구조는 추가 환경 확인이 필요합니다.
진단은 같은 `IBKClient`의 인증 오류 중지 상태를 해제하지 않습니다.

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

이 경로의 테스트는 합성 HTML과 모의 드라이버만 사용합니다. 실제 은행 요청과 인증정보가
필요하지 않습니다. GitHub Actions도 이 경로만 실행합니다.

루트의 기존 `test_hana_submit.py`, `test_woori_submit.py`, `test_woori_debug.py`, `tests.py`는
실은행에 접속하는 수동 점검 스크립트입니다. 오프라인 테스트에 포함하지 마세요.
`pytest.ini`는 기본 수집 경로를 `tests_offline`으로 제한합니다.

## 주의

- 이 라이브러리는 은행 웹페이지 구조가 바뀌면 바로 깨질 수 있습니다.
- 하나은행, 우리은행은 가상 키패드를 사용하므로 Selenium 브라우저 자동화에 의존합니다.
- 계좌가 `빠른조회` 대상이 아니면 은행에서 조회를 거절합니다.
- 민감한 정보는 로컬 환경에서만 다루세요.

## 변경 이력 (Changelog)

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
