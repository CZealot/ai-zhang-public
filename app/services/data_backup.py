"""运行中定期备份 data 目录（滚动覆盖同一份快照）。"""

from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path

from app.config import PROJECT_ROOT, get_settings

logger = logging.getLogger(__name__)

BACKUP_INTERVAL_SEC = 30 * 60
_stop = threading.Event()
_thread: threading.Thread | None = None


def data_dir() -> Path:
    """解析 SQLite 所在 data 目录。"""
    url = get_settings().database_url
    prefix = "sqlite:///"
    if url.startswith(prefix):
        raw = url[len(prefix) :]
        if raw and raw != ":memory:":
            path = Path(raw)
            if not path.is_absolute():
                path = (PROJECT_ROOT / path).resolve()
            return path.parent
    return (PROJECT_ROOT / "data").resolve()


def backup_dir() -> Path:
    return (PROJECT_ROOT / "data_backup").resolve()


def run_backup_once() -> Path | None:
    """复制 data → data_backup（先写临时目录再替换，保证一份完整快照）。"""
    src = data_dir()
    if not src.is_dir():
        logger.warning("data backup skipped: missing %s", src)
        return None
    dest = backup_dir()
    tmp = dest.parent / f"{dest.name}.tmp"
    try:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        tmp.rename(dest)
        logger.info("data backup ok -> %s", dest)
        return dest
    except Exception:
        logger.exception("data backup failed")
        shutil.rmtree(tmp, ignore_errors=True)
        return None


def _loop() -> None:
    # 启动后先立即备份一次
    run_backup_once()
    while not _stop.wait(BACKUP_INTERVAL_SEC):
        run_backup_once()


def start_backup_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="data-backup", daemon=True)
    _thread.start()
    logger.info("data backup scheduler started interval=%ss", BACKUP_INTERVAL_SEC)


def stop_backup_scheduler() -> None:
    _stop.set()
