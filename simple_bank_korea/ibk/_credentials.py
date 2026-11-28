"""In-memory personal-account credentials; never persisted by the library."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

from .errors import ConfigurationError


@dataclass(frozen=True, repr=False)
class Credentials:
    alias: str
    account: str
    birthday: str
    password: str

    def validate(self) -> None:
        if not isinstance(self.alias, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.alias):
            raise ConfigurationError("계좌 별칭은 영문·숫자·밑줄·하이픈 1~64자로 지정하세요.")
        if not isinstance(self.account, str) or not re.fullmatch(r"[0-9]{10,20}", self.account):
            raise ConfigurationError("계좌번호는 숫자 문자열로 입력하세요.")
        if not isinstance(self.birthday, str) or not re.fullmatch(r"[0-9]{6}", self.birthday):
            raise ConfigurationError("생년월일은 앞자리 0을 포함한 여섯 자리 문자열이어야 합니다.")
        try:
            datetime.strptime(self.birthday, "%y%m%d")
        except ValueError:
            raise ConfigurationError("생년월일 형식을 확인하세요.") from None
        if not isinstance(self.password, str) or not re.fullmatch(r"[0-9]{4}", self.password):
            raise ConfigurationError("계좌 비밀번호는 네 자리 숫자 문자열이어야 합니다.")


def personal_credentials(bank_num: str, birthday: str, password: str, alias: str = "ibk") -> Credentials:
    # Do not silently coerce integer passwords/birthdays: lost leading zeroes
    # cannot be recovered reliably, and a guess would cause a bank submission.
    if not isinstance(bank_num, str):
        raise ConfigurationError("IBK 계좌번호·생년월일·비밀번호는 문자열로 전달하세요.")
    credentials = Credentials(alias, bank_num.strip().replace("-", ""), birthday, password)
    credentials.validate()
    return credentials
