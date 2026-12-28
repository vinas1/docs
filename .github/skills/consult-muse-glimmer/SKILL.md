---
name: consult-muse-glimmer
description: Delegate complex coding, debugging, architectural review, or second-opinion analysis to the local Meta Muse Glimmer 1.5 (30B) model via ./scripts/ask-muse-glimmer.ps1.
---

# Consult Muse Glimmer 1.5

Use this skill when the user invokes `/consult-muse-glimmer` or asks for a second opinion, deep code audit, or complex reasoning check from **Muse Glimmer 1.5**.

## Workflow

1. **Gather relevant context:** Read any files, error logs, or snippets referenced by the user so you can pass complete, self-contained context in a single prompt.
2. **Construct the query:** Formulate a clear, focused prompt containing the problem statement, relevant code/config, and exact question.
3. **Execute the bridge script:** Run the helper script from the workspace root using PowerShell (`pwsh`):
   ```powershell
   pwsh -NoProfile -File ./scripts/ask-muse-glimmer.ps1 -Prompt "<ESCAPED_PROMPT>"
