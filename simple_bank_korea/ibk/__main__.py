"""Credential-free command-line tools for the IBK browser profile."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .crawler import prepare_profile
from .errors import IBKError


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser(
        "prepare-profile", help="전용 GUI 프로필에서 사용자가 직접 권한을 확인한 뒤 진단",
    )
    prepare.add_argument("--profile-dir", required=True, help="계속 재사용할 전용 Chrome 프로필 경로")
    prepare.add_argument("--chrome-binary", help="Chrome/Chromium 실행 파일 경로")
    prepare.add_argument("--driver-path", help="ChromeDriver 실행 파일 경로")
    prepare.add_argument("--timeout", type=float, default=45, help="페이지 제한시간(1~180초)")
    prepare.add_argument("--observe-seconds", type=float, default=15,
                         help="수동 완료 뒤 진단 관찰시간(1~60초)")
    prepare.add_argument("--include-alert-text", action="store_true",
                         help="진단 안내문 원문 포함(개인정보 마스킹 아님; 공유 전 확인)")
    args = parser.parse_args(argv)
    try:
        result = prepare_profile(
            args.profile_dir, timeout=args.timeout, chrome_binary=args.chrome_binary,
            driver_path=args.driver_path, observe_seconds=args.observe_seconds,
            include_alert_text=args.include_alert_text,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except IBKError as error:
        print(json.dumps(error.diagnostic(), ensure_ascii=False, indent=2))
        return error.exit_code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
