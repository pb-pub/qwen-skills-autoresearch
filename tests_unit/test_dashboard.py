"""
Unit tests for dashboard/server.py

Uses FastAPI's TestClient (requires httpx).
Install: pip install httpx
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

# httpx is required by FastAPI TestClient — skip all tests if missing
pytest.importorskip("httpx")

from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def out_dir(tmp_path):
    """Create a temporary out/ directory and patch dashboard.server.OUT_DIR."""
    d = tmp_path / "out"
    d.mkdir()
    return d


@pytest.fixture()
def skill_file(tmp_path):
    """Create a temporary skill/SKILL.md and patch dashboard.server.SKILL_FILE."""
    skill_dir = tmp_path / "skill"
    skill_dir.mkdir()
    sf = skill_dir / "SKILL.md"
    sf.write_text("---\nname: test-skill\n---\nBody.\n")
    return sf


@pytest.fixture()
def index_html(tmp_path):
    """Create a temporary index.html and patch dashboard.server.INDEX_HTML."""
    p = tmp_path / "index.html"
    p.write_text("<html><body>dashboard</body></html>")
    return p


@pytest.fixture()
def client(out_dir, skill_file, index_html):
    """Return a TestClient with all paths patched to tmp dirs."""
    import dashboard.server as srv
    srv.OUT_DIR = out_dir
    srv.SKILL_FILE = skill_file
    srv.INDEX_HTML = index_html
    return TestClient(srv.app)


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------

class TestIndexEndpoint:
    def test_returns_html(self, client, index_html):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "dashboard" in resp.text

    def test_404_when_html_missing(self, client):
        import dashboard.server as srv
        srv.INDEX_HTML = Path("/nonexistent/index.html")
        resp = client.get("/")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/status
# ---------------------------------------------------------------------------

class TestStatusEndpoint:
    def test_returns_default_when_file_missing(self, client):
        resp = client.get("/api/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["last_action"] == "not_started"
        assert data["running"] is False

    def test_returns_file_content(self, client, out_dir):
        status = {
            "running": True, "epoch": 3, "max_epochs": 10,
            "patience": 1, "max_patience": 3,
            "elapsed_seconds": 120.0, "budget_seconds": 600,
            "best_score": 0.85, "pass_rate": 0.857, "avg_quality": 0.667,
            "last_action": "improved",
        }
        (out_dir / "status.json").write_text(json.dumps(status))
        resp = client.get("/api/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["epoch"] == 3
        assert data["running"] is True
        assert data["last_action"] == "improved"

    def test_handles_corrupt_json(self, client, out_dir):
        (out_dir / "status.json").write_text("NOT JSON{{{")
        resp = client.get("/api/status")
        assert resp.status_code == 200
        assert resp.json()["last_action"] == "not_started"


# ---------------------------------------------------------------------------
# GET /api/evolution
# ---------------------------------------------------------------------------

class TestEvolutionEndpoint:
    def test_returns_empty_list_when_missing(self, client):
        resp = client.get("/api/evolution")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_returns_list(self, client, out_dir):
        records = [
            {"epoch": 0, "combined": 0.35, "action": "baseline"},
            {"epoch": 1, "combined": 0.71, "action": "improved"},
        ]
        (out_dir / "evolution.json").write_text(json.dumps(records))
        resp = client.get("/api/evolution")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        assert data[1]["epoch"] == 1

    def test_handles_object_instead_of_list(self, client, out_dir):
        (out_dir / "evolution.json").write_text(json.dumps({"oops": True}))
        resp = client.get("/api/evolution")
        assert resp.status_code == 200
        assert resp.json() == []


# ---------------------------------------------------------------------------
# GET /api/latest
# ---------------------------------------------------------------------------

class TestLatestEndpoint:
    def test_returns_default_when_missing(self, client):
        resp = client.get("/api/latest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"] == []
        assert data["pass_rate"] == 0

    def test_returns_file_content(self, client, out_dir):
        payload = {
            "pass_rate": 0.857,
            "avg_quality": 0.667,
            "results": [{"test": "t1.prompt", "passed": True}],
        }
        (out_dir / "latest.json").write_text(json.dumps(payload))
        resp = client.get("/api/latest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["pass_rate"] == pytest.approx(0.857)
        assert len(data["results"]) == 1


# ---------------------------------------------------------------------------
# GET /api/skill
# ---------------------------------------------------------------------------

class TestSkillEndpoint:
    def test_returns_skill_content(self, client, skill_file):
        resp = client.get("/api/skill")
        assert resp.status_code == 200
        data = resp.json()
        assert "test-skill" in data["content"]

    def test_returns_empty_when_file_missing(self, client):
        import dashboard.server as srv
        srv.SKILL_FILE = Path("/nonexistent/SKILL.md")
        resp = client.get("/api/skill")
        assert resp.status_code == 200
        assert resp.json()["content"] == ""
