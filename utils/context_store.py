"""
Context Store
=============
SQLite-backed shared state store for all agents.
Replaces the in-memory dict — survives server restarts and is thread-safe.
"""

import json
import sqlite3
import threading
import os
from typing import Any, Dict

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trustchain.db")

_lock = threading.Lock()


def _get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.commit()
    return conn


class ContextStore:
    def init(self, txn_id: str, data: dict):
        with _lock:
            with _get_conn() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO transactions (id, data) VALUES (?, ?)",
                    (txn_id, json.dumps(data))
                )

    def get(self, txn_id: str) -> dict:
        with _lock:
            with _get_conn() as conn:
                row = conn.execute(
                    "SELECT data FROM transactions WHERE id = ?", (txn_id,)
                ).fetchone()
                return json.loads(row[0]) if row else {}

    def update(self, txn_id: str, updates: dict):
        with _lock:
            with _get_conn() as conn:
                row = conn.execute(
                    "SELECT data FROM transactions WHERE id = ?", (txn_id,)
                ).fetchone()
                existing = json.loads(row[0]) if row else {}
                existing.update(updates)
                conn.execute(
                    "INSERT OR REPLACE INTO transactions (id, data) VALUES (?, ?)",
                    (txn_id, json.dumps(existing))
                )

    def delete(self, txn_id: str):
        with _lock:
            with _get_conn() as conn:
                conn.execute("DELETE FROM transactions WHERE id = ?", (txn_id,))

    def all(self) -> dict:
        with _lock:
            with _get_conn() as conn:
                rows = conn.execute("SELECT id, data FROM transactions").fetchall()
                return {row[0]: json.loads(row[1]) for row in rows}
