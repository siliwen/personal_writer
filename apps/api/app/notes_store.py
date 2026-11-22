"""「写下的」条目存储层（纯标准库）。

设计意图：
- 这是首页 moxx.cn 上一小块动态内容的存储，与写作业务无关，因此**复用同一个
  FastAPI 进程**（moxx-api :8010）而不是新起一个服务：少一个 systemd 单元、
  少一个 venv、少一份端口与反代配置。
- 用独立的 SQLite 文件，不去碰写作业务的主库（那一套是 PostgreSQL + Alembic），
  避免为了三行日志去做一次数据库迁移。
- 本模块只依赖标准库，方便在没有 FastAPI 的环境里直接跑逻辑测试。
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

# apps/api/app/notes_store.py -> apps/api
_API_DIR = Path(__file__).resolve().parent.parent

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    body       TEXT    NOT NULL DEFAULT '',
    note_date  TEXT    NOT NULL,
    created_at TEXT    NOT NULL,
    updated_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_date ON notes(note_date DESC, id DESC);
"""

_schema_lock = threading.Lock()
_schema_ready_for: set[str] = set()

# 正文上限：日记可能很长，给到 2 万字；仍设上限是为了避免误传整本书把库撑坏。
MAX_BODY_CHARS = 20000
MAX_TITLE_CHARS = 120

# 图片：只收这四种位图。**明确不收 SVG**——SVG 可以带脚本，直出等于给自己开 XSS 口子。
_ALLOWED_IMAGES: dict[str, str] = {
    "png": ".png",
    "jpeg": ".jpg",
    "jpg": ".jpg",
    "webp": ".webp",
    "gif": ".gif",
}
_MAGIC_PREFIXES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def db_path() -> Path:
    """数据库位置。可用 NOTES_DB_PATH 覆盖（测试用）。"""
    raw = os.environ.get("NOTES_DB_PATH", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _API_DIR / "data" / "notes.db"


def media_dir() -> Path:
    """图片目录。可用 NOTES_MEDIA_DIR 覆盖（测试用）。

    放在应用目录而不是 Web 根目录：后端不需要对 /var/www/home 有写权限，
    nginx 用一个 alias 把它挂到 /media/ 下即可。
    """
    raw = os.environ.get("NOTES_MEDIA_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _API_DIR / "data" / "media"


def read_api_key() -> str:
    """写入密钥。优先读环境变量，其次读文件；都没有则返回空串（拒绝一切写入）。"""
    key = os.environ.get("NOTES_API_KEY", "").strip()
    if key:
        return key
    raw = os.environ.get("NOTES_API_KEY_FILE", "").strip()
    path = Path(raw).expanduser() if raw else (_API_DIR / "data" / ".api-key")
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    key = str(path)
    if key not in _schema_ready_for:
        with _schema_lock:
            if key not in _schema_ready_for:
                conn.executescript(_SCHEMA)
                conn.commit()
                _schema_ready_for.add(key)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_DATE_PATTERNS = (
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), ("y", "m", "d")),
    (re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$"), ("y", "m", "d")),
    (re.compile(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})$"), ("y", "m", "d")),
    (re.compile(r"^(\d{4})-(\d{1,2})$"), ("y", "m")),
    (re.compile(r"^(\d{4})\.(\d{1,2})$"), ("y", "m")),
)


def normalize_date(raw: str | None) -> str:
    """把 2026-11-22 / 2026.11.22 / 2026-11 统一成 YYYY-MM-DD（只给年月时取 1 号）。

    非法值直接抛 ValueError，避免把脏数据写进库。
    """
    if raw is None or not str(raw).strip():
        return date.today().isoformat()
    text = str(raw).strip()
    for pattern, order in _DATE_PATTERNS:
        matched = pattern.match(text)
        if not matched:
            continue
        parts = dict(zip(order, matched.groups()))
        year = int(parts["y"])
        month = int(parts.get("m", 1))
        day = int(parts.get("d", 1))
        try:
            return date(year, month, day).isoformat()
        except ValueError as exc:
            raise ValueError(f"日期不合法：{text}") from exc
    raise ValueError(f"日期格式无法识别：{text}（支持 2026-11-22 / 2026.11 / 2026-11）")


def _row_to_dict(row: sqlite3.Row, *, with_body: bool) -> dict[str, Any]:
    body = row["body"] or ""
    item: dict[str, Any] = {
        "id": row["id"],
        "title": row["title"],
        "date": row["note_date"],
        "updated_at": row["updated_at"],
        # 列表页只需要知道"能不能点进去"，不需要全文（长文列表会很重）
        "has_body": bool(body.strip()),
    }
    if with_body:
        item["body"] = body
    return item


def list_notes(limit: int = 30, *, with_body: bool = True) -> list[dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id, title, body, note_date, updated_at FROM notes "
            "ORDER BY note_date DESC, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [_row_to_dict(row, with_body=with_body) for row in rows]
    finally:
        conn.close()


def get_note(note_id: int) -> dict[str, Any] | None:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id, title, body, note_date, created_at, updated_at FROM notes WHERE id = ?",
            (int(note_id),),
        ).fetchone()
        if row is None:
            return None
        item = _row_to_dict(row, with_body=True)
        item["created_at"] = row["created_at"]
        return item
    finally:
        conn.close()


def create_note(title: str, body: str = "", note_date: str | None = None) -> dict[str, Any]:
    title = (title or "").strip()
    if not title:
        raise ValueError("标题不能为空")
    body = (body or "").strip()
    if len(title) > MAX_TITLE_CHARS:
        raise ValueError("标题过长（上限 120 字）")
    if len(body) > MAX_BODY_CHARS:
        raise ValueError("正文过长（上限 20000 字）")
    when = normalize_date(note_date)
    stamp = _now()
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO notes (title, body, note_date, created_at, updated_at) VALUES (?,?,?,?,?)",
            (title, body, when, stamp, stamp),
        )
        conn.commit()
        note_id = int(cursor.lastrowid)
    finally:
        conn.close()
    return get_note(note_id) or {}


