"""
Streamlit Dashboard for Candidate Score Reconciliation Engine.

Run: streamlit run dashboard/app.py
Requires the FastAPI server to be running on http://localhost:8000
"""

import streamlit as st
import requests
import json
import pandas as pd
from datetime import datetime

API_BASE = "http://localhost:8000"

st.set_page_config(
    page_title="Candidate Score Reconciliation",
    page_icon="📊",
    layout="wide"
)

# ── Custom CSS ──────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .main-header {
        font-size: 2.2rem;
        font-weight: 700;
        color: #1f2937;
        margin-bottom: 0.5rem;
    }
    .metric-card {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        padding: 1.2rem;
        border-radius: 12px;
        color: white;
        text-align: center;
    }
    .metric-card h3 { margin: 0; font-size: 0.9rem; opacity: 0.85; }
    .metric-card h1 { margin: 0.3rem 0 0; font-size: 2rem; }
    .score-high { color: #10b981; font-weight: 700; }
    .score-mid { color: #f59e0b; font-weight: 700; }
    .score-low { color: #ef4444; font-weight: 700; }
</style>
""", unsafe_allow_html=True)


def api_get(path: str):
    """Make a GET request to the API and return the JSON response."""
    try:
        resp = requests.get(f"{API_BASE}{path}", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except requests.ConnectionError:
        st.error("Cannot connect to the API server. Make sure it's running on http://localhost:8000")
        return None
    except requests.HTTPError as e:
        st.error(f"API error: {e.response.status_code} — {e.response.text}")
        return None


def api_post(path: str, data: dict):
    """Make a POST request to the API."""
    try:
        resp = requests.post(f"{API_BASE}{path}", json=data, timeout=10)
        return resp
    except requests.ConnectionError:
        st.error("Cannot connect to the API server.")
        return None


def api_put(path: str, data: dict):
    """Make a PUT request to the API."""
    try:
        resp = requests.put(f"{API_BASE}{path}", json=data, timeout=5)
        resp.raise_for_status()
        return resp.json()
    except requests.ConnectionError:
        st.error("Cannot connect to the API server.")
        return None


def score_color(score: float) -> str:
    if score >= 80:
        return "score-high"
    elif score >= 60:
        return "score-mid"
    return "score-low"


# ── Sidebar Navigation ─────────────────────────────────────────────────────
st.sidebar.title("📊 Navigation")
page = st.sidebar.radio("Go to", [
    "🏠 Dashboard",
    "📝 Submit Event",
    "🔄 Replay Events",
    "⚙️ Rules Configuration",
    "📜 Audit Log"
])

# ── Page: Dashboard ────────────────────────────────────────────────────────
if page == "🏠 Dashboard":
    st.markdown('<div class="main-header">Candidate Score Reconciliation Dashboard</div>', unsafe_allow_html=True)

    # Health check
    health = api_get("/health")
    if health:
        st.success(f"API Status: {health['status'].upper()}")

    # Load all candidates
    data = api_get("/candidates")
    if data and data.get("candidates"):
        candidates = data["candidates"]

        # Metrics row
        col1, col2, col3, col4 = st.columns(4)
        scores = [c["final_score"] for c in candidates]
        with col1:
            st.metric("Total Candidates", len(candidates))
        with col2:
            st.metric("Avg Final Score", f"{sum(scores)/len(scores):.1f}")
        with col3:
            st.metric("Highest Score", f"{max(scores):.1f}")
        with col4:
            st.metric("Lowest Score", f"{min(scores):.1f}")

        st.divider()

        # Candidates table
        st.subheader("All Candidates")
        table_data = []
        for c in candidates:
            table_data.append({
                "Candidate ID": c["candidate_id"],
                "Final Score": c["final_score"],
                "Last Updated": c["last_updated"],
                "Sources": len(c["evidence"]),
                "Version": c["version"]
            })
        df = pd.DataFrame(table_data)
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.divider()

        # Individual candidate details
        st.subheader("Candidate Detail View")
        candidate_ids = [c["candidate_id"] for c in candidates]
        selected = st.selectbox("Select a candidate", candidate_ids)

        if selected:
            state = api_get(f"/candidates/{selected}")
            if state:
                col_left, col_right = st.columns(2)

                with col_left:
                    st.markdown("#### Score Breakdown")
                    evidence_data = []
                    for ev in state["evidence"]:
                        evidence_data.append({
                            "Source": ev["source"],
                            "Score": ev["score"],
                            "Timestamp": ev["timestamp"],
                            "Reason": ev["reason"]
                        })
                    ev_df = pd.DataFrame(evidence_data)
                    st.dataframe(ev_df, use_container_width=True, hide_index=True)

                with col_right:
                    st.markdown("#### Score Visualization")
                    if evidence_data:
                        chart_df = pd.DataFrame({
                            "Source": [e["Source"] for e in evidence_data],
                            "Score": [e["Score"] for e in evidence_data]
                        })
                        st.bar_chart(chart_df.set_index("Source"))

                # Audit history
                audit = api_get(f"/candidates/{selected}/audit")
                if audit and audit.get("audit_log"):
                    st.markdown("#### Decision History")
                    for entry in audit["audit_log"]:
                        with st.expander(f"v{entry['version']} — Score: {entry['final_score']} — {entry['decided_at']}"):
                            st.write(f"**Rule Applied:** {entry['rule_applied']}")
                            st.write(f"**Reasoning:** {entry['reasoning']}")
                            st.write("**Input Scores:**")
                            st.json(entry["input_scores"])
    elif data:
        st.info("No candidates in the system yet. Submit some events to get started.")

# ── Page: Submit Event ──────────────────────────────────────────────────────
elif page == "📝 Submit Event":
    st.markdown('<div class="main-header">Submit Score Event</div>', unsafe_allow_html=True)

    with st.form("event_form"):
        col1, col2 = st.columns(2)
        with col1:
            candidate_id = st.text_input("Candidate ID", placeholder="e.g., C001")
            source = st.selectbox("Scoring Source", [
                "resume_scoring", "interview_scoring", "skill_alignment"
            ])
        with col2:
            score = st.slider("Score", 0.0, 100.0, 75.0, 0.1)
            timestamp = st.text_input(
                "Timestamp (ISO 8601)",
                value=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
            )

        submitted = st.form_submit_button("Submit Event", use_container_width=True)

        if submitted:
            if not candidate_id:
                st.error("Candidate ID is required")
            else:
                event = {
                    "candidate_id": candidate_id,
                    "source": source,
                    "score": score,
                    "timestamp": timestamp
                }
                resp = api_post("/events", event)
                if resp:
                    if resp.status_code == 201:
                        data = resp.json()
                        st.success(f"Event created! Final score for {candidate_id}: {data['final_score']}")
                    elif resp.status_code == 409:
                        st.warning("Duplicate event — already exists in the system.")
                    else:
                        st.error(f"Error {resp.status_code}: {resp.text}")

# ── Page: Replay Events ────────────────────────────────────────────────────
elif page == "🔄 Replay Events":
    st.markdown('<div class="main-header">Replay Events</div>', unsafe_allow_html=True)

    st.markdown("Paste a JSON array of events to replay. This will clear existing state for affected candidates and rebuild from the provided events.")

    events_json = st.text_area(
        "Events JSON",
        height=300,
        placeholder='[\n  {"candidate_id": "C001", "source": "resume_scoring", "score": 82.5, "timestamp": "2026-08-15T10:00:00Z"}\n]'
    )

    if st.button("Replay Events", use_container_width=True):
        if events_json:
            try:
                events = json.loads(events_json)
                resp = api_post("/replay", {"events": events})
                if resp and resp.status_code == 200:
                    data = resp.json()
                    st.success(f"Replayed successfully! {data['candidates_updated']} candidate(s) updated.")
                    for state in data["states"]:
                        st.write(f"**{state['candidate_id']}**: Final Score = {state['final_score']}")
                elif resp:
                    st.error(f"Error {resp.status_code}: {resp.text}")
            except json.JSONDecodeError:
                st.error("Invalid JSON. Please check your input.")

    # Load fixtures button
    st.divider()
    st.subheader("Load Sample Fixtures")
    if st.button("Load fixtures/sample_events.json", use_container_width=True):
        try:
            with open("fixtures/sample_events.json", "r") as f:
                fixture = json.load(f)
            events = fixture["events"]
            loaded = 0
            dupes = 0
            for event in events:
                payload = {
                    "candidate_id": event["candidate_id"],
                    "source": event["source"],
                    "score": event["score"],
                    "timestamp": event["timestamp"]
                }
                resp = api_post("/events", payload)
                if resp and resp.status_code == 201:
                    loaded += 1
                elif resp and resp.status_code == 409:
                    dupes += 1
            st.success(f"Loaded {loaded} events ({dupes} duplicates skipped)")
        except FileNotFoundError:
            st.error("fixtures/sample_events.json not found. Run from the project root directory.")

# ── Page: Rules Configuration ──────────────────────────────────────────────
elif page == "⚙️ Rules Configuration":
    st.markdown('<div class="main-header">Reconciliation Rules</div>', unsafe_allow_html=True)

    rules = api_get("/rules")
    if rules:
        st.markdown("#### Current Rules")
        st.json(rules)

        st.divider()
        st.markdown("#### Update Rules")

        with st.form("rules_form"):
            priority_str = st.text_input(
                "Priority (comma-separated)",
                value=", ".join(rules["priority"])
            )
            threshold = st.slider(
                "Fallback Threshold",
                0.0, 100.0,
                float(rules["fallback_threshold"]),
                0.5
            )
            update = st.form_submit_button("Update Rules", use_container_width=True)

            if update:
                priority_list = [p.strip() for p in priority_str.split(",") if p.strip()]
                new_rules = {
                    "priority": priority_list,
                    "fallback_threshold": threshold
                }
                result = api_put("/rules", new_rules)
                if result:
                    st.success("Rules updated successfully!")
                    st.json(result)

# ── Page: Audit Log ─────────────────────────────────────────────────────────
elif page == "📜 Audit Log":
    st.markdown('<div class="main-header">Audit Log Viewer</div>', unsafe_allow_html=True)

    candidate_id = st.text_input("Enter Candidate ID", placeholder="e.g., C001")

    if candidate_id:
        audit = api_get(f"/candidates/{candidate_id}/audit")
        if audit and audit.get("audit_log"):
            st.subheader(f"Audit Trail for {candidate_id}")
            st.write(f"**{len(audit['audit_log'])} decision(s)** recorded")

            for entry in audit["audit_log"]:
                with st.expander(
                    f"Version {entry['version']} | Score: {entry['final_score']} | {entry['decided_at']}"
                ):
                    col1, col2 = st.columns(2)
                    with col1:
                        st.markdown(f"**Rule Applied:** `{entry['rule_applied']}`")
                        st.markdown(f"**Final Score:** {entry['final_score']}")
                        st.markdown(f"**Reasoning:** {entry['reasoning']}")
                    with col2:
                        st.markdown("**Input Scores:**")
                        input_df = pd.DataFrame(entry["input_scores"])
                        st.dataframe(input_df, use_container_width=True, hide_index=True)
        elif candidate_id:
            st.warning(f"No audit log found for candidate '{candidate_id}'")
