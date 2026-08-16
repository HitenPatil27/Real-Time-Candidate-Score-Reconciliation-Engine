# Real-Time Candidate Score Reconciliation Engine

A real-time analytics engine for recruitment platforms that processes candidate score events from multiple AI scoring models, resolves conflicts using configurable business rules, and maintains a consistent, auditable, and replayable state per candidate. Built with **FastAPI** + **SQLite**.

---

## Quick Start

### 1. Clone & Setup

```bash
git clone <repo-url>
cd project
python -m venv venv

# Windows
venv\Scripts\activate

# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
```

### 2. Run the API Server

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The API is now live at **http://localhost:8000**. Interactive docs at **http://localhost:8000/docs**.

### 3. Run Tests

```bash
pytest tests/ -v
```

### 4. Run Streamlit Dashboard (Optional)

```bash
streamlit run dashboard/app.py
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/events` | Ingest a candidate score event |
| `POST` | `/replay` | Replay a batch of events |
| `GET` | `/candidates` | List all candidates |
| `GET` | `/candidates/{id}` | Get reconciled state for a candidate |
| `GET` | `/candidates/{id}/audit` | Get audit trail for a candidate |
| `GET` | `/rules` | Get current reconciliation rules |
| `PUT` | `/rules` | Update reconciliation rules |
| `GET` | `/health` | Health check |

### Submit an Event

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{
    "candidate_id": "C001",
    "source": "resume_scoring",
    "score": 82.5,
    "timestamp": "2026-08-15T10:00:00Z"
  }'
```

**Responses:**
- `201 Created` — Event ingested, candidate reconciled
- `409 Conflict` — Duplicate event (idempotent)
- `422 Unprocessable Entity` — Validation error

### Replay Events

```bash
curl -X POST http://localhost:8000/replay \
  -H "Content-Type: application/json" \
  -d '{
    "events": [
      {"candidate_id": "C001", "source": "resume_scoring", "score": 82.5, "timestamp": "2026-08-15T10:00:00Z"},
      {"candidate_id": "C001", "source": "interview_scoring", "score": 91.0, "timestamp": "2026-08-15T11:00:00Z"}
    ]
  }'
```

---

## Reconciliation Logic

The engine uses a **replay-from-source** pattern. Every time a new event arrives, it re-evaluates ALL events for that candidate to produce a deterministic result:

1. **Gather** all events for the candidate, sorted by timestamp
2. **Group by source** — keep only the latest event per source
3. **Apply threshold filter** — select sources with score ≥ `fallback_threshold` (default: 70)
4. **Select winner:**
   - If any sources meet threshold → pick the highest score among them
   - If no sources meet threshold → pick the highest score from all sources
   - **Tiebreaker:** latest timestamp wins. If timestamps tie, priority list ordering wins
5. **Record** the final score, evidence, and audit trail entry

### Key Properties

- **Deterministic:** Same events → same final state, regardless of insertion order
- **Idempotent:** Duplicate events are detected via SHA-256 hash and rejected (409)
- **Auditable:** Every reconciliation decision is logged with full evidence and reasoning
- **Replayable:** `POST /replay` rebuilds state from scratch for any set of events

---

## Project Structure

```
project/
├── app/
│   ├── main.py              # FastAPI endpoints
│   ├── models.py            # Pydantic request/response schemas
│   ├── database.py          # SQLite schema & connection management
│   ├── reconciliation.py    # Core conflict resolution engine
│   ├── rules.py             # Business rules engine
│   └── audit.py             # Audit log writer & reader
├── tests/
│   ├── conftest.py          # Shared test fixtures (isolated DB per test)
│   ├── test_events.py       # Ingestion, validation, duplicate detection
│   ├── test_reconciliation.py # Rule application, scoring, consistency
│   ├── test_replay.py       # Out-of-order replay determinism
│   └── test_audit.py        # Audit log generation & immutability
├── fixtures/
│   └── sample_events.json   # 7 edge-case scenarios
├── dashboard/
│   └── app.py               # Streamlit visualization dashboard
├── requirements.txt
├── README.md
└── prd.md
```

---

## Fixtures & Edge Cases

The file `fixtures/sample_events.json` includes 15 events covering 7 edge cases:

| # | Edge Case | Expected Behavior |
|---|-----------|-------------------|
| 1 | Duplicate event | Second submission returns 409 |
| 2 | Out-of-order arrival | Final state is the same regardless of arrival order |
| 3 | All below threshold | Fallback to the highest score |
| 4 | Score tiebreaking | Latest timestamp wins |
| 5 | Single source | That source's score is the final score |
| 6 | Score update (same source) | Latest event from the source supersedes older ones |
| 7 | Multiple interleaved candidates | Each candidate is reconciled independently |

---

## Database

All data is stored in a single SQLite file (`reconciliation.db`):

- **events** — Raw event store with SHA-256 dedup hash
- **candidate_state** — Current reconciled state per candidate
- **audit_log** — Immutable decision trace log
- **reconciliation_rules** — Configurable business rules

---

## Test Coverage

```bash
pytest tests/ -v --tb=short
```

Tests cover all five required categories:
- ✅ Duplicate detection (test_events.py)
- ✅ Out-of-order event replay (test_replay.py)
- ✅ Rule application (test_reconciliation.py)
- ✅ Final score consistency (test_reconciliation.py)
- ✅ Audit log generation (test_audit.py)

---

## Dynamic Rule Updates

Update rules without restarting the server:

```bash
curl -X PUT http://localhost:8000/rules \
  -H "Content-Type: application/json" \
  -d '{
    "priority": ["skill_alignment", "interview_scoring", "resume_scoring"],
    "fallback_threshold": 80.0
  }'
```

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| API | FastAPI + Uvicorn |
| Database | SQLite |
| Validation | Pydantic v2 |
| Testing | pytest + httpx |
| Dashboard | Streamlit |
