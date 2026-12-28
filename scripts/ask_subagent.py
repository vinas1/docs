"""Mistral5 subagent caller with streaming output to a VS Code editor tab.

Usage:
    python scripts/ask_subagent.py "Your prompt here" [--max-steps 12] [--no-window] [--no-file]

Streams Mistral5's response token-by-token to .vscode/subagent-live.md,
which VS Code hot-reloads in an editor tab. Supports tool calls with
the same semantics as ask-subagent.ps1.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

# Try to use rich for proper terminal rendering
try:
    from rich.console import Console
    from rich.text import Text
    console = Console()
    HAS_RICH = True
except ImportError:
    HAS_RICH = False

ENDPOINT = "http://amd-halo:1234/v1/chat/completions"
MODEL = "mistral-5-nano-95b-a7b-preview-abliterated"
SEARXNG_URL = "http://192.168.0.60:8080"
REPO_ROOT = Path(__file__).parent.parent
TIMEOUT = 600
LIVE_FILE = REPO_ROOT / ".vscode" / "subagent-live.md"

SYSTEM_PROMPT = (
    "You are an autonomous software engineering and research specialist with "
    "workspace and web tools (list_files, search_text, read_file, edit_file, "
    "write_file, run_command, web_search, fetch_url). Inspect the repository "
    "or search the web as needed before answering. When asked for a second "
    "opinion or architecture review, do not modify files. When delegated "
    "implementation work, edit the target files directly, verify your changes "
    "with run_command or search_text, and summarize what you changed."
)

TOOLS = [
    {"type": "function", "function": {
        "name": "list_files",
        "description": "List relative file paths in the repository.",
        "parameters": {"type": "object", "properties": {
            "subpath": {"type": "string", "description": "Optional subdirectory"}}}}},
    {"type": "function", "function": {
        "name": "search_text",
        "description": "Search for a regex or text pattern across repository files.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"},
            "glob": {"type": "string", "description": "Filename filter like *.py"}},
            "required": ["pattern"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read the UTF-8 contents of a file relative to the repository root.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "Replace an exact unique substring in an existing repository file.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "oldText": {"type": "string"},
            "newText": {"type": "string"}}, "required": ["path", "oldText", "newText"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create a new file or overwrite an entire file relative to the repository root.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Run a PowerShell command in the repository root.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Search the web via local SearXNG.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "fetch_url",
        "description": "Fetch a web page by URL and extract readable text content.",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"},
            "maxChars": {"type": "integer"}}, "required": ["url"]}}},
]


def resolve_repo_path(rel_path: str) -> Path:
    full = Path(REPO_ROOT / rel_path).resolve()
    if not str(full).startswith(str(REPO_ROOT.resolve())):
        raise ValueError(f"Access denied outside repository root: {rel_path}")
    return full


def stream_request(messages, tools, model=MODEL, endpoint=ENDPOINT, reasoning_effort="medium"):
    """Send a streaming chat completion request. Yields (kind, text) tuples.

    kind: 'content' | 'reasoning' | 'tool_call' | 'done'
    """
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "stream": True,
        "reasoning_effort": reasoning_effort,
    }).encode("utf-8")

    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        buffer = ""
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                yield ("done", "")
                return
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            choice = chunk.get("choices", [{}])[0]
            delta = choice.get("delta", {})
            if delta.get("content"):
                yield ("content", delta["content"])
            if delta.get("reasoning_content"):
                yield ("reasoning", delta["reasoning_content"])
            if delta.get("tool_calls"):
                for tc in delta["tool_calls"]:
                    fn = tc.get("function", {})
                    if fn.get("name"):
                        yield ("tool_call", fn["name"])
                    if fn.get("arguments"):
                        yield ("tool_args", fn["arguments"])


def execute_tool(name, args):
    """Execute a tool call, returning its result text."""
    if name == "list_files":
        target = resolve_repo_path(args.get("subpath", "")) if args.get("subpath") else REPO_ROOT
        items = []
        for p in target.rglob("*"):
            if p.is_file() and not any(part in (".git", "node_modules", "bin", "obj") for part in p.parts):
                items.append(str(p.relative_to(REPO_ROOT)))
            if len(items) >= 250:
                break
        return "\n".join(items) if items else "No files found."

    if name == "search_text":
        glob = args.get("glob", "*")
        pattern = args["pattern"]
        matches = []
        for p in REPO_ROOT.rglob(glob):
            if p.is_file() and not any(part in (".git", "node_modules", "bin", "obj") for part in p.parts):
                try:
                    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                        if re.search(pattern, line):
                            matches.append(f"{p.relative_to(REPO_ROOT)}:{i}: {line.strip()}")
                        if len(matches) >= 60:
                            break
                except Exception:
                    pass
            if len(matches) >= 60:
                break
        return "\n".join(matches) if matches else "No matches found."

    if name == "read_file":
        return resolve_repo_path(args["path"]).read_text(encoding="utf-8", errors="replace")

    if name == "edit_file":
        target = resolve_repo_path(args["path"])
        content = target.read_text(encoding="utf-8")
        old = args["oldText"]
        count = content.count(old)
        if count == 0:
            return f"Error: oldText not found in {args['path']}."
        if count > 1:
            return f"Error: oldText matched {count} times; provide more context."
        target.write_text(content.replace(old, args["newText"]), encoding="utf-8")
        return f"Successfully edited {args['path']}."

    if name == "write_file":
        target = resolve_repo_path(args["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(args["content"], encoding="utf-8")
        return f"Successfully wrote {args['path']}."

    if name == "run_command":
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", args["command"]],
            capture_output=True, text=True, timeout=120, cwd=str(REPO_ROOT),
        )
        out = (result.stdout + result.stderr).strip()
        return out if out else "(Command completed with no output)"

    if name == "web_search":
        limit = args.get("limit", 6)
        query = urllib.parse.quote(args["query"])
        url = f"{SEARXNG_URL}/search?q={query}&format=json"
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = json.loads(resp.read())
        hits = [f"- {r.get('title', '')}\n  URL: {r.get('url', '')}\n  Snippet: {r.get('content', '')}"
                for r in data.get("results", [])[:limit]]
        return "\n\n".join(hits) if hits else "No web search results found."

    if name == "fetch_url":
        max_chars = args.get("maxChars", 12000)
        with urllib.request.urlopen(args["url"], timeout=30) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s{2,}", "\n", text).strip()
        return text[:max_chars] + ("\n...[truncated]" if len(text) > max_chars else "")

    return f"Unknown tool: {name}"


def run_agent(prompt, max_steps=12, use_window=True, use_file=True, reasoning_effort="medium"):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    # Initialize live file
    live_writer = None
    if use_file:
        LIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
        LIVE_FILE.write_text(f"### Subagent: `{MODEL}`\n\n", encoding="utf-8")
        live_writer = open(LIVE_FILE, "a", encoding="utf-8")

    def write_live(text):
        if live_writer:
            live_writer.write(text)
            live_writer.flush()

    for step in range(1, max_steps + 1):
        header = f"\n---\n\n**Step {step}/{max_steps}**\n\n"
        write_live(header)
        print(f"\n{'='*60}")
        print(f"STEP {step}/{max_steps}")
        print(f"{'='*60}")

        collected_content = ""
        collected_reasoning = ""
        tool_calls = []
        current_tool = None
        current_args = ""
        reasoning_started = False

        for kind, text in stream_request(messages, TOOLS, reasoning_effort=reasoning_effort):
            if kind == "reasoning":
                collected_reasoning += text
                if not reasoning_started:
                    write_live("> 💭 ")
                    reasoning_started = True
                else:
                    write_live(" ")
                write_live(text)
                if HAS_RICH:
                    console.print(Text(text, style="dim"), end="", highlight=False)
                else:
                    clean = re.sub(r"\033\[[0-9;]*m", "", text)
                    print(clean, end="", flush=True)
            elif kind == "content":
                if reasoning_started:
                    write_live("\n\n")
                    reasoning_started = False
                collected_content += text
                write_live(text)
                if HAS_RICH:
                    console.print(text, end="", highlight=False)
                else:
                    print(text, end="", flush=True)
            elif kind == "tool_call":
                if reasoning_started:
                    write_live("\n\n")
                    reasoning_started = False
                current_tool = text
                current_args = ""
                tool_calls.append({"name": text, "arguments": ""})
                write_live(f"\n🔧 **Tool:** `{text}`\n\n")
                if HAS_RICH:
                    console.print(f"\n[bold magenta][tool: {text}][/bold magenta]", end="", highlight=False)
                else:
                    print(f"\n[tool: {text}]", end="", flush=True)
            elif kind == "tool_args":
                current_args += text
                if tool_calls:
                    tool_calls[-1]["arguments"] = current_args
            elif kind == "done":
                pass

        if reasoning_started:
            write_live("\n\n")
        print()  # newline after stream
        write_live("\n")

        if not tool_calls:
            # Final response
            messages.append({"role": "assistant", "content": collected_content})
            if live_writer:
                live_writer.close()
            return collected_content

        # Record assistant message with tool calls
        messages.append({
            "role": "assistant",
            "content": collected_content or None,
            "tool_calls": [
                {"id": f"call_{step}_{i}", "type": "function",
                 "function": {"name": tc["name"], "arguments": tc["arguments"]}}
                for i, tc in enumerate(tool_calls)
            ],
        })

        # Execute each tool
        for i, tc in enumerate(tool_calls):
            try:
                args = json.loads(tc["arguments"]) if tc["arguments"] else {}
            except json.JSONDecodeError:
                args = {}
            print(f"  -> {tc['name']}...", end=" ", flush=True)
            write_live(f"→ `{tc['name']}`... ")
            try:
                result = execute_tool(tc["name"], args)
                print(f"({len(result)} chars)")
                write_live(f"({len(result)} chars)\n\n")
            except Exception as e:
                result = f"Tool error: {e}"
                print(f"ERROR: {e}")
                write_live(f"**ERROR:** {e}\n\n")
            messages.append({
                "role": "tool",
                "tool_call_id": f"call_{step}_{i}",
                "content": result,
            })

    print("\n[WARNING: Reached max steps without final response]")
    if live_writer:
        write_live("\n\n⚠️ *Reached max steps without final response*\n")
        live_writer.close()
    return None


def main():
    parser = argparse.ArgumentParser(description="Mistral5 subagent with streaming")
    parser.add_argument("prompt", help="The prompt/task for Mistral5")
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--no-window", action="store_true", help="Run in current console")
    parser.add_argument("--no-file", action="store_true", help="Don't write to live file")
    parser.add_argument("--reasoning", choices=["low", "medium", "high"], default="medium",
                        help="Reasoning effort: low (fast), medium (balanced), high (thorough)")
    args = parser.parse_args()

    if not args.no_window:
        # Open the live file in VS Code first, then launch the agent
        if not args.no_file:
            code_cmd = shutil.which("code") or "code"
            subprocess.Popen(
                [code_cmd, "--reuse-window", str(LIVE_FILE)],
                cwd=str(REPO_ROOT),
            )
        # Launch in a new console window
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), args.prompt,
             "--max-steps", str(args.max_steps), "--no-window",
             "--reasoning", args.reasoning] +
            (["--no-file"] if args.no_file else []),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            cwd=str(REPO_ROOT),
        )
        print(f"Launched Mistral5 in a new window (PID {proc.pid})")
        print(f"Live transcript: {LIVE_FILE}")
        return

    run_agent(args.prompt, max_steps=args.max_steps, use_window=False,
              use_file=not args.no_file, reasoning_effort=args.reasoning)


if __name__ == "__main__":
    main()