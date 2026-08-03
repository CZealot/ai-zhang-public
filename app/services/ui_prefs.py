"""用户个性化设置（跟随账号）。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.user import User

REPLY_SPEEDS = frozenset({"fast", "slow", "very_slow"})
TYPING_POSITIONS = frozenset({"in_chat", "topbar"})
THEMES = frozenset({"light", "dark"})

DEFAULT_UI_PREFS: dict[str, Any] = {
    "reply_speed": "slow",
    "typing_position": "in_chat",
    "autofocus_keyboard": True,
    "theme": "light",
}


def normalize_ui_prefs(raw: Any) -> dict[str, Any]:
    """合并默认值并校验枚举字段。"""
    base = dict(DEFAULT_UI_PREFS)
    data: dict[str, Any] = {}
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            data = {}

    speed = str(data.get("reply_speed") or base["reply_speed"]).strip()
    if speed not in REPLY_SPEEDS:
        speed = base["reply_speed"]

    typing_pos = str(data.get("typing_position") or base["typing_position"]).strip()
    if typing_pos not in TYPING_POSITIONS:
        typing_pos = base["typing_position"]

    theme = str(data.get("theme") or base["theme"]).strip()
    if theme not in THEMES:
        theme = base["theme"]

    autofocus = data.get("autofocus_keyboard", base["autofocus_keyboard"])
    if isinstance(autofocus, str):
        autofocus = autofocus.strip().lower() in {"1", "true", "yes", "是", "on"}
    else:
        autofocus = bool(autofocus)

    return {
        "reply_speed": speed,
        "typing_position": typing_pos,
        "autofocus_keyboard": autofocus,
        "theme": theme,
    }


def get_user_ui_prefs(user: User) -> dict[str, Any]:
    return normalize_ui_prefs(getattr(user, "ui_prefs", None))


def update_user_ui_prefs(db: Session, user: User, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_user_ui_prefs(user)
    merged = {**current, **(patch or {})}
    prefs = normalize_ui_prefs(merged)
    user.ui_prefs = json.dumps(prefs, ensure_ascii=False)
    db.add(user)
    db.commit()
    db.refresh(user)
    return prefs
