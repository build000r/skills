"""
Helpers for reviewing skill usage across Claude Code, Codex, and Grok session logs.
"""

from __future__ import annotations

import json
import importlib.util
import re
import shlex
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

try:
    from lib.skill_facts import build_skill_fact_bundle
    from lib.skill_families import (
        build_family_candidates,
        build_llm_interpretation_packet,
        build_opportunities_from_candidates,
    )
except ModuleNotFoundError:
    def _load_local_module(filename: str, module_name: str) -> Any:
        module_path = Path(__file__).resolve().with_name(filename)
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)
        return module

    _skill_facts = _load_local_module("skill_facts.py", "skill_facts_local")
    _skill_families = _load_local_module("skill_families.py", "skill_families_local")
    build_skill_fact_bundle = _skill_facts.build_skill_fact_bundle
    build_family_candidates = _skill_families.build_family_candidates
    build_llm_interpretation_packet = _skill_families.build_llm_interpretation_packet
    build_opportunities_from_candidates = _skill_families.build_opportunities_from_candidates

REVIEW_HISTORY_FILE = Path.home() / ".claude" / "skill-review-history.jsonl"
MARKERS_DIR = Path.home() / ".claude" / "skill-markers"
CLAUDE_PROJECTS_DIR = Path.home() / ".claude" / "projects"
CODEX_SESSIONS_DIR = Path.home() / ".codex" / "sessions"
GROK_SESSIONS_DIR = Path.home() / ".grok" / "sessions"
ANTIGRAVITY_BRAIN_DIR = Path.home() / ".gemini" / "antigravity-cli" / "brain"

SKILL_ID_RE = re.compile(r"^[a-z0-9-]+$")
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---(?:\n|$)", re.DOTALL)

SYNTHETIC_EXACT_PROMPTS = {
    "pong",
    "pong.",
    "reply with the single word pong",
    "reply with the single word pong.",
}

INSTRUCTION_END_MARKERS = (
    "</environment_context>",
    "</INSTRUCTIONS>",
    "</instructions>",
)

VALIDATION_PATTERNS = [
    re.compile(
        pattern,
        re.IGNORECASE,
    )
    for pattern in (
        r"\bquick_validate\.py\b",
        r"\bpackage_skill\.py\b",
        r"\blink-skills\.sh\b",
        r"\bpytest\b",
        r"\bcargo test\b",
        r"\bnpm test\b",
        r"\bpnpm test\b",
        r"\bbun test\b",
        r"\buv run pytest\b",
        r"\bmake (test|check)\b",
        r"\bscripts/check\.sh\b",
        r"\bscripts/test-[A-Za-z0-9_.-]+\.sh\b",
    )
]

CHECKPOINT_PATTERN = re.compile(
    r"\b(do you want|want me to|should i|would you like|okay to|confirm|is that okay|should we|do we need to|does this look good)\b",
    re.IGNORECASE,
)

CORRECTION_PATTERN = re.compile(
    r"\b(actually|instead|don't|do not|wrong|missed|why did|you need to|should have|not what i meant|rather than)\b",
    re.IGNORECASE,
)

VALIDATED_CORRECTION_PATTERN = re.compile(
    r"\b(actually|wrong|missed|why did|should have|not what i meant|rather than)\b",
    re.IGNORECASE,
)

ERROR_SIGNATURE_PATTERN = re.compile(
    r"\b("
    r"traceback|exception|stack trace|file ?not ?found|no such file|"
    r"permission denied|crash(?:ed|es|ing)?|failed|error(?: code)?|"
    r"exit code [1-9][0-9]*|non[- ]?zero|timeout|timed out|"
    r"assertion|tests? failed|red build|ci red|broken|unparsable|"
    r"not found|missing (?:file|transcript|helper|dependency|module|import|artifact|receipt|evidence)"
    r")\b",
    re.IGNORECASE,
)

RISK_GATING_PATTERN = re.compile(
    r"\b("
    r"wait until|hold on|not yet|should have asked|needed to ask|"
    r"ask further questions|ask first|clarify first|clarify if required|"
    r"confirm first|check first|"
    r"before (?:diving in|proceeding|upload(?:ing)?|email(?:ing)?|"
    r"send(?:ing)?|ship(?:ping)?|publish(?:ing)?|post(?:ing)?|deploy(?:ing)?)|"
    r"human in the loop|lawyer in the loop"
    r")\b",
    re.IGNORECASE,
)

RISK_GATING_ACTION_PATTERN = re.compile(
    r"\b(ask|clarify|confirm|check(?: with)?|approval|approve|sign[- ]?off|reach out to)\b",
    re.IGNORECASE,
)

RISK_GATING_BOUNDARY_PATTERN = re.compile(
    r"\b(before|first|until|prior to|if required|in the loop)\b",
    re.IGNORECASE,
)

COMMAND_STEM_EXCLUDE = {"python", "python3", "bash", "sh", "zsh", "env"}


def parse_date(date_str: str | None) -> datetime:
    """Parse relative dates, YYYY-MM-DD, or an ISO-8601 timestamp."""
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    if not date_str or date_str == "today":
        return today
    if date_str == "yesterday":
        return today - timedelta(days=1)
    if date_str == "week":
        return today - timedelta(days=7)
    if date_str == "month":
        return today - timedelta(days=30)
    try:
        parsed = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
    except ValueError:
        parsed = datetime.strptime(date_str, "%Y-%m-%d")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def load_marker(skill: str) -> dict[str, Any] | None:
    """Load the last review marker for a skill when present."""
    marker_path = MARKERS_DIR / f"{skill}.json"
    if not marker_path.exists():
        return None
    try:
        return json.loads(marker_path.read_text())
    except json.JSONDecodeError:
        return None


def iso_week(dt: datetime) -> str:
    """Return ISO week string like 2026-W11."""
    y, w, _ = dt.isocalendar()
    return f"{y}-W{w:02d}"


def parse_timestamp(value: str | None, fallback: datetime) -> datetime:
    """Parse an ISO timestamp with a safe fallback."""
    if not value:
        return fallback
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return fallback


