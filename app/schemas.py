from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.services.username_rules import USERNAME_RULE_TEXT, validate_username


class OkResponse(BaseModel):
    ok: bool = True


class AchievementUnlockedItem(BaseModel):
    id: str
    name: str
    flavor: str
    condition: str
    unlocked_at: str | None = None


class AchievementListResponse(BaseModel):
    completed_count: int = 0
    items: list[AchievementUnlockedItem] = Field(default_factory=list)


class AchievementEventRequest(BaseModel):
    event: str = Field(..., min_length=1, max_length=64)


class AchievementEventResponse(BaseModel):
    ok: bool = True
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class AdminAchievementItem(BaseModel):
    username: str
    user_id: str
    achievement_id: str
    name: str
    flavor: str = ""
    condition: str = ""
    unlocked_at: str


class AdminAchievementCatalogItem(BaseModel):
    id: str
    name: str
    flavor: str = ""
    condition: str = ""


class AdminAchievementCatalogResponse(BaseModel):
    items: list[AdminAchievementCatalogItem] = Field(default_factory=list)


class AdminAchievementListResponse(BaseModel):
    total_unlocks: int = 0
    unique_users: int = 0
    catalog_size: int = 0
    mode: str = "idle"
    filter_label: str = ""
    catalog: list[AdminAchievementCatalogItem] = Field(default_factory=list)
    items: list[AdminAchievementItem] = Field(default_factory=list)


class AdminAchievementGrantRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    achievement_id: str = Field(..., min_length=1, max_length=64)


class AdminAchievementGrantResponse(BaseModel):
    ok: bool = True
    username: str
    achievement_id: str
    already_had: bool = False
    message: str = ""
    unlocked: AchievementUnlockedItem | None = None


class AuthRegisterRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=16, description="昵称")
    password: str = Field(..., min_length=4, max_length=64, description="密码")

    @field_validator("username")
    @classmethod
    def _username_ok(cls, v: str) -> str:
        try:
            return validate_username(v)
        except ValueError as exc:
            raise ValueError(USERNAME_RULE_TEXT) from exc


class AuthLoginRequest(BaseModel):
    username: str = Field(
        ..., min_length=1, max_length=16, description="用户ID（6位）或昵称"
    )
    password: str = Field(..., min_length=4, max_length=64)

    @field_validator("username")
    @classmethod
    def _username_trim(cls, v: str) -> str:
        name = (v or "").strip()
        if not name:
            raise ValueError("请输入用户ID或昵称")
        return name


class UserPreferences(BaseModel):
    reply_speed: Literal["fast", "slow", "very_slow"] = "slow"
    typing_position: Literal["in_chat", "topbar"] = "in_chat"
    autofocus_keyboard: bool = True
    theme: Literal["light", "dark"] = "light"


class UserPreferencesUpdateRequest(BaseModel):
    reply_speed: Literal["fast", "slow", "very_slow"] | None = None
    typing_position: Literal["in_chat", "topbar"] | None = None
    autofocus_keyboard: bool | None = None
    theme: Literal["light", "dark"] | None = None


class UserPreferencesResponse(BaseModel):
    preferences: UserPreferences
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class AuthUserResponse(BaseModel):
    id: str
    username: str
    is_admin: bool = False
    invite_verified: bool = False
    public_id: str | None = None
    public_id_checked: str | None = None
    username_needs_change: bool = False
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)
    preferences: UserPreferences | None = None
    preferences_customized: bool = False


class AuthTokenResponse(BaseModel):
    token: str
    user: AuthUserResponse


class ChatInitRequest(BaseModel):
    """创建新会话。user_id 由登录态决定，忽略客户端伪造。"""

    pass


class ChatInitResponse(BaseModel):
    session_id: str
    message_id: str
    welcome: str
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="用户消息")
    session_id: str | None = Field(
        default=None,
        description="会话 ID；不传则自动创建，传同一 ID 可继续对话",
    )


class HistoryMessage(BaseModel):
    message_id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: str
    source: str | None = None
    feedback_rating: Literal["up", "down"] | None = Field(
        default=None,
        description="助手消息反馈；未标记为 null",
    )


