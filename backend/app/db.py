from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  group_id TEXT NOT NULL,
  name TEXT NOT NULL,
  state TEXT NOT NULL,
  writes_held INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS freeze_state (
  group_id TEXT PRIMARY KEY,
  frozen INTEGER NOT NULL DEFAULT 0,
  since TEXT,
  reason TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pending_signals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  sig TEXT NOT NULL,
  status TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS inflight_writes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  bytes INTEGER NOT NULL,
  status TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  signal_fate TEXT NOT NULL,
  write_fate TEXT NOT NULL,
  half_freeze_rollback INTEGER NOT NULL,
  cross_group_block INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);
-- 半截挂起卷：一次「挂起手 -> 二次确认条 -> 未提交断会话」对应一行。
-- token 是按组稳定的半截冻号（甲 half-frz-jia / 乙 half-frz-yi），
-- attempt 是同号下的第几次尝试；phase 状态机：
--   confirming -> committed            （确认条点提交，整组正式冻）
--   confirming -> voided               （显式取消，或断会话恢复按回卷档退回未冻）
--   confirming -> cracked              （断会话恢复按留半截档保留裂缝）
--   cracked    -> committed / voided   （重连后在半截冻窗口续办合缝）
CREATE TABLE IF NOT EXISTS half_freeze (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token TEXT NOT NULL,
  group_id TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  phase TEXT NOT NULL,
  track TEXT NOT NULL,
  run_id TEXT NOT NULL DEFAULT '',
  session_id TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  evidence_file TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  last_beat TEXT NOT NULL,
  disconnected_at TEXT,
  resolved_at TEXT,
  UNIQUE(token, attempt)
);
CREATE INDEX IF NOT EXISTS idx_half_group_phase ON half_freeze(group_id, phase);
CREATE INDEX IF NOT EXISTS idx_half_token_attempt ON half_freeze(token, attempt);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=8000")
    con.executescript(SCHEMA)
    return con


@contextmanager
def db():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def log(con, kind: str, detail: str) -> None:
    con.execute("INSERT INTO events(kind, detail) VALUES (?, ?)", (kind, detail))
