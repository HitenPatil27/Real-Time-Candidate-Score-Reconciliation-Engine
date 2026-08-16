"""Tests for event replay — out-of-order handling and deterministic state reproduction."""
import json


class TestReplay:
    """Test POST /replay endpoint."""

    def test_replay_produces_same_state_as_sequential(self, client):
        """Events inserted one-by-one should yield the same state as replaying them all at once."""
        events = [
            {"candidate_id": "R001", "source": "resume_scoring", "score": 82.5, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "R001", "source": "interview_scoring", "score": 91.0, "timestamp": "2026-08-15T11:00:00Z"},
            {"candidate_id": "R001", "source": "skill_alignment", "score": 77.0, "timestamp": "2026-08-15T12:00:00Z"},
        ]

        # Insert sequentially
        for e in events:
            client.post("/events", json=e)
        sequential_state = client.get("/candidates/R001").json()

        # Replay same events
        replay_resp = client.post("/replay", json={"events": events})
        assert replay_resp.status_code == 200
        replay_state = client.get("/candidates/R001").json()

        assert sequential_state["final_score"] == replay_state["final_score"]

    def test_out_of_order_replay_same_result(self, client):
        """Events replayed in different orders must produce the same final state."""
        events_chronological = [
            {"candidate_id": "R002", "source": "resume_scoring", "score": 70.0, "timestamp": "2026-08-15T09:00:00Z"},
            {"candidate_id": "R002", "source": "interview_scoring", "score": 88.0, "timestamp": "2026-08-15T11:00:00Z"},
            {"candidate_id": "R002", "source": "skill_alignment", "score": 72.0, "timestamp": "2026-08-15T13:00:00Z"},
        ]

        events_reversed = list(reversed(events_chronological))

        events_shuffled = [
            events_chronological[1],  # interview
            events_chronological[2],  # skill
            events_chronological[0],  # resume
        ]

        # Replay chronological
        resp1 = client.post("/replay", json={"events": events_chronological})
        state1 = resp1.json()["states"][0]

        # Replay reversed
        resp2 = client.post("/replay", json={"events": events_reversed})
        state2 = resp2.json()["states"][0]

        # Replay shuffled
        resp3 = client.post("/replay", json={"events": events_shuffled})
        state3 = resp3.json()["states"][0]

        assert state1["final_score"] == state2["final_score"] == state3["final_score"] == 88.0

    def test_replay_with_duplicates_ignores_dupes(self, client):
        """Replay with duplicate events should process only unique events."""
        event = {"candidate_id": "R003", "source": "resume_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"}
        events_with_dupes = [event, event, event]

        resp = client.post("/replay", json={"events": events_with_dupes})
        assert resp.status_code == 200
        data = resp.json()
        assert data["candidates_updated"] == 1
        assert data["states"][0]["final_score"] == 80.0
        assert len(data["states"][0]["evidence"]) == 1

    def test_replay_multiple_candidates(self, client):
        """Replay affecting multiple candidates should reconcile each independently."""
        events = [
            {"candidate_id": "RM1", "source": "resume_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "RM2", "source": "resume_scoring", "score": 90.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "RM1", "source": "interview_scoring", "score": 85.0, "timestamp": "2026-08-15T11:00:00Z"},
            {"candidate_id": "RM2", "source": "interview_scoring", "score": 60.0, "timestamp": "2026-08-15T11:00:00Z"},
        ]

        resp = client.post("/replay", json={"events": events})
        assert resp.status_code == 200
        data = resp.json()
        assert data["candidates_updated"] == 2

        states = {s["candidate_id"]: s for s in data["states"]}
        assert states["RM1"]["final_score"] == 85.0  # interview > resume, both above threshold
        assert states["RM2"]["final_score"] == 90.0  # resume 90 > interview 60

    def test_replay_clears_old_state(self, client):
        """Replay should clear old events for affected candidates and rebuild from scratch."""
        # Insert initial events
        client.post("/events", json={
            "candidate_id": "RC", "source": "resume_scoring", "score": 95.0, "timestamp": "2026-08-15T10:00:00Z"
        })
        state_before = client.get("/candidates/RC").json()
        assert state_before["final_score"] == 95.0

        # Replay with DIFFERENT events for same candidate
        replay_events = [
            {"candidate_id": "RC", "source": "resume_scoring", "score": 60.0, "timestamp": "2026-08-15T10:00:00Z"},
        ]
        resp = client.post("/replay", json={"events": replay_events})
        assert resp.status_code == 200

        state_after = client.get("/candidates/RC").json()
        # Old 95 should be gone — now it's just 60
        assert state_after["final_score"] == 60.0

    def test_empty_replay_returns_422(self, client):
        """Replay with empty events list should return 422."""
        resp = client.post("/replay", json={"events": []})
        assert resp.status_code == 422
