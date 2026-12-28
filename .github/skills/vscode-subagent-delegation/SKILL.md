---
name: vscode-subagent-delegation
description: Use VS Code's native subagent delegation in Copilot Chat for bounded research, comparison, or review tasks. Use when delegating work to another agent or model; do not build scripts to launch agents.
---

# Delegate work to subagents in VS Code

Use VS Code's built-in agent delegation. A subagent gets a focused task in a separate context and returns findings to the main agent, which remains responsible for the overall task and final result.

## Identify the harness first

The **agent harness** is the runtime; the **model** is the language model it runs. A local model does not necessarily mean the Local harness is selected.

- **Copilot harness:** Ask for delegation in natural language and use the native subagent capability provided by VS Code (Copilot's delegation tool is `task`). The main agent can choose to delegate, but an explicit request is more reliable. Do not write a tool-call simulator or invoke an imagined command-line interface.
- **Local harness (deprecated):** In Chat, select **Local** and **Agent**, open **Configure Tools**, and enable **Run Subagent** (`agent/runSubagent`). Then ask for a focused subtask. Local subagents receive the delegated task and applicable instructions, not the main conversation history; each invocation is stateless.
- **Other harnesses:** Follow that harness's native delegation and agent-file rules. Do not carry tool names, agent configuration, or model-selection assumptions across harnesses.

If the native delegation capability is unavailable, do not pretend to delegate and do not invent a way to invoke it. Explain which harness/tool is missing and continue directly if appropriate, or ask the user to enable it.

## Decide whether to delegate

Delegate work that is substantial, bounded, and useful as a separate result, such as:

- Researching existing code patterns before implementation.
- Comparing independent approaches.
- Reviewing a substantial change for correctness or test gaps.

Handle quick lookups, small edits, and one continuous investigation directly. Use parallel subagents only for independent tasks; don't create agents "just in case." Delegation adds model requests and may add cost or latency.

## Write a useful delegation request

State the goal, scope and relevant paths, constraints (including whether edits are allowed), expected result, and stopping point. Supply essential context explicitly; do not assume the subagent sees the full main-chat history. Avoid overlapping edit assignments because separate contexts may still share the same files or worktree.

Example:

```text
Use a subagent to trace how configuration is loaded in src/config and its tests.
Do not edit files or run commands. Return the relevant file paths, a concise
description of the flow, and any uncertainty. Stop after reporting findings;
I will use them to implement the change in this chat.
```

For independent review perspectives:

```text
Use two subagents to review the current changes without editing files:
one for behavioral correctness and one for missing tests. Have each return
only actionable findings with file and line references. Combine the results,
remove duplicates, and verify findings against the code.
```

## Verify and use the result

1. Make sure the main agent actually invoked a subagent. A response that merely says it delegated is not proof; inspect the subagent activity/indicator in the parent chat.
2. Read the returned findings and check important claims against the workspace. Treat paths, assumptions, and recommendations as leads, not verified facts.
3. If edits were allowed, inspect the actual diff and validation results. A read-only subagent viewer does not guarantee that the subagent itself lacked write tools.
4. Send follow-up instructions through the main chat, not the read-only subagent view. Give the subagent's missing context again if you delegate a follow-up.
5. The main agent synthesizes the findings, resolves conflicts, performs the requested work, and reports what it verified.

For a reusable specialist, create a custom agent rather than a script. In a Copilot workspace, custom agents use `.github/agents/<name>.agent.md`; give the agent a clear description and only the tools its role needs. A research-only helper can use `tools: ['read', 'search']`, and `user-invocable: false` hides it from the picker while allowing other agents to invoke it. Do not set `disable-model-invocation: true` if it must be callable as a subagent. To prefer a particular model, use a model identifier offered for the selected harness in the custom-agent `model` field; confirm it is available rather than guessing an ID.

## Do not do this

- Do not create Python, JavaScript, PowerShell, shell, or other scripts to launch, route, or coordinate models.
- Do not invent agent APIs, endpoints, CLI commands, or tool names.
- Do not manually imitate a subagent response or claim delegation without an observed native tool invocation.
- Do not assume a subagent has all parent-chat context, or that a separate context means separate files.
- Do not use a subagent as a substitute for checking its claims or reviewing changes.

## Official references

- [Use subagents in Visual Studio Code](https://code.visualstudio.com/docs/agents/run/subagents)
- [Use Agent Skills in VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills)
- [Custom agents in VS Code](https://code.visualstudio.com/docs/agent-customization/custom-agents)
- [Custom agent file reference](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference)
