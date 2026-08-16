import json
import sqlite3
from app.models import ReconciliationRules


def get_rules(conn: sqlite3.Connection) -> ReconciliationRules:
    """Load current reconciliation rules from the database."""
    row = conn.execute("SELECT priority, fallback_threshold FROM reconciliation_rules WHERE id = 1").fetchone()
    if row is None:
        return ReconciliationRules()
    return ReconciliationRules(
        priority=json.loads(row["priority"]),
        fallback_threshold=row["fallback_threshold"]
    )


def update_rules(conn: sqlite3.Connection, rules: ReconciliationRules) -> ReconciliationRules:
    """Update reconciliation rules in the database. Returns the updated rules."""
    conn.execute(
        """
        UPDATE reconciliation_rules
        SET priority = ?, fallback_threshold = ?, updated_at = datetime('now')
        WHERE id = 1
        """,
        (json.dumps(rules.priority), rules.fallback_threshold)
    )
    conn.commit()
    return get_rules(conn)
