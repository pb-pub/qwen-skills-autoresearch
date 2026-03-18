"""
Unit tests for agent.py
"""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest


ROOT = Path(__file__).parent.parent


# ---------------------------------------------------------------------------
# combined_score
# ---------------------------------------------------------------------------

class TestCombinedScore:
    def test_formula(self):
        from agent import combined_score
        assert combined_score(1.0, 1.0) == pytest.approx(1.0)
        assert combined_score(0.0, 0.0) == pytest.approx(0.0)
        assert combined_score(1.0, 0.0) == pytest.approx(0.7)
        assert combined_score(0.0, 1.0) == pytest.approx(0.3)

    def test_mid_values(self):
        from agent import combined_score
        # 0.7*0.5 + 0.3*0.5 = 0.5
        assert combined_score(0.5, 0.5) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# write_status
# ---------------------------------------------------------------------------

class TestWriteStatus:
    def test_writes_valid_json(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.OUT_DIR", tmp_path)
        from agent import write_status
        write_status(True, 3, 1, 0.85, 0.857, 0.667, 142.3, "improved")
        data = json.loads((tmp_path / "status.json").read_text())
        assert data["running"] is True
        assert data["epoch"] == 3
        assert data["patience"] == 1
        assert data["best_score"] == pytest.approx(0.85, abs=1e-3)
        assert data["last_action"] == "improved"

    def test_running_false_when_done(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.OUT_DIR", tmp_path)
        from agent import write_status
        write_status(False, 5, 3, 0.9, 1.0, 0.8, 300.0, "done:patience")
        data = json.loads((tmp_path / "status.json").read_text())
        assert data["running"] is False

    def test_includes_budget_and_max_fields(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.OUT_DIR", tmp_path)
        from agent import write_status
        write_status(True, 1, 0, 0.5, 0.5, 0.5, 10.0, "baseline")
        data = json.loads((tmp_path / "status.json").read_text())
        assert "max_epochs" in data
        assert "max_patience" in data
        assert "budget_seconds" in data


# ---------------------------------------------------------------------------
# append_evolution
# ---------------------------------------------------------------------------

class TestAppendEvolution:
    def test_writes_list(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.OUT_DIR", tmp_path)
        from agent import append_evolution
        records = [
            {"epoch": 0, "pass_rate": 0.5, "avg_quality": 0.0, "combined": 0.35, "action": "baseline"},
            {"epoch": 1, "pass_rate": 0.8, "avg_quality": 0.5, "combined": 0.71, "action": "improved"},
        ]
        append_evolution(records)
        data = json.loads((tmp_path / "evolution.json").read_text())
        assert isinstance(data, list)
        assert len(data) == 2
        assert data[1]["epoch"] == 1

    def test_overwrites_existing(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.OUT_DIR", tmp_path)
        from agent import append_evolution
        append_evolution([{"epoch": 0}])
        append_evolution([{"epoch": 0}, {"epoch": 1}])
        data = json.loads((tmp_path / "evolution.json").read_text())
        assert len(data) == 2


# ---------------------------------------------------------------------------
# build_failure_summary
# ---------------------------------------------------------------------------

class TestBuildFailureSummary:
    def _latest(self, results):
        return {"pass_rate": 0, "avg_quality": 0, "results": results}

    def test_identifies_false_negative(self):
        from agent import build_failure_summary
        latest = self._latest([{
            "passed": False,
            "expected_trigger": True,
            "trigger_detected": False,
            "prompt": "Create a widget",
            "quality_markers_missing": [],
        }])
        summary = build_failure_summary(latest)
        assert "FALSE NEGATIVE" in summary
        assert "Create a widget" in summary

    def test_identifies_false_positive(self):
        from agent import build_failure_summary
        latest = self._latest([{
            "passed": False,
            "expected_trigger": False,
            "trigger_detected": True,
            "prompt": "Write a hello world",
            "quality_markers_missing": [],
        }])
        summary = build_failure_summary(latest)
        assert "FALSE POSITIVE" in summary
        assert "Write a hello world" in summary

    def test_aggregates_missing_markers(self):
        from agent import build_failure_summary
        latest = self._latest([
            {
                "passed": True,
                "expected_trigger": True,
                "trigger_detected": True,
                "prompt": "p1",
                "quality_markers_missing": ["Q_OBJECT", "#pragma once"],
            },
            {
                "passed": True,
                "expected_trigger": True,
                "trigger_detected": True,
                "prompt": "p2",
                "quality_markers_missing": ["Q_OBJECT"],
            },
        ])
        summary = build_failure_summary(latest)
        assert "Q_OBJECT" in summary
        assert "#pragma once" in summary

    def test_no_failures_returns_message(self):
        from agent import build_failure_summary
        latest = self._latest([{
            "passed": True,
            "expected_trigger": True,
            "trigger_detected": True,
            "prompt": "p",
            "quality_markers_missing": [],
        }])
        summary = build_failure_summary(latest)
        assert "No failures" in summary


# ---------------------------------------------------------------------------
# collect_all_quality_markers
# ---------------------------------------------------------------------------

class TestCollectAllQualityMarkers:
    def test_aggregates_unique_markers(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.TESTS_DIR", tmp_path)
        (tmp_path / "a.prompt").write_text(json.dumps({
            "prompt": "p", "expected_trigger": True,
            "quality_markers": ["Q_OBJECT", "#pragma once"],
        }))
        (tmp_path / "b.prompt").write_text(json.dumps({
            "prompt": "p", "expected_trigger": True,
            "quality_markers": ["Q_OBJECT", "signals:"],
        }))
        from agent import collect_all_quality_markers
        markers = collect_all_quality_markers()
        assert sorted(markers) == sorted(["#pragma once", "Q_OBJECT", "signals:"])

    def test_returns_empty_when_no_tests(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.TESTS_DIR", tmp_path)
        from agent import collect_all_quality_markers
        assert collect_all_quality_markers() == []

    def test_handles_missing_quality_markers_key(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.TESTS_DIR", tmp_path)
        (tmp_path / "c.prompt").write_text(json.dumps({
            "prompt": "p", "expected_trigger": False,
        }))
        from agent import collect_all_quality_markers
        assert collect_all_quality_markers() == []


# ---------------------------------------------------------------------------
# build_mutation_prompt
# ---------------------------------------------------------------------------

class TestBuildMutationPrompt:
    def test_includes_failure_summary(self):
        from agent import build_mutation_prompt
        result = build_mutation_prompt("SKILL_TEXT", "FALSE NEGATIVE: foo", ["Q_OBJECT"], 2)
        assert "FALSE NEGATIVE: foo" in result

    def test_includes_markers(self):
        from agent import build_mutation_prompt
        result = build_mutation_prompt("SKILL_TEXT", "summary", ["Q_OBJECT", "signals:"], 1)
        assert "Q_OBJECT" in result
        assert "signals:" in result

    def test_includes_skill_text(self):
        from agent import build_mutation_prompt
        result = build_mutation_prompt("MY SKILL BODY", "summary", [], 1)
        assert "MY SKILL BODY" in result

    def test_includes_epoch(self):
        from agent import build_mutation_prompt
        result = build_mutation_prompt("s", "f", [], 7)
        assert "7" in result

    def test_instructs_keep_name(self):
        from agent import build_mutation_prompt
        result = build_mutation_prompt("s", "f", [], 1)
        assert "name" in result.lower()
        assert "unchanged" in result.lower()


# ---------------------------------------------------------------------------
# run_qwen_mutation (mocked)
# ---------------------------------------------------------------------------

class TestRunQwenMutation:
    def test_calls_qwen_with_yolo(self):
        from agent import run_qwen_mutation
        mock_result = MagicMock()
        with patch("agent.subprocess.run", return_value=mock_result) as m:
            run_qwen_mutation("fix the skill")
            cmd = m.call_args[0][0]
            assert "--yolo" in cmd
            assert "fix the skill" in cmd

    def test_handles_timeout_gracefully(self):
        import subprocess as sp
        from agent import run_qwen_mutation
        exc = sp.TimeoutExpired(cmd=["qwen"], timeout=120)
        with patch("agent.subprocess.run", side_effect=exc):
            # Should not raise
            run_qwen_mutation("prompt")

    def test_exits_when_qwen_not_found(self):
        from agent import run_qwen_mutation
        with patch("agent.subprocess.run", side_effect=FileNotFoundError):
            with pytest.raises(SystemExit):
                run_qwen_mutation("prompt")


# ---------------------------------------------------------------------------
# start_dashboard / stop_dashboard
# ---------------------------------------------------------------------------

class TestStartDashboard:
    def test_returns_popen_process(self):
        from agent import start_dashboard
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # still running
        mock_proc.pid = 12345
        with patch("agent.subprocess.Popen", return_value=mock_proc), \
             patch("agent.time.sleep"):
            proc = start_dashboard()
        assert proc is mock_proc

    def test_exits_if_server_dies_immediately(self):
        from agent import start_dashboard
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 1  # exited with error
        mock_proc.stderr.read.return_value = "address already in use"
        with patch("agent.subprocess.Popen", return_value=mock_proc), \
             patch("agent.time.sleep"):
            with pytest.raises(SystemExit):
                start_dashboard()

    def test_opens_browser(self, monkeypatch):
        """main() should call webbrowser.open."""
        from agent import DASHBOARD_PORT
        opened = []
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.pid = 99
        with patch("agent.subprocess.Popen", return_value=mock_proc), \
             patch("agent.time.sleep"), \
             patch("agent.webbrowser.open", side_effect=lambda url: opened.append(url)), \
             patch("agent._run_evolution"):
            import agent
            agent.main()
        assert any(str(DASHBOARD_PORT) in u for u in opened)

    def test_dashboard_stopped_on_evolution_error(self):
        """Dashboard must be shut down even if _run_evolution raises."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.pid = 99
        with patch("agent.subprocess.Popen", return_value=mock_proc), \
             patch("agent.time.sleep"), \
             patch("agent.webbrowser.open"), \
             patch("agent._run_evolution", side_effect=RuntimeError("boom")):
            import agent
            with pytest.raises(RuntimeError, match="boom"):
                agent.main()
        mock_proc.terminate.assert_called_once()


class TestStopDashboard:
    def test_terminates_running_process(self):
        from agent import stop_dashboard
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # still running
        stop_dashboard(mock_proc)
        mock_proc.terminate.assert_called_once()
        mock_proc.wait.assert_called_once()

    def test_skips_if_already_exited(self):
        from agent import stop_dashboard
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 0  # already done
        stop_dashboard(mock_proc)
        mock_proc.terminate.assert_not_called()

    def test_kills_if_terminate_times_out(self):
        from agent import stop_dashboard
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.wait.side_effect = subprocess.TimeoutExpired(cmd=[], timeout=5)
        stop_dashboard(mock_proc)
        mock_proc.kill.assert_called_once()
