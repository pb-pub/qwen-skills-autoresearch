"""
runner.py — Generic evaluation engine for Qwen Code skill testing.

Reads skill/SKILL.md, installs it into project/, runs each tests/*.prompt,
and writes out/latest.json with per-test results.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).parent
SKILL_FILE = ROOT / "skill" / "SKILL.md"
PROJECT_DIR = ROOT / "project"
TESTS_DIR = ROOT / "tests"
OUT_DIR = ROOT / "out"
SETTINGS_SRC = ROOT / ".qwen" / "settings.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def read_skill_name() -> str:
    """Parse the YAML frontmatter of skill/SKILL.md and return the name field."""
    text = SKILL_FILE.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            front = yaml.safe_load(parts[1])
            if front and "name" in front:
                return front["name"]
    raise ValueError("Could not read 'name' from skill/SKILL.md frontmatter")


def snapshot_files(directory: Path, exclude: tuple[str, ...] = ()) -> set:
    """Return a set of relative file paths under directory, skipping excluded subdirs."""
    result = set()
    if not directory.exists():
        return result
    for p in directory.rglob("*"):
        if p.is_file():
            parts = p.relative_to(directory).parts
            if any(parts[0] == ex for ex in exclude):
                continue
            try:
                result.add(str(p.relative_to(directory)))
            except ValueError:
                pass
    return result


def detect_trigger(stdout: str) -> bool:
    """
    Detect whether qwen used a skill tool during the run.

    Strategy:
    1. Parse NDJSON lines; look for tool_use events where name contains "skill".
    2. Fallback: check if "tool_use" and "skill" appear on the same line.
    """
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        # Try JSON parse
        try:
            obj = json.loads(line)
            # Stream-JSON events have type / name fields
            event_type = obj.get("type", "")
            if event_type == "tool_use":
                name = obj.get("name", "")
                if "skill" in name.lower():
                    return True
            # Some formats nest inside content blocks
            for block in obj.get("content", []):
                if isinstance(block, dict):
                    if block.get("type") == "tool_use" and "skill" in block.get("name", "").lower():
                        return True
        except (json.JSONDecodeError, TypeError):
            # Fallback: substring match
            if "tool_use" in line and "skill" in line:
                return True
    return False


def run_qwen(prompt: str, cwd: Path, timeout: int = 180) -> tuple[str, bool]:
    """
    Run `qwen --yolo --output-format stream-json "<prompt>"` in cwd.

    Returns (stdout, timed_out).
    """
    qwen_bin = shutil.which("qwen") or "qwen"
    cmd = [qwen_bin, "--yolo", "--output-format", "stream-json", prompt]
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return (result.stdout or "") + (result.stderr or ""), False
    except subprocess.TimeoutExpired as exc:
        partial = ""
        if exc.stdout:
            partial += exc.stdout if isinstance(exc.stdout, str) else exc.stdout.decode(errors="replace")
        if exc.stderr:
            partial += exc.stderr if isinstance(exc.stderr, str) else exc.stderr.decode(errors="replace")
        return partial, True
    except FileNotFoundError:
        print(f"ERROR: '{qwen_bin}' not found. Is Qwen Code installed and on PATH?", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Core evaluation
# ---------------------------------------------------------------------------

def run_tests(
    skill_name: str | None = None,
    *,
    write_output: bool = True,
) -> dict:
    """
    Evaluate all tests/*.prompt files.

    Returns a dict with pass_rate, avg_quality, and results list.
    """
    if skill_name is None:
        skill_name = read_skill_name()

    # Validate project is a git repo
    if not (PROJECT_DIR / ".git").exists():
        print("ERROR: project/.git not found. Please initialize a git repo in project/.", file=sys.stderr)
        sys.exit(1)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "backups").mkdir(exist_ok=True)
    (OUT_DIR / "debug").mkdir(exist_ok=True)

    # Collect test files
    test_files = sorted(TESTS_DIR.glob("*.prompt"))
    if not test_files:
        print("WARNING: No *.prompt files found in tests/", file=sys.stderr)

    # Destination for skill inside project
    skill_dest_dir = PROJECT_DIR / ".qwen" / "skills" / skill_name
    settings_dest = PROJECT_DIR / ".qwen" / "settings.json"

    results = []
    quality_scores = []

    for test_path in test_files:
        test_name = test_path.name
        print(f"\n--- Running test: {test_name} ---")

        # Parse test file
        test_data = json.loads(test_path.read_text(encoding="utf-8"))
        prompt = test_data["prompt"]
        expected_trigger = test_data["expected_trigger"]
        quality_markers = test_data.get("quality_markers")  # optional

        # --- Reset project ---
        subprocess.run(
            ["git", "-C", str(PROJECT_DIR), "reset", "--hard", "HEAD"],
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(PROJECT_DIR), "clean", "-fd"],
            capture_output=True,
        )

        # --- Restore .qwen config (git clean -fd wiped it) ---
        skill_dest_dir.mkdir(parents=True, exist_ok=True)
        if SETTINGS_SRC.exists():
            settings_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SETTINGS_SRC, settings_dest)

        # --- Install skill ---
        shutil.copy2(SKILL_FILE, skill_dest_dir / "SKILL.md")

        # --- Snapshot before ---
        before_files = snapshot_files(PROJECT_DIR, exclude=(".git", ".qwen"))

        # --- Run qwen ---
        t0 = time.monotonic()
        stdout, timed_out = run_qwen(prompt, PROJECT_DIR)
        elapsed = time.monotonic() - t0
        print(f"  qwen finished in {elapsed:.1f}s (timed_out={timed_out})")

        # --- Save raw output for inspection ---
        debug_log = OUT_DIR / "debug" / f"{test_path.stem}.log"
        debug_log.write_text(stdout, encoding="utf-8", errors="replace")
        print(f"  raw output → out/debug/{debug_log.name}")

        # --- Detect trigger ---
        trigger_detected = detect_trigger(stdout)
        trigger_score = 1 if (trigger_detected == expected_trigger) else 0
        passed = trigger_score == 1

        print(f"  expected_trigger={expected_trigger}  detected={trigger_detected}  pass={passed}")

        # --- Quality scoring ---
        quality_score = None
        markers_found = []
        markers_missing = []

        if quality_markers and expected_trigger:
            after_files = snapshot_files(PROJECT_DIR, exclude=(".git", ".qwen"))
            new_files = after_files - before_files

            if new_files:
                print(f"  new files: {sorted(new_files)}")
            else:
                print("  no new files created")

            # Gather text of new files
            new_content = ""
            for rel in new_files:
                fp = PROJECT_DIR / rel
                try:
                    new_content += fp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass

            for marker in quality_markers:
                if marker in new_content:
                    markers_found.append(marker)
                else:
                    markers_missing.append(marker)

            quality_score = len(markers_found) / len(quality_markers) if quality_markers else None
            quality_scores.append(quality_score)
            print(f"  quality={quality_score:.2f}  found={markers_found}  missing={markers_missing}")

        result = {
            "test": test_name,
            "prompt": prompt[:120] + ("…" if len(prompt) > 120 else ""),
            "expected_trigger": expected_trigger,
            "trigger_detected": trigger_detected,
            "trigger_score": trigger_score,
            "quality_score": quality_score,
            "quality_markers_found": markers_found,
            "quality_markers_missing": markers_missing,
            "passed": passed,
            "timed_out": timed_out,
        }
        results.append(result)

        # Write latest.json after each test (for live dashboard)
        if write_output:
            _write_latest(results, quality_scores)

    pass_rate = sum(r["trigger_score"] for r in results) / len(results) if results else 0.0
    avg_quality = (sum(quality_scores) / len(quality_scores)) if quality_scores else 0.0

    summary = {
        "pass_rate": pass_rate,
        "avg_quality": avg_quality,
        "results": results,
    }

    if write_output:
        (OUT_DIR / "latest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"\n=== Results: pass_rate={pass_rate:.3f}  avg_quality={avg_quality:.3f} ===")
    return summary


def _write_latest(results: list, quality_scores: list) -> None:
    pass_rate = sum(r["trigger_score"] for r in results) / len(results) if results else 0.0
    avg_quality = (sum(quality_scores) / len(quality_scores)) if quality_scores else 0.0
    data = {
        "pass_rate": pass_rate,
        "avg_quality": avg_quality,
        "results": results,
    }
    (OUT_DIR / "latest.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    run_tests()
