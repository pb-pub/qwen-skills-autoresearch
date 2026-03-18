"""
agent.py — Generic evolution loop for Qwen Code skill improvement.

Iteratively mutates skill/SKILL.md using qwen, evaluates with runner.py,
and keeps changes only when the combined score improves.

Constants:
  MAX_EPOCHS     = 10
  PATIENCE       = 3   (stop after N consecutive non-improving epochs)
  BUDGET_SECONDS = 3600
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import yaml

from runner import SKILL_FILE, TESTS_DIR, OUT_DIR, run_tests, read_skill_name

DASHBOARD_PORT = 8000


def start_dashboard() -> subprocess.Popen:
    """Start the uvicorn dashboard server in the background and return the process."""
    cmd = [
        sys.executable, "-m", "uvicorn",
        "dashboard.server:app",
        "--port", str(DASHBOARD_PORT),
        "--log-level", "warning",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    # Give the server a moment to bind the port
    time.sleep(1.5)
    if proc.poll() is not None:
        err = proc.stderr.read() if proc.stderr else ""
        print(f"ERROR: Dashboard failed to start.\n{err}", file=sys.stderr)
        sys.exit(1)
    return proc


def stop_dashboard(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

# ---------------------------------------------------------------------------
# Constants (overridable via CLI args)
# ---------------------------------------------------------------------------
MAX_EPOCHS = 10
PATIENCE = 3
BUDGET_SECONDS = 3600

ROOT = Path(__file__).parent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def combined_score(pass_rate: float, avg_quality: float) -> float:
    return 0.7 * pass_rate + 0.3 * avg_quality


def write_status(
    running: bool,
    epoch: int,
    patience: int,
    best_score: float,
    pass_rate: float,
    avg_quality: float,
    elapsed: float,
    last_action: str,
) -> None:
    status = {
        "running": running,
        "epoch": epoch,
        "max_epochs": MAX_EPOCHS,
        "patience": patience,
        "max_patience": PATIENCE,
        "elapsed_seconds": round(elapsed, 1),
        "budget_seconds": BUDGET_SECONDS,
        "best_score": round(best_score, 4),
        "pass_rate": round(pass_rate, 4),
        "avg_quality": round(avg_quality, 4),
        "last_action": last_action,
    }
    (OUT_DIR / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")


def append_evolution(evolution: list) -> None:
    (OUT_DIR / "evolution.json").write_text(json.dumps(evolution, indent=2), encoding="utf-8")


def build_failure_summary(latest: dict) -> str:
    """Build a human-readable failure summary from the latest test run."""
    lines = []
    false_positives = []
    false_negatives = []
    missing_markers_agg: dict[str, int] = {}

    for r in latest.get("results", []):
        if not r["passed"]:
            if r["expected_trigger"] and not r["trigger_detected"]:
                false_negatives.append(r["prompt"])
            elif not r["expected_trigger"] and r["trigger_detected"]:
                false_positives.append(r["prompt"])
        for m in r.get("quality_markers_missing", []):
            missing_markers_agg[m] = missing_markers_agg.get(m, 0) + 1

    if false_positives:
        lines.append("FALSE POSITIVES (skill triggered when it should NOT have):")
        for p in false_positives:
            lines.append(f"  - {p[:100]}")
    if false_negatives:
        lines.append("FALSE NEGATIVES (skill did NOT trigger when it should have):")
        for p in false_negatives:
            lines.append(f"  - {p[:100]}")
    if missing_markers_agg:
        sorted_markers = sorted(missing_markers_agg.items(), key=lambda x: -x[1])
        lines.append("QUALITY MARKERS FREQUENTLY MISSING (marker: count):")
        for marker, count in sorted_markers:
            lines.append(f"  - '{marker}': missing in {count} test(s)")

    return "\n".join(lines) if lines else "No failures detected."


def collect_all_quality_markers() -> list[str]:
    """Aggregate unique quality markers from all test files."""
    markers = set()
    for tf in TESTS_DIR.glob("*.prompt"):
        try:
            data = json.loads(tf.read_text(encoding="utf-8"))
            for m in data.get("quality_markers", []):
                markers.add(m)
        except (json.JSONDecodeError, OSError):
            pass
    return sorted(markers)


def run_qwen_mutation(prompt: str, timeout: int = 180) -> None:
    """Run qwen to mutate skill/SKILL.md in root directory."""
    qwen_bin = shutil.which("qwen") or "qwen"
    # Pass prompt via stdin to avoid shell argument length limits (Windows ~32K chars).
    # The bare --yolo flag puts qwen in non-interactive edit mode.
    cmd = [qwen_bin, "--yolo", "--output-format", "stream-json"]
    try:
        result = subprocess.run(
            cmd,
            input=prompt,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        combined = (result.stdout or "") + (result.stderr or "")
        if not combined.strip():
            print("  mutation produced no output")
    except subprocess.TimeoutExpired:
        print(f"  WARNING: mutation qwen call timed out after {timeout}s")
    except FileNotFoundError:
        print(f"ERROR: '{qwen_bin}' not found.", file=sys.stderr)
        sys.exit(1)


HINTS_FILE = ROOT / "hints.md"


def build_mutation_prompt(
    skill_text: str,
    failure_summary: str,
    all_markers: list[str],
    epoch: int,
) -> str:
    markers_str = ", ".join(f'"{m}"' for m in all_markers) if all_markers else "(none)"

    hints_section = ""
    if HINTS_FILE.exists():
        hints_text = HINTS_FILE.read_text(encoding="utf-8").strip()
        if hints_text:
            hints_section = f"\nUSER HINTS (take these into account):\n{hints_text}\n"

    return f"""Rewrite skill/SKILL.md to fix these test failures:

