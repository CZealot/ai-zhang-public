from fastapi import APIRouter

from app import __version__
from app.config import get_settings
from app.database import check_db_connection
from app.services.llm import is_llm_configured
from app.services.prompt import load_persona_text

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    settings = get_settings()
    db_ok = check_db_connection()
    llm_ok = is_llm_configured()
    persona_ok = bool(load_persona_text().strip())
    status = "ok" if db_ok and llm_ok and persona_ok else "degraded"
    return {
        "status": status,
        "app": "AI镜像聊天助手",
        "version": __version__,
        "env": settings.app_env,
        "db": "ok" if db_ok else "error",
        "llm": "configured" if llm_ok else "not_configured",
        "llm_model": settings.llm_model if llm_ok else None,
        "llm_thinking_enabled": settings.llm_thinking_enabled,
        "persona_loaded": persona_ok,
        "persona_file": str(settings.persona_path),
    }
