"""Guards against model replies that are not meant for the person.

Smaller OpenAI-compatible models sometimes write code, internal context or a
tool call as plain text instead of actually calling a tool.
"""

from __future__ import annotations

import re

_THINK_RE = re.compile(r"<think>.*?</think>|\A.*?</think>", re.DOTALL | re.IGNORECASE)
_CONTEXT_RE = re.compile(r"\[Contexte interne.*", re.DOTALL | re.IGNORECASE)
_LEAK_RE = re.compile(
    r"\[Contexte interne|```(?:python|py)\b|<tool_call|go\.Figure\(|\bpx\.\w+\("
    r"|\bfig\.(?:update|add)_\w+|\"(?:dataset_id|chart_id)\"\s*:",
    re.IGNORECASE,
)


def is_leak(text: str) -> bool:
    return bool(_LEAK_RE.search(_THINK_RE.sub("", text)))


def clean_reply(text: str) -> str:
    """Return the part of a reply that can be shown; empty if nothing is safe."""
    text = _CONTEXT_RE.sub("", _THINK_RE.sub("", text)).strip()
    return "" if _LEAK_RE.search(text) else text
