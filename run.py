"""启动AI镜像聊天助手服务。用法：python run.py"""

import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    print(f"AI镜像聊天助手启动中 → http://{settings.host}:{settings.port}/")
    print(f"对话记录页     → http://{settings.host}:{settings.port}/sessions")
    print(f"健康检查       → http://{settings.host}:{settings.port}/health")
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.is_development,
    )


if __name__ == "__main__":
    main()