class ChatResponse(BaseModel):
    session_id: str
    message_id: str
    user_message_id: str | None = Field(
        default=None,
        description="本轮用户消息 ID，用于撤回",
    )
    answer: str
    source: str = Field(description="回复来源：llm / fallback / welcome / policy")
    history: list[HistoryMessage]
    detention: bool = Field(
        default=False,
        description="是否因连续违禁触发十五分钟禁闭弹窗",
    )
    detention_message: str | None = None
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class ChatRecallRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=36)
    message_id: str = Field(
        ...,
        min_length=1,
        max_length=36,
        description="要撤回的用户消息 ID",
    )


class ChatRecallResponse(BaseModel):
    ok: bool = True
    session_id: str
    recalled_message_id: str
    content: str = Field(description="被撤回的用户原文，便于回填输入框")
    deleted_count: int = 0
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class ChatFeedbackRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=36)
    message_id: str = Field(..., min_length=1, max_length=36)
    rating: Literal["up", "down"]
    reason: str | None = Field(default=None, max_length=128)
    comment: str | None = Field(default=None, max_length=1000)


class ChatFeedbackResponse(BaseModel):
    ok: bool = True
    feedback_id: str | None = None
    message_id: str
    rating: Literal["up", "down"] | None = None
    cleared: bool = False
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class SessionHistoryResponse(BaseModel):
    session_id: str
    user_id: str
    messages: list[HistoryMessage]


class SessionFeedbackItem(BaseModel):
    feedback_id: str
    message_id: str
    rating: Literal["up", "down"]
    reason: str | None = None
    comment: str | None = None
    updated_at: str
    content_preview: str | None = None
    source: str | None = None


class SessionFeedbackResponse(BaseModel):
    session_id: str
    up_count: int = 0
    down_count: int = 0
    unmarked_assistant_count: int = 0
    items: list[SessionFeedbackItem] = Field(default_factory=list)


class SessionSaveHistoryResponse(BaseModel):
    ok: bool = True
    session_id: str
    user_id: str
    relative_path: str
    overwritten: bool
    message_count: int
    saved_at: str
    up_count: int = 0
    down_count: int = 0
    unmarked_assistant_count: int = 0


class SessionSummary(BaseModel):
    session_id: str
    user_id: str
    username: str | None = Field(
        default=None, description="展示用昵称；user_id 为账号内部 UUID"
    )
    message_count: int
    last_message_at: str | None = None
    created_at: str | None = None
    title: str | None = Field(
        default=None,
        description="会话标题（自定义或首条用户消息摘要）",
    )
    custom_title: bool = False


class SessionListResponse(BaseModel):
    sessions: list[SessionSummary]


class SessionRenameRequest(BaseModel):
    title: str = Field(..., max_length=64, description="会话名称；空字符串表示恢复自动标题")


class SessionRenameResponse(BaseModel):
    ok: bool = True
    session_id: str
    title: str | None = None
    custom_title: bool = False
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class ChangeUsernameRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=16)

    @field_validator("username")
    @classmethod
    def _username_ok(cls, v: str) -> str:
        try:
            return validate_username(v)
        except ValueError as exc:
            raise ValueError(USERNAME_RULE_TEXT) from exc


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=4, max_length=64)
    new_password: str = Field(..., min_length=4, max_length=64)


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=64)


class FeedbackGlobalItem(BaseModel):
    feedback_id: str
    session_id: str
    message_id: str
    user_id: str | None = None
    rating: Literal["up", "down"]
    updated_at: str
    content_preview: str | None = None


class FeedbackGlobalStatsResponse(BaseModel):
    up_count: int = 0
    down_count: int = 0
    total: int = 0
    items: list[FeedbackGlobalItem] = Field(default_factory=list)


class UserSummary(BaseModel):
    username: str
    session_count: int
    message_count: int
    last_active_at: str | None = None
    has_account: bool = True
    is_banned: bool = False
    is_admin: bool = False
    is_online: bool = False
    login_blocked_until: str | None = None
    admin_remark: str | None = None
    content_flagged: bool = False
    content_strike_count: int = 0
    invite_verified: bool = False
    login_block_reason: str | None = None
    hourly_rate_limited: bool = False
    public_id: str | None = None
    username_needs_change: bool = False


class UserRemarkRequest(BaseModel):
    remark: str | None = Field(default=None, max_length=128)