def strip_instruction_preamble(text: str) -> str:
    """Drop embedded AGENTS/environment blocks from user prompts when present."""
    cleaned = text.strip()
    cleaned = re.sub(r"<environment_context>.*?</environment_context>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<collaboration_mode>.*?</collaboration_mode>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<permissions instructions>.*?</permissions instructions>", "", cleaned, flags=re.DOTALL)
    for marker in INSTRUCTION_END_MARKERS:
        idx = cleaned.rfind(marker)
        if idx != -1:
            tail = cleaned[idx + len(marker):].strip()
            if tail:
                cleaned = tail
                break
    return cleaned


def normalize_user_message(text: str) -> str | None:
    """Return meaningful user text or None for wrapper/system injection blocks."""
    cleaned = strip_instruction_preamble(text).strip()
    if not cleaned:
        return None

    wrapper_starts = (
        "# /loop",
        "# AGENTS.md instructions",
        "# Session Recovery Context",
        "Base directory for this skill:",
        "Another Claude session sent a message:",
        "(Reload of /",
        "<INSTRUCTIONS>",
        "<agent-message",
        "<artifact-content-authored-by-others",
        "<bash-input>",
        "<command-message>",
        "<command-name>",
        "<cross-session-message",
        "<environment_context>",
        "<local-command-caveat>",
        "<local-command-stdout>",
        "<skill>",
        "<subagent_notification>",
        "<task-notification>",
        "<permissions instructions>",
        "<collaboration_mode>",
        "This session is being continued from a previous conversation",
    )
    if cleaned.startswith(wrapper_starts):
        return None
    if cleaned.startswith("Supervise the ") and "Each tick:" in cleaned:
        return None
    if cleaned.lower() in SYNTHETIC_EXACT_PROMPTS:
        return None
    return cleaned


