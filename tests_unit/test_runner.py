"""
Unit tests for runner.py
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

# ---------------------------------------------------------------------------
# Helpers to locate the project root from any working directory
# ---------------------------------------------------------------------------
ROOT = Path(__file__).parent.parent


# ---------------------------------------------------------------------------
# read_skill_name
# ---------------------------------------------------------------------------

class TestReadSkillName:
    def test_reads_name_from_frontmatter(self, tmp_path, monkeypatch):
        skill_file = tmp_path / "SKILL.md"
        skill_file.write_text("---\nname: my-skill\n---\nBody text.\n")
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        from runner import read_skill_name
        assert read_skill_name() == "my-skill"

    def test_raises_when_no_name_field(self, tmp_path, monkeypatch):
        skill_file = tmp_path / "SKILL.md"
        skill_file.write_text("---\ntrigger: something\n---\nBody.\n")
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        from runner import read_skill_name
        with pytest.raises(ValueError, match="name"):
            read_skill_name()

    def test_raises_when_no_frontmatter(self, tmp_path, monkeypatch):
        skill_file = tmp_path / "SKILL.md"
        skill_file.write_text("No frontmatter here.\n")
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        from runner import read_skill_name
        with pytest.raises((ValueError, Exception)):
            read_skill_name()

    def test_handles_extra_frontmatter_fields(self, tmp_path, monkeypatch):
        skill_file = tmp_path / "SKILL.md"
        skill_file.write_text("---\nname: qt-widget\nversion: 1\nauthor: test\n---\n")
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        from runner import read_skill_name
        assert read_skill_name() == "qt-widget"


# ---------------------------------------------------------------------------
# snapshot_files
# ---------------------------------------------------------------------------

class TestSnapshotFiles:
    def test_returns_empty_set_for_missing_dir(self, tmp_path):
        from runner import snapshot_files
        result = snapshot_files(tmp_path / "nonexistent")
        assert result == set()

    def test_returns_relative_paths(self, tmp_path):
        (tmp_path / "a.cpp").write_text("x")
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.h").write_text("y")
        from runner import snapshot_files
        result = snapshot_files(tmp_path)
        assert "a.cpp" in result
        assert str(Path("sub") / "b.h") in result

    def test_ignores_directories(self, tmp_path):
        (tmp_path / "subdir").mkdir()
        from runner import snapshot_files
        result = snapshot_files(tmp_path)
        assert all(not (tmp_path / r).is_dir() for r in result)

    def test_empty_directory(self, tmp_path):
        from runner import snapshot_files
        assert snapshot_files(tmp_path) == set()


# ---------------------------------------------------------------------------
# detect_trigger
# ---------------------------------------------------------------------------

class TestDetectTrigger:
    def test_detects_tool_use_with_skill_name(self):
        from runner import detect_trigger
        line = json.dumps({"type": "tool_use", "name": "skill_qt_widget", "id": "1"})
        assert detect_trigger(line) is True

    def test_no_trigger_on_unrelated_tool(self):
        from runner import detect_trigger
        line = json.dumps({"type": "tool_use", "name": "file_write", "id": "1"})
        assert detect_trigger(line) is False

    def test_fallback_substring_match(self):
        from runner import detect_trigger
        # Non-JSON line containing both keywords
        assert detect_trigger('tool_use   skill_invoked here') is True

    def test_no_trigger_on_empty_output(self):
        from runner import detect_trigger
        assert detect_trigger("") is False

    def test_no_trigger_when_skill_missing(self):
        from runner import detect_trigger
        line = json.dumps({"type": "tool_use", "name": "bash_exec"})
        assert detect_trigger(line) is False

    def test_detects_nested_content_block(self):
        from runner import detect_trigger
        payload = json.dumps({
            "type": "message",
            "content": [
                {"type": "tool_use", "name": "skill_generate_class", "input": {}}
            ]
        })
        assert detect_trigger(payload) is True

    def test_case_insensitive_skill_in_name(self):
        from runner import detect_trigger
        line = json.dumps({"type": "tool_use", "name": "SKILL_GENERATE"})
        assert detect_trigger(line) is True

    def test_multiline_stdout(self):
        from runner import detect_trigger
        stdout = "\n".join([
            json.dumps({"type": "text", "text": "Thinking..."}),
            json.dumps({"type": "tool_use", "name": "skill_widget"}),
            json.dumps({"type": "text", "text": "Done."}),
        ])
        assert detect_trigger(stdout) is True

    def test_no_trigger_only_tool_use_no_skill(self):
        from runner import detect_trigger
        stdout = "\n".join([
            json.dumps({"type": "tool_use", "name": "read_file"}),
            json.dumps({"type": "tool_use", "name": "write_file"}),
        ])
        assert detect_trigger(stdout) is False


# ---------------------------------------------------------------------------
# run_qwen (mocked subprocess)
# ---------------------------------------------------------------------------

class TestRunQwen:
    def test_returns_stdout_on_success(self):
        from runner import run_qwen
        mock_result = MagicMock()
        mock_result.stdout = "output line\n"
        mock_result.stderr = ""
        with patch("runner.subprocess.run", return_value=mock_result) as m:
            stdout, timed_out = run_qwen("do something", Path("/tmp"))
            assert timed_out is False
            assert "output line" in stdout
            # Verify --yolo and --output-format stream-json are passed
            cmd = m.call_args[0][0]
            assert "--yolo" in cmd
            assert "--output-format" in cmd
            assert "stream-json" in cmd

    def test_returns_timed_out_true_on_timeout(self):
        from runner import run_qwen
        exc = subprocess.TimeoutExpired(cmd=["qwen"], timeout=60)
        exc.stdout = b"partial"
        exc.stderr = b""
        with patch("runner.subprocess.run", side_effect=exc):
            stdout, timed_out = run_qwen("do something", Path("/tmp"))
            assert timed_out is True
            assert "partial" in stdout

    def test_exits_on_file_not_found(self):
        from runner import run_qwen
        with patch("runner.subprocess.run", side_effect=FileNotFoundError):
            with pytest.raises(SystemExit):
                run_qwen("prompt", Path("/tmp"))

    def test_passes_prompt_as_last_arg(self):
        from runner import run_qwen
        mock_result = MagicMock()
        mock_result.stdout = ""
        mock_result.stderr = ""
        with patch("runner.subprocess.run", return_value=mock_result) as m:
            run_qwen("my test prompt", Path("/tmp"))
            cmd = m.call_args[0][0]
            assert cmd[-1] == "my test prompt"


# ---------------------------------------------------------------------------
# run_tests (integration-style, mocked subprocess + filesystem)
# ---------------------------------------------------------------------------

class TestRunTests:
    def _make_env(self, tmp_path):
        """Set up a minimal fake environment for run_tests."""
        # skill
        skill_dir = tmp_path / "skill"
        skill_dir.mkdir()
        skill_file = skill_dir / "SKILL.md"
        skill_file.write_text("---\nname: test-skill\n---\nBody.\n")

        # project with .git
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        (project_dir / ".git").mkdir()
        (project_dir / "src").mkdir()

        # tests
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        test1 = tests_dir / "test1.prompt"
        test1.write_text(json.dumps({
            "prompt": "Create a widget",
            "expected_trigger": True,
            "quality_markers": ["Q_OBJECT", "#pragma once"],
        }))

        # out
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        (out_dir / "backups").mkdir()

        return skill_file, project_dir, tests_dir, out_dir

    def test_pass_rate_1_when_trigger_correct(self, tmp_path, monkeypatch):
        skill_file, project_dir, tests_dir, out_dir = self._make_env(tmp_path)
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tests_dir)
        monkeypatch.setattr("runner.OUT_DIR", out_dir)
        monkeypatch.setattr("runner.SETTINGS_SRC", tmp_path / "nonexistent_settings.json")

        # qwen produces a tool_use skill event; also creates a new file
        def fake_qwen(prompt, cwd, timeout=60):
            # Create a new file in project/src
            new_file = project_dir / "src" / "Widget.h"
            new_file.write_text("#pragma once\nQ_OBJECT\n")
            output = json.dumps({"type": "tool_use", "name": "skill_test"})
            return output, False

        monkeypatch.setattr("runner.run_qwen", fake_qwen)
        # mock git commands
        monkeypatch.setattr("runner.subprocess.run", lambda *a, **kw: MagicMock(returncode=0))

        from runner import run_tests
        result = run_tests("test-skill", write_output=False)

        assert result["pass_rate"] == 1.0
        assert len(result["results"]) == 1
        assert result["results"][0]["passed"] is True

    def test_fail_when_trigger_not_detected(self, tmp_path, monkeypatch):
        skill_file, project_dir, tests_dir, out_dir = self._make_env(tmp_path)
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tests_dir)
        monkeypatch.setattr("runner.OUT_DIR", out_dir)
        monkeypatch.setattr("runner.SETTINGS_SRC", tmp_path / "nonexistent.json")

        monkeypatch.setattr("runner.run_qwen", lambda p, cwd, timeout=60: ("no skill here", False))
        monkeypatch.setattr("runner.subprocess.run", lambda *a, **kw: MagicMock(returncode=0))

        from runner import run_tests
        result = run_tests("test-skill", write_output=False)

        assert result["pass_rate"] == 0.0
        assert result["results"][0]["passed"] is False

    def test_quality_score_computed_for_new_files(self, tmp_path, monkeypatch):
        skill_file, project_dir, tests_dir, out_dir = self._make_env(tmp_path)
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tests_dir)
        monkeypatch.setattr("runner.OUT_DIR", out_dir)
        monkeypatch.setattr("runner.SETTINGS_SRC", tmp_path / "nonexistent.json")

        def fake_qwen(prompt, cwd, timeout=60):
            (project_dir / "src" / "Out.h").write_text("Q_OBJECT\n")  # only 1 of 2 markers
            return json.dumps({"type": "tool_use", "name": "skill_x"}), False

        monkeypatch.setattr("runner.run_qwen", fake_qwen)
        monkeypatch.setattr("runner.subprocess.run", lambda *a, **kw: MagicMock(returncode=0))

        from runner import run_tests
        result = run_tests("test-skill", write_output=False)

        q = result["results"][0]["quality_score"]
        assert q == pytest.approx(0.5)  # 1 of 2 markers found

    def test_exits_if_no_git_repo(self, tmp_path, monkeypatch):
        skill_dir = tmp_path / "skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: s\n---\n")
        project_dir = tmp_path / "project"
        project_dir.mkdir()  # no .git

        monkeypatch.setattr("runner.SKILL_FILE", skill_dir / "SKILL.md")
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tmp_path / "tests")
        monkeypatch.setattr("runner.OUT_DIR", tmp_path / "out")

        from runner import run_tests
        with pytest.raises(SystemExit):
            run_tests("s", write_output=False)

    def test_no_quality_score_for_negative_tests(self, tmp_path, monkeypatch):
        skill_file, project_dir, tests_dir, out_dir = self._make_env(tmp_path)
        # Replace test with expected_trigger=False
        test1 = tests_dir / "test1.prompt"
        test1.write_text(json.dumps({
            "prompt": "Do something unrelated",
            "expected_trigger": False,
        }))
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tests_dir)
        monkeypatch.setattr("runner.OUT_DIR", out_dir)
        monkeypatch.setattr("runner.SETTINGS_SRC", tmp_path / "nonexistent.json")
        monkeypatch.setattr("runner.run_qwen", lambda p, cwd, timeout=60: ("no trigger", False))
        monkeypatch.setattr("runner.subprocess.run", lambda *a, **kw: MagicMock(returncode=0))

        from runner import run_tests
        result = run_tests("test-skill", write_output=False)

        assert result["results"][0]["quality_score"] is None

    def test_timed_out_flag_propagated(self, tmp_path, monkeypatch):
        skill_file, project_dir, tests_dir, out_dir = self._make_env(tmp_path)
        monkeypatch.setattr("runner.SKILL_FILE", skill_file)
        monkeypatch.setattr("runner.PROJECT_DIR", project_dir)
        monkeypatch.setattr("runner.TESTS_DIR", tests_dir)
        monkeypatch.setattr("runner.OUT_DIR", out_dir)
        monkeypatch.setattr("runner.SETTINGS_SRC", tmp_path / "nonexistent.json")
        monkeypatch.setattr("runner.run_qwen", lambda p, cwd, timeout=60: ("", True))
        monkeypatch.setattr("runner.subprocess.run", lambda *a, **kw: MagicMock(returncode=0))

        from runner import run_tests
        result = run_tests("test-skill", write_output=False)
        assert result["results"][0]["timed_out"] is True
