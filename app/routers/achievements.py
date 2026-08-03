"""成就 API：用户查看 / 客户端事件 / 管理台。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.dependencies import get_current_admin, get_current_user, get_db
from app.models.user import User
from app.schemas import (
    AchievementEventRequest,
    AchievementEventResponse,
    AchievementListResponse,
    AchievementUnlockedItem,
    AdminAchievementCatalogItem,
    AdminAchievementCatalogResponse,
    AdminAchievementGrantRequest,
    AdminAchievementGrantResponse,
    AdminAchievementListResponse,
)
from app.services.achievements import (
    ACHIEVEMENT_CATALOG,
    CLIENT_EVENTS,
    get_achievement_def,
    handle_client_event,
    list_admin_achievements,
    list_user_achievements,
    try_unlock,
)
from app.services.admin_audit import log_admin_action
from app.services.auth_service import get_user_by_username

router = APIRouter(prefix="/api/achievements", tags=["achievements"])


@router.get("/me", response_model=AchievementListResponse)
def get_my_achievements(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    data = list_user_achievements(db, user)
    return AchievementListResponse(
        completed_count=data["completed_count"],
        items=[AchievementUnlockedItem(**it) for it in data["items"]],
    )


@router.post("/events", response_model=AchievementEventResponse)
def post_achievement_event(
    body: AchievementEventRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ev = (body.event or "").strip()
    if ev not in CLIENT_EVENTS:
        raise HTTPException(status_code=400, detail="未知成就事件")
    unlocked = handle_client_event(db, user, ev)
    return AchievementEventResponse(
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked]
    )


@router.get("/admin/catalog", response_model=AdminAchievementCatalogResponse)
def get_admin_achievement_catalog(
    _admin: User = Depends(get_current_admin),
):
    """成就目录（供管理台下拉选择）。"""
    return AdminAchievementCatalogResponse(
        items=[
            AdminAchievementCatalogItem(
                id=a["id"],
                name=a["name"],
                flavor=a["flavor"],
                condition=a["condition"],
            )
            for a in ACHIEVEMENT_CATALOG
        ]
    )


@router.get("/admin", response_model=AdminAchievementListResponse)
def get_admin_achievements(
    username: str | None = Query(default=None),
    achievement_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    data = list_admin_achievements(
        db, username=username, achievement_id=achievement_id, limit=limit
    )
    return AdminAchievementListResponse(**data)


@router.post("/admin/grant", response_model=AdminAchievementGrantResponse)
def post_admin_grant_achievement(
    body: AdminAchievementGrantRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """管理员指定用户立刻获得某成就（未弹过窗则下次心跳会弹出）。"""
    username = (body.username or "").strip()
    achievement_id = (body.achievement_id or "").strip()
    if not username or not achievement_id:
        raise HTTPException(status_code=400, detail="请指定用户与成就")

    meta = get_achievement_def(achievement_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="成就不存在")

    target = get_user_by_username(db, username)
    if target is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    unlocked = try_unlock(db, target, achievement_id)
    if unlocked is None:
        log_admin_action(
            db,
            admin=admin,
            action="achievement_grant",
            target_type="user",
            target_id=target.username,
            detail=f"成就已拥有：{meta['name']}（{achievement_id}）",
        )
        return AdminAchievementGrantResponse(
            username=target.username,
            achievement_id=achievement_id,
            already_had=True,
            message=f"「{target.username}」已拥有成就「{meta['name']}」",
        )

    log_admin_action(
        db,
        admin=admin,
        action="achievement_grant",
        target_type="user",
        target_id=target.username,
        detail=f"授予成就：{meta['name']}（{achievement_id}）",
    )
    return AdminAchievementGrantResponse(
        username=target.username,
        achievement_id=achievement_id,
        already_had=False,
        message=f"已授予「{target.username}」成就「{meta['name']}」",
        unlocked=AchievementUnlockedItem(**unlocked),
    )
