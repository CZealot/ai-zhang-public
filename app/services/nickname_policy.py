"""昵称敏感词：注册 / 改名 / 存量审查。"""

from __future__ import annotations

from app.services.username_rules import normalize_username

# 对外统一口径（不暴露具体人名或名单）
NICKNAME_UNAVAILABLE_MSG = "昵称包含敏感词或不可用，请更换"

# 代表开发者/管理员身份的词（子串，大小写不敏感）；仅内部拦截用
# 开源示例使用虚构名「陶寒」；请改成你自己的拦截名单
_IDENTITY_BLOCKLIST = [
    "陶寒",
    "老陶",
    "陶哥",
    "小寒",
    "寒哥",
    "demoadmin",
    "开发者本人",
]

# 昵称不宜出现的常规敏感词（子集，避免误伤过短词）
_NICKNAME_BANNED = [
    "色情",
    "约炮",
    "援交",
    "卖淫",
    "嫖娼",
    "赌博",
    "吸毒",
    "贩毒",
    "冰毒",
    "海洛因",
    "台独",
    "港独",
    "疆独",
    "藏独",
    "法轮功",
    "习近平",
    "毛主席万岁",
]


def _fold(text: str) -> str:
    return (text or "").casefold()


def _hits_identity(name: str) -> bool:
    folded = _fold(name)
    return any(_fold(term) in folded for term in _IDENTITY_BLOCKLIST)


def _hits_banned(name: str) -> bool:
    folded = _fold(name)
    for term in _NICKNAME_BANNED:
        if term.casefold() in folded or term in name:
            return True
    return False


def nickname_violation_reason(username: str) -> str | None:
    """若昵称违规返回原因文案，否则 None。"""
    name = normalize_username(username)
    if not name:
        return "昵称不能为空"
    if _hits_identity(name) or _hits_banned(name):
        return NICKNAME_UNAVAILABLE_MSG
    return None


def assert_nickname_allowed(username: str, *, is_admin: bool = False) -> str:
    from app.services.username_rules import validate_username

    name = validate_username(username)
    if _hits_banned(name):
        raise ValueError(NICKNAME_UNAVAILABLE_MSG)
    if _hits_identity(name):
        if is_admin:
            return name
        raise ValueError(NICKNAME_UNAVAILABLE_MSG)
    return name


def username_needs_forced_rename(username: str, *, is_admin: bool = False) -> bool:
    """管理员账号免强制改名；仍禁止普通用户注册此类昵称。"""
    if is_admin:
        return False
    return nickname_violation_reason(username) is not None
