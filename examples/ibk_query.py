"""Default: credentials-free diagnosis. --query explicitly performs one inquiry.

--include-alert-text prints an optional, length-limited bank notice during
diagnosis only. It does not mask personal information; review before sharing.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import warnings

from simple_bank_korea.ibk import ConfigurationError, IBKClient, IBKError


def secret(prompt: str) -> str:
    if not sys.stdin.isatty():
        raise ConfigurationError("실계좌 조회 예제는 사용자 PC의 대화형 터미널에서 실행하세요.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except (getpass.GetPassWarning, EOFError):
            raise ConfigurationError("입력값이 화면에 표시되지 않는 터미널이 필요합니다.") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--query", action="store_true", help="본인 계좌로 한 번 조회(실계좌 동작 미검증)")
    mode.add_argument("--include-alert-text", action="store_true",
                      help="인증 없는 진단에 안내문 원문 포함(개인정보 마스킹 아님; 공유 전 확인)")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--headless", action="store_true", help="실계좌 호환성 미검증")
    args = parser.parse_args()
    try:
        client = IBKClient(headless=args.headless)
        if not args.query:
            print(json.dumps(client.diagnose(include_alert_text=args.include_alert_text),
                             ensure_ascii=False, indent=2))
            return 0
        snapshot = client.get_snapshot(
            bank_num=secret("계좌번호: "), birthday=secret("생년월일(YYMMDD): "),
            password=secret("계좌 비밀번호: "), days=args.days,
        )
        print(json.dumps({
            "complete": snapshot.complete,
            "rows": len(snapshot.transactions),
            "current_balance": snapshot.current_balance,
            "observed_at": snapshot.observed_at.isoformat(),
        }, ensure_ascii=False, indent=2))
        return 0
    except IBKError as error:
        print(json.dumps(error.diagnostic(), ensure_ascii=False, indent=2))
        return error.exit_code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
