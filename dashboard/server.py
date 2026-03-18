"""
dashboard/server.py — FastAPI server for the evolution dashboard.

Start with:
    uvicorn dashboard.server:app --reload --port 8000
"""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse

ROOT = Path(__file__).parent.parent
OUT_DIR = ROOT / "out"
SKILL_FILE = ROOT / "skill" / "SKILL.md"
INDEX_HTML = Path(__file__).parent / "index.html"

app = FastAPI(title="Skill Evolution Dashboard")


def _read_json(path: Path) -> dict | list:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


@app.get("/")
async def index():
    if not INDEX_HTML.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(INDEX_HTML, media_type="text/html")


@app.get("/api/status")
async def api_status():
    data = _read_json(OUT_DIR / "status.json")
    if not data:
        # Return a default "not started" payload
        data = {
            "running": False,
            "epoch": 0,
            "max_epochs": 10,
            "patience": 0,
            "max_patience": 3,
            "elapsed_seconds": 0,
            "budget_seconds": 600,
            "best_score": 0,
            "pass_rate": 0,
            "avg_quality": 0,
            "last_action": "not_started",
        }
    return JSONResponse(data)


@app.get("/api/evolution")
async def api_evolution():
    data = _read_json(OUT_DIR / "evolution.json")
    if not isinstance(data, list):
        data = []
    return JSONResponse(data)


@app.get("/api/latest")
async def api_latest():
    data = _read_json(OUT_DIR / "latest.json")
    if not data:
        data = {"pass_rate": 0, "avg_quality": 0, "results": []}
    return JSONResponse(data)


@app.get("/api/skill")
async def api_skill():
    if not SKILL_FILE.exists():
        return JSONResponse({"content": ""})
    try:
        content = SKILL_FILE.read_text(encoding="utf-8")
    except OSError:
        content = ""
    return JSONResponse({"content": content})
