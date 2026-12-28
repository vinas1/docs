## Subagent Delegation

### Mistral5 (`consult-mistral`)

Do **not** use VS Code's built-in `runSubagent` or `task` tool to call Mistral5 (it silently falls back to the coordinator model).

Instead, use the **`consult-mistral`** skill (`./scripts/ask_subagent.py` via your terminal tool), which gives Mistral5 direct autonomous access to the repository and streams its response to `.vscode/subagent-live.md`.

**Reasoning levels & step counts:**
| Task Type | `--reasoning` | `--max-steps` |
|-----------|---------------|---------------|
| Quick question / second opinion | `low` | 4 |
| Code review / architecture check | `medium` | 8 |
| Deep research / complex debugging | `high` | 15+ |

Use `consult-mistral` proactively in two modes:
1. **Consensus & Second Opinion (Read-Only Consultation):** Before making major architectural changes, resolving ambiguous bugs, or choosing between competing designs, invoke with the relevant file paths and constraints, explicitly instructing it **not** to modify files. Ask it to critique your proposed approach, identify edge cases, and recommend alternatives, then synthesize both perspectives before proceeding.
2. **Scoped Implementation (Worker Delegation):** For self-contained subtasks, delegate the exact target files and acceptance criteria and instruct it to verify its edits with `run_command` or `search_text`. Never edit the same files concurrently while it is running—review its changes afterward with `read` or `git diff`.

### Qwen4 (`consult-qwen`)

Do **not** use VS Code's built-in `runSubagent` or `task` tool to call Qwen4 (its `model` schema rejects local `customendpoint` models and falls back to the coordinator model).

Instead, always use the **`consult-qwen`** skill (`./scripts/ask-subagent.ps1` via your terminal tool), which gives Qwen4 direct autonomous access to the repository (`list_files`, `search_text`, `read_file`, `edit_file`, `write_file`, `run_command`) and web research (`web_search`, `fetch_url`).

Use `consult-qwen` proactively in two modes:
1. **Consensus & Second Opinion (Read-Only Consultation):** Before making major architectural changes, resolving ambiguous bugs, or choosing between competing designs, invoke `consult-qwen` with the relevant file paths and constraints, explicitly instructing it **not** to modify files. Ask it to critique your proposed approach, identify edge cases, and recommend alternatives, then synthesize both perspectives before proceeding.
2. **Scoped Implementation (Worker Delegation):** For self-contained subtasks (such as writing a helper module, adding tests, refactoring a specific file, or running research checks), delegate the exact target files and acceptance criteria to `consult-qwen` and instruct it to verify its edits with `run_command` or `search_text`. Never edit the same files concurrently while `consult-qwen` is running—review its changes afterward with `read` or `git diff`.

## Plex Integration

- Token stored in `cookies/plex_token.txt` (captured via CDP from signed-in Chrome).
- `XELP_PLEX_TOKEN` env var overrides the file.
- Shared servers (owned=False) work with the account token for metadata; stream URLs may need the resource token (`res.accessToken`).
- Friend's server COOK-NUC is remote — LAN connections time out, relays respond.

## Key Files

- `app.py` — Flask backend with Plex helpers (`get_plex_token`, `_plex_server_for`, `_plex_find_video`, `_plex_stream_url`, `_run_plex_download`)
- `scripts/ask_subagent.py` — Mistral5 subagent caller with streaming to `.vscode/subagent-live.md`
- `scripts/ask-subagent.ps1` — PowerShell fallback (no live file)
- `scripts/_get_plex_token.py` — CDP token extractor
- `context/rolling-context2.md` — handoff log
- `context/project-context.md` — project status
