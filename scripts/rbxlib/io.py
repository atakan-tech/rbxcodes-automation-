"""JSON read/write helpers. Files stay untouched when the payload is identical."""

from __future__ import annotations

import json
from pathlib import Path


def load_json(path, default):
    file_path = Path(path)
    if not file_path.exists():
        return default
    return json.loads(file_path.read_text(encoding="utf-8"))


def dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def write_json(path, data) -> bool:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps(data)
    if file_path.exists() and file_path.read_text(encoding="utf-8") == text:
        return False
    file_path.write_text(text, encoding="utf-8")
    return True


def _strip(value, ignore: set[str]):
    if isinstance(value, dict):
        return {key: _strip(item, ignore) for key, item in value.items() if key not in ignore}
    if isinstance(value, list):
        return [_strip(item, ignore) for item in value]
    return value


def write_json_if_semantic_change(path, data, ignore=("generatedAt",)) -> bool:
    """Skip the write when only volatile keys such as generatedAt changed."""
    file_path = Path(path)
    ignore_set = set(ignore)
    if file_path.exists():
        try:
            current = json.loads(file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            current = None
        if current is not None and _strip(current, ignore_set) == _strip(data, ignore_set):
            return False
    return write_json(file_path, data)
