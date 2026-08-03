"""助手回复后处理：去括号动作描写、去 Markdown 痕迹、规范省略号与多气泡、减轻句号。"""

from __future__ import annotations

import re

# 全角/半角括号内的短内容（常见舞台指示），整段删掉
_STAGE_PAREN = re.compile(r"[（(][^（）()\n]{0,30}[）)]")

# 句末切开：！； 后切开；单句号后切开但不动「。。。」内部；？ 后非？时切开
_SENTENCE_END = re.compile(r"(?<=[！；])|(?<=。)(?!。)|(?<=？)(?=[^？])")

# 长于该长度的单行视为「长段落气泡」，不再按句号切开
_LONG_BUBBLE_CHARS = 42


def normalize_ellipsis(text: str) -> str:
    """所有省略号统一为「。。。」（三个句号）。"""
    if not text:
        return ""
    # Unicode 省略号 …
    out = text.replace("…", "。。。")
    # ASCII 三点及以上
    out = re.sub(r"\.{3,}", "。。。", out)
    # 连续两个及以上中文句号 → 恰好三个
    out = re.sub(r"。{2,}", "。。。", out)
    return out


def scrub_stage_directions(text: str) -> str:
    """去掉（伸个懒腰）（警觉）一类括号动作/情绪描写。"""
    cleaned = _STAGE_PAREN.sub("", text or "")
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def scrub_markdown(text: str) -> str:
    """去掉常见 Markdown 标记（聊天页按纯文本展示，加粗/列表会露馅）。"""
    out = text or ""
    # 配对加粗/斜体
    out = re.sub(r"\*\*([^*]+?)\*\*", r"\1", out, flags=re.DOTALL)
    out = re.sub(r"__([^_]+?)__", r"\1", out, flags=re.DOTALL)
    out = re.sub(r"(?<!\w)\*([^*\n]+?)\*(?!\w)", r"\1", out)
    # 行内代码、链接
    out = re.sub(r"`([^`]+)`", r"\1", out)
    out = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", out)
    # 标题 / 无序与有序列表前缀
    out = re.sub(r"(?m)^#{1,6}\s+", "", out)
    out = re.sub(r"(?m)^\s*[-*+]\s+", "", out)
    out = re.sub(r"(?m)^\s*\d+\.\s+", "", out)
    # 残留的成对/半截 ** __
    out = out.replace("**", "").replace("__", "")
    # 模型常把闭引号单独换行：合并回上一行
    out = re.sub(r"\n([」』”\"'])", r"\1", out)
    return out


def _split_sentence_chunks(text: str) -> list[str]:
    # 长段落：整段保留为一个气泡（偶尔的完整长气泡）
    if len(text) >= _LONG_BUBBLE_CHARS:
        return [text]
    parts = [p.strip() for p in _SENTENCE_END.split(text) if p and p.strip()]
    if len(parts) >= 2:
        return parts
    return [text] if text else []


def _lighten_trailing_period(line: str) -> str:
    """短气泡去掉句末单句号；保留「。。。」与长段落中的句号。"""
    if not line:
        return line
    if line.endswith("。。。"):
        return line
    # 长段落气泡：保留句号
    if len(line) >= _LONG_BUBBLE_CHARS:
        return line
    # 仅去掉末尾一个「。」（不是「。。」）
    if line.endswith("。") and not line.endswith("。。"):
        return line[:-1]
    return line


def split_bubble_lines(text: str, *, max_bubbles: int = 5) -> list[str]:
    """将助手回复拆成多条短气泡文本。"""
    raw = normalize_ellipsis(scrub_markdown(scrub_stage_directions(text)))
    if not raw:
        return []

    chunks: list[str] = []
    if "\n" in raw:
        for line in raw.splitlines():
            line = line.strip()
            if line:
                chunks.extend(_split_sentence_chunks(line))
    else:
        chunks = _split_sentence_chunks(raw)

    if not chunks:
        return [raw]
    return [_lighten_trailing_period(c) for c in chunks[:max_bubbles]]


def normalize_assistant_answer(text: str) -> str:
    """落库用：规范省略号；多气泡换行；清除舞台指示与 Markdown；减轻短句句号。"""
    parts = split_bubble_lines(text)
    if not parts:
        return normalize_ellipsis(scrub_markdown((text or "").strip()))
    return "\n".join(parts)
