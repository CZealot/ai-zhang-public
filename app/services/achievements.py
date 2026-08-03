"""成就目录、解锁与查询。

规则：
- 仅在事件触发时解锁；不为存量正式用户批量补发。
- 未完成成就不入库、不对用户展示总数。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.achievement import UserAchievement
from app.models.feedback import MessageFeedback
from app.models.message import ChatMessage
from app.models.session import ChatSession
from app.models.user import User
from app.timefmt import format_dt

# id 稳定，勿随意改名（已解锁记录依赖 id）
ACHIEVEMENT_CATALOG: list[dict[str, str]] = [
    {
        "id": "invite_enter",
        "name": "受邀入场",
        "flavor": "看来，你是管理员认可的人",
        "condition": "通过邀请码验证并成功注册账号",
    },
    {
        "id": "first_contact",
        "name": "首次接触！",
        "flavor": "一段缘分的开端",
        "condition": "和AI镜像聊天助手进行首次对话",
    },
    {
        "id": "dark_mode_first",
        "name": "天黑了？",
        "flavor": "好吧，只是背景黑了",
        "condition": "首次切换深色模式",
    },
    {
        "id": "theme_flash",
        "name": "强者特有的黑白闪！",
        "flavor": "切来切去不晃眼睛吗？",
        "condition": "短时间内连续切换深色模式和浅色模式5次",
    },
    {
        "id": "rebirth",
        "name": "我重生了...",
        "flavor": "...但是什么也没有记住",
        "condition": "创建一个新对话",
    },
    {
        "id": "delete_session",
        "name": "往日种种...",
        "flavor": "...你当真不记得了？",
        "condition": "删除一个会话",
    },
    {
        "id": "refused",
        "name": "竟然不许！",
        "flavor": "人机也是有脾气的",
        "condition": "提出的要求被AI镜像聊天助手拒绝",
    },
    {
        "id": "rename_title",
        "name": "标题党",
        "flavor": "震惊！这个用户居然给会话改了标题！",
        "condition": "更改一个会话的标题",
    },
    {
        "id": "policy_hit",
        "name": "天意的大手",
        "flavor": "网络不是法外之地，请文明发言",
        "condition": "触发一次违禁词提醒",
    },
    {
        "id": "feedback_suggest",
        "name": "我有意见！",
        "flavor": "感谢您的反馈",
        "condition": "在设置-意见反馈中提交一条反馈",
    },
    {
        "id": "got_notice",
        "name": "上层叙事",
        "flavor": "管理员有话要对你说",
        "condition": "收到一条管理员留言",
    },
    {
        "id": "view_version",
        "name": "居然真的有人看！",
        "flavor": "这东西更新了甚至都没有提醒...",
        "condition": "在设置-版本与已知问题中查看更新公告",
    },
    {
        "id": "haojiahuo",
        "name": "好家伙",
        "flavor": "不要再好家伙了...",
        "condition": "AI镜像聊天助手回复“好家伙”",
    },
    {
        "id": "question_marks",
        "name": "你不对劲",
        "flavor": "人机都觉得你有问题",
        "condition": "AI镜像聊天助手回复“？”或“？？？”",
    },
    {
        "id": "ellipsis",
        "name": "。。。",
        "flavor": "这可是管理员的标志性回复之一！",
        "condition": "AI镜像聊天助手回复“。。。”",
    },
    {
        "id": "notice_guilty",
        "name": "给我好好看公告啊！",
        "flavor": "有一说一，没想到真有人会选这个",
        "condition": "在查看公告时选择“没有（心虚）”",
    },
    {
        "id": "ask_status",
        "name": "怎么这么八卦",
        "flavor": "想知道什么，直接问本人不就好了",
        "condition": "向AI镜像聊天助手打听管理员的近况",
    },
    {
        "id": "recall",
        "name": "败者食尘",
        "flavor": "撤回消息，也算是一种时间回溯吧",
        "condition": "撤回一条消息",
    },
    {
        "id": "egg_classic",
        "name": "更好的对话体验",
        "flavor": "你就说是不是吧",
        "condition": "触发Deepseek彩蛋",
    },
    {
        "id": "egg_coffee",
        "name": "谢谢你的咖啡",
        "flavor": "下次还是当面请管理员喝吧",
        "condition": "触发彩蛋“请管理员喝咖啡”",
    },
    {
        "id": "egg_glitch",
        "name": "都说了不要点击",
        "flavor": "这下好了吧...",
        "condition": "触发彩蛋“崩坏”",
    },
    {
        "id": "dont_click_abort",
        "name": "真听话！",
        "flavor": "说不点就不点，真是乖孩子",
        "condition": "点进“不要点击”但中途放弃",
    },
    {
        "id": "rename_nick",
        "name": "改头换面",
        "flavor": "你以为换个名字，我就认不出你了吗？",
        "condition": "首次更换昵称",
    },
    {
        "id": "force_offline",
        "name": "休息一会儿吧",
        "flavor": "适度聊天益脑，沉迷聊天伤身",
        "condition": "被管理员“强制下线”",
    },
    {
        "id": "detention",
        "name": "好好改造！",
        "flavor": "都说了网络不是法外之地...",
        "condition": "被“关禁闭”",
    },
    {
        "id": "password_reset",
        "name": "记性不好",
        "flavor": "这次可别再忘了啊",
        "condition": "成功重置密码",
    },
    {
        "id": "like_once",
        "name": "好评！",
        "flavor": "AI镜像聊天助手很高兴",
        "condition": "为一条消息点赞",
    },
    {
        "id": "like_five",
        "name": "好评如潮！",
        "flavor": "AI镜像聊天助手更高兴了！",
        "condition": "点赞超过五次",
    },
    {
        "id": "dislike_once",
        "name": "差评",
        "flavor": "看来还有进步空间",
        "condition": "为一条消息点踩",
    },
    {
        "id": "dislike_five",
        "name": "差评如潮！",
        "flavor": "要不还是下架算了",
        "condition": "点踩超过五次",
    },
    {
        "id": "feedback_flip",
        "name": "反复横跳",
        "flavor": "到底点不点啊",
        "condition": "短时间内连续多次点击点赞或点踩",
    },
    {
        "id": "chat_20",
        "name": "畅聊之火",
        "flavor": "看起来聊得很开心",
        "condition": "聊天轮次达到二十轮",
    },
    {
        "id": "personalize",
        "name": "个性化服务",
        "flavor": "我的界面，我说了算！",
        "condition": "首次在个性化中修改设置并保存",
    },
    {
        "id": "lucky",
        "name": "幸运儿",
        "flavor": "运气真好，去买彩票吧",
        "condition": "随机触发一种小概率事件",
    },
    {
        "id": "hesitation",
        "name": "犹豫就会败北",
        "flavor": "这一次，是助手的完败",
        "condition": "触发“对方正在犹豫要不要回你...”提示",
    },
    {
        "id": "about_page",
        "name": "了解助手的另一种方式",
        "flavor": "其实最好的了解方式还是聊天哦",
        "condition": "查看[关于AI镜像聊天助手]页面",
    },
    {
        "id": "chat_60",
        "name": "促膝长谈",
        "flavor": "和助手聊这么久，小心管理员吃醋哦（开玩笑的）",
        "condition": "一个会话内聊天轮数超过60轮",
    },
    {
        "id": "export_session",
        "name": "你有权保持沉默...",
        "flavor": "...但你所说的每一句话都会成为呈堂证供！",
        "condition": "首次导出会话",
    },
]

_CATALOG_BY_ID = {a["id"]: a for a in ACHIEVEMENT_CATALOG}

CLIENT_EVENTS = frozenset(
    {
        "dark_mode_first",
        "theme_flash",
        "view_version",
        "notice_guilty",
        "dont_click_abort",
        "feedback_flip",
        "lucky",
        "hesitation",
        "about_page",
        "export_session",
    }
)

_STATUS_ASK_KEYWORDS = (
    "近况",
    "最近在干嘛",
    "最近怎么样",
    "最近如何",
    "在忙什么",
    "忙什么",
    "他最近",
    "陶寒最近",
    "陶哥最近",
    "开发者最近",
    "管理员最近",
    "主人近况",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_achievement_def(achievement_id: str) -> dict[str, str] | None:
    return _CATALOG_BY_ID.get(achievement_id)


def achievement_to_public(meta: dict[str, str], *, unlocked_at: datetime | None = None) -> dict:
    item = {
        "id": meta["id"],
        "name": meta["name"],
        "flavor": meta["flavor"],
        "condition": meta["condition"],
    }
    if unlocked_at is not None:
        item["unlocked_at"] = format_dt(unlocked_at)
    return item


def try_unlock(db: Session, user: User, achievement_id: str) -> dict | None:
    """若尚未解锁则写入并返回成就公开信息；已解锁或不存在则返回 None。"""
    meta = get_achievement_def(achievement_id)
    if meta is None or user is None:
        return None
    exists = db.scalars(
        select(UserAchievement.id).where(
            UserAchievement.user_id == user.id,
            UserAchievement.achievement_id == achievement_id,
        )
    ).first()
    if exists:
        return None
    row = UserAchievement(
        user_id=user.id,
        username=user.username,
        achievement_id=achievement_id,
        unlocked_at=_utcnow(),
        client_seen=False,
    )
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        return None
    return achievement_to_public(meta, unlocked_at=row.unlocked_at)


def unlock_many(db: Session, user: User, achievement_ids: list[str]) -> list[dict]:
    unlocked: list[dict] = []
    for aid in achievement_ids:
        item = try_unlock(db, user, aid)
        if item:
            unlocked.append(item)
    return unlocked


def mark_unlocks_seen(db: Session, user: User, achievement_ids: list[str]) -> None:
    """标记已向客户端展示过的成就（避免心跳重复弹窗）。"""
    ids = [aid for aid in achievement_ids if aid]
    if not ids or user is None:
        return
    rows = list(
        db.scalars(
            select(UserAchievement).where(
                UserAchievement.user_id == user.id,
                UserAchievement.achievement_id.in_(ids),
                UserAchievement.client_seen.is_(False),
            )
        ).all()
    )
    if not rows:
        return
    for row in rows:
        row.client_seen = True
        db.add(row)
    try:
        db.commit()
    except Exception:
        db.rollback()


def deliver_unlocks(db: Session, user: User, items: list[dict]) -> list[dict]:
    """接口返回解锁列表前调用：标记已展示。"""
    if not items:
        return []
    mark_unlocks_seen(db, user, [it.get("id", "") for it in items])
    return items


def pop_unseen_achievements(db: Session, user: User) -> list[dict]:
    """取出尚未弹窗的成就并标记已展示（心跳用）。"""
    rows = list(
        db.scalars(
            select(UserAchievement)
            .where(
                UserAchievement.user_id == user.id,
                UserAchievement.client_seen.is_(False),
            )
            .order_by(UserAchievement.unlocked_at.asc())
        ).all()
    )
    items: list[dict] = []
    for row in rows:
        meta = get_achievement_def(row.achievement_id)
        if not meta:
            row.client_seen = True
            db.add(row)
            continue
        items.append(achievement_to_public(meta, unlocked_at=row.unlocked_at))
        row.client_seen = True
        db.add(row)
    if rows:
        try:
            db.commit()
        except Exception:
            db.rollback()
            return []
    return items


def list_user_achievements(db: Session, user: User) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(UserAchievement)
            .where(UserAchievement.user_id == user.id)
            .order_by(UserAchievement.unlocked_at.desc())
        ).all()
    )
    items = []
    for row in rows:
        meta = get_achievement_def(row.achievement_id)
        if not meta:
            continue
        items.append(achievement_to_public(meta, unlocked_at=row.unlocked_at))
    return {"completed_count": len(items), "items": items}


def list_admin_achievements(
    db: Session,
    *,
    username: str | None = None,
    achievement_id: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    catalog = [
        {
            "id": a["id"],
            "name": a["name"],
            "flavor": a["flavor"],
            "condition": a["condition"],
        }
        for a in ACHIEVEMENT_CATALOG
    ]
    total_unlocks = db.scalar(select(func.count()).select_from(UserAchievement)) or 0
    unique_users = db.scalar(
        select(func.count(func.distinct(UserAchievement.user_id)))
    ) or 0

    uname = (username or "").strip()
    aid = (achievement_id or "").strip()
    mode = "idle"
    filter_label = ""
    rows: list[UserAchievement] = []

    if uname and aid:
        # 同时指定时以成就为主，再筛该用户（一般前端不会同时传）
        mode = "achievement"
        meta = get_achievement_def(aid)
        filter_label = (meta or {}).get("name") or aid
        rows = list(
            db.scalars(
                select(UserAchievement)
                .where(
                    UserAchievement.achievement_id == aid,
                    UserAchievement.username == uname,
                )
                .order_by(UserAchievement.unlocked_at.desc())
                .limit(limit)
            ).all()
        )
    elif uname:
        mode = "user"
        filter_label = uname
        rows = list(
            db.scalars(
                select(UserAchievement)
                .where(UserAchievement.username == uname)
                .order_by(UserAchievement.unlocked_at.desc())
                .limit(limit)
            ).all()
        )
    elif aid:
        mode = "achievement"
        meta = get_achievement_def(aid)
        if meta is None:
            return {
                "total_unlocks": int(total_unlocks),
                "unique_users": int(unique_users),
                "catalog_size": len(ACHIEVEMENT_CATALOG),
                "mode": "achievement",
                "filter_label": aid,
                "catalog": catalog,
                "items": [],
            }
        filter_label = meta["name"]
        rows = list(
            db.scalars(
                select(UserAchievement)
                .where(UserAchievement.achievement_id == aid)
                .order_by(UserAchievement.unlocked_at.desc())
                .limit(limit)
            ).all()
        )

    items = []
    for row in rows:
        meta = get_achievement_def(row.achievement_id)
        items.append(
            {
                "username": row.username,
                "user_id": row.user_id,
                "achievement_id": row.achievement_id,
                "name": (meta or {}).get("name") or row.achievement_id,
                "flavor": (meta or {}).get("flavor") or "",
                "condition": (meta or {}).get("condition") or "",
                "unlocked_at": format_dt(row.unlocked_at),
            }
        )
    return {
        "total_unlocks": int(total_unlocks),
        "unique_users": int(unique_users),
        "catalog_size": len(ACHIEVEMENT_CATALOG),
        "mode": mode,
        "filter_label": filter_label,
        "catalog": catalog,
        "items": items,
    }


def handle_client_event(db: Session, user: User, event: str) -> list[dict]:
    ev = (event or "").strip()
    if ev not in CLIENT_EVENTS:
        return []
    mapping = {
        "dark_mode_first": "dark_mode_first",
        "theme_flash": "theme_flash",
        "view_version": "view_version",
        "notice_guilty": "notice_guilty",
        "dont_click_abort": "dont_click_abort",
        "feedback_flip": "feedback_flip",
        "lucky": "lucky",
        "hesitation": "hesitation",
        "about_page": "about_page",
        "export_session": "export_session",
    }
    aid = mapping.get(ev)
    if not aid:
        return []
    item = try_unlock(db, user, aid)
    return deliver_unlocks(db, user, [item] if item else [])


def count_user_feedback(db: Session, user: User, *, rating: str) -> int:
    session_ids = list(
        db.scalars(select(ChatSession.id).where(ChatSession.user_id == user.id)).all()
    )
    if not session_ids:
        return 0
    return int(
        db.scalar(
            select(func.count())
            .select_from(MessageFeedback)
            .where(
                MessageFeedback.session_id.in_(session_ids),
                MessageFeedback.rating == rating,
            )
        )
        or 0
    )


def count_user_messages_in_session(db: Session, session_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.role == "user",
            )
        )
        or 0
    )


def unlocks_after_assistant_reply(
    db: Session,
    user: User,
    *,
    session_id: str,
    user_message: str,
    answer: str,
    source: str,
) -> list[dict]:
    """聊天完成后根据内容与轮次尝试解锁。"""
    unlocked: list[dict] = []

    def add(aid: str) -> None:
        item = try_unlock(db, user, aid)
        if item:
            unlocked.append(item)

    add("first_contact")

    if source == "policy":
        add("refused")
        add("policy_hit")

    text = (user_message or "").strip()
    if any(k in text for k in _STATUS_ASK_KEYWORDS):
        add("ask_status")

    # 按气泡行检查标志性短回复
    lines = [ln.strip() for ln in (answer or "").replace("\r\n", "\n").split("\n") if ln.strip()]
    for line in lines:
        if line == "好家伙":
            add("haojiahuo")
        if line in ("？", "???", "？？？"):
            add("question_marks")
        if line == "。。。":
            add("ellipsis")

    turns = count_user_messages_in_session(db, session_id)
    if turns >= 20:
        add("chat_20")
    if turns > 60:
        add("chat_60")

    return unlocked


def unlocks_after_feedback(
    db: Session, user: User, *, rating: str | None, cleared: bool
) -> list[dict]:
    unlocked: list[dict] = []
    if cleared:
        return unlocked

    def add(aid: str) -> None:
        item = try_unlock(db, user, aid)
        if item:
            unlocked.append(item)

    if rating == "up":
        add("like_once")
        if count_user_feedback(db, user, rating="up") > 5:
            add("like_five")
    elif rating == "down":
        add("dislike_once")
        if count_user_feedback(db, user, rating="down") > 5:
            add("dislike_five")
    return unlocked
