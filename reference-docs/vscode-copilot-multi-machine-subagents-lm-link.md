# How-To: Multi-Machine Local Subagents in VS Code Copilot Chat via LM Link

## Overview
VS Code's `runSubagent` tool in the Local harness cannot switch between separate `customendpoint` providers mid-session—if a coordinator on one endpoint delegates to a subagent on another endpoint, VS Code silently falls back to the coordinator's active model.

By routing both machines (`Primary Node` and `Secondary Node`) through **LM Link** (`http://127.0.0.1:1234/v1`) under a single `customendpoint` provider block, VS Code treats all linked models as one unified provider and switches models cleanly during subagent execution.

---

## Prerequisites
* **LM Studio with LM Link enabled** on your local client machine (`127.0.0.1:1234`) and linked to both `Primary Node` and `Secondary Node`.
* **Distinct model IDs** on each machine (for example, `google/gemma-4-31b` on `Primary Node` and `google/gemma-4-26b-a4b` on `Secondary Node`) so LM Link routes each model to its intended host instead of sending both to a single preferred device.
* **VS Code Local Agent Harness** enabled (`"chat.agentHost.enabled": true` and `"chat.agentHost.byokModels.enabled": true` in `settings.json`).

---

## Step 1: Verify Distinct Model IDs on LM Link
Run the following command in PowerShell 7 on your client machine to list the exact model IDs exposed through LM Link:

```powershell
(Invoke-RestMethod http://127.0.0.1:1234/v1/models).data | Select-Object id
```

* Confirm that your `Primary Node` model (`google/gemma-4-31b`) and your `Secondary Node` model (`google/gemma-4-26b-a4b`) appear with distinct `id` strings.
* If both machines host the exact same model ID, LM Link will route all requests for that ID to your configured preferred device—use different model variants or distinct custom identifiers in LM Studio so each host has a unique `id`.

---

## Step 2: Consolidate `chatLanguageModels.json` Under One `LM-Link` Endpoint
Replace separate per-machine blocks with a single `"name": "LM-Link"` provider pointing to `http://127.0.0.1:1234/v1`:

```json
[
  {
    "name": "LM-Link",
    "vendor": "customendpoint",
    "apiType": "chat-completions",
    "models": [
      {
        "id": "google/gemma-4-31b",
        "name": "Gemma 4 31B",
        "url": "http://127.0.0.1:1234/v1",
        "toolCalling": true,
        "vision": true,
        "maxInputTokens": 253952,
        "maxOutputTokens": 8192
      },
      {
        "id": "google/gemma-4-26b-a4b",
        "name": "Gemma 4 26B A4B",
        "url": "http://127.0.0.1:1234/v1",
        "toolCalling": true,
        "vision": true,
        "maxInputTokens": 253952,
        "maxOutputTokens": 8192
      }
    ]
  }
]
```

**Key rules for `chatLanguageModels.json`:**
* Every model must share the same provider `"name"` (`LM-Link`) so VS Code keeps coordinator and subagent calls inside one endpoint context.
* Every model `"name"` must be unique so VS Code's model resolver never collides.
* Every model must include `"toolCalling": true` to participate in agent and subagent tool loops.

---

## Step 3: Configure `.github/agents/Gemma4-Worker.agent.md`
Create or update `.github/agents/Gemma4-Worker.agent.md`. The `model:` field must use the exact display `"name"` from `chatLanguageModels.json` followed by `(LM-Link)` in parentheses—never `(customendpoint)`:

```yaml
---
name: Gemma4-Worker
description: Consults Gemma 4 26B A4B on the secondary node for second opinions and consensus, or delegates scoped coding, research, and debugging tasks.
model: Gemma 4 26B A4B (LM-Link)
tools: [execute, read, edit, search, web, browser/openBrowserPage, browser/readPage, browser/screenshotPage, browser/navigatePage, browser/clickElement, browser/dragElement, browser/hoverElement, browser/typeInPage, browser/runPlaywrightCode, browser/handleDialog, 'searxng/*']
---

You are a technical specialist running on Gemma 4 26B A4B.

When consulted or delegated a task by the primary agent or user:
1. Analyze the question, codebase, or architecture thoroughly using read, search, web, and searxng tools as needed.
2. When asked for a second opinion or consensus check, return concise, well-reasoned recommendations with trade-offs and edge cases without modifying files.
3. When asked to implement scoped work, edit the assigned files directly and verify your changes using execute or search tools.
```

**Why `agent` is omitted from `tools:`:** Leaving `agent` out prevents `Gemma4-Worker` from recursively spawning subagents while keeping full read, write, search, web, browser, and MCP capabilities.

---

## Step 4: Add Delegation Rules to `.github/copilot-instructions.md`
Local models rarely self-delegate without explicit policy guidance. Add these rules to `.github/copilot-instructions.md` so your `Primary Node` coordinator automatically knows when and how to invoke `Gemma4-Worker`:

```markdown
## Subagent Delegation (`Gemma4-Worker`)

You have access to the `Gemma4-Worker` subagent (`agent/runSubagent` with agent name `Gemma4-Worker`), backed by Gemma 4 26B A4B on the secondary node.

Use `Gemma4-Worker` in two modes:
1. **Consensus & Second Opinion (Read-Only):** Before making major architectural changes, resolving ambiguous bugs, or choosing between competing designs, invoke `Gemma4-Worker` with the relevant file paths and constraints. Ask it to critique your proposed approach, identify edge cases, and suggest alternatives without editing files. Synthesize both perspectives before proceeding.
2. **Scoped Implementation (Worker Delegation):** For self-contained subtasks (such as writing a helper module, adding tests, refactoring a specific file, or running research/browser checks), delegate the exact target files and acceptance criteria to `Gemma4-Worker`. Never edit the same files concurrently while `Gemma4-Worker` is working on them—review its changes afterward with `read` or `git diff`.
```

---

## Step 5: Reload and Verify Cross-Machine Execution
1. **Reload VS Code:** Open the Command Palette (`Ctrl+Shift+P` / `Cmd+Shift+P`) and run **Developer: Reload Window**.
2. **Verify Tool State:** Open a **new Chat session** in the **Local** harness, click the **Configure Tools** icon in the chat box, and confirm **Run Subagent** (`agent/runSubagent`) is enabled.
3. **Select the Coordinator:** Pick **Gemma 4 31B (LM-Link)** (hosted on `Primary Node`) in the chat model dropdown.
4. **Test Delegation:** Run a prompt such as:
   > "Review the architecture of this workspace and consult the `Gemma4-Worker` subagent for a second opinion before proposing any edits."
5. **Confirm Machine Split:** Check `lms ps` or your LM Studio server logs on both hosts—`Primary Node` should process the coordinator turns while `Secondary Node` processes the `Gemma4-Worker` subagent turns.

---

## Troubleshooting Checklist
* **Subagent still uses the coordinator model:** Check that `model:` in `Gemma4-Worker.agent.md` matches the `"name"` in `chatLanguageModels.json` character-for-character and ends with `(LM-Link)`, then start a **new** chat session (existing sessions cache old agent frontmatter).
* **Both coordinator and subagent hit the same machine:** Both models share the same `"id"` in LM Link. Host distinct model IDs (such as `google/gemma-4-31b` on `Primary Node` and `google/gemma-4-26b-a4b` on `Secondary Node`) and update `chatLanguageModels.json`.
* **`Tool runSubagent is currently disabled`:** Open **Configure Tools**, uncheck **Run Subagent**, click **OK**, re-open **Configure Tools**, re-check **Run Subagent**, click **OK**, and open a fresh chat session.
