"""Tests for event ingestion, validation, and duplicate detection."""


class TestEventIngestion:
    """Test POST /events endpoint."""

    def test_valid_event_returns_201(self, client, sample_event):
        resp = client.post("/events", json=sample_event)
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "created"
        assert data["candidate_id"] == "C001"
        assert data["event_hash"]  # non-empty hash
        assert data["final_score"] == 82.5

    def test_duplicate_event_returns_409(self, client, sample_event):
        resp1 = client.post("/events", json=sample_event)
        assert resp1.status_code == 201

        resp2 = client.post("/events", json=sample_event)
        assert resp2.status_code == 409
        assert "Duplicate" in resp2.json()["detail"]

    def test_triple_duplicate_still_409(self, client, sample_event):
        """Idempotency: submitting 3 times only creates one event."""
        client.post("/events", json=sample_event)
        resp2 = client.post("/events", json=sample_event)
        resp3 = client.post("/events", json=sample_event)
        assert resp2.status_code == 409
        assert resp3.status_code == 409

    def test_same_candidate_different_source_accepted(self, client, sample_event, interview_event):
        resp1 = client.post("/events", json=sample_event)
        resp2 = client.post("/events", json=interview_event)
        assert resp1.status_code == 201
        assert resp2.status_code == 201

    def test_same_source_different_timestamp_accepted(self, client):
        event1 = {
            "candidate_id": "C001",
            "source": "resume_scoring",
            "score": 80.0,
            "timestamp": "2026-08-15T10:00:00Z"
        }
        event2 = {
            "candidate_id": "C001",
            "source": "resume_scoring",
            "score": 85.0,
            "timestamp": "2026-08-15T12:00:00Z"
        }
        resp1 = client.post("/events", json=event1)
        resp2 = client.post("/events", json=event2)
        assert resp1.status_code == 201
        assert resp2.status_code == 201


class TestEventValidation:
    """Test input validation for POST /events."""

    def test_missing_candidate_id_returns_422(self, client):
        resp = client.post("/events", json={
            "source": "resume_scoring",
            "score": 80.0,
            "timestamp": "2026-08-15T10:00:00Z"
        })
        assert resp.status_code == 422

    def test_empty_candidate_id_returns_422(self, client):
        resp = client.post("/events", json={
            "candidate_id": "",
            "source": "resume_scoring",
            "score": 80.0,
            "timestamp": "2026-08-15T10:00:00Z"
        })
        assert resp.status_code == 422

    def test_score_below_zero_returns_422(self, client):
        resp = client.post("/events", json={
            "candidate_id": "C001",
            "source": "resume_scoring",
            "score": -5.0,
            "timestamp": "2026-08-15T10:00:00Z"
        })
        assert resp.status_code == 422

    def test_score_above_100_returns_422(self, client):
        resp = client.post("/events", json={
            "candidate_id": "C001",
            "source": "resume_scoring",
            "score": 105.0,
            "timestamp": "2026-08-15T10:00:00Z"
        })
        assert resp.status_code == 422

    def test_invalid_timestamp_returns_422(self, client):
        resp = client.post("/events", json={
            "candidate_id": "C001",
            "source": "resume_scoring",
            "score": 80.0,
            "timestamp": "not-a-timestamp"
        })
        assert resp.status_code == 422

    def test_missing_score_returns_422(self, client):
        resp = client.post("/events", json={
            "candidate_id": "C001",
            "source": "resume_scoring",
            "timestamp": "2026-08-15T10:00:00Z"
        })
        assert resp.status_code == 422

    def test_empty_body_returns_422(self, client):
        resp = client.post("/events", json={})
        assert resp.status_code == 422


class TestCandidateRetrieval:
    """Test GET /candidates/{candidate_id}."""

    def test_nonexistent_candidate_returns_404(self, client):
        resp = client.get("/candidates/NONEXISTENT")
        assert resp.status_code == 404

    def test_existing_candidate_returns_state(self, client, sample_event):
        client.post("/events", json=sample_event)
        resp = client.get("/candidates/C001")
        assert resp.status_code == 200
        data = resp.json()
        assert data["candidate_id"] == "C001"
        assert data["final_score"] == 82.5
        assert len(data["evidence"]) == 1
        assert data["evidence"][0]["source"] == "resume_scoring"

    def test_state_updates_after_new_event(self, client, sample_event, interview_event):
        client.post("/events", json=sample_event)
        client.post("/events", json=interview_event)
        resp = client.get("/candidates/C001")
        data = resp.json()
        # Interview score (91.0) is higher and meets threshold → should be final
        assert data["final_score"] == 91.0
        assert len(data["evidence"]) == 2


class TestHealthCheck:
    def test_health_returns_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"