{failure_summary}

The rewritten skill must include code templates containing all of these strings: {markers_str}

Current skill text:
```
{skill_text}
```

Epoch: {epoch}
{hints_section}
IMPORTANT: You MUST use your file-write tool to overwrite skill/SKILL.md with the improved version.
Keep the `name:` frontmatter field unchanged. Do not just describe changes — actually write the file.
YAML FRONTMATTER RULE: if the frontmatter contains a `description:` field with colons in its value, \
use a YAML block scalar (e.g. `description: >-\\n  ...`) to avoid parse errors."""


# ---------------------------------------------------------------------------
# Main evolution loop
# ---------------------------------------------------------------------------

def main() -> None:
    global MAX_EPOCHS, PATIENCE, BUDGET_SECONDS

    parser = argparse.ArgumentParser(description="Skill evolution loop")
    parser.add_argument("--epochs", type=int, default=MAX_EPOCHS, help="Max epochs (default: %(default)s)")
    parser.add_argument("--patience", type=int, default=PATIENCE, help="Stop after N non-improving epochs (default: %(default)s)")
    parser.add_argument("--budget", type=int, default=BUDGET_SECONDS, help="Time budget in seconds (default: %(default)s)")
    args = parser.parse_args()

    MAX_EPOCHS = args.epochs
    PATIENCE = args.patience
    BUDGET_SECONDS = args.budget

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "backups").mkdir(exist_ok=True)

    # --- Start dashboard ---
    print(f"Starting dashboard on http://localhost:{DASHBOARD_PORT} …")
    dashboard_proc = start_dashboard()
    webbrowser.open(f"http://localhost:{DASHBOARD_PORT}")
    print(f"Dashboard running (PID {dashboard_proc.pid}). Press Ctrl+C to stop.\n")

    try:
        _run_evolution()
    finally:
        print("\nShutting down dashboard…")
        stop_dashboard(dashboard_proc)


def _run_evolution() -> None:
    skill_name = read_skill_name()
    print(f"Skill name: {skill_name}")
    print(f"MAX_EPOCHS={MAX_EPOCHS}, PATIENCE={PATIENCE}, BUDGET={BUDGET_SECONDS}s\n")

    all_markers = collect_all_quality_markers()
    t_start = time.monotonic()

    # --- Baseline (epoch 0) ---
    print("=== Epoch 0 (baseline) ===")
    baseline = run_tests(skill_name)
    pr = baseline["pass_rate"]
    aq = baseline["avg_quality"]
    cs = combined_score(pr, aq)

    best_score = cs
    best_pr = pr
    best_aq = aq
    best_skill_text = SKILL_FILE.read_text(encoding="utf-8")

    # Backup the baseline skill so it can always be recovered
    baseline_backup = OUT_DIR / "backups" / "skill_epoch_0_baseline.md"
    baseline_backup.write_text(best_skill_text, encoding="utf-8")

    evolution = [{"epoch": 0, "pass_rate": pr, "avg_quality": aq, "combined": cs, "action": "baseline"}]
    append_evolution(evolution)

    elapsed = time.monotonic() - t_start
    write_status(True, 0, 0, best_score, pr, aq, elapsed, "baseline")
    print(f"Baseline: pass_rate={pr:.3f}  avg_quality={aq:.3f}  combined={cs:.3f}")

    patience_counter = 0

    for epoch in range(1, MAX_EPOCHS + 1):
        elapsed = time.monotonic() - t_start

        # --- Stop conditions ---
        if patience_counter >= PATIENCE:
            print(f"\nStopping: patience limit ({PATIENCE}) reached.")
            break
        if elapsed > BUDGET_SECONDS:
            print(f"\nStopping: time budget ({BUDGET_SECONDS}s) exceeded.")
            break
        if best_pr == 1.0 and best_aq == 1.0:
            print("\nStopping: perfect score achieved.")
            break

        print(f"\n=== Epoch {epoch} (patience={patience_counter}) ===")

        # --- Build failure summary ---
        try:
            latest = json.loads((OUT_DIR / "latest.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            latest = {}
        failure_summary = build_failure_summary(latest)
        print(f"Failure summary:\n{failure_summary}\n")

        # --- Save current skill text ---
        prev_skill_text = SKILL_FILE.read_text(encoding="utf-8")

        # --- Mutate skill ---
        mutation_prompt = build_mutation_prompt(prev_skill_text, failure_summary, all_markers, epoch)
        print("Running qwen mutation...")
        run_qwen_mutation(mutation_prompt)

        # --- Check if skill changed ---
        new_skill_text = SKILL_FILE.read_text(encoding="utf-8")
        print(f"  skill changed: {new_skill_text != prev_skill_text}")
        if new_skill_text == prev_skill_text:
            print("  Skill unchanged — skipping evaluation.")
            patience_counter += 1
            action = "unchanged"
            evolution.append({
                "epoch": epoch,
                "pass_rate": best_pr,
                "avg_quality": best_aq,
                "combined": best_score,
                "action": action,
            })
            append_evolution(evolution)
            elapsed = time.monotonic() - t_start
            write_status(True, epoch, patience_counter, best_score, best_pr, best_aq, elapsed, action)
            continue

        # --- Back up every mutation attempt immediately (before evaluation) ---
        attempt_backup = OUT_DIR / "backups" / f"skill_epoch_{epoch}_attempt.md"
        attempt_backup.write_text(new_skill_text, encoding="utf-8")

        # --- Evaluate new skill ---
        result = run_tests(skill_name)
        new_pr = result["pass_rate"]
        new_aq = result["avg_quality"]
        new_cs = combined_score(new_pr, new_aq)

        print(f"  New scores: pass_rate={new_pr:.3f}  avg_quality={new_aq:.3f}  combined={new_cs:.3f}")
        print(f"  Best so far: {best_score:.3f}")

        if new_cs > best_score:
            # Improvement — rename attempt backup to reflect outcome
            improved_backup = OUT_DIR / "backups" / f"skill_epoch_{epoch}_improved.md"
            attempt_backup.rename(improved_backup)
            best_score = new_cs
            best_pr = new_pr
            best_aq = new_aq
            best_skill_text = new_skill_text
            patience_counter = 0
            action = "improved"
            print(f"  IMPROVED → backed up to {improved_backup.name}")
        else:
            # No improvement — restore skill; keep attempt backup for inspection
            SKILL_FILE.write_text(prev_skill_text, encoding="utf-8")
            patience_counter += 1
            action = "reverted"
            print(f"  No improvement — skill reverted (patience={patience_counter}), attempt saved to {attempt_backup.name}")

        evolution.append({
            "epoch": epoch,
            "pass_rate": new_pr if action != "reverted" else best_pr,
            "avg_quality": new_aq if action != "reverted" else best_aq,
            "combined": new_cs if action != "reverted" else best_score,
            "action": action,
        })
        append_evolution(evolution)

        elapsed = time.monotonic() - t_start
        write_status(True, epoch, patience_counter, best_score, best_pr, best_aq, elapsed, action)

    # --- Ensure best skill is installed ---
    current_skill = SKILL_FILE.read_text(encoding="utf-8")
    if current_skill != best_skill_text:
        print("\nRestoring best skill to skill/SKILL.md")
        SKILL_FILE.write_text(best_skill_text, encoding="utf-8")

    elapsed = time.monotonic() - t_start
    stop_reason = (
        "patience" if patience_counter >= PATIENCE
        else "budget" if elapsed > BUDGET_SECONDS
        else "perfect" if best_pr == 1.0 and best_aq == 1.0
        else "max_epochs"
    )
    write_status(False, len(evolution) - 1, patience_counter, best_score, best_pr, best_aq, elapsed, f"done:{stop_reason}")

    print(f"\n{'='*60}")
    print(f"Evolution complete. Epochs run: {len(evolution)-1}")
    print(f"Best combined score: {best_score:.4f}  (pass_rate={best_pr:.3f}, avg_quality={best_aq:.3f})")
    print(f"Total time: {elapsed:.1f}s")
    print(f"Stop reason: {stop_reason}")


if __name__ == "__main__":
    main()
