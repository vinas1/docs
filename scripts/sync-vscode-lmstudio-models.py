#!/usr/bin/env python3
"""
</> DevPlat vscode copilot chatLanguageModels.json updater for LM Studio.

Discovers everything exclusively through the `lms` CLI (no hardcoded hosts,
model lists, or display names) and writes these VS Code model categories:

  * Local      - models stored on this machine (served at 127.0.0.1).
  * <host>     - one category per remote LM Link host that has models,
                 pointing directly at http://<host>:1234/v1.
  * LM-Link    - every model, reached through the local LM Link tunnel
                 (http://127.0.0.1:1234/v1). Only emitted when at least one
                 remote host exists; use it when you cannot reach hosts directly.

Requirement: LM Studio must be running (the `lms` CLI ships with it).
"""

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# Initialize Windows console for ANSI escape sequences if applicable
if platform.system() == "Windows":
    try:
        os.system("")
    except Exception:
        pass

# Strip ANSI styling if stdout is not a TTY (e.g. redirected to a file or pipe)
USE_COLOR = sys.stdout.isatty()
GREEN = "\033[92m" if USE_COLOR else ""
CYAN = "\033[96m" if USE_COLOR else ""
BLUE = "\033[38;2;0;132;255m" if USE_COLOR else ""  # DevPlat Brand Blue #0084ff
YELLOW = "\033[93m" if USE_COLOR else ""
RED = "\033[91m" if USE_COLOR else ""
BOLD = "\033[1m" if USE_COLOR else ""
RESET = "\033[0m" if USE_COLOR else ""

DEVPLAT_BANNER = f"""{BLUE}{BOLD}
 ██████╗ ███████╗██╗   ██╗██████╗ ██╗      █████╗ ████████╗
 ██╔══██╗██╔════╝██║   ██║██╔══██╗██║     ██╔══██╗╚══██╔══╝
 ██║  ██║█████╗  ██║   ██║██████╔╝██║     ███████║   ██║   
 ██║  ██║██╔══╝  ╚██╗ ██╔╝██╔═══╝ ██║     ██╔══██║   ██║   
 ██████╔╝███████╗ ╚████╔╝ ██║     ███████╗██║  ██║   ██║   
 ╚═════╝ ╚══════╝  ╚═══╝  ╚═╝     ╚══════╝╚═╝  ╚═╝   ╚═╝   
           </> Developer Platform & Tools{RESET}
"""

LOCAL_URL = "http://127.0.0.1:1234/v1"
REMOTE_URL_TEMPLATE = "http://{host}:1234/v1"
LMS_TIMEOUT_SECONDS = 60

START_LM_STUDIO_HINT = (
    "Start LM Studio (open the app, or run 'lms daemon up') and make sure it is "
    "running, then re-run this script."
)

CONTEXT_PRESETS = {
    "16k": 16384,
    "32k": 32768,
    "64k": 65536,
    "96k": 98304,
    "100k": 102400,
    "128k": 131072,
}


def die(message: str, hint: str = "") -> None:
    print(f"{RED}Error: {message}{RESET}", file=sys.stderr)
    if hint:
        print(f"{YELLOW}{hint}{RESET}", file=sys.stderr)
    sys.exit(1)


