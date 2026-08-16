import hashlib
import json
import sqlite3
from datetime import datetime
from typing import List, Optional, Tuple

from app.models import CandidateState, EvidenceEntry, ReconciliationRules
from app.rules import get_rules
from app.audit import write_audit_entry


def compute_event_hash(candidate_id: str, source: str, score: float, timestamp: str) -> str:
    """Compute a SHA-256 hash for deduplication. Deterministic for identical inputs."""
    raw = f"{candidate_id}|{source}|{score:.10f}|{timestamp}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def store_event(conn: sqlite3.Connection, candidate_id: str, source: str, score: float, timestamp: str) -> str:
    """
    Insert an event into the event store.
    Returns the event_hash on success.
    Raises sqlite3.IntegrityError if duplicate (hash collision).
    """
    event_hash = compute_event_hash(candidate_id, source, score, timestamp)
    conn.execute(
        """
        INSERT INTO events (candidate_id, source, score, timestamp, event_hash)
        VALUES (?, ?, ?, ?, ?)
        """,
        (candidate_id, source, score, timestamp, event_hash)
    )
    return event_hash


def get_candidate_events(conn: sqlite3.Connection, candidate_id: str) -> List[dict]:
    """Fetch all events for a candidate, sorted by timestamp ascending then by source priority."""
    rows = conn.execute(
        """
        SELECT candidate_id, source, score, timestamp
        FROM events
        WHERE candidate_id = ?
        ORDER BY timestamp ASC, source ASC
        """,
        (candidate_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def _parse_timestamp(ts: str) -> datetime:
    """Parse an ISO 8601 timestamp string into a datetime object."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def reconcile_candidate(conn: sqlite3.Connection, candidate_id: str) -> CandidateState:
    """
    Core reconciliation algorithm — deterministic and replayable.

    Steps:
      1. Load all events for the candidate.
      2. Group by source, keeping only the LATEST event per source.
      3. Load business rules (priority list + fallback threshold).
      4. Filter sources whose score meets the fallback_threshold.
      5. If any pass: pick the highest score among them.
      6. If none pass: pick the highest score from ALL sources.
      7. Tiebreaker: if multiple sources share the highest score, pick the one
         with the latest timestamp. If timestamps also tie, use the priority
         list ordering (lower index = higher priority).
      8. Persist the final state, evidence, and an audit log entry.
    """
    events = get_candidate_events(conn, candidate_id)
    if not events:
        raise ValueError(f"No events found for candidate {candidate_id}")

    rules = get_rules(conn)

    # Step 2: Group by source → keep latest event per source
    latest_by_source: dict[str, dict] = {}
    for event in events:
        src = event["source"]
        if src not in latest_by_source:
            latest_by_source[src] = event
        else:
            existing_ts = _parse_timestamp(latest_by_source[src]["timestamp"])
            current_ts = _parse_timestamp(event["timestamp"])
            if current_ts > existing_ts:
                latest_by_source[src] = event

    source_scores = list(latest_by_source.values())

    # Step 4: Filter by threshold
    above_threshold = [s for s in source_scores if s["score"] >= rules.fallback_threshold]

    # Build a priority rank lookup (lower = better)
    priority_rank = {src: idx for idx, src in enumerate(rules.priority)}
    max_rank = len(rules.priority)

    def sort_key(entry: dict) -> Tuple[float, float, int]:
        """Sort key: highest score first, latest timestamp first, highest priority first."""
        return (
            -entry["score"],
            -_parse_timestamp(entry["timestamp"]).timestamp(),
            priority_rank.get(entry["source"], max_rank)
        )

    if above_threshold:
        # Step 5: Pick highest among those meeting threshold
        above_threshold.sort(key=sort_key)
        winner = above_threshold[0]
        rule_applied = "threshold_met"
        reasoning = (
            f"Source '{winner['source']}' score {winner['score']:.1f} meets threshold "
            f"{rules.fallback_threshold:.1f}. Selected as highest qualifying score"
        )
        if len(above_threshold) > 1:
            others = ", ".join(
                f"{s['source']}={s['score']:.1f}" for s in above_threshold[1:]
            )
            reasoning += f" (other qualifying: {others})"
        reasoning += "."
    else:
        # Step 6: None meet threshold — pick highest from all
        source_scores.sort(key=sort_key)
        winner = source_scores[0]
        rule_applied = "fallback_highest"
        reasoning = (
            f"No source met threshold {rules.fallback_threshold:.1f}. "
            f"Falling back to highest score: '{winner['source']}' = {winner['score']:.1f}."
        )

    final_score = winner["score"]
    last_updated = winner["timestamp"]

    # Build evidence list
    evidence = []
    for entry in source_scores:
        is_winner = (entry["source"] == winner["source"])
        if is_winner:
            reason = f"Selected — {rule_applied}"
        elif entry["score"] >= rules.fallback_threshold:
            reason = f"Met threshold but not highest ({entry['score']:.1f})"
        else:
            reason = f"Below threshold {rules.fallback_threshold:.1f}"
        evidence.append(EvidenceEntry(
            source=entry["source"],
            score=entry["score"],
            timestamp=entry["timestamp"],
            reason=reason
        ))

    # Get current version
    existing = conn.execute(
        "SELECT version FROM candidate_state WHERE candidate_id = ?",
        (candidate_id,)
    ).fetchone()
    version = (existing["version"] + 1) if existing else 1

    # Upsert candidate state
    evidence_json = json.dumps([e.model_dump() for e in evidence])
    conn.execute(
        """
        INSERT INTO candidate_state (candidate_id, final_score, last_updated, evidence, version)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(candidate_id) DO UPDATE SET
            final_score = excluded.final_score,
            last_updated = excluded.last_updated,
            evidence = excluded.evidence,
            version = excluded.version
        """,
        (candidate_id, final_score, last_updated, evidence_json, version)
    )

    # Write audit log
    input_scores_for_audit = [
        {"source": e["source"], "score": e["score"], "timestamp": e["timestamp"]}
        for e in source_scores
    ]
    write_audit_entry(
        conn=conn,
        candidate_id=candidate_id,
        input_scores=input_scores_for_audit,
        rule_applied=rule_applied,
        final_score=final_score,
        reasoning=reasoning,
        version=version
    )

    return CandidateState(
        candidate_id=candidate_id,
        final_score=final_score,
        last_updated=last_updated,
        evidence=evidence,
        reconciliation_rules=rules,
        version=version
    )


def get_candidate_state(conn: sqlite3.Connection, candidate_id: str) -> Optional[CandidateState]:
    """Load the current reconciled state for a candidate. Returns None if not found."""
    row = conn.execute(
        "SELECT candidate_id, final_score, last_updated, evidence, version FROM candidate_state WHERE candidate_id = ?",
        (candidate_id,)
    ).fetchone()
    if row is None:
        return None

    rules = get_rules(conn)
    evidence_data = json.loads(row["evidence"])
    evidence = [EvidenceEntry(**e) for e in evidence_data]

    return CandidateState(
        candidate_id=row["candidate_id"],
        final_score=row["final_score"],
        last_updated=row["last_updated"],
        evidence=evidence,
        reconciliation_rules=rules,
        version=row["version"]
    )


def replay_events(conn: sqlite3.Connection, events: List[dict]) -> List[CandidateState]:
    """
    Replay a list of events deterministically.

    1. Collect all affected candidate IDs.
    2. Clear their state and events.
    3. Re-insert events sorted by timestamp.
    4. Reconcile each candidate.
    """
    if not events:
        return []

    # Sort events by timestamp for deterministic replay
    sorted_events = sorted(events, key=lambda e: _parse_timestamp(e["timestamp"]))

    # Collect affected candidates
    affected_candidates = set(e["candidate_id"] for e in sorted_events)

    # Clear existing data for affected candidates
    for cid in affected_candidates:
        conn.execute("DELETE FROM events WHERE candidate_id = ?", (cid,))
        conn.execute("DELETE FROM candidate_state WHERE candidate_id = ?", (cid,))

    # Re-insert events (skip duplicates silently during replay)
    for event in sorted_events:
        event_hash = compute_event_hash(
            event["candidate_id"], event["source"], event["score"], event["timestamp"]
        )
        try:
            conn.execute(
                """
                INSERT INTO events (candidate_id, source, score, timestamp, event_hash)
                VALUES (?, ?, ?, ?, ?)
                """,
                (event["candidate_id"], event["source"], event["score"], event["timestamp"], event_hash)
            )
        except sqlite3.IntegrityError:
            # Duplicate within replay batch — skip
            pass

    # Reconcile each affected candidate
    states = []
    for cid in sorted(affected_candidates):
        state = reconcile_candidate(conn, cid)
        states.append(state)

    return states
