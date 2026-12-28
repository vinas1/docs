---
name: consult-gemma
description: Consults Gemma4 31B running on the ripper server via PowerShell (./scripts/ask-subagent.ps1) for architecture checks, code reviews, debugging, or a second opinion. Use whenever the user asks to consult Gemma4, ask the subagent, query ripper, or get a second opinion.
---
# Consult Gemma4 Subagent on Ripper

To delegate a question, code review, or second opinion to **Gemma4 31B** running on `ripper`, run the local PowerShell bridge script (`./scripts/ask-subagent.ps1`) via your `powershell` tool instead of the built-in `task` tool.

## Basic Usage
For general questions, architecture trade-offs, or debugging help:

```powershell
pwsh -NoProfile -File "./scripts/ask-subagent.ps1" -Prompt "<your clear, self-contained question>"
