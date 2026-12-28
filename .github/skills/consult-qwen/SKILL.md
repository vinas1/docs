---
name: consult-qwen
description: Delegates autonomous coding, debugging, repo research, or second-opinion consensus checks to Qwen4 via PowerShell (./scripts/ask-subagent.ps1). Use whenever the user asks to consult Qwen4, ask the subagent, query ripper, delegate work, or get a second opinion.
---

# Qwen4 Autonomous Subagent

To consult or delegate work to Qwen4, invoke `./scripts/ask-subagent.ps1` via your terminal tool instead of `runSubagent`, passing both `-Endpoint` and `-Model` explicitly.

Qwen4 has direct autonomous access to the workspace repository (`list_files`, `search_text`, `read_file`, `edit_file`, `write_file`, and `run_command`), so it can inspect the codebase and modify files itself.

## Usage
```powershell
pwsh -NoProfile -File "./scripts/ask-subagent.ps1" -Endpoint "http://ripper:1234/v1/chat/completions" -Model "qwen4-35b-a3b-uncensored-hauhaucs-balanced" -Prompt "<clear task, target files, and whether to review only or edit files>"
