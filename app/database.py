import sqlite3
import os
import json
from contextlib import contextmanager

DATABASE_PATH = os.environ.get("DATABASE_PATH", "reconciliation.db")


def get_connection(db_path: str = None) -> sqlite3.Connection:
    """Create a new SQLite connection with WAL mode and foreign keys enabled."""
    path = db_path or DATABASE_PATH
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_db(db_path: str = None):
    """Context manager that yields a connection and commits on success, rolls back on error."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str = None):
    """Create all tables and indexes if they don't exist."""
    with get_db(db_path) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL,
                source TEXT NOT NULL,
                score REAL NOT NULL,
                timestamp TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_events_candidate
                ON events(candidate_id);

            CREATE INDEX IF NOT EXISTS idx_events_hash
                ON events(event_hash);

            CREATE TABLE IF NOT EXISTS candidate_state (
                candidate_id TEXT PRIMARY KEY,
                final_score REAL NOT NULL,
                last_updated TEXT NOT NULL,
                evidence TEXT NOT NULL DEFAULT '[]',
                version INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL,
                input_scores TEXT NOT NULL,
                rule_applied TEXT NOT NULL,
                final_score REAL NOT NULL,
                reasoning TEXT NOT NULL,
                decided_at TEXT NOT NULL DEFAULT (datetime('now')),
                version INTEGER NOT NULL DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_audit_candidate
                ON audit_log(candidate_id);

            CREATE TABLE IF NOT EXISTS reconciliation_rules (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                priority TEXT NOT NULL DEFAULT '["interview_scoring", "resume_scoring", "skill_alignment"]',
                fallback_threshold REAL NOT NULL DEFAULT 70.0,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            INSERT OR IGNORE INTO reconciliation_rules (id, priority, fallback_threshold)
            VALUES (1, '["interview_scoring", "resume_scoring", "skill_alignment"]', 70.0);
        """)


def reset_db(db_path: str = None):
    """Drop and recreate all tables. Used for testing."""
    with get_db(db_path) as conn:
        conn.executescript("""
            DROP TABLE IF EXISTS events;
            DROP TABLE IF EXISTS candidate_state;
            DROP TABLE IF EXISTS audit_log;
            DROP TABLE IF EXISTS reconciliation_rules;
        """)
    init_db(db_path)
