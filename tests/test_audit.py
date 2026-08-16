"""Tests for audit log generation — immutability, completeness, and evidence tracking."""


class TestAuditLogGeneration:
    """Test that audit logs are generated correctly on each reconciliation."""

    def test_audit_created_on_event_ingestion(self, client, sample_event):
        """Each event ingestion triggers reconciliation, which must produce an audit entry."""
        client.post("/events", json=sample_event)

        resp = client.get("/candidates/C001/audit")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["audit_log"]) == 1

        entry = data["audit_log"][0]
        assert entry["candidate_id"] == "C001"
        assert entry["final_score"] == 82.5
        assert entry["rule_applied"]  # non-empty
        assert entry["reasoning"]     # non-empty
        assert entry["decided_at"]    # non-empty timestamp

    def test_audit_grows_with_each_event(self, client, sample_event, interview_event):
        """Each new event for a candidate should produce an additional audit entry."""
        client.post("/events", json=sample_event)
        client.post("/events", json=interview_event)

        resp = client.get("/candidates/C001/audit")
        data = resp.json()
        assert len(data["audit_log"]) == 2

        # First entry: only resume score
        assert data["audit_log"][0]["final_score"] == 82.5
        # Second entry: interview score wins
        assert data["audit_log"][1]["final_score"] == 91.0

    def test_audit_includes_all_input_scores(self, client):
        """The audit entry must list ALL source scores considered in the decision."""
        events = [
            {"candidate_id": "AU", "source": "resume_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "AU", "source": "interview_scoring", "score": 90.0, "timestamp": "2026-08-15T11:00:00Z"},
            {"candidate_id": "AU", "source": "skill_alignment", "score": 75.0, "timestamp": "2026-08-15T12:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        resp = client.get("/candidates/AU/audit")
        last_entry = resp.json()["audit_log"][-1]

        # Should have 3 input scores in the last audit entry
        assert len(last_entry["input_scores"]) == 3
        sources = {s["source"] for s in last_entry["input_scores"]}
        assert sources == {"resume_scoring", "interview_scoring", "skill_alignment"}

    def test_audit_reasoning_is_human_readable(self, client, sample_event):
        """Reasoning should be a descriptive string, not a code reference."""
        client.post("/events", json=sample_event)

        resp = client.get("/candidates/C001/audit")
        entry = resp.json()["audit_log"][0]
        reasoning = entry["reasoning"]
        assert isinstance(reasoning, str)
        assert len(reasoning) > 10  # not just "ok" or empty

    def test_audit_for_below_threshold_mentions_fallback(self, client, below_threshold_events):
        """When all scores are below threshold, audit should mention fallback logic."""
        for e in below_threshold_events:
            client.post("/events", json=e)

        resp = client.get("/candidates/C003/audit")
        last_entry = resp.json()["audit_log"][-1]
        assert "fallback" in last_entry["rule_applied"].lower() or "No source met threshold" in last_entry["reasoning"]

    def test_audit_versions_increment(self, client, sample_event, interview_event):
        """Each reconciliation should increment the version number."""
        client.post("/events", json=sample_event)
        client.post("/events", json=interview_event)

        resp = client.get("/candidates/C001/audit")
        entries = resp.json()["audit_log"]
        assert entries[0]["version"] == 1
        assert entries[1]["version"] == 2

    def test_audit_nonexistent_candidate_returns_404(self, client):
        resp = client.get("/candidates/GHOST/audit")
        assert resp.status_code == 404

    def test_audit_immutability_after_replay(self, client):
        """
        Audit log for the ORIGINAL reconciliation should still exist even after replay
        adds new entries. Old entries are never deleted.
        """
        events = [
            {"candidate_id": "AI", "source": "resume_scoring", "score": 80.0, "timestamp": "2026-08-15T10:00:00Z"},
            {"candidate_id": "AI", "source": "interview_scoring", "score": 90.0, "timestamp": "2026-08-15T11:00:00Z"},
        ]
        for e in events:
            client.post("/events", json=e)

        audit_before = client.get("/candidates/AI/audit").json()
        count_before = len(audit_before["audit_log"])

        # Replay the same events
        client.post("/replay", json={"events": events})

        audit_after = client.get("/candidates/AI/audit").json()
        count_after = len(audit_after["audit_log"])

        # Replay should ADD new audit entries, not remove old ones
        assert count_after > count_before

        # Old entries should still be there (check IDs are preserved)
        old_ids = {e["id"] for e in audit_before["audit_log"]}
        new_ids = {e["id"] for e in audit_after["audit_log"]}
        assert old_ids.issubset(new_ids)
