"""将会话落盘到 tests/test_session_history/（同 session_id 覆盖）。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.repositories.feedback_repo import list_feedback_by_session
from app.repositories.session_repo import get_session as get_chat_session
from app.services.admin_annotations import list_annotations
from app.services.history import get_history
from app.timefmt import format_dt

HISTORY_DIR = PROJECT_ROOT / "tests" / "test_session_history"

_SESSION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def history_file_path(session_id: str) -> Path:
    if not _SESSION_ID_RE.match(session_id):
        raise ValueError("invalid session_id")
    return HISTORY_DIR / f"session-{session_id}.json"


def _annotation_dict(row) -> dict:
    return {
        "id": row.id,
        "session_id": row.session_id,
        "message_id": row.message_id,
        "admin_username": row.admin_username,
        "content": row.content,
        "created_at": format_dt(row.created_at),
        "updated_at": format_dt(row.updated_at),
    }


def build_session_export_payload(db: Session, session_id: str) -> dict | None:
    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        return None
    messages = get_history(db, session_id)
    if messages is None:
        return None

    feedback_rows = list_feedback_by_session(db, session_id)
    up_count = sum(1 for r in feedback_rows if r.rating == "up")
    down_count = sum(1 for r in feedback_rows if r.rating == "down")
    assistant_ids = {m["message_id"] for m in messages if m.get("role") == "assistant"}
    rated_ids = {r.message_id for r in feedback_rows}
    unmarked = sum(1 for mid in assistant_ids if mid not in rated_ids)

    feedback_items = [
        {
            "feedback_id": row.id,
            "message_id": row.message_id,
            "rating": row.rating,
            "reason": row.reason,
            "comment": row.comment,
            "updated_at": format_dt(row.updated_at),
        }
        for row in feedback_rows
    ]

    anno_rows = list_annotations(db, session_id)
    session_annotations = [_annotation_dict(r) for r in anno_rows if not r.message_id]
    message_annotations = [_annotation_dict(r) for r in anno_rows if r.message_id]
    by_message: dict[str, list[dict]] = {}
    for item in message_annotations:
        mid = item["message_id"] or ""
        by_message.setdefault(mid, []).append(item)

    # 把消息级批注挂到对应消息上，便于阅读
    enriched_messages = []
    for m in messages:
        row = dict(m)
        mid = m.get("message_id")
        if mid and mid in by_message:
            row["annotations"] = by_message[mid]
        else:
            row["annotations"] = []
        enriched_messages.append(row)

    from app.services.session_owner import resolve_username

    display_name = resolve_username(db, chat_session.user_id)
    return {
        "user_id": display_name,
        "account_id": chat_session.user_id,
        "session_id": session_id,
        "saved_at": format_dt(datetime.now(timezone.utc)),
        "feedback_summary": {
            "up_count": up_count,
            "down_count": down_count,
            "unmarked_assistant_count": unmarked,
            "items": feedback_items,
        },
        "annotations": {
            "session": session_annotations,
            "messages": message_annotations,
        },
        "messages": enriched_messages,
    }


def build_session_export_text(db: Session, session_id: str, *, fmt: str = "markdown") -> str | None:
    payload = build_session_export_payload(db, session_id)
    if payload is None:
        return None
    title = f"会话 {session_id}"
    session_annos = (payload.get("annotations") or {}).get("session") or []
    lines: list[str] = []

    if fmt == "txt":
        lines.append(title)
        lines.append(f"用户: {payload['user_id']}")
        lines.append(f"导出时间: {payload['saved_at']}")
        lines.append("-" * 40)
        if session_annos:
            lines.append("[会话批注]")
            for a in session_annos:
                lines.append(
                    f"- {a.get('admin_username') or ''} · {a.get('updated_at') or a.get('created_at') or ''}"
                )
                lines.append(f"  {a.get('content') or ''}")
            lines.append("-" * 40)
        for m in payload["messages"]:
            role = "用户" if m.get("role") == "user" else "助手"
            lines.append(f"[{role}] {m.get('created_at') or ''}")
            lines.append(m.get("content") or "")
            for a in m.get("annotations") or []:
                lines.append(
                    f"  [批注/{a.get('admin_username') or ''}] {a.get('content') or ''}"
                )
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    # markdown
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"- 用户：`{payload['user_id']}`")
    lines.append(f"- 导出时间：{payload['saved_at']}")
    lines.append("")
    if session_annos:
        lines.append("## 会话批注")
        lines.append("")
        for a in session_annos:
            who = a.get("admin_username") or "管理员"
            when = a.get("updated_at") or a.get("created_at") or ""
            lines.append(f"- **{who}**（{when}）：{a.get('content') or ''}")
        lines.append("")
    lines.append("## 对话")
    lines.append("")
    for m in payload["messages"]:
        role = "用户" if m.get("role") == "user" else "助手"
        lines.append(f"### {role}")
        lines.append("")
        lines.append(m.get("content") or "")
        lines.append("")
        if m.get("created_at"):
            lines.append(f"*{m['created_at']}*")
            lines.append("")
        annos = m.get("annotations") or []
        if annos:
            lines.append("**批注：**")
            lines.append("")
            for a in annos:
                who = a.get("admin_username") or "管理员"
                when = a.get("updated_at") or a.get("created_at") or ""
                lines.append(f"- {who}（{when}）：{a.get('content') or ''}")
            lines.append("")
    return "\n".join(lines)


def save_session_history_file(db: Session, session_id: str) -> dict:
    payload = build_session_export_payload(db, session_id)
    if payload is None:
        raise FileNotFoundError("session not found")

    path = history_file_path(session_id)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    overwritten = path.is_file()
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    relative = path.relative_to(PROJECT_ROOT).as_posix()
    anno = payload.get("annotations") or {}
    return {
        "path": str(path),
        "relative_path": relative,
        "overwritten": overwritten,
        "user_id": payload["user_id"],
        "session_id": session_id,
        "message_count": len(payload["messages"]),
        "saved_at": payload["saved_at"],
        "annotation_count": len(anno.get("session") or [])
        + len(anno.get("messages") or []),
        "feedback_summary": {
            "up_count": payload["feedback_summary"]["up_count"],
            "down_count": payload["feedback_summary"]["down_count"],
            "unmarked_assistant_count": payload["feedback_summary"][
                "unmarked_assistant_count"
            ],
        },
    }