class OwnerStatusCreateRequest(BaseModel):
    kind: Literal["minor", "major"]
    content: str = Field(..., min_length=1, max_length=2000)


class OwnerStatusUpdateRequest(BaseModel):
    kind: Literal["minor", "major"] | None = None
    content: str | None = Field(default=None, min_length=1, max_length=2000)


class OwnerStatusItem(BaseModel):
    id: str
    kind: str
    kind_label: str
    content: str
    created_at: str
    updated_at: str
    expires_at: str | None = None


class OwnerStatusListResponse(BaseModel):
    items: list[OwnerStatusItem]
    purged: int = 0


class OwnerStatusMutationResponse(BaseModel):
    ok: bool = True
    item: OwnerStatusItem
    message: str = ""


class VersionNoteCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    content: str = Field(..., min_length=1, max_length=8000)


class VersionNoteItem(BaseModel):
    id: str
    title: str
    content: str
    admin_username: str
    created_at: str


class VersionNoteListResponse(BaseModel):
    items: list[VersionNoteItem]


class VersionNotePublishResponse(BaseModel):
    ok: bool = True
    note: VersionNoteItem
    message: str = ""


class UserListResponse(BaseModel):
    users: list[UserSummary]


class ForgotPasswordRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=16)

    @field_validator("username")
    @classmethod
    def _trim(cls, v: str) -> str:
        name = (v or "").strip()
        if not name:
            raise ValueError("请输入昵称")
        return name


class ForgotPasswordResponse(BaseModel):
    ok: bool = True
    message: str


class PasswordResetItem(BaseModel):
    id: str
    username: str
    status: str
    created_at: str
    resolved_at: str | None = None


class PasswordResetListResponse(BaseModel):
    items: list[PasswordResetItem]


class OnlineUserItem(BaseModel):
    username: str
    user_id: str
    last_seen_at: str
    is_admin: bool = False


class OnlineUserListResponse(BaseModel):
    users: list[OnlineUserItem]


class ModerationActionResponse(BaseModel):
    ok: bool = True
    username: str
    message: str | None = None
    login_blocked_until: str | None = None
    tokens_revoked: int = 0
    new_password: str | None = None
    hourly_rate_limited: bool | None = None


class DeleteUserResponse(BaseModel):
    ok: bool = True
    deleted: str = "user"
    username: str
    had_account: bool = False
    session_count: int = 0
    message_count: int = 0
    token_count: int = 0


class DeleteSessionResponse(BaseModel):
    ok: bool = True
    deleted: str = "session"
    session_id: str
    user_id: str
    message_count: int = 0
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class AnnotationCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    message_id: str | None = Field(default=None, max_length=36)


class AnnotationUpdateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class AnnotationItem(BaseModel):
    id: str
    session_id: str
    message_id: str | None = None
    admin_username: str
    content: str
    created_at: str
    updated_at: str


class AnnotationListResponse(BaseModel):
    items: list[AnnotationItem]


class NoticeCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)


class NoticeItem(BaseModel):
    id: str
    username: str
    admin_username: str
    content: str
    created_at: str
    read_at: str | None = None


class NoticeListResponse(BaseModel):
    items: list[NoticeItem]


class AnnouncementCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class AnnouncementItem(BaseModel):
    id: str
    admin_username: str
    content: str
    created_at: str
    recipient_count: int = 0
    read_count: int = 0


class AnnouncementListResponse(BaseModel):
    items: list[AnnouncementItem]


class AnnouncementPublishResponse(BaseModel):
    ok: bool = True
    announcement: AnnouncementItem
    message: str = ""


class UserAnnouncementItem(BaseModel):
    id: str
    announcement_id: str
    admin_username: str
    content: str
    created_at: str
    read_at: str | None = None


class UserAnnouncementListResponse(BaseModel):
    items: list[UserAnnouncementItem]


class HeartbeatResponse(BaseModel):
    user: AuthUserResponse
    notices: list[NoticeItem] = Field(default_factory=list)
    announcements: list[UserAnnouncementItem] = Field(default_factory=list)
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class VerifyPasswordRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=64)
    egg_kind: Literal["classic", "coffee", "glitch"] = "classic"


