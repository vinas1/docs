---
name: consult-mistral
description: Delegates autonomous coding, debugging, repo research, or second-opinion consensus checks to Mistral5 via Python (./scripts/ask_subagent.py). Use whenever the user asks to consult Mistral5, ask the subagent, query ripper, delegate work, or get a second opinion.
---

# Mistral5 Autonomous Subagent

To consult or delegate work to Mistral5, invoke `./scripts/ask_subagent.py` via your terminal tool instead of `runSubagent`. The script streams Mistral5's response to `.vscode/subagent-live.md` (auto-opened in VS Code) and runs the tool loop in a separate console window.

Mistral5 has direct autonomous access to the workspace repository (`list_files`, `search_text`, `read_file`, `edit_file`, `write_file`, `run_command`, `web_search`, `fetch_url`), so it can inspect the codebase and modify files itself.

## Usage
```powershell
.\.venv\Scripts\python.exe scripts/ask_subagent.py "<clear task, target files, and whether to review only or edit files>" --reasoning low --max-steps 4
```

### Reasoning Levels & Step Counts
| Task Type | `--reasoning` | `--max-steps` | Notes |
|-----------|---------------|---------------|-------|
| Quick question / second opinion | `low` | 4 | Fast, minimal thinking |
| Code review / architecture check | `medium` | 8 | Balanced |
| Deep research / complex debugging | `high` | 15+ | Mistral thinks thoroughly, needs more tool rounds |

### Options
- `--reasoning low|medium|high` — thinking depth (default: medium)
- `--max-steps N` — tool-loop iterations (default: 12; use 4 for low, 8 for medium, 15+ for high)
- `--no-window` — run in current console instead of spawning a new window
- `--no-file` — skip writing to `.vscode/subagent-live.md`

### Fallback
The PowerShell script `./scripts/ask-subagent.ps1` remains available as a fallback (no live file streaming, 600s timeout).