def truncate(text: str, max_chars: int = 240) -> str:
    """Truncate text for compact JSON output."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def skill_token_regex(skill: str) -> re.Pattern[str]:
    """Match a skill token in prose or paths."""
    return re.compile(rf"(?<![A-Za-z0-9-]){re.escape(skill)}(?=$|[^A-Za-z0-9-])", re.IGNORECASE)


def is_assistant_ack(message: str, skill: str) -> bool:
    """Detect the conventional skill acknowledgement line without prefix collisions."""
    return bool(
        re.search(
            rf"(?<![A-Za-z0-9-])using\s+`?{re.escape(skill)}`?(?=$|[^A-Za-z0-9-])",
            message,
            re.IGNORECASE,
        )
    )


def extract_assistant_ack_mode(message: str, skill: str) -> str | None:
    """Extract an optional mode tag from `Using <skill> (<mode>)` or `Using <skill> — <mode>`."""
    paren_match = re.search(
        rf"(?<![A-Za-z0-9-])using\s+`?{re.escape(skill)}`?\s*\(\s*([A-Za-z0-9][A-Za-z0-9_-]*)\s*\)",
        message,
        re.IGNORECASE,
    )
    if paren_match:
        return paren_match.group(1).lower()

    dash_match = re.search(
        rf"(?<![A-Za-z0-9-])using\s+`?{re.escape(skill)}`?\s*(?:—|--)\s*([A-Za-z0-9][A-Za-z0-9_-]*)(?=$|[\s.,:;!?])",
        message,
        re.IGNORECASE,
    )
    if dash_match:
        return dash_match.group(1).lower()

    return None


def _prose_skill_token_regex(skill: str) -> re.Pattern[str]:
    """Match a standalone skill token in prose without matching filesystem path segments."""
    return re.compile(rf"(?<![A-Za-z0-9_/-]){re.escape(skill)}(?=$|[^A-Za-z0-9_/-])", re.IGNORECASE)


def has_user_trigger(message: str, skill: str) -> bool:
    """Detect an explicit user request for a skill after stripping prompt boilerplate."""
    cleaned = normalize_user_message(message)
    if not cleaned:
        return False

    if re.search(
        rf"(?:^|[\s(\[\"'`])(?:\$|/){re.escape(skill)}(?=$|[^A-Za-z0-9_/-])",
        cleaned,
        re.IGNORECASE,
    ):
        return True

    if not _prose_skill_token_regex(skill).search(cleaned):
        return False

    return bool(
        re.search(
            r"\b(use|update|improve|fix|build|create|design|review|audit|mode|skill)\b",
            cleaned,
            re.IGNORECASE,
        )
    )


def _is_valid_skill_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(SKILL_ID_RE.match(value))
        and not value.startswith("-")
        and not value.endswith("-")
        and "--" not in value
    )


def _default_skill_catalog_roots() -> list[Path]:
    script_repo_root = Path(__file__).resolve().parents[3]
    candidates = [
        Path.home() / ".claude" / "skills",
        Path.home() / ".codex" / "skills",
        Path.home() / ".gemini" / "skills",
        script_repo_root,
        script_repo_root.parent / "skills-private",
        script_repo_root.parent.parent / "skills-private",
    ]
    roots: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser()
        if resolved.exists() and resolved not in seen:
            seen.add(resolved)
            roots.append(resolved)
    return roots


def load_skill_supersedes(
    skill: str,
    roots: list[Path] | tuple[Path, ...] | None = None,
) -> list[str]:
    """Read declared `supersedes` (or `metadata.supersedes`) for a skill from SKILL.md."""
    try:
        import yaml
    except ImportError:
        return []

    search_roots = list(roots) if roots is not None else _default_skill_catalog_roots()
    for root in search_roots:
        skill_md = Path(root).expanduser() / skill / "SKILL.md"
        if not skill_md.is_file():
            continue
        try:
            content = skill_md.read_text(encoding="utf-8")
        except OSError:
            continue
        match = FRONTMATTER_RE.match(content)
        if not match:
            continue
        try:
            fm = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(fm, dict):
            continue

        raw_list = fm.get("supersedes")
        if raw_list is None and isinstance(fm.get("metadata"), dict):
            raw_list = fm["metadata"].get("supersedes")
        if not isinstance(raw_list, list):
            return []

        result: list[str] = []
        seen: set[str] = set()
        for item in raw_list:
            if _is_valid_skill_id(item) and item != skill and item not in seen:
                seen.add(item)
                result.append(item)
        return result
    return []


def normalize_command_text(command: Any) -> str | None:
    """Normalize command payloads from session logs into shell-like text."""
    if isinstance(command, str):
        normalized = command.strip()
        return normalized or None

    if isinstance(command, (list, tuple)):
        parts = []
        for item in command:
            if item is None:
                continue
            text = str(item).strip()
            if text:
                parts.append(text)
        if not parts:
            return None
        try:
            return shlex.join(parts)
        except AttributeError:
            return " ".join(shlex.quote(part) for part in parts)

    return None


def command_stem(command: Any) -> str | None:
    """Return a compact command stem from a shell command payload."""
    command_text = normalize_command_text(command)
    if not command_text:
        return None

    try:
        parts = shlex.split(command_text)
    except ValueError:
        parts = command_text.split()

    if not parts:
        return None

    stem = Path(parts[0]).name
    if stem in COMMAND_STEM_EXCLUDE and len(parts) > 1:
        return Path(parts[1]).name
    return stem


def normalize_tool_name(name: Any) -> str | None:
    """Return a normalized tool/function name when present."""
    if not isinstance(name, str):
        return None
    normalized = name.strip()
    return normalized or None


def find_skill_path_hits(value: Any, skill: str) -> list[str]:
    """Collect strings from nested JSON-like data that mention a skill path."""
    hits: list[str] = []
    token = skill_token_regex(skill)

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for child in node.values():
                _walk(child)
            return
        if isinstance(node, list):
            for child in node:
                _walk(child)
            return
        if not isinstance(node, str):
            return

        if token.search(node) and ("/" in node or ".md" in node or ".py" in node or ".skill" in node):
            hits.append(truncate(node, 220))

    _walk(value)
    return hits


def is_checkpoint_message(message: str) -> bool:
    """Detect user-facing checkpoint prompts rather than normal progress updates."""
    return "?" in message and bool(CHECKPOINT_PATTERN.search(message))


def is_risk_gating_message(message: str) -> bool:
    """Detect user cues that the run should have paused before a risky boundary."""
    if RISK_GATING_PATTERN.search(message):
        return True
    return bool(
        RISK_GATING_ACTION_PATTERN.search(message)
        and RISK_GATING_BOUNDARY_PATTERN.search(message)
    )


def is_error_signature_correction(message: str) -> bool:
    """Detect post-start corrections backed by a concrete failure signature."""
    cleaned = normalize_user_message(message)
    if not cleaned:
        return False
    return bool(VALIDATED_CORRECTION_PATTERN.search(cleaned) and ERROR_SIGNATURE_PATTERN.search(cleaned))


def extract_codex_user_text(entry: dict[str, Any]) -> str | None:
    """Extract user text from a Codex session line."""
    entry_type = entry.get("type")
    payload = entry.get("payload", {})

    if entry_type == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
        parts = []
        for item in payload.get("content", []):
            if item.get("type") == "input_text":
                text = item.get("text", "")
                if text and not text.startswith("<environment_context>"):
                    parts.append(text)
        return "\n".join(parts).strip() or None

    if entry_type == "event_msg" and payload.get("type") == "user_message":
        text = payload.get("message", "")
        return text.strip() or None

    return None


def extract_codex_assistant_text(entry: dict[str, Any]) -> str | None:
    """Extract assistant text from a Codex session line."""
    entry_type = entry.get("type")
    payload = entry.get("payload", {})

    if entry_type == "event_msg" and payload.get("type") == "agent_message":
        text = payload.get("message", "")
        return text.strip() or None

    if entry_type == "response_item" and payload.get("type") == "message" and payload.get("role") == "assistant":
        parts = []
        for item in payload.get("content", []):
            if item.get("type") == "output_text":
                text = item.get("text", "")
                if text:
                    parts.append(text)
        return "\n".join(parts).strip() or None

    if entry_type == "event_msg" and payload.get("type") == "task_complete":
        text = payload.get("last_agent_message")
        if isinstance(text, str):
            return text.strip() or None
        return None

    return None


def extract_claude_user_text(entry: dict[str, Any]) -> str | None:
    """Extract user text from a Claude Code session line."""
    if entry.get("type") != "user":
        return None

    message = entry.get("message", {})
    if message.get("role") != "user":
        return None

    content = message.get("content")
    if isinstance(content, str):
        return content.strip() or None

    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text", "")
                if text:
                    parts.append(text)
        return "\n".join(parts).strip() or None

    return None


def extract_claude_assistant_text(entry: dict[str, Any]) -> list[str]:
    """Extract assistant text blocks from a Claude Code session line."""
    if entry.get("type") != "assistant":
        return []

    message = entry.get("message", {})
    if message.get("role") != "assistant":
        return []

    texts = []
    for block in message.get("content", []):
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text", "")
            if text:
                texts.append(text.strip())
    return texts


def extract_codex_function_call(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Extract a Codex function call payload."""
    if entry.get("type") != "response_item":
        return None

    payload = entry.get("payload", {})
    if payload.get("type") != "function_call":
        return None

    arguments = payload.get("arguments")
    parsed_arguments: Any = arguments
    if isinstance(arguments, str):
        try:
            parsed_arguments = json.loads(arguments)
        except json.JSONDecodeError:
            parsed_arguments = arguments

    command = None
    if isinstance(parsed_arguments, dict):
        command = parsed_arguments.get("cmd") or parsed_arguments.get("command")

    return {
        "name": payload.get("name"),
        "arguments": parsed_arguments,
        "command": command,
    }