class VerifyPasswordResponse(BaseModel):
    ok: bool = True
    egg_kind: str = "classic"
    redirect_url: str | None = "https://chat.deepseek.com/"
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class GlitchEggResponse(BaseModel):
    ok: bool = True
    message: str
    login_blocked_until: str | None = None
    ban_seconds: int = 180
    tokens_revoked: int = 0
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class ChatFeedbackClearRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=36)
    message_id: str = Field(..., min_length=1, max_length=36)


class SearchHit(BaseModel):
    message_id: str
    session_id: str
    user_id: str
    username: str | None = None
    role: str
    content_preview: str
    created_at: str | None = None
    session_title: str | None = None


class SearchResponse(BaseModel):
    query: str
    total: int
    items: list[SearchHit] = Field(default_factory=list)


class SessionExportTextResponse(BaseModel):
    ok: bool = True
    session_id: str
    format: str
    filename: str
    content: str
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class AuditLogItem(BaseModel):
    id: str
    admin_username: str
    action: str
    action_label: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    detail: str | None = None
    created_at: str


class AuditLogListResponse(BaseModel):
    items: list[AuditLogItem]


class LlmUsageBucket(BaseModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0
    est_cost_cny: float = 0.0


class LlmUsageRecentItem(BaseModel):
    created_at: str
    username: str | None = None
    session_id: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0
    est_cost_cny: float = 0.0


class LlmUsageSummaryResponse(BaseModel):
    model: str = ""
    official_usage_url: str = "https://platform.deepseek.com/usage"
    price_input_cache_hit_per_million_cny: float = 0.02
    price_input_cache_miss_per_million_cny: float = 1.0
    price_input_per_million_cny: float = 0.0
    price_output_per_million_cny: float = 0.0
    today: LlmUsageBucket
    last_7_days: LlmUsageBucket
    all_time: LlmUsageBucket
    recent: list[LlmUsageRecentItem] = Field(default_factory=list)


class SuggestionCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class SuggestionItem(BaseModel):
    id: str
    username: str
    content: str
    created_at: str
    read_at: str | None = None
    unlocked_achievements: list[AchievementUnlockedItem] = Field(default_factory=list)


class SuggestionListResponse(BaseModel):
    items: list[SuggestionItem]


class EasterEggUserItem(BaseModel):
    username: str
    trigger_count: int
    first_triggered_at: str | None = None
    last_triggered_at: str | None = None


class EasterEggStatsResponse(BaseModel):
    kind: str = "classic"
    kind_label: str = "原彩蛋（DeepSeek）"
    unique_users: int
    total_triggers: int
    items: list[EasterEggUserItem] = Field(default_factory=list)


class EasterEggAllStatsResponse(BaseModel):
    eggs: list[EasterEggStatsResponse] = Field(default_factory=list)


class InviteCodeCreateRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=64, description="管理员登录密码")


class InviteCodeItem(BaseModel):
    id: str
    code: str
    created_at: str
    created_by: str
    bound: bool = False
    bound_username: str | None = None
    bound_at: str | None = None
    expires_at: str | None = None
    fail_count: int = 0


class InviteCodeListResponse(BaseModel):
    items: list[InviteCodeItem]
    purged: int = 0


class InviteCodeCreateResponse(BaseModel):
    ok: bool = True
    item: InviteCodeItem
    message: str = "已生成邀请码"


class RedeemInviteRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, max_length=32, description="邀请码")


class InviteRequestCreateRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500, description="申请说明")


class InviteRequestItem(BaseModel):
    id: str
    user_id: str
    username: str
    note: str | None = None
    status: str
    invite_code: str | None = None
    admin_message: str | None = None
    created_at: str
    resolved_at: str | None = None
    resolved_by: str | None = None


class InviteRequestListResponse(BaseModel):
    items: list[InviteRequestItem]


class InviteRequestRejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500, description="拒绝原因")


class InviteRequestApproveRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=64, description="管理员登录密码")


class InviteRequestActionResponse(BaseModel):
    ok: bool = True
    request: InviteRequestItem
    message: str = ""


class BannerResponse(BaseModel):
    content: str
    updated_at: str | None = None


class BannerUpdateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=500)


class BroadcastNoticeRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)


class BroadcastNoticeResponse(BaseModel):
    ok: bool = True
    sent: int = 0
    online_total: int = 0
    message: str = ""
