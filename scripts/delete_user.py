"""删除指定昵称的用户及其全部会话/消息/令牌。

用法（建议先停掉一键启动）：
  cd e:\\AI_zhang
  .\\.venv\\Scripts\\python.exe scripts\\delete_user.py 昵称
  .\\.venv\\Scripts\\python.exe scripts\\delete_user.py 昵称 --yes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text

from app.config import PROJECT_ROOT


def delete_user(username: str, *, confirm: bool) -> int:
    username = username.strip()
    if not username:
        print("请提供昵称")
        return 2

    db_path = PROJECT_ROOT / "data" / "ai_zhang.db"
    if not db_path.is_file():
        print(f"数据库不存在: {db_path}")
        return 2

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as conn:
        user = conn.execute(
            text("SELECT id, username FROM users WHERE username = :u"),
            {"u": username},
        ).mappings().first()

        session_ids = [
            r[0]
            for r in conn.execute(
                text("SELECT id FROM sessions WHERE user_id = :u"),
                {"u": username},
            ).all()
        ]

        msg_count = 0
        if session_ids:
            # SQLite IN 列表
            placeholders = ",".join(f":s{i}" for i in range(len(session_ids)))
            params = {f"s{i}": sid for i, sid in enumerate(session_ids)}
            msg_count = conn.execute(
                text(f"SELECT COUNT(*) FROM messages WHERE session_id IN ({placeholders})"),
                params,
            ).scalar() or 0

        print(f"数据库: {db_path}")
        print(f"昵称: {username}")
        print(f"注册账号: {'有 id=' + user['id'] if user else '无（可能只有旧会话残留）'}")
        print(f"会话数: {len(session_ids)}")
        print(f"消息数: {msg_count}")

        if not user and not session_ids:
            print("没有可删除的数据。")
            return 1

        if not confirm:
            print("未删除。确认后请执行：")
            print(f'  .\\.venv\\Scripts\\python.exe scripts\\delete_user.py "{username}" --yes')
            return 0

        if session_ids:
            placeholders = ",".join(f":s{i}" for i in range(len(session_ids)))
            params = {f"s{i}": sid for i, sid in enumerate(session_ids)}
            conn.execute(
                text(f"DELETE FROM message_feedback WHERE session_id IN ({placeholders})"),
                params,
            )
            conn.execute(
                text(f"DELETE FROM messages WHERE session_id IN ({placeholders})"),
                params,
            )
            conn.execute(
                text(f"DELETE FROM sessions WHERE id IN ({placeholders})"),
                params,
            )

        if user:
            conn.execute(
                text("DELETE FROM auth_tokens WHERE user_id = :id"),
                {"id": user["id"]},
            )
            conn.execute(
                text("DELETE FROM users WHERE id = :id"),
                {"id": user["id"]},
            )
        else:
            conn.execute(
                text("DELETE FROM auth_tokens WHERE username = :u"),
                {"u": username},
            )

        print("已删除。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="删除AI镜像聊天助手用户及其聊天记录")
    parser.add_argument("username", help="要删除的昵称")
    parser.add_argument("--yes", action="store_true", help="确认删除")
    args = parser.parse_args()
    return delete_user(args.username, confirm=args.yes)


if __name__ == "__main__":
    raise SystemExit(main())