def extract_claude_tool_uses(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract Claude tool_use blocks in a Codex-like shape."""
    if entry.get("type") != "assistant":
        return []

    message = entry.get("message", {})
    if message.get("role") != "assistant":
        return []

    tool_uses = []
    for block in message.get("content", []):
        if isinstance(block, dict) and block.get("type") == "tool_use":
            input_value = block.get("input")
            command = None
            if isinstance(input_value, dict):
                command = input_value.get("command") or input_value.get("cmd")
            tool_uses.append(
                {
                    "name": block.get("name"),
                    "arguments": input_value,
                    "command": command,
                }
            )
    return tool_uses


def extract_grok_text(entry: dict[str, Any], role: str) -> str | None:
    """Extract meaningful user/assistant text from a Grok chat-history line."""
    if entry.get("type") != role:
        return None
    if role == "user" and entry.get("synthetic_reason"):
        return None

    content = entry.get("content")
    if isinstance(content, str):
        text = content.strip()
    elif isinstance(content, list):
        text = "\n".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ).strip()
    else:
        return None

    if role == "user" and text.startswith(("<user_info>", "<system-reminder>")):
        return None
    return text or None


def extract_grok_tool_uses(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract Grok assistant tool calls in the normalized review shape."""
    if entry.get("type") != "assistant":
        return []

    tool_uses = []
    for call in entry.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        arguments = call.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                pass
        command = None
        if isinstance(arguments, dict):
            command = arguments.get("command") or arguments.get("cmd")
        tool_uses.append(
            {
                "name": call.get("name"),
                "arguments": arguments,
                "command": command,
            }
        )
    return tool_uses


def grok_turn_completed(events_path: Path) -> bool:
    """Return whether Grok recorded a completed turn, ignoring corrupt event lines."""
    try:
        events_handle = open(events_path, "r", encoding="utf-8")
    except (FileNotFoundError, OSError):
        return False

    with events_handle:
        for line in events_handle:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "turn_ended":
                return True
    return False


def grok_turn_records(events_path: Path) -> list[dict[str, Any]]:
    """Return completed Grok turn spans, ignoring malformed or unmatched events."""
    try:
        events_handle = open(events_path, "r", encoding="utf-8")
    except (FileNotFoundError, OSError):
        return []

    records: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    with events_handle:
        for line in events_handle:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "turn_started":
                current = event
                continue
            if event.get("type") != "turn_ended" or current is None:
                continue
            started_at = parse_timestamp(current.get("ts"), None)
            if started_at is None:
                current = None
                continue
            outcome = event.get("outcome")
            records.append(
                {
                    "turn_number": current.get("turn_number"),
                    "started_at": started_at,
                    "completed": outcome in {None, "completed"},
                    "outcome": outcome,
                }
            )
            current = None
    return records


def collect_grok_turn_data(path: Path, mtime: datetime) -> list[dict[str, Any]]:
    """Collect event-backed logical Grok turns from one chat-history file.

    Grok chat lines do not carry timestamps. Its events file does, and both files
    preserve turn order. When compaction leaves fewer user slices than event
    spans, tail alignment keeps the surviving latest turns honest without
    inventing timestamps for discarded history.
    """
    records = grok_turn_records(path.with_name("events.jsonl"))
    if not records:
        return []

    try:
        summary = json.loads(path.with_name("summary.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        summary = {}
    info = summary.get("info") if isinstance(summary.get("info"), dict) else {}
    project = info.get("cwd") or summary.get("git_root_dir") or infer_project_from_path("grok", path)
    base_session_id = info.get("id") or transcript_session_id("grok", path)

    slices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    try:
        chat_handle = open(path, "r", encoding="utf-8")
    except (FileNotFoundError, OSError):
        return []

    with chat_handle:
        for line in chat_handle:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            user_text = extract_grok_text(entry, "user")
            if user_text:
                normalized_user = normalize_user_message(user_text)
                if not normalized_user:
                    continue
                if current is not None:
                    slices.append(current)
                current = {
                    "user_messages": [normalized_user],
                    "assistant_messages": [],
                    "function_calls": [],
                }
                continue
            if current is None:
                continue
            assistant_text = extract_grok_text(entry, "assistant")
            if assistant_text:
                current["assistant_messages"].append(assistant_text)
            current["function_calls"].extend(extract_grok_tool_uses(entry))
    if current is not None:
        slices.append(current)

    pair_count = min(len(slices), len(records))
    if pair_count == 0:
        return []
    paired_slices = slices[-pair_count:]
    paired_records = records[-pair_count:]
    turns: list[dict[str, Any]] = []
    for turn_slice, record in zip(paired_slices, paired_records):
        turn_number = record.get("turn_number")
        turn_suffix = str(turn_number) if turn_number is not None else str(len(turns))
        turns.append(
            {
                "provider": "grok",
                "file": str(path),
                "session_id": f"{base_session_id}:turn:{turn_suffix}",
                "parent_session_id": base_session_id,
                "turn_number": turn_number,
                "project": project,
                "timestamp": record["started_at"],
                "user_messages": turn_slice["user_messages"],
                "assistant_messages": turn_slice["assistant_messages"],
                "function_calls": turn_slice["function_calls"],
                "task_complete": record["completed"],
                "turn_outcome": record.get("outcome"),
                "read_error": None,
            }
        )
    return turns


def _decode_antigravity_arg_value(value: Any) -> Any:
    """Decode JSON-quoted string values emitted in Antigravity tool_calls args."""
    if isinstance(value, str):
        stripped = value.strip()
        if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
            try:
                decoded = json.loads(stripped)
                if isinstance(decoded, str):
                    return decoded
            except json.JSONDecodeError:
                pass
        return value
    if isinstance(value, dict):
        return {k: _decode_antigravity_arg_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode_antigravity_arg_value(v) for v in value]
    return value


def extract_antigravity_user_text(entry: dict[str, Any]) -> str | None:
    """Extract real user prompt text from an Antigravity transcript line."""
    if entry.get("type") != "USER_INPUT":
        return None
    source = entry.get("source")
    if source and source != "USER_EXPLICIT":
        return None
    content = entry.get("content")
    if not isinstance(content, str) or not content.strip():
        return None

    req_match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
    if req_match:
        text = req_match.group(1).strip()
        return text or None

    cleaned = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", content, flags=re.DOTALL)
    cleaned = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<SYSTEM_MESSAGE>.*?</SYSTEM_MESSAGE>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<SKILL>.*?</SKILL>", "", cleaned, flags=re.DOTALL)
    cleaned = cleaned.strip()
    return cleaned or None


def extract_antigravity_assistant_text(entry: dict[str, Any]) -> str | None:
    """Extract assistant response text from an Antigravity planner response line."""
    if entry.get("type") != "PLANNER_RESPONSE":
        return None
    content = entry.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    return None


def extract_antigravity_tool_calls(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized tool calls from an Antigravity planner response line."""
    if entry.get("type") != "PLANNER_RESPONSE":
        return []
    tool_uses: list[dict[str, Any]] = []
    for call in entry.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        raw_args = call.get("args")
        decoded_args = _decode_antigravity_arg_value(raw_args)
        command = None
        if isinstance(decoded_args, dict):
            command = (
                decoded_args.get("CommandLine")
                or decoded_args.get("command")
                or decoded_args.get("cmd")
            )
        tool_uses.append(
            {
                "name": call.get("name"),
                "arguments": decoded_args,
                "command": command,
            }
        )
    return tool_uses


def _infer_antigravity_project(function_calls: list[dict[str, Any]], user_messages: list[str]) -> str | None:
    """Infer workspace/project path from Antigravity tool calls or user prompts."""
    repo_pattern = re.compile(r"(/[^\s\"']+?/(?:repos|projects)/(?:opensource/)?[A-Za-z0-9._-]+)")
    for call in function_calls:
        args = call.get("arguments")
        if isinstance(args, dict):
            for val in args.values():
                if isinstance(val, str):
                    match = repo_pattern.search(val)
                    if match:
                        return match.group(1)
    for text in user_messages:
        match = repo_pattern.search(text)
        if match:
            return match.group(1)
    return None


def list_session_files(source: str, since: datetime, until: datetime) -> list[tuple[str, Path, datetime]]:
    """List Claude/Codex/Grok/Antigravity session files in descending modified-time order."""
    items: list[tuple[str, Path, datetime]] = []

    include_codex = source in {"codex", "both", "all"}
    include_claude = source in {"claude", "both", "all"}
    include_grok = source in {"grok", "all"}
    include_antigravity = source in {"antigravity", "all"}

    if include_codex and CODEX_SESSIONS_DIR.exists():
        for path in CODEX_SESSIONS_DIR.rglob("rollout-*.jsonl"):
            try:
                stat = path.stat()
            except (FileNotFoundError, OSError):
                continue
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if since <= mtime <= until:
                items.append(("codex", path, mtime))

    if include_claude and CLAUDE_PROJECTS_DIR.exists():
        for path in CLAUDE_PROJECTS_DIR.rglob("*.jsonl"):
            if path.name.startswith("agent-"):
                continue
            try:
                stat = path.stat()
            except (FileNotFoundError, OSError):
                continue
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if since <= mtime <= until:
                items.append(("claude", path, mtime))

    if include_grok and GROK_SESSIONS_DIR.exists():
        for path in GROK_SESSIONS_DIR.rglob("chat_history.jsonl"):
            try:
                stat = path.stat()
            except (FileNotFoundError, OSError):
                continue
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if since <= mtime <= until:
                items.append(("grok", path, mtime))

    if include_antigravity and ANTIGRAVITY_BRAIN_DIR.exists():
        for path in ANTIGRAVITY_BRAIN_DIR.glob("*/.system_generated/logs/transcript.jsonl"):
            try:
                stat = path.stat()
            except (FileNotFoundError, OSError):
                continue
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if since <= mtime <= until:
                items.append(("antigravity", path, mtime))

    items.sort(key=lambda item: item[2], reverse=True)
    return items


def transcript_session_id(provider: str, path: Path) -> str:
    """Return a compact stable id for a transcript run."""
    if provider == "antigravity" and len(path.parents) >= 3:
        return f"antigravity:{path.parent.parent.parent.name}"
    return f"{provider}:{path.stem}"


def collect_session_data(provider: str, path: Path, mtime: datetime) -> dict[str, Any]:
    """Collect normalized messages and tool calls from one transcript file."""
    user_messages: list[str] = []
    assistant_messages: list[str] = []
    function_calls: list[dict[str, Any]] = []
    task_complete = False
    project = None
    timestamp = mtime
    session_id = transcript_session_id(provider, path)

    seen_user = set()
    seen_assistant = set()
    saw_antigravity_ts = False
    last_antigravity_planner_complete: bool | None = None

    if provider == "grok":
        summary_path = path.with_name("summary.json")
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            summary = {}
        info = summary.get("info") if isinstance(summary.get("info"), dict) else {}
        project = info.get("cwd") or summary.get("git_root_dir") or project
        summary_session_id = info.get("id")
        if isinstance(summary_session_id, str) and summary_session_id.strip():
            session_id = summary_session_id.strip()
        timestamp = parse_timestamp(summary.get("created_at"), timestamp)
        task_complete = grok_turn_completed(path.with_name("events.jsonl"))

    try:
        handle = open(path, "r", encoding="utf-8")
    except FileNotFoundError:
        return {
            "provider": provider,
            "file": str(path),
            "session_id": session_id,
            "project": infer_project_from_path(provider, path),
            "timestamp": timestamp,
            "user_messages": user_messages,
            "assistant_messages": assistant_messages,
            "function_calls": function_calls,
            "task_complete": task_complete,
            "read_error": "missing_transcript",
        }

    with handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            if provider == "codex":
                if entry.get("type") == "session_meta":
                    payload = entry.get("payload", {})
                    project = payload.get("cwd") or project
                    timestamp = parse_timestamp(entry.get("timestamp"), timestamp)
                    payload_session_id = payload.get("id") or payload.get("session_id")
                    if isinstance(payload_session_id, str) and payload_session_id.strip():
                        session_id = payload_session_id.strip()

                text = extract_codex_user_text(entry)
                if text:
                    cleaned = normalize_user_message(text)
                    if cleaned and cleaned not in seen_user:
                        seen_user.add(cleaned)
                        user_messages.append(cleaned)

                text = extract_codex_assistant_text(entry)
                if text and text not in seen_assistant:
                    seen_assistant.add(text)
                    assistant_messages.append(text)

                call = extract_codex_function_call(entry)
                if call:
                    function_calls.append(call)

                if entry.get("type") == "event_msg" and entry.get("payload", {}).get("type") == "task_complete":
                    task_complete = True

            elif provider == "claude":
                text = extract_claude_user_text(entry)
                if text:
                    cleaned = normalize_user_message(text)
                    if cleaned and cleaned not in seen_user:
                        seen_user.add(cleaned)
                        user_messages.append(cleaned)

                for text in extract_claude_assistant_text(entry):
                    if text and text not in seen_assistant:
                        seen_assistant.add(text)
                        assistant_messages.append(text)

                function_calls.extend(extract_claude_tool_uses(entry))

            elif provider == "antigravity":
                if not saw_antigravity_ts and entry.get("created_at"):
                    timestamp = parse_timestamp(entry.get("created_at"), timestamp)
                    saw_antigravity_ts = True

                user_text = extract_antigravity_user_text(entry)
                if user_text:
                    last_antigravity_planner_complete = False
                    cleaned = normalize_user_message(user_text)
                    if cleaned and cleaned not in seen_user:
                        seen_user.add(cleaned)
                        user_messages.append(cleaned)

                assistant_text = extract_antigravity_assistant_text(entry)
                if assistant_text and assistant_text not in seen_assistant:
                    seen_assistant.add(assistant_text)
                    assistant_messages.append(assistant_text)

                calls = extract_antigravity_tool_calls(entry)
                function_calls.extend(calls)

                if entry.get("type") == "PLANNER_RESPONSE":
                    last_antigravity_planner_complete = bool(assistant_text and not calls)

            else:
                text = extract_grok_text(entry, "user")
                if text:
                    cleaned = normalize_user_message(text)
                    if cleaned and cleaned not in seen_user:
                        seen_user.add(cleaned)
                        user_messages.append(cleaned)

                text = extract_grok_text(entry, "assistant")
                if text and text not in seen_assistant:
                    seen_assistant.add(text)
                    assistant_messages.append(text)

                function_calls.extend(extract_grok_tool_uses(entry))

    if provider == "antigravity":
        if last_antigravity_planner_complete is not None:
            task_complete = last_antigravity_planner_complete
        if not project:
            project = _infer_antigravity_project(function_calls, user_messages)

    return {
        "provider": provider,
        "file": str(path),
        "session_id": session_id,
        "project": project or infer_project_from_path(provider, path),
        "timestamp": timestamp,
        "user_messages": user_messages,
        "assistant_messages": assistant_messages,
        "function_calls": function_calls,
        "task_complete": task_complete,
        "read_error": None,
    }


def parse_normalized_session(
    session: dict[str, Any],
    skill: str,
    extra_validation_patterns: list[re.Pattern[str]] | None = None,
) -> dict[str, Any]:
    """Parse normalized transcript data into one skill-invocation summary."""
    validation_commands: list[str] = []
    checkpoint_messages: list[str] = []
    correction_messages: list[str] = []
    risk_gating_messages: list[str] = []
    command_stems: Counter[str] = Counter()
    tool_counts: Counter[str] = Counter()
    touched_paths: list[str] = []
    matched_on: set[str] = set()
    ack_modes: list[str] = []
    seen_ack_modes: set[str] = set()
    seen_paths = set()
    provider = session["provider"]
    user_messages = session["user_messages"]
    assistant_messages = session["assistant_messages"]
    function_calls = session["function_calls"]
    task_complete = session["task_complete"]

    for index, text in enumerate(user_messages):
        if has_user_trigger(text, skill):
            matched_on.add("user_trigger")
        if index > 0 and is_error_signature_correction(text):
            correction_messages.append(truncate(text))
        if is_risk_gating_message(text):
            risk_gating_messages.append(truncate(text))

    for text in assistant_messages:
        if is_assistant_ack(text, skill):
            matched_on.add("assistant_ack")
            mode = extract_assistant_ack_mode(text, skill)
            if mode and mode not in seen_ack_modes:
                seen_ack_modes.add(mode)
                ack_modes.append(mode)
        if is_checkpoint_message(text):
            checkpoint_messages.append(truncate(text))

    for call in function_calls:
        tool_name = normalize_tool_name(call.get("name"))
        if tool_name:
            tool_counts[tool_name] += 1

        command_text = normalize_command_text(call.get("command"))
        if command_text:
            for pattern in [*VALIDATION_PATTERNS, *(extra_validation_patterns or [])]:
                if pattern.search(command_text):
                    validation_commands.append(truncate(command_text))
                    break
            stem = command_stem(command_text)
            if stem:
                command_stems[stem] += 1

        for hit in find_skill_path_hits(call.get("arguments"), skill):
            if hit not in seen_paths:
                seen_paths.add(hit)
                touched_paths.append(hit)
                matched_on.add("skill_path")

    match_score = 0
    if "assistant_ack" in matched_on:
        match_score += 3
    if "skill_path" in matched_on:
        match_score += 2
    if "user_trigger" in matched_on:
        match_score += 1

    result = {
        "provider": provider,
        "file": session["file"],
        "session_id": session["session_id"],
        "project": session["project"],
        "timestamp": session["timestamp"].isoformat(),
        "matched_on": sorted(matched_on),
        "match_score": match_score,
        "read_error": session.get("read_error"),
        "user_request": truncate(user_messages[0], 500) if user_messages else None,
        "assistant_ack": next(
            (truncate(msg, 500) for msg in assistant_messages if is_assistant_ack(msg, skill)),
            None,
        ),
        "ack_mode": ack_modes[0] if ack_modes else None,
        "ack_modes": ack_modes,
        "validation_commands": validation_commands,
        "checkpoint_messages": checkpoint_messages[:5],
        "user_corrections": correction_messages[:5],
        "risk_gating_messages": risk_gating_messages[:5],
        "touched_paths": touched_paths[:10],
        "tool_calls": sum(tool_counts.values()),
        "tool_counts": dict(tool_counts),
        "command_stems": dict(command_stems),
        "task_complete": task_complete,
    }
    for field in ("parent_session_id", "turn_number", "turn_outcome"):
        if field in session:
            result[field] = session[field]
    return result


def parse_session(
    provider: str,
    path: Path,
    mtime: datetime,
    skill: str,
    extra_validation_patterns: list[re.Pattern[str]] | None = None,
) -> dict[str, Any]:
    """Parse a Claude/Codex/Grok transcript into a skill-invocation summary."""
    return parse_normalized_session(
        collect_session_data(provider, path, mtime),
        skill,
        extra_validation_patterns=extra_validation_patterns,
    )


def infer_project_from_path(provider: str, path: Path) -> str:
    """Infer a project label from a transcript path when metadata is absent."""
    if provider == "claude":
        return path.parent.name.replace("-", "/")[1:] if path.parent.name.startswith("-") else path.parent.name
    if provider == "grok":
        return unquote(path.parent.parent.name)
    if provider == "antigravity":
        return "antigravity"
    return "unknown"


def build_tool_count_rows(
    tool_counts: Counter[str],
    provider_tool_counts: dict[str, Counter[str]] | None = None,
) -> list[dict[str, Any]]:
    """Render tool counters as stable JSON rows."""
    provider_tool_counts = provider_tool_counts or {}
    rows = []
    for tool, count in sorted(tool_counts.items(), key=lambda item: (-item[1], item[0])):
        providers = {}
        for provider in sorted(provider_tool_counts):
            provider_count = provider_tool_counts[provider].get(tool, 0)
            if provider_count:
                providers[provider] = provider_count
        row = {
            "tool": tool,
            "count": count,
        }
        if providers:
            row["providers"] = providers
        rows.append(row)
    return rows


def build_opportunities(
    skill: str,
    source: str,
    invocations: list[dict[str, Any]],
    summary: dict[str, Any],
) -> list[dict[str, Any]]:
    """Generate improvement opportunities from shared deterministic family candidates."""
    generated_at = datetime.now(timezone.utc).isoformat()
    fact_bundle = build_skill_fact_bundle(
        skill=skill,
        source=source,
        since="",
        until="",
        generated_at=generated_at,
        sessions_scanned=0,
        invocations=invocations,
        summary=summary,
        tool_counts=[],
    )
    family_candidates = build_family_candidates(fact_bundle, source=source)
    return build_opportunities_from_candidates(family_candidates)


def _detect_trigger_leak(
    session: dict[str, Any],
    parsed_target: dict[str, Any],
    supersedes: list[str],
) -> dict[str, Any] | None:
    """Detect unhandled target triggers or legacy-predecessor trigger leaks."""
    if parsed_target["match_score"] >= 2:
        return None

    target_miss = "user_trigger" in parsed_target["matched_on"]
    leaked_predecessors: list[str] = []
    predecessor_signals: dict[str, list[str]] = {}

    for pred in supersedes:
        signals: set[str] = set()
        for text in session["user_messages"]:
            if has_user_trigger(text, pred):
                signals.add("user_trigger")
                break
        for text in session["assistant_messages"]:
            if is_assistant_ack(text, pred):
                signals.add("assistant_ack")
                break
        for call in session["function_calls"]:
            if find_skill_path_hits(call.get("arguments"), pred):
                signals.add("skill_path")
                break
        if signals:
            leaked_predecessors.append(pred)
            predecessor_signals[pred] = sorted(signals)

    if not target_miss and not leaked_predecessors:
        return None

    return {
        "provider": parsed_target["provider"],
        "file": parsed_target["file"],
        "session_id": parsed_target["session_id"],
        "project": parsed_target["project"],
        "timestamp": parsed_target["timestamp"],
        "leak_kind": "legacy_trigger_leak" if leaked_predecessors else "target_trigger_miss",
        "target_matched_on": parsed_target["matched_on"],
        "leaked_predecessors": sorted(leaked_predecessors),
        "predecessor_signals": predecessor_signals,
        "user_request": parsed_target["user_request"],
    }


def scan_skill_invocations(
    skill: str,
    source: str = "both",
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    validation_patterns: list[str] | None = None,
    supersedes: list[str] | None = None,
) -> dict[str, Any]:
    """Scan Claude/Codex/Grok/Antigravity logs for past invocations and trigger leaks."""
    since = since or parse_date("month")
    until = until or datetime.now(timezone.utc)
    normalized_supersedes = sorted({item for item in (supersedes or []) if item and item != skill})

    invocations: list[dict[str, Any]] = []
    trigger_leaks: list[dict[str, Any]] = []
    sessions_scanned = 0
    providers = Counter()
    stems = Counter()
    tools = Counter()
    provider_tools: dict[str, Counter[str]] = defaultdict(Counter)
    extra_validation_patterns = [re.compile(pattern, re.IGNORECASE) for pattern in (validation_patterns or [])]

    for provider, path, mtime in list_session_files(source, since, until):
        sessions_scanned += 1
        session_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if provider == "grok":
            turn_data = collect_grok_turn_data(path, mtime)
            if turn_data:
                context_active = False
                for turn in turn_data:
                    inherited_context = context_active
                    parsed_turn = parse_normalized_session(
                        turn,
                        skill,
                        extra_validation_patterns=extra_validation_patterns,
                    )
                    if parsed_turn["match_score"] >= 2:
                        context_active = True
                    if inherited_context and "assistant_ack" not in parsed_turn["matched_on"]:
                        parsed_turn["matched_on"] = sorted(
                            set(parsed_turn["matched_on"]) | {"session_skill_context"}
                        )
                    if parsed_turn["match_score"] < 2 and context_active:
                        parsed_turn["matched_on"] = sorted(
                            set(parsed_turn["matched_on"]) | {"session_skill_context"}
                        )
                        parsed_turn["match_score"] = 2
                    session_pairs.append((turn, parsed_turn))
        if not session_pairs:
            raw_session = collect_session_data(provider, path, mtime)
            parsed_single = parse_normalized_session(
                raw_session,
                skill,
                extra_validation_patterns=extra_validation_patterns,
            )
            session_pairs = [(raw_session, parsed_single)]

        for raw_session, parsed in session_pairs:
            parsed_timestamp = parse_timestamp(parsed.get("timestamp"), mtime)
            if provider == "grok" and (parsed_timestamp < since or parsed_timestamp > until):
                continue
            if parsed["match_score"] < 2:
                leak = _detect_trigger_leak(raw_session, parsed, normalized_supersedes)
                if leak is not None:
                    trigger_leaks.append(leak)
                continue
            invocations.append(parsed)
            providers[provider] += 1
            stems.update(parsed["command_stems"])
            tools.update(parsed["tool_counts"])
            provider_tools[provider].update(parsed["tool_counts"])

    invocations.sort(key=lambda item: item["timestamp"], reverse=True)
    invocations = invocations[:limit]
    trigger_leaks.sort(key=lambda item: item["timestamp"], reverse=True)
    providers = Counter(item["provider"] for item in invocations)
    ack_mode_counts = Counter(item["ack_mode"] for item in invocations if item.get("ack_mode"))
    stems = Counter()
    tools = Counter()
    provider_tools = defaultdict(Counter)
    for item in invocations:
        stems.update(item["command_stems"])
        tools.update(item["tool_counts"])
        provider_tools[item["provider"]].update(item["tool_counts"])
    last_invoked_at = invocations[0]["timestamp"] if invocations else None
    total = len(invocations)
    legacy_leaks_total = sum(1 for item in trigger_leaks if item["leak_kind"] == "legacy_trigger_leak")
    target_misses_total = sum(1 for item in trigger_leaks if item["leak_kind"] == "target_trigger_miss")

    def rate(predicate: Any) -> float:
        if total == 0:
            return 0.0
        return round(sum(1 for item in invocations if predicate(item)) / total, 3)

    summary = {
        "providers": {provider: providers[provider] for provider in sorted(providers)},
        "metrics": {
            "ack_rate": rate(
                lambda item: bool({"assistant_ack", "session_skill_context"} & set(item["matched_on"]))
            ),
            "validation_rate": rate(lambda item: bool(item["validation_commands"])),
            "checkpoint_rate": rate(lambda item: bool(item["checkpoint_messages"])),
            "risk_gating_rate": rate(lambda item: bool(item["risk_gating_messages"])),
            "correction_rate": rate(lambda item: bool(item["user_corrections"])),
            "completion_rate": rate(lambda item: item["task_complete"]),
        },
        "ack_modes": {mode: ack_mode_counts[mode] for mode in sorted(ack_mode_counts)},
        "trigger_leaks_found": len(trigger_leaks),
        "legacy_trigger_leaks_found": legacy_leaks_total,
        "target_trigger_misses_found": target_misses_total,
        "top_command_stems": [
            {"stem": stem, "count": count}
            for stem, count in sorted(stems.items(), key=lambda item: (-item[1], item[0]))[:8]
        ],
        "total_tool_calls": sum(tools.values()),
        "unique_tools": len(tools),
        "top_tools": build_tool_count_rows(tools, provider_tools)[:8],
    }
    generated_at = datetime.now(timezone.utc).isoformat()
    tool_count_rows = build_tool_count_rows(tools, provider_tools)
    fact_bundle = build_skill_fact_bundle(
        skill=skill,
        source=source,
        since=since.isoformat(),
        until=until.isoformat(),
        generated_at=generated_at,
        sessions_scanned=sessions_scanned,
        invocations=invocations,
        summary=summary,
        tool_counts=tool_count_rows,
    )
    family_candidates = build_family_candidates(fact_bundle, source=source)
    llm_interpretation_packet = build_llm_interpretation_packet(fact_bundle, family_candidates)

    report = {
        "skill": skill,
        "supersedes": normalized_supersedes,
        "generated_at": generated_at,
        "source": source,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "sessions_scanned": sessions_scanned,
        "invocations_found": total,
        "trigger_leaks_found": len(trigger_leaks),
        "last_invoked_at": last_invoked_at,
        "summary": summary,
        "tool_counts": tool_count_rows,
        "invocations": invocations,
        "trigger_leaks": trigger_leaks[:limit],
        "fact_bundle": fact_bundle,
        "family_candidates": family_candidates,
        "llm_interpretation_packet": llm_interpretation_packet,
    }
    report["opportunities"] = build_opportunities_from_candidates(family_candidates)
    return report


def scan_tool_invocations(
    source: str = "both",
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int | None = None,
    skill: str | None = None,
) -> dict[str, Any]:
    """Count raw tool/function invocations across transcript files."""
    since = since or parse_date("month")
    until = until or datetime.now(timezone.utc)

    sessions_scanned = 0
    sessions_matched = 0
    sessions_with_tool_calls = 0
    providers = Counter()
    tool_counts = Counter()
    provider_tools: dict[str, Counter[str]] = defaultdict(Counter)

    for provider, path, mtime in list_session_files(source, since, until):
        sessions_scanned += 1

        if skill:
            session = parse_session(provider, path, mtime, skill)
            if session["match_score"] < 2:
                continue
            session_tool_counts = Counter(session["tool_counts"])
        else:
            session_data = collect_session_data(provider, path, mtime)
            session_tool_counts = Counter()
            for call in session_data["function_calls"]:
                tool_name = normalize_tool_name(call.get("name"))
                if tool_name:
                    session_tool_counts[tool_name] += 1

        sessions_matched += 1
        providers[provider] += 1

        if session_tool_counts:
            sessions_with_tool_calls += 1
            tool_counts.update(session_tool_counts)
            provider_tools[provider].update(session_tool_counts)

        if limit is not None and sessions_matched >= limit:
            break

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "skill": skill,
        "limit": limit,
        "sessions_scanned": sessions_scanned,
        "sessions_matched": sessions_matched,
        "sessions_with_tool_calls": sessions_with_tool_calls,
        "providers": dict(providers),
        "summary": {
            "total_tool_calls": sum(tool_counts.values()),
            "unique_tools": len(tool_counts),
            "top_tools": build_tool_count_rows(tool_counts, provider_tools)[:12],
        },
        "tool_counts": build_tool_count_rows(tool_counts, provider_tools),
    }


def write_marker(report: dict[str, Any]) -> Path:
    """Write the lightweight last-seen marker for a skill review run."""
    MARKERS_DIR.mkdir(parents=True, exist_ok=True)
    marker_path = MARKERS_DIR / f"{report['skill']}.json"
    marker = {
        "skill": report["skill"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_invoked_at": report.get("last_invoked_at"),
        "reviewed_since": report.get("since"),
        "reviewed_until": report.get("until"),
        "since_source": report.get("since_source"),
        "invocations_found": report.get("invocations_found", 0),
        "providers": report.get("summary", {}).get("providers", {}),
        "history_file": str(REVIEW_HISTORY_FILE),
    }
    marker_path.write_text(json.dumps(marker, indent=2) + "\n")
    return marker_path


def load_history(
    skill: str | None = None,
    skills: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Load persisted skill review history for one skill or a lineage skill set."""
    if not REVIEW_HISTORY_FILE.exists():
        return []

    allowed_skills = set(skills) if skills is not None else None
    if skill and allowed_skills is not None:
        allowed_skills.add(skill)

    records = []
    with open(REVIEW_HISTORY_FILE, "r") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            rec_skill = record.get("skill")
            if allowed_skills is not None:
                if rec_skill not in allowed_skills:
                    continue
            elif skill and rec_skill != skill:
                continue
            records.append(record)
    return records


def aggregate_history_by_week(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate saved review history by ISO week."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        grouped[record.get("week", "unknown")].append(record)

    aggregated: dict[str, dict[str, Any]] = {}
    for week, items in sorted(grouped.items()):
        count = len(items)
        invocations = sum(item.get("invocations", 0) for item in items)
        metrics = {}
        for key in (
            "ack_rate",
            "validation_rate",
            "checkpoint_rate",
            "risk_gating_rate",
            "correction_rate",
            "completion_rate",
        ):
            values = [item.get("metrics", {}).get(key, 0.0) for item in items]
            metrics[key] = round(sum(values) / len(values), 3) if values else 0.0
        aggregated[week] = {
            "reviews": count,
            "invocations": invocations,
            "metrics": metrics,
        }
    return aggregated
