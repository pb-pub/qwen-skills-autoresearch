# Auto-Research Qt Skills

> Autonomous feedback loop that iteratively rewrites a Qwen Code skill until it reliably triggers on the right prompts and produces high-quality code — no human in the loop.

Inspired by [karpathy/autoresearch](https://github.com/karpathy/autoresearch): treat the skill as a program, tests as its fitness function, and an LLM as the mutation engine. Survive only if you improve.

---

## How it works

```
python agent.py
│
├─ starts dashboard on http://localhost:8000 and opens it in your browser
│
├─ epoch 0 (baseline)
│   └─ runner.py
│       for each tests/*.prompt (sorted):
│         1. git reset --hard HEAD       (clean sandbox)
│         2. install skill/SKILL.md      → project/.qwen/skills/<name>/
│         3. qwen --yolo (prompt via stdin)  (cwd = project/)
│         4. detect new files in src/    → trigger_score (0 or 1)
│         5. scan new files for markers  → quality_score (0.0–1.0)
│       → out/latest.json
│
└─ loop (max 10 epochs, patience=3, budget=600s)
    mutate: qwen edits skill/SKILL.md based on failure summary
    if file changed → re-run runner.py
      improved  → keep, rename backup to skill_epoch_N_improved.md, patience=0
      no change → restore, patience++
    → out/evolution.json, out/status.json  (dashboard polls these)
    → shuts down dashboard on exit
```

---

## Quick start

### 1. Prerequisites

- Python ≥ 3.11
- [Qwen Code CLI](https://github.com/QwenLM/qwen-code) installed and on `PATH`
- Git

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Provide your inputs

| What | Where | Notes |
|---|---|---|
| Skill definition | `skill/SKILL.md` | YAML frontmatter must include `name:` |
| Sandbox project | `project/` | Must be a git repository (`git init`) |
| Test cases | `tests/*.prompt` | JSON — see format below |

**Test file format:**

```json
{
  "prompt": "Create a Qt widget class UserProfileWidget with signals and Q_PROPERTY.",
  "expected_trigger": true,
  "quality_markers": ["#pragma once", "Q_OBJECT", "signals:", "Q_PROPERTY"]
}
```

- `expected_trigger: true` — skill should fire for this prompt.
- `expected_trigger: false` — skill should NOT fire (negative test).
- `quality_markers` — optional; strings that must appear in newly generated files. Only meaningful when `expected_trigger` is true.

**Minimal `skill/SKILL.md`:**

```markdown
---
name: qt-widget
---

TRIGGER: when the user asks to create a Qt widget class.
DO NOT TRIGGER: for non-Qt code.

When triggered, generate a .h/.cpp pair with:
- #pragma once
- Q_OBJECT macro
- signals: section
```

### 4. Run

```bash
python agent.py
```

The dashboard opens automatically at `http://localhost:8000`. That's it.

To evaluate the current skill without mutation:

```bash
python runner.py
```

---

## Included tests

The `tests/` directory contains 10 ready-to-use test cases for the `creating-qt-classes` skill (`skill/SKILL.md`):

| File | Trigger | What it covers |
|---|---|---|
| `01_create_interface.prompt` | ✅ | Interface with pure virtual method (`IFoo : QObject`) |
| `02_create_concrete_with_signals.prompt` | ✅ | Concrete class with dependency injection, `Q_PROPERTY`, `signals:` |
| `03_create_simple_concrete.prompt` | ✅ | Simple concrete class (no signals, no `Q_OBJECT`) |
| `04_create_mock.prompt` | ✅ | Google Mock class with `MOCK_METHOD` |
| `05_register_cmake.prompt` | ✅ | Adding files to `qt_add_library` in CMakeLists.txt |
| `06_negative_fix_runtime_crash.prompt` | ❌ | Debugging a threading crash — no class creation |
| `07_negative_write_qml.prompt` | ❌ | Writing a QML component — not C++ |
| `08_negative_explain_concept.prompt` | ❌ | Conceptual question about `Q_PROPERTY` |
| `09_create_interface_with_property.prompt` | ✅ | Interface with `Q_PROPERTY` and `signals:` on the interface itself |
| `10_negative_write_unit_test.prompt` | ❌ | Writing a GTest — uses mocks but doesn't create a class |

---

## Output files

| File | Description |
|---|---|
| `out/latest.json` | Per-test results from the most recent runner run |
| `out/evolution.json` | Score history across all epochs |
| `out/status.json` | Current agent state (epoch, patience, scores, elapsed) |
| `out/backups/skill_epoch_0_baseline.md` | Skill at start of run |
| `out/backups/skill_epoch_N_attempt.md` | Every mutation attempt (saved before evaluation) |
| `out/backups/skill_epoch_N_improved.md` | Renamed from `_attempt` when score improved |

---

## Dashboard

Starts automatically with `agent.py` at `http://localhost:8000`.

- **Header**: epoch counter, elapsed time, patience gauge, best combined score
- **Score chart**: SVG line chart of combined score per epoch, colour-coded by action (improved / reverted / unchanged)
- **Test results table**: per-test trigger detection, pass/fail, quality score, missing markers
- **Current skill**: live scrollable view of `skill/SKILL.md`
- **Status badge**: RUNNING / DONE / STOPPED (patience) / STOPPED (budget)

---

## Scoring

```
combined = 0.7 × pass_rate + 0.3 × avg_quality
```

- `pass_rate` — fraction of tests where trigger detection matched `expected_trigger`
- `avg_quality` — average quality-marker coverage across positive tests that declare `quality_markers`

The agent keeps a mutation only when `combined` strictly increases.

---

## Unit tests

```bash
pytest tests_unit/ -v
```

68 tests covering `runner.py`, `agent.py`, and `dashboard/server.py`.
