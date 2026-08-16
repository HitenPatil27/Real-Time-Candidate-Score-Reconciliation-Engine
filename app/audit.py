import json
import sqlite3
from typing import List


def write_audit_entry(
    conn: sqlite3.Connection,
    candidate_id: str,
    input_scores: List[dict],
    rule_applied: str,
    final_score: float,
    reasoning: str,
    version: int
) -> int:
    """Write an immutable audit log entry. Returns the new entry's ID."""
    cursor = conn.execute(
        """
        INSERT INTO audit_log (candidate_id, input_scores, rule_applied, final_score, reasoning, version)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            candidate_id,
            json.dumps(input_scores),
            rule_applied,
            final_score,
            reasoning,
            version
        )
    )
    return cursor.lastrowid


def get_audit_log(conn: sqlite3.Connection, candidate_id: str) -> List[dict]:
    """Retrieve the full audit trail for a candidate, oldest first."""
    rows = conn.execute(
        """
        SELECT id, candidate_id, input_scores, rule_applied, final_score, reasoning, decided_at, version
        FROM audit_log
        WHERE candidate_id = ?
        ORDER BY id ASC
        """,
        (candidate_id,)
    ).fetchall()

    entries = []
    for row in rows:
        entries.append({
            "id": row["id"],
            "candidate_id": row["candidate_id"],
            "input_scores": json.loads(row["input_scores"]),
            "rule_applied": row["rule_applied"],
            "final_score": row["final_score"],
            "reasoning": row["reasoning"],
            "decided_at": row["decided_at"],
            "version": row["version"]
        })
    return entries
