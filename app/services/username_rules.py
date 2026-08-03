"""用户名 / 密码校验规则。"""

from __future__ import annotations

import re

# 2～16 字：中文、英文字母、数字；不含标点与空白
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9\u4e00-\u9fff]{2,16}$")
USERNAME_RULE_TEXT = "昵称需为 2～16 个字，仅可含中文、英文字母或数字，不能有标点或空格"


def normalize_username(username: str) -> str:
    return (username or "").strip()


def validate_username(username: str) -> str:
    name = normalize_username(username)
    if not USERNAME_PATTERN.fullmatch(name):
        raise ValueError(USERNAME_RULE_TEXT)
    return name
