from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .replies import clean_reply

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    chart_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS charts (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    title TEXT NOT NULL,
    code TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    figure_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_charts_session ON charts(session_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    """Small SQLite persistence layer for sessions, messages and chart artifacts."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ sessions
    def ensure_session(self, session_id: str | None) -> str:
        sid = (session_id or "").strip() or f"s_{uuid.uuid4().hex[:16]}"
        if len(sid) > 80 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in sid):
            raise ValueError("Identifiant de session invalide.")
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, title, created_at, updated_at) VALUES (?, NULL, ?, ?)",
                (sid, now, now),
            )
        return sid

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if session is None:
                return None
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
            charts = {
                row["id"]: row
                for row in conn.execute(
                    "SELECT * FROM charts WHERE session_id = ?", (session_id,)
                ).fetchall()
            }
        messages: list[dict[str, Any]] = []
        for row in rows:
            item: dict[str, Any] = {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "created_at": row["created_at"],
            }
            chart_row = charts.get(row["chart_id"])
            if chart_row is not None:
                item["chart"] = self._chart_public(chart_row)
            messages.append(item)
        return {
            "id": session["id"],
            "title": session["title"],
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "messages": messages,
        }

    def add_message(self, session_id: str, role: str, content: str, chart_id: str | None = None) -> str:
        message_id = f"m_{uuid.uuid4().hex[:16]}"
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (id, session_id, role, content, chart_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, session_id, role, content, chart_id, now),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            if role == "user":
                title = " ".join(content.split())
                title = title[:72] + ("…" if len(title) > 72 else "")
                conn.execute(
                    "UPDATE sessions SET title = COALESCE(title, ?) WHERE id = ?", (title, session_id)
                )
        return message_id

    def delete_message(self, message_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))

    # -------------------------------------------------------------------- charts
    def save_chart(
        self,
        *,
        chart_id: str,
        session_id: str,
        title: str,
        code: str,
        dataset_id: str,
        figure: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO charts (id, session_id, title, code, dataset_id, figure_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    chart_id,
                    session_id,
                    title,
                    code,
                    dataset_id,
                    json.dumps(figure, ensure_ascii=False),
                    _now(),
                ),
            )

    def update_chart_title(self, chart_id: str, title: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE charts SET title = ? WHERE id = ?", (title, chart_id))

    def get_chart(self, chart_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM charts WHERE id = ?", (chart_id,)).fetchone()
        return self._chart_public(row) if row is not None else None

    @staticmethod
    def _chart_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "code": row["code"],
            "dataset_id": row["dataset_id"],
            "figure": json.loads(row["figure_json"]),
            "csv_url": f"/api/datasets/{row['dataset_id']}/csv",
            "created_at": row["created_at"],
        }

    # ------------------------------------------------------------------- history
    def load_history(self, session_id: str, limit: int = 12) -> list[dict[str, Any]]:
        """Recent messages, oldest first, with chart context attached to assistant turns."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM (SELECT rowid AS _rid, * FROM messages WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?) "
                "ORDER BY created_at ASC, _rid ASC",
                (session_id, limit),
            ).fetchall()
            chart_ids = [row["chart_id"] for row in rows if row["chart_id"]]
            charts: dict[str, sqlite3.Row] = {}
            if chart_ids:
                placeholders = ",".join("?" for _ in chart_ids)
                charts = {
                    row["id"]: row
                    for row in conn.execute(
                        f"SELECT * FROM charts WHERE id IN ({placeholders})", chart_ids
                    ).fetchall()
                }

        history: list[dict[str, Any]] = []
        for row in rows:
            content = row["content"]
            chart_row = charts.get(row["chart_id"])
            if chart_row is None:
                if row["role"] == "assistant":
                    # Older turns may have saved leaked code; do not teach it back to the model.
                    content = clean_reply(content) or "(Réponse précédente non affichée.)"
                history.append({"role": row["role"], "content": content})
                continue
            history.extend(_replay_chart_turn(chart_row, clean_reply(content)))
        return history


def _replay_chart_turn(chart: sqlite3.Row, explanation: str) -> list[dict[str, Any]]:
    """Rebuild a past chart answer as the tool calls that produced it.

    Text placed in an assistant message gets imitated by the model, so the code of
    previous charts only ever appears as tool-call arguments.
    """
    messages: list[dict[str, Any]] = []
    steps = [
        (
            "render_chart",
            {"dataset_id": chart["dataset_id"], "titre": chart["title"], "code": chart["code"]},
            {"ok": True, "chart_id": chart["id"]},
        ),
        (
            "present_answer",
            {"chart_id": chart["id"], "titre": chart["title"], "explication": explanation},
            {"ok": True, "note": "Affiché. Toute nouvelle demande exige get_data puis un nouveau graphique."},
        ),
    ]
    for name, arguments, result in steps:
        call_id = f"past_{name}_{chart['id']}"
        function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
        messages.append(
            {"role": "assistant", "content": None, "tool_calls": [{"id": call_id, "type": "function", "function": function}]}
        )
        messages.append({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result, ensure_ascii=False)})
    return messages