def update_note(note_id: int, **fields: Any) -> dict[str, Any] | None:
    current = get_note(note_id)
    if current is None:
        return None

    sets: list[str] = []
    params: list[Any] = []
    if "title" in fields and fields["title"] is not None:
        title = str(fields["title"]).strip()
        if not title:
            raise ValueError("标题不能为空")
        if len(title) > MAX_TITLE_CHARS:
            raise ValueError("标题过长（上限 120 字）")
        sets.append("title = ?")
        params.append(title)
    if "body" in fields and fields["body"] is not None:
        body = str(fields["body"]).strip()
        if len(body) > MAX_BODY_CHARS:
            raise ValueError("正文过长（上限 20000 字）")
        sets.append("body = ?")
        params.append(body)
    if "date" in fields and fields["date"] is not None:
        sets.append("note_date = ?")
        params.append(normalize_date(fields["date"]))
    if not sets:
        return current

    sets.append("updated_at = ?")
    params.append(_now())
    params.append(int(note_id))
    conn = _connect()
    try:
        conn.execute(f"UPDATE notes SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
    finally:
        conn.close()
    return get_note(note_id)


def delete_note(note_id: int) -> bool:
    conn = _connect()
    try:
        cursor = conn.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


# ---------------------------------------------------------------- 图片

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MEDIA_URL_PREFIX = "/media"


def _sniff_ext(data: bytes) -> str | None:
    for prefix, ext in _MAGIC_PREFIXES:
        if data.startswith(prefix):
            return ext
    # WebP: RIFF....WEBP
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def save_media(data: bytes) -> str:
    """保存一张图片，返回可直接放进正文的 URL（``/media/<随机名>``）。

    类型判定以文件头魔数为准，**不信任调用方给的 Content-Type / 文件名**：
    把 .html 改名成 .jpg 传上来也会被拒。返回值里不含用户输入的任何部分。
    """
    if not data:
        raise ValueError("空文件")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"图片过大（上限 {MAX_IMAGE_BYTES // (1024 * 1024)}MB）")
    ext = _sniff_ext(data)
    if ext is None:
        raise ValueError("只支持 PNG / JPEG / WebP / GIF")

    folder = media_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{os.urandom(12).hex()}{ext}"
    target = folder / name
    # 先写临时文件再改名，避免 nginx 读到写了一半的图
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    return f"{MEDIA_URL_PREFIX}/{name}"
