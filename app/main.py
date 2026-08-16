import sqlite3
from contextlib import asynccontextmanager, contextmanager
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

from app.database import init_db, get_connection, DATABASE_PATH
from app.models import (
    ScoreEvent, CandidateState, ReplayRequest, ReplayResponse,
    EventResponse, ReconciliationRules, AuditEntry
)
from app.reconciliation import (
    store_event, reconcile_candidate, get_candidate_state, replay_events
)
from app.rules import get_rules, update_rules
from app.audit import get_audit_log


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize the database on startup."""
    init_db()
    yield


app = FastAPI(
    title="Candidate Score Reconciliation Engine",
    description="Real-time analytics engine that reconciles conflicting candidate scores from multiple AI models.",
    version="1.0.0",
    lifespan=lifespan
)


def _get_conn() -> sqlite3.Connection:
    """Get a database connection. Separated for testability."""
    return get_connection()


# ---------------------------------------------------------------------------
# POST /events — Ingest a candidate score event
# ---------------------------------------------------------------------------
@app.post("/events", status_code=status.HTTP_201_CREATED, response_model=EventResponse)
def ingest_event(event: ScoreEvent):
    """
    Accept a candidate score event.
    Returns 201 on success, 409 if duplicate, 400 if malformed (handled by Pydantic).
    """
    conn = _get_conn()
    try:
        event_hash = store_event(
            conn, event.candidate_id, event.source, event.score, event.timestamp
        )
        state = reconcile_candidate(conn, event.candidate_id)
        conn.commit()
        return EventResponse(
            status="created",
            candidate_id=event.candidate_id,
            event_hash=event_hash,
            final_score=state.final_score
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate event for candidate '{event.candidate_id}' from source '{event.source}'"
        )
    except ValueError as e:
        conn.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# POST /replay — Replay a batch of events
# ---------------------------------------------------------------------------
@app.post("/replay", response_model=ReplayResponse)
def replay(request: ReplayRequest):
    """
    Replay a list of events. Clears existing state for affected candidates,
    re-inserts events sorted by timestamp, and reconciles each candidate.
    """
    conn = _get_conn()
    try:
        events_data = [e.model_dump() for e in request.events]
        states = replay_events(conn, events_data)
        conn.commit()
        return ReplayResponse(
            status="replayed",
            candidates_updated=len(states),
            states=states
        )
    except ValueError as e:
        conn.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GET /candidates/{candidate_id} — Get current reconciled state
# ---------------------------------------------------------------------------
@app.get("/candidates/{candidate_id}", response_model=CandidateState)
def get_candidate(candidate_id: str):
    """Retrieve the current reconciled state for a candidate."""
    conn = _get_conn()
    try:
        state = get_candidate_state(conn, candidate_id)
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Candidate '{candidate_id}' not found"
            )
        return state
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GET /candidates/{candidate_id}/audit — Get audit trail
# ---------------------------------------------------------------------------
@app.get("/candidates/{candidate_id}/audit")
def get_candidate_audit(candidate_id: str):
    """Retrieve the full audit trail for a candidate."""
    conn = _get_conn()
    try:
        entries = get_audit_log(conn, candidate_id)
        if not entries:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No audit log found for candidate '{candidate_id}'"
            )
        return {"candidate_id": candidate_id, "audit_log": entries}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GET /rules — Get current reconciliation rules
# ---------------------------------------------------------------------------
@app.get("/rules", response_model=ReconciliationRules)
def get_current_rules():
    """Retrieve the current reconciliation rules."""
    conn = _get_conn()
    try:
        return get_rules(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# PUT /rules — Update reconciliation rules (dynamic, no restart needed)
# ---------------------------------------------------------------------------
@app.put("/rules", response_model=ReconciliationRules)
def set_rules(rules: ReconciliationRules):
    """Update reconciliation rules dynamically without restarting the service."""
    conn = _get_conn()
    try:
        updated = update_rules(conn, rules)
        return updated
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GET /candidates — List all candidates with their current state
# ---------------------------------------------------------------------------
@app.get("/candidates")
def list_candidates():
    """List all candidates and their current reconciled states."""
    conn = _get_conn()
    try:
        import json
        rows = conn.execute(
            "SELECT candidate_id, final_score, last_updated, evidence, version FROM candidate_state ORDER BY candidate_id"
        ).fetchall()
        rules = get_rules(conn)
        candidates = []
        for row in rows:
            from app.models import EvidenceEntry
            evidence_data = json.loads(row["evidence"])
            evidence = [EvidenceEntry(**e) for e in evidence_data]
            candidates.append(CandidateState(
                candidate_id=row["candidate_id"],
                final_score=row["final_score"],
                last_updated=row["last_updated"],
                evidence=evidence,
                reconciliation_rules=rules,
                version=row["version"]
            ))
        return {"candidates": candidates, "count": len(candidates)}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
@app.get("/health")
def health_check():
    """Simple health check endpoint."""
    return {"status": "healthy", "service": "candidate-score-reconciliation-engine"}
