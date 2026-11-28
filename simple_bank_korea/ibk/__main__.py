"""Credential-free command-line tools for the IBK browser profile and keypad."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .crawler import diagnose_keypad, prepare_profile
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
    keypad = commands.add_parser(
        "diagnose-keypad", help="인증정보 입력·조회 없이 빈 보안 키패드 이미지 판독 진단",
    )
    keypad.add_argument("--profile-dir", help="재사용할 전용 Chrome 프로필 경로(생략 시 임시 프로필)")
    keypad.add_argument("--field", choices=("password", "birthday"), default="password",
                        help="진단할 보안 입력란(기본: password)")
    keypad.add_argument("--save-image", help="키패드 이미지만 저장할 PNG 경로")
    keypad.add_argument("--headless", action="store_true", help="화면 없는 Chrome 실행(기본: GUI)")
    keypad.add_argument("--chrome-binary", help="Chrome/Chromium 실행 파일 경로")
    keypad.add_argument("--driver-path", help="ChromeDriver 실행 파일 경로")
    keypad.add_argument("--timeout", type=float, default=45, help="페이지 제한시간(1~180초)")
    keypad.add_argument("--observe-seconds", type=float, default=15,
                        help="진입 화면 관찰시간(1~60초)")
    args = parser.parse_args(argv)
    try:
        if args.command == "diagnose-keypad":
            result = diagnose_keypad(
                headless=args.headless, profile_dir=args.profile_dir, timeout=args.timeout,
                chrome_binary=args.chrome_binary, driver_path=args.driver_path,
                field=args.field, observe_seconds=args.observe_seconds, image_path=args.save_image,
            )
            exit_code = 0 if result.get("status") == "keypad_recognized" else 20
        else:
            result = prepare_profile(
                args.profile_dir, timeout=args.timeout, chrome_binary=args.chrome_binary,
                driver_path=args.driver_path, observe_seconds=args.observe_seconds,
                include_alert_text=args.include_alert_text,
            )
            exit_code = 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return exit_code
    except IBKError as error:
        print(json.dumps(error.diagnostic(), ensure_ascii=False, indent=2))
        return error.exit_code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
