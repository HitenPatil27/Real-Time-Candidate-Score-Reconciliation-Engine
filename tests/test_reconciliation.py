"""Tests for the reconciliation engine — rule application, scoring logic, and consistency."""


class TestThresholdLogic:
    """Test that the fallback_threshold rule is applied correctly."""

    def test_score_above_threshold_wins(self, client, sample_event, interview_event):
        """When multiple sources are above threshold, the highest score wins."""
        client.post("/events", json=sample_event)       # resume 82.5
        client.post("/events", json=interview_event)     # interview 91.0

        resp = client.get("/candidates/C001")
        data = resp.json()
        assert data["final_score"] == 91.0

    def test_all_below_threshold_uses_fallback(self, client, below_threshold_events):
        """When no source meets threshold, fallback to the highest score regardless."""
        for event in below_threshold_events:
            client.post("/events", json=event)

        resp = client.get("/candidates/C003")
        data = resp.json()
        # All below 70: 55, 62, 48 → highest is 62 (interview_scoring)
        assert data["final_score"] == 62.0

    def test_mixed_threshold_picks_above(self, client):
        """When some sources meet threshold and some don't, pick from those above."""
        events = [
            {"candidate_id": "CX", "source": "resume_scoring", "score": 60.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "CX", "source": "interview_scoring", "score": 75.0, "timestamp": "2026-08-15T11:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        resp = client.get("/candidates/CX")
        data = resp.json()
        # Only interview_scoring (75) meets threshold 70 → selected
        assert data["final_score"] == 75.0


class TestTiebreaking:
    """Test tiebreaking when multiple sources have equal scores."""

    def test_same_score_latest_timestamp_wins(self, client, tiebreaker_events):
        """When scores tie, the one with the latest timestamp should win."""
        for event in tiebreaker_events:
            client.post("/events", json=event)

        resp = client.get("/candidates/C004")
        data = resp.json()
        assert data["final_score"] == 85.0
        # The last_updated should reflect the winner's timestamp (interview at 12:00)
        assert "12:00:00" in data["last_updated"]

    def test_same_score_same_timestamp_uses_priority(self, client):
        """When score AND timestamp tie, use priority list ordering."""
        events = [
            {"candidate_id": "CT", "source": "resume_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "CT", "source": "interview_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        resp = client.get("/candidates/CT")
        data = resp.json()
        assert data["final_score"] == 80.0
        # interview_scoring has higher priority (index 0) than resume_scoring (index 1)
        # so interview should be the winner
        winner_evidence = [e for e in data["evidence"] if "Selected" in e["reason"]]
        assert len(winner_evidence) == 1
        assert winner_evidence[0]["source"] == "interview_scoring"


class TestScoreUpdate:
    """Test that a newer event from the same source supersedes the older one."""

    def test_latest_event_per_source_wins(self, client):
        events = [
            {"candidate_id": "C006", "source": "interview_scoring", "score": 65.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "C006", "source": "interview_scoring", "score": 89.0, "timestamp": "2026-08-15T14:00:00Z"},
            {"candidate_id": "C006", "source": "resume_scoring", "score": 74.0, "timestamp": "2026-08-15T09:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        resp = client.get("/candidates/C006")
        data = resp.json()
        # Latest interview score is 89 (supersedes 65), resume is 74
        # Both above threshold, interview 89 wins
        assert data["final_score"] == 89.0


class TestSingleSource:
    """Test that a candidate with only one source works correctly."""

    def test_single_source_is_final_score(self, client):
        event = {"candidate_id": "C005", "source": "resume_scoring", "score": 76.3, "timestamp": "2026-08-15T09:30:00Z"}
        client.post("/events", json=event)

        resp = client.get("/candidates/C005")
        data = resp.json()
        assert data["final_score"] == 76.3
        assert len(data["evidence"]) == 1


class TestFinalScoreConsistency:
    """Test that final score is deterministic regardless of event insertion order."""

    def test_same_events_different_order_same_result(self, client):
        """Insert events in two different orders and verify final score is identical."""
        events_order_a = [
            {"candidate_id": "CD", "source": "resume_scoring", "score": 82.5, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "CD", "source": "interview_scoring", "score": 91.0, "timestamp": "2026-08-15T11:00:00Z"},
            {"candidate_id": "CD", "source": "skill_alignment", "score": 77.0, "timestamp": "2026-08-15T12:00:00Z"},
        ]

        # Insert in original order
        for e in events_order_a:
            client.post("/events", json=e)

        resp_a = client.get("/candidates/CD")
        score_a = resp_a.json()["final_score"]

        # Replay in reversed order
        events_reversed = list(reversed(events_order_a))
        replay_resp = client.post("/replay", json={"events": events_reversed})
        assert replay_resp.status_code == 200

        resp_b = client.get("/candidates/CD")
        score_b = resp_b.json()["final_score"]

        assert score_a == score_b == 91.0


class TestDynamicRules:
    """Test dynamic rule updates via PUT /rules."""

    def test_get_default_rules(self, client):
        resp = client.get("/rules")
        assert resp.status_code == 200
        data = resp.json()
        assert data["fallback_threshold"] == 70.0
        assert "interview_scoring" in data["priority"]

    def test_update_rules(self, client):
        new_rules = {
            "priority": ["skill_alignment", "interview_scoring", "resume_scoring"],
            "fallback_threshold": 80.0
        }
        resp = client.put("/rules", json=new_rules)
        assert resp.status_code == 200
        data = resp.json()
        assert data["fallback_threshold"] == 80.0
        assert data["priority"][0] == "skill_alignment"

    def test_updated_rules_affect_reconciliation(self, client):
        """After changing threshold to 90, a score of 82.5 falls below threshold."""
        new_rules = {"priority": ["interview_scoring", "resume_scoring"], "fallback_threshold": 90.0}
        client.put("/rules", json=new_rules)

        events = [
            {"candidate_id": "CR", "source": "resume_scoring", "score": 82.5, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "CR", "source": "interview_scoring", "score": 85.0, "timestamp": "2026-08-15T11:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        resp = client.get("/candidates/CR")
        data = resp.json()
        # Both below threshold 90 → fallback to highest → interview 85
        assert data["final_score"] == 85.0

        # Check that the audit reasoning mentions fallback
        audit = client.get("/candidates/CR/audit").json()
        last_entry = audit["audit_log"][-1]
        assert "fallback" in last_entry["rule_applied"].lower() or "No source met threshold" in last_entry["reasoning"]
