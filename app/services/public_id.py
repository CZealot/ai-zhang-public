"""对外用户 ID（6 位数字）分配与校验码。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.site_setting import SiteSetting
from app.models.user import User

ADMIN_PUBLIC_ID = "000000"
SEQ_KEY = "public_id_next"
# 下一位可分配序号（整数）；000000 保留给管理员，普通用户从 000001 起
DEFAULT_NEXT_SEQ = 1
# 一次性迁移标记：管理员 ID 从 000001 改为 000000，其余顺位前移
MIGRATE_ADMIN_ZERO_KEY = "public_id_admin_zero_v2"


def luhn_check_digit(digits: str) -> str:
    """对纯数字串计算使整体通过 Luhn 的一位校验码。"""
    s = "".join(ch for ch in (digits or "") if ch.isdigit())
    if not s:
        return "0"

    def checksum(num: str) -> int:
        total = 0
        rev = num[::-1]
        for i, ch in enumerate(rev):
            n = int(ch)
            if i % 2 == 1:
                n *= 2
                if n > 9:
                    n -= 9
            total += n
        return total % 10

    for d in range(10):
        if checksum(s + str(d)) == 0:
            return str(d)
    return "0"


def public_id_with_check(public_id: str) -> str:
    """6 位 ID + 1 位校验码（共 7 位），供提示词识别。"""
    pid = normalize_public_id(public_id)
    if not pid:
        return ""
    return pid + luhn_check_digit(pid)


def verify_public_id_with_check(raw: str) -> bool:
    text = (raw or "").strip()
    if len(text) != 7 or not text.isdigit():
        return False
    body, check = text[:6], text[6]
    return luhn_check_digit(body) == check


def normalize_public_id(raw: str | None) -> str | None:
    text = (raw or "").strip()
    if len(text) == 7 and text.isdigit() and verify_public_id_with_check(text):
        return text[:6]
    if len(text) == 6 and text.isdigit():
        return text
    return None


def format_public_id(seq: int) -> str:
    if seq < 0 or seq > 999999:
        raise ValueError("public id seq out of range")
    return f"{seq:06d}"


def _get_next_seq(db: Session) -> int:
    row = db.get(SiteSetting, SEQ_KEY)
    if row is None:
        for obj in db.new:
            if isinstance(obj, SiteSetting) and obj.key == SEQ_KEY:
                row = obj
                break
    if row is None or not (row.value or "").strip().isdigit():
        return DEFAULT_NEXT_SEQ
    return max(DEFAULT_NEXT_SEQ, int(row.value.strip()))


def _set_next_seq(db: Session, value: int) -> None:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    row = db.get(SiteSetting, SEQ_KEY)
    if row is None:
        for obj in db.new:
            if isinstance(obj, SiteSetting) and obj.key == SEQ_KEY:
                row = obj
                break
    if row is None:
        row = SiteSetting(key=SEQ_KEY, value=str(value), updated_at=now)
        db.add(row)
    else:
        row.value = str(value)
        row.updated_at = now
    # 同一事务内多次分配时必须立刻可见，避免重复 INSERT 同一 key
    db.flush()


def _migration_flag_done(db: Session) -> bool:
    row = db.get(SiteSetting, MIGRATE_ADMIN_ZERO_KEY)
    return bool(row and (row.value or "").strip() == "1")


def _set_migration_flag(db: Session) -> None:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    row = db.get(SiteSetting, MIGRATE_ADMIN_ZERO_KEY)
    if row is None:
        row = SiteSetting(key=MIGRATE_ADMIN_ZERO_KEY, value="1", updated_at=now)
    else:
        row.value = "1"
        row.updated_at = now
    db.add(row)
    db.flush()


def migrate_admin_id_to_zero(db: Session) -> None:
    """
    一次性：管理员 → 000000，其余已有用户 ID 各减 1（向前顺位）。
    可修复半完成状态（已有 000000 但缺少 000001、其余仍为 000002+）。
    """
    users = list(db.scalars(select(User)).all())
    holders = [
        u
        for u in users
        if (u.public_id or "").strip().isdigit()
        and len((u.public_id or "").strip()) == 6
    ]
    if not holders:
        _set_migration_flag(db)
        return

    pids = {(u.public_id or "").strip() for u in holders}
    has_zero = ADMIN_PUBLIC_ID in pids
    has_one = "000001" in pids
    half_done = has_zero and (not has_one) and any(
        (not bool(u.is_admin)) and int(u.public_id) >= 2 for u in holders
    )
    classic = (not has_zero) and any(
        bool(u.is_admin) and (u.public_id or "").strip() == "000001" for u in holders
    )

    if has_zero and has_one and not half_done:
        _set_migration_flag(db)
        return
    if _migration_flag_done(db) and has_zero and not half_done:
        return
    if not classic and not half_done:
        _set_migration_flag(db)
        return

    snapshot = [(u, int(u.public_id)) for u in holders]
    for u, _old in snapshot:
        u.public_id = None
        db.add(u)
    db.flush()

    max_assigned = 0
    admin_assigned = False
    for u, old in sorted(snapshot, key=lambda x: x[1]):
        # 主管理员（旧 000001 或已是 000000）→ 000000
        if bool(u.is_admin) and old in (0, 1) and not admin_assigned:
            u.public_id = ADMIN_PUBLIC_ID
            db.add(u)
            admin_assigned = True
            continue

        new_num = old - 1
        if new_num < 1:
            new_num = 1
        u.public_id = format_public_id(new_num)
        db.add(u)
        max_assigned = max(max_assigned, new_num)

    if not admin_assigned:
        primary = next((u for u, _ in snapshot if bool(u.is_admin)), None)
        if primary is not None:
            # 若误占了普通号，腾出后再设管理员号
            if primary.public_id and primary.public_id != ADMIN_PUBLIC_ID:
                occupied = int(primary.public_id)
                max_assigned = max(max_assigned, occupied)
            primary.public_id = ADMIN_PUBLIC_ID
            db.add(primary)

    nxt = _get_next_seq(db)
    desired = max(max_assigned + 1, DEFAULT_NEXT_SEQ)
    if nxt > 1:
        desired = max(desired, nxt - 1)
    _set_next_seq(db, desired)
    _set_migration_flag(db)


def get_user_by_public_id(db: Session, public_id: str) -> User | None:
    pid = normalize_public_id(public_id)
    if not pid:
        return None
    return db.scalars(select(User).where(User.public_id == pid)).first()


def assign_public_id(db: Session, user: User, *, commit: bool = False) -> str | None:
    """
    为已通过邀请验证的正式用户分配不可变 6 位 ID。
    管理员固定 000000；其余按全局序号递增，已删除 ID 永不回收。
    已有 public_id 则原样返回。
    """
    if getattr(user, "public_id", None):
        return user.public_id
    if not bool(getattr(user, "invite_verified", False)) and not bool(
        getattr(user, "is_admin", False)
    ):
        return None

    if bool(getattr(user, "is_admin", False)):
        existing_admin = db.scalars(
            select(User).where(User.public_id == ADMIN_PUBLIC_ID)
        ).first()
        if existing_admin is not None and existing_admin.id != user.id:
            # 000000 已被占用：该管理员走普通序号
            pass
        else:
            user.public_id = ADMIN_PUBLIC_ID
            db.add(user)
            # 确保普通用户序号至少从 1 起
            nxt = _get_next_seq(db)
            if nxt < 1:
                _set_next_seq(db, 1)
            if commit:
                db.commit()
                db.refresh(user)
            return user.public_id

    # 普通正式用户 / 非首位管理员
    while True:
        seq = _get_next_seq(db)
        if seq < 1:
            seq = 1
        candidate = format_public_id(seq)
        _set_next_seq(db, seq + 1)
        taken = db.scalars(select(User).where(User.public_id == candidate)).first()
        if taken is None and candidate != ADMIN_PUBLIC_ID:
            user.public_id = candidate
            db.add(user)
            if commit:
                db.commit()
                db.refresh(user)
            return user.public_id
        # 碰撞则继续下一个（理论仅迁移异常时）


def ensure_admin_public_id(db: Session, user: User) -> None:
    """确保主管理员持有 000000。"""
    if not bool(getattr(user, "is_admin", False)):
        return
    if user.public_id == ADMIN_PUBLIC_ID:
        return
    holder = db.scalars(select(User).where(User.public_id == ADMIN_PUBLIC_ID)).first()
    if holder is None:
        user.public_id = ADMIN_PUBLIC_ID
        db.add(user)
