---
name: openwebui-research
description: Research questions with the repository's local Open WebUI through its persistent Edge CDP bridge. Use when the user asks for research, current web information, or source discovery and Open WebUI is available.
---

# Open WebUI research

Use the local Open WebUI at `http://deb-k3s:31031/` as the first research stop for research requests in this repository. It is driven through Edge's CDP server on `127.0.0.1:65523`.

## Required connection workflow

- Send questions through `scripts\ask_openwebui.py` from the repository root. It forwards requests to `http://127.0.0.1:8766/ask`, where the daemon holds the persistent CDP WebSocket.
- Do not create a fresh CDP WebSocket connection per query or bypass the HTTP bridge; Edge may show an approval prompt for new CDP connections.
- Reuse a running daemon. Check its health with `Invoke-RestMethod http://127.0.0.1:8766/`.
- If the bridge is unavailable, confirm Edge is running with an Open WebUI tab at `http://deb-k3s:31031/`, then start `python scripts\openwebui_daemon.py` and leave it running. Do not start a duplicate daemon if one is already listening.
- If the daemon cannot connect or a query fails, report the error. Do not claim to have researched through Open WebUI or silently substitute another source.

## Asking research questions

- Make each prompt self-contained: state the subject, scope, relevant date range, and what decision or question the research should answer.
- Ask for primary sources and direct URLs, publication dates, and a short explanation of how each source supports the finding. Request uncertainty and conflicting evidence rather than a confident guess.
- For broad topics, break the work into focused questions and use follow-ups to resolve gaps.
- Treat Open WebUI's response as research leads, not verified facts. Check important claims against the cited source pages or authoritative documentation before presenting them; distinguish verified facts from the model's synthesis.
- Summarize the result for the user with citations/URLs and clearly note any source that could not be independently checked.

## Command

```powershell
python scripts\ask_openwebui.py "Research <topic>. Focus on <scope/date range>. Prefer primary sources; provide direct URLs, dates, key evidence, and unresolved uncertainties."
```
