import os
import tempfile
import pytest
from fastapi.testclient import TestClient

from app.database import init_db, DATABASE_PATH
from app.main import app, _get_conn
from app import database as db_module


@pytest.fixture(autouse=True)
def isolated_db(tmp_path):
    """
    Each test gets its own isolated SQLite database file.
    Patches DATABASE_PATH and _get_conn so the app uses the temp DB.
    """
    test_db = str(tmp_path / "test.db")

    # Patch the module-level DATABASE_PATH
    original_path = db_module.DATABASE_PATH
    db_module.DATABASE_PATH = test_db

    # Initialize fresh schema
    init_db(test_db)

    yield test_db

    # Restore
    db_module.DATABASE_PATH = original_path


@pytest.fixture
def client(isolated_db):
    """FastAPI test client backed by the isolated DB."""
    return TestClient(app)


@pytest.fixture
def sample_event():
    """A single valid score event."""
    return {
        "candidate_id": "C001",
        "source": "resume_scoring",
        "score": 82.5,
        "timestamp": "2026-08-15T10:00:00Z"
    }


@pytest.fixture
def interview_event():
    """A valid interview score event for C001."""
    return {
        "candidate_id": "C001",
        "source": "interview_scoring",
        "score": 91.0,
        "timestamp": "2026-08-15T11:00:00Z"
    }


@pytest.fixture
def below_threshold_events():
    """Three events for C003, all below the default threshold of 70."""
    return [
        {
            "candidate_id": "C003",
            "source": "resume_scoring",
            "score": 55.0,
            "timestamp": "2026-08-15T10:00:00Z"
        },
        {
            "candidate_id": "C003",
            "source": "interview_scoring",
            "score": 62.0,
            "timestamp": "2026-08-15T11:00:00Z"
        },
        {
            "candidate_id": "C003",
            "source": "skill_alignment",
            "score": 48.0,
            "timestamp": "2026-08-15T12:00:00Z"
        }
    ]


@pytest.fixture
def tiebreaker_events():
    """Two events with identical scores but different timestamps for tiebreaking."""
    return [
        {
            "candidate_id": "C004",
            "source": "resume_scoring",
            "score": 85.0,
            "timestamp": "2026-08-15T10:00:00Z"
        },
        {
            "candidate_id": "C004",
            "source": "interview_scoring",
            "score": 85.0,
            "timestamp": "2026-08-15T12:00:00Z"
        }
    ]
