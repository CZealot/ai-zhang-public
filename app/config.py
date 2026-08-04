from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8100
    api_key: str | None = None
    database_url: str = "sqlite:///./data/ai_zhang.db"

    # DeepSeek V4 Flash（OpenAI 兼容）
    llm_api_base: str = "https://api.deepseek.com/v1"
    llm_api_key: str | None = None
    llm_model: str = "deepseek-v4-flash"
    llm_thinking_enabled: bool = False
    llm_timeout_seconds: int = 90
    # 上游繁忙（503/502/429）时自动重试：总尝试次数含首次；退避约 backoff * attempt 秒
    llm_retry_max_attempts: int = 3
    llm_retry_backoff_seconds: float = 1.5
    llm_max_tokens: int = 2048
    llm_temperature: float = 0.85
    # DeepSeek V4 Flash 官方单价（元 / 百万 tokens）
    # https://platform.deepseek.com/usage
    llm_price_input_cache_hit_per_million_cny: float = 0.02
    llm_price_input_cache_miss_per_million_cny: float = 1.0
    llm_price_output_per_million_cny: float = 2.0
    # 兼容旧 .env：未拆缓存命中时，按「未命中」单价估算输入
    llm_price_input_per_million_cny: float = 1.0

    history_max_turns: int = 40
    message_max_length: int = 2000
    welcome_message: str = (
        "嗨，我是AI镜像聊天助手。不是本人哈，就是个陪聊的镜像。。。有事直接说"
    )
    persona_file: str = "_persona_extract.txt"
    # 逗号分隔的管理员昵称（启动时写入 users.is_admin）；默认主人账号
    admin_usernames: str = "DemoAdmin"

    @property
    def is_development(self) -> bool:
        return self.app_env.lower() == "development"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key and self.llm_api_key.strip())

    @property
    def persona_path(self) -> Path:
        path = Path(self.persona_file)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path

    @property
    def admin_username_set(self) -> set[str]:
        names = {
            part.strip()
            for part in (self.admin_usernames or "").split(",")
            if part.strip()
        }
        return names or {"DemoAdmin"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