def run_lms(*args: str) -> subprocess.CompletedProcess:
    """Run an lms command, returning the completed process (stdout+stderr captured)."""
    try:
        return subprocess.run(
            ["lms", *args],
            capture_output=True,
            text=True,
            timeout=LMS_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        die(
            "'lms' CLI not found in PATH.",
            "Install/launch LM Studio at least once (it installs the 'lms' CLI), "
            "then start LM Studio and re-run this script.",
        )
    except subprocess.TimeoutExpired:
        die(f"'lms {' '.join(args)}' timed out.", START_LM_STUDIO_HINT)


def load_models() -> list[dict]:
    """Return model metadata from `lms ls --json`, waking LM Studio if needed."""
    res = run_lms("ls", "--json")
    if res.returncode != 0 or not res.stdout.strip():
        # LM Studio may be asleep; give it a moment, then retry once.
        print(f"{YELLOW}LM Studio did not respond; retrying in 3 seconds...{RESET}")
        time.sleep(3)
        res = run_lms("ls", "--json")
    if res.returncode != 0:
        die("LM Studio is not running or 'lms' could not reach it.", START_LM_STUDIO_HINT)
    try:
        models = json.loads(res.stdout)
    except json.JSONDecodeError:
        die("Could not parse 'lms ls --json' output.", START_LM_STUDIO_HINT)
    if not models:
        die("LM Studio reports no models.", "Download a model in LM Studio and re-run.")
    return models


def load_link_devices() -> dict[str, str]:
    """Map LM Link device identifier -> device name using `lms link status`.

    Prefers `lms link status --json` for structured data, falling back to text
    parsing if JSON is unavailable or fails to decode.
    Returns an empty mapping if LM Link is disabled or has no peers.
    """
    res_json = run_lms("link", "status", "--json")
    if res_json.returncode == 0 and res_json.stdout.strip():
        try:
            data = json.loads(res_json.stdout)
            devices: dict[str, str] = {}
            for peer in data.get("peers", []):
                ident = peer.get("deviceIdentifier")
                name = peer.get("deviceName")
                if ident and name:
                    devices[ident] = name
            if devices:
                return devices
        except json.JSONDecodeError:
            pass

    # Fallback to text parsing
    res = run_lms("link", "status")
    devices = {}
    current_name = None
    for line in (res.stdout + res.stderr).splitlines():
        # Device headers are indented two spaces ("  - name"); loaded-model
        # entries are indented deeper, so they are not mistaken for devices.
        m_name = re.match(r"^ {2}-\s+(\S.*?)\s*$", line)
        m_id = re.match(r"^\s+Identifier:\s*(\S+)", line)
        if m_name:
            current_name = m_name.group(1)
        elif m_id and current_name:
            devices[m_id.group(1)] = current_name
            current_name = None
    return devices


def load_active_model_contexts(link_devices: dict[str, str] | None = None) -> dict[tuple[str, str], int]:
    """Query currently loaded model context lengths from `lms ps`.

    Prefers `lms ps --json` for exact contextLength values, falling back to text parsing.
    Returns mapping of (model_identifier, device) -> context_tokens and
    (model_identifier, "") -> context_tokens.
    """
    res_json = run_lms("ps", "--json")
    if res_json.returncode == 0 and res_json.stdout.strip():
        try:
            data = json.loads(res_json.stdout)
            contexts: dict[tuple[str, str], int] = {}
            dev_map = link_devices or {}
            for item in data:
                ident = item.get("identifier") or item.get("modelKey")
                ctx = item.get("contextLength")
                dev_id = item.get("deviceIdentifier")
                dev_name = dev_map.get(dev_id, dev_id) if dev_id else "Local"
                if ident and ctx:
                    contexts[(ident, dev_name)] = int(ctx)
                    contexts[(ident, "")] = int(ctx)
            if contexts:
                return contexts
        except (json.JSONDecodeError, ValueError):
            pass

    # Fallback to text parsing
    res = run_lms("ps")
    contexts = {}
    if res.returncode == 0 and res.stdout.strip():
        for line in res.stdout.strip().splitlines()[1:]:
            m = re.search(r"(\d+(?:\.\d+)?)\s+(?:GB|MB|KB)\s+(\d+)\s+", line)
            if m:
                ctx = int(m.group(2))
                parts = line.split()
                if parts:
                    ident = parts[0]
                    dev = parts[-1]
                    contexts[(ident, dev)] = ctx
                    contexts[(ident, "")] = ctx
    return contexts


def parse_context_size(val: str | int | None) -> int | None:
    """Parse user context input like '64k', '96k', '100K', or raw integer."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    cleaned = str(val).strip().lower()
    if cleaned in CONTEXT_PRESETS:
        return CONTEXT_PRESETS[cleaned]
    m = re.match(r"^(\d+)(k|m)?$", cleaned)
    if m:
        num = int(m.group(1))
        unit = m.group(2)
        if unit == "k":
            return num * 1024
        if unit == "m":
            return num * 1024 * 1024
        return num
    return None


def default_context(active_contexts: dict[tuple[str, str], int], override: str | None) -> tuple[int, str]:
    """Pick the context window used for models that are not currently loaded.

    Loaded models always use their live setting from `lms ps`. For the rest
    (LM Studio only reports a context size for loaded models) we use, in order:
      1. the optional --context-size override,
      2. the largest context among loaded models (what this user actually runs),
      3. a 64K default.
    Returns (tokens, description of where it came from).
    """
    if override:
        parsed = parse_context_size(override)
        if parsed:
            return parsed, "--context-size override"
        print(f"{YELLOW}Warning: unrecognized --context-size '{override}'; ignoring it.{RESET}")

    if active_contexts:
        return max(active_contexts.values()), "largest loaded model's live setting"

    return CONTEXT_PRESETS["64k"], "built-in default (no models loaded)"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _pretty_publisher(publisher: str) -> str:
    """Display form of a publisher string, derived only from the string itself.

    Mixed-case values (e.g. 'HauhauCS') are kept as published; all-lowercase
    values are capitalized. No per-vendor lookup table is used.
    """
    publisher = publisher.strip()
    if publisher != publisher.lower() and publisher != publisher.upper():
        return publisher
    return publisher[:1].upper() + publisher[1:]


def base_model_name(model_key: str, meta: dict) -> str:
    """Readable name from lms metadata, falling back to the model key."""
    display = (meta.get("displayName") or "").strip()
    if display:
        return display
    tail = model_key.split("/")[-1]
    return re.sub(r"[-_]+", " ", tail).title()


def assign_unique_names(meta_by_key: dict[str, dict]) -> dict[str, str]:
    """Name every model from lms metadata, disambiguating only on collisions.

    Models keep their LM Studio display name. When two different models share
    a name, we progressively add the publisher, the quantization, and finally
    the model key until every name is unique. Nothing is hardcoded, so it
    behaves the same on any machine and with any model library.
    """
    names = {k: base_model_name(k, m) for k, m in meta_by_key.items()}

    def collisions() -> set[str]:
        seen: dict[str, int] = {}
        for n in names.values():
            seen[n] = seen.get(n, 0) + 1
        return {n for n, count in seen.items() if count > 1}

    # Step 1: add the publisher where it is not already part of the name.
    dup = collisions()
    for key, meta in meta_by_key.items():
        if names[key] in dup:
            publisher = (meta.get("publisher") or "").strip()
            if publisher and _norm(publisher) not in _norm(names[key]):
                names[key] = f"{_pretty_publisher(publisher)} {names[key]}"

    # Step 2: add the quantization.
    dup = collisions()
    for key, meta in meta_by_key.items():
        if names[key] in dup:
            quant = ((meta.get("quantization") or {}).get("name") or "").strip()
            if quant:
                names[key] = f"{names[key]} ({quant})"

    # Step 3: the model key is unique by definition.
    dup = collisions()
    for key in meta_by_key:
        if names[key] in dup:
            names[key] = f"{names[key]} [{key}]"

    return names


def parse_param_billions(params: str | None) -> float | None:
    """Total parameter count in billions from an lms paramsString.

    Handles forms like '12B', '4.0B', '350M', '35B-A3B' (MoE total-active),
    and '64x2.6B' (experts x size). Returns None when it cannot be parsed.
    """
    if not params:
        return None
    text = params.strip().upper()
    m = re.match(r"^(\d+)\s*X\s*([\d.]+)\s*([BM])", text)
    if m:
        value = int(m.group(1)) * float(m.group(2))
        return value / 1000 if m.group(3) == "M" else value
    m = re.match(r"^([\d.]+)\s*([BM])", text)
    if m:
        value = float(m.group(1))
        return value / 1000 if m.group(2) == "M" else value
    return None


# Upper bound on the fallback context for models that are NOT loaded, by size.
# Small models degrade (and waste KV-cache memory) with very long contexts.
# Larger models are capped only by the fallback context and their own maximum.
UNLOADED_CONTEXT_CAPS = (
    (4.0, 32768),   # <= 4B
    (14.0, 65536),  # <= 14B
)


def estimate_context_window(
    model_key: str,
    host: str,
    meta: dict,
    preferred_context: int,
    active_contexts: dict[tuple[str, str], int],
) -> tuple[int, int]:
    """Return (maxInputTokens, maxOutputTokens); the two always sum to the context window.

    Order of precedence:
      1. Embedding models: their own (small) maximum.
      2. Loaded models: the live context reported by `lms ps`.
      3. Unloaded models: the fallback context, capped by parameter size.
    Every result is capped by the model's own maxContextLength.
    """
    is_embedding = meta.get("type") == "embedding"
    arch_max = meta.get("maxContextLength") or CONTEXT_PRESETS["64k"]

    if is_embedding or arch_max <= 4096:
        return split_context_window(min(arch_max, 2048))

    live = active_contexts.get((model_key, host)) or active_contexts.get((model_key, ""))
    if live:
        target = live
    else:
        target = preferred_context
        size = parse_param_billions(meta.get("paramsString"))
        if size is not None:
            for max_size, cap in UNLOADED_CONTEXT_CAPS:
                if size <= max_size:
                    target = min(target, cap)
                    break

    # The context window is shared by the prompt and the reply, so
    # maxInputTokens + maxOutputTokens must equal the context window.
    return split_context_window(min(target, arch_max))


def split_context_window(context: int) -> tuple[int, int]:
    """Split a context window into (maxInputTokens, maxOutputTokens) summing to `context`."""
    if context <= 16384:
        max_out = min(4096, max(512, context // 4))
    elif context <= 32768:
        max_out = 4096
    else:
        max_out = 8192
    return context - max_out, max_out


def build_entry(
    model_key: str,
    name: str,
    host: str,
    url: str,
    meta: dict,
    preferred_context: int,
    active_contexts: dict[tuple[str, str], int],
) -> dict:
    is_embedding = meta.get("type") == "embedding"
    max_in, max_out = estimate_context_window(
        model_key, host, meta, preferred_context, active_contexts
    )
    return {
        "id": model_key,
        "name": name,
        "url": url,
        "toolCalling": bool(meta.get("trainedForToolUse")) and not is_embedding,
        "vision": bool(meta.get("vision")),
        "maxInputTokens": max_in,
        "maxOutputTokens": max_out,
    }


def category(name: str, models: list[dict]) -> dict:
    return {
        "name": name,
        "vendor": "customendpoint",
        "apiType": "chat-completions",
        "models": models,
    }


def build_categories(
    models: list[dict],
    link_devices: dict[str, str],
    preferred_context: int,
    active_contexts: dict[tuple[str, str], int],
) -> list[dict]:
    meta_by_key: dict[str, dict] = {}
    by_host: dict[str, dict[str, dict]] = {}  # host -> modelKey -> meta

    for item in models:
        key = item.get("modelKey")
        if not key:
            continue
        meta_by_key.setdefault(key, item)
        device_id = item.get("deviceIdentifier")
        if device_id is None:
            host = "Local"
        else:
            host = link_devices.get(device_id, f"remote-{device_id[:8]}")
        by_host.setdefault(host, {}).setdefault(key, item)

    names = assign_unique_names(meta_by_key)

    categories = []

    local = by_host.pop("Local", {})
    if local:
        categories.append(
            category(
                "Local",
                [
                    build_entry(k, names[k], "Local", LOCAL_URL, m, preferred_context, active_contexts)
                    for k, m in sorted(local.items())
                ],
            )
        )

    remote_hosts = sorted(by_host)
    for host in remote_hosts:
        url = REMOTE_URL_TEMPLATE.format(host=host)
        categories.append(
            category(
                host,
                [
                    build_entry(k, names[k], host, url, m, preferred_context, active_contexts)
                    for k, m in sorted(by_host[host].items())
                ],
            )
        )

    # A LM-Link category only adds value when more than one machine is involved.
    if remote_hosts:
        categories.append(
            category(
                "LM-Link",
                [
                    build_entry(k, names[k], "LM-Link", LOCAL_URL, m, preferred_context, active_contexts)
                    for k, m in sorted(meta_by_key.items())
                ],
            )
        )

    return categories


VSCODE_VARIANTS = ("Code", "Code - Insiders", "VSCodium")


def vscode_config_root() -> Path:
    """Per-OS directory that holds VS Code's (and its variants') user data."""
    sys_name = platform.system()
    if sys_name == "Windows":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    if sys_name == "Darwin":
        return Path.home() / "Library" / "Application Support"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else Path.home() / ".config"


def resolve_target_paths() -> list[Path]:
    """Every chatLanguageModels.json to update across installed VS Code variants.

    Covers stable, Insiders, VSCodium, a portable install (VSCODE_PORTABLE),
    and each variant's profiles. Falls back to stable VS Code when none exist.
    """
    user_dirs: list[Path] = []
    portable = os.environ.get("VSCODE_PORTABLE")
    if portable:
        user_dirs.append(Path(portable) / "user-data" / "User")

    root = vscode_config_root()
    user_dirs += [root / v / "User" for v in VSCODE_VARIANTS if (root / v / "User").is_dir()]
    if not user_dirs:
        user_dirs.append(root / "Code" / "User")

    targets: set[Path] = set()
    for code_user in user_dirs:
        targets.add(code_user / "chatLanguageModels.json")
        profiles_dir = code_user / "profiles"
        if profiles_dir.is_dir():
            gs_dirs = sorted(
                profiles_dir.glob("*/globalStorage"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if gs_dirs:
                targets.add(gs_dirs[0].parent / "chatLanguageModels.json")
            targets.update(profiles_dir.glob("*/chatLanguageModels.json"))

    return sorted(targets)


HOST_RESOLVE_TIMEOUT_SECONDS = 2.0


def host_resolves(host: str, timeout: float = HOST_RESOLVE_TIMEOUT_SECONDS) -> bool:
    """True if `host` resolves via DNS/mDNS within `timeout` seconds.

    getaddrinfo has no timeout of its own and can hang on unresolvable names,
    so the lookup runs in a daemon thread that is abandoned if it is too slow.
    """
    result: list[bool] = []

    def lookup() -> None:
        try:
            socket.getaddrinfo(host, None)
            result.append(True)
        except (socket.gaierror, OSError):
            result.append(False)

    thread = threading.Thread(target=lookup, daemon=True)
    thread.start()
    thread.join(timeout)
    return bool(result and result[0])


def check_remote_hosts(categories: list[dict]) -> list[str]:
    """Return remote category names whose hostname does not resolve from here."""
    remote = [c["name"] for c in categories if c["name"] not in ("Local", "LM-Link")]
    return [host for host in remote if not host_resolves(host)]


BACKUPS_TO_KEEP = 5


def backup_existing(target: Path) -> Path | None:
    """Back up `target` before it is replaced.

    The first backup ever taken is kept as `<name>.orig` and never overwritten,
    so the user's original hand-written config is always recoverable. Each run
    also writes a timestamped backup; only the newest BACKUPS_TO_KEEP are kept.
    """
    if not target.exists():
        return None

    original = target.with_name(target.name + ".orig")
    if not original.exists():
        shutil.copy2(target, original)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = target.with_name(f"{target.name}.{stamp}.bak")
    shutil.copy2(target, backup)

    backups = sorted(target.parent.glob(f"{target.name}.*.bak"))
    for old in backups[:-BACKUPS_TO_KEEP]:
        old.unlink(missing_ok=True)
    return backup


def write_atomically(target: Path, payload: str) -> None:
    """Write `payload` to `target` so readers never see a partial file.

    Content goes to a temp file in the same directory, is flushed to disk,
    validated as JSON, and then swapped in with os.replace (atomic on the
    same filesystem on macOS, Linux, and Windows).
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        json.loads(tmp.read_text(encoding="utf-8"))
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Update VS Code chatLanguageModels.json from LM Studio (via the lms CLI)."
    )
    parser.add_argument(
        "-c",
        "--context-size",
        type=str,
        default=None,
        help=(
            "Optional override for models that are not loaded (e.g. 32k, 64k, 100k). "
            "By default loaded models use their live context and the rest use the "
            "largest live context."
        ),
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        "--preview",
        action="store_true",
        help="Simulate discovery & preview JSON without writing files.",
    )
    parser.add_argument(
        "-r",
        "--reload",
        action="store_true",
        help="Reload VS Code window after updating (code --reload-window).",
    )
    args = parser.parse_args()

    print(DEVPLAT_BANNER)

    # Display available command line switches so users don't need to inspect code
    print(f" {BOLD}Available Switches:{RESET}")
    print(f"   {CYAN}-n, --dry-run, --preview{RESET}    Simulate discovery & preview JSON without modifying files")
    print(f"   {CYAN}-r, --reload{RESET}                Reload VS Code window after applying changes")
    print(f"   {CYAN}-c, --context-size <val>{RESET}    Override context for unloaded models (e.g. 32k, 64k, 100k)")
    print(f"   {CYAN}-h, --help{RESET}                  Display detailed command line reference\n")

    if shutil.which("lms") is None:
        die(
            "'lms' CLI not found in PATH.",
            "Install/launch LM Studio at least once (it installs the 'lms' CLI), "
            "then start LM Studio and re-run this script.",
        )

    print(f"{CYAN}Discovering models with 'lms ls --json'...{RESET}")
    models = load_models()

    print(f"{CYAN}Discovering remote hosts with 'lms link status'...{RESET}")
    link_devices = load_link_devices()

    print(f"{CYAN}Reading live context sizes of loaded models via 'lms ps'...{RESET}")
    active_contexts = load_active_model_contexts(link_devices)

    preferred_context, source = default_context(active_contexts, args.context_size)
    print(f"{CYAN}Context for models that are not loaded: {preferred_context:,} tokens ({source}){RESET}")

    categories = build_categories(models, link_devices, preferred_context, active_contexts)

    print(f"\n{BOLD}Categories & Context Breakdown:{RESET}")
    for cat in categories:
        url = cat["models"][0]["url"] if cat["models"] else "-"
        print(f"  • {cat['name']:<14} {len(cat['models']):>3} models  {url}")
        for m in cat["models"][:3]:
            print(f"      - {m['name'][:32]:<32} in: {m['maxInputTokens']:<6} out: {m['maxOutputTokens']:<5}")
        if len(cat["models"]) > 3:
            print(f"      - ... and {len(cat['models']) - 3} more")

    if not any(c["name"] == "LM-Link" for c in categories):
        print(f"  {YELLOW}(No remote hosts found - LM-Link category omitted.){RESET}")

    unresolved = check_remote_hosts(categories)
    for host in unresolved:
        print(
            f"  {YELLOW}Notice: host '{host}' does not resolve from this machine. "
            f"Use the 'LM-Link' category in VS Code, or make '{host}' resolvable "
            f"(DNS, mDNS, or your hosts file).{RESET}"
        )

    payload = json.dumps(categories, indent=2) + "\n"

    targets = resolve_target_paths()
    print(f"\n{BOLD}Target Configuration Paths:{RESET}")
    for t in targets:
        print(f"  • {t}")

    if args.dry_run:
        print(f"\n{YELLOW}[Dry Run] No files modified.{RESET}")
        return

    for t in targets:
        if t.exists() and t.read_text(encoding="utf-8") == payload:
            print(f"{GREEN}✓ Already up to date: {t}{RESET}")
            continue
        backup = backup_existing(t)
        write_atomically(t, payload)
        suffix = f" (backup: {backup.name})" if backup else ""
        print(f"{GREEN}✓ Updated & verified: {t}{suffix}{RESET}")

    print(f"\n{GREEN}Successfully refreshed VS Code chatLanguageModels.json!{RESET}")

    if args.reload:
        print(f"{CYAN}Reloading VS Code window...{RESET}")
        reloaded = False
        if platform.system() == "Darwin":
            # On macOS, trigger Developer: Reload Window via AppleScript keystroke
            # if VS Code is running.
            osa_script = """
            tell application "System Events"
                if exists (processes whose bundle identifier is "com.microsoft.VSCode") then
                    tell application "Visual Studio Code" to activate
                    delay 0.2
                    keystroke "p" using {command down, shift down}
                    delay 0.2
                    keystroke "Developer: Reload Window"
                    delay 0.2
                    key code 36
                end if
            end tell
            """
            res = subprocess.run(["osascript", "-e", osa_script], capture_output=True, text=True)
            if res.returncode == 0:
                reloaded = True

        if not reloaded:
            print(f"{CYAN}In VS Code, press {BOLD}Cmd+Shift+P{RESET}{CYAN} (or Ctrl+Shift+P) and select {BOLD}Developer: Reload Window{RESET}{CYAN} to apply immediately.{RESET}")
    else:
        print(f"{CYAN}To apply changes in VS Code, run {BOLD}Developer: Reload Window{RESET}{CYAN} from the Command Palette.{RESET}")


if __name__ == "__main__":
    main()
