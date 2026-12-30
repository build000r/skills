#!/usr/bin/env python3
"""Unified staged CI gate for build000r/skills.

Provides one golden path across local Make targets, direct CLI, and sbp-queue:
  - Stage 1 (fast commit checks): quarantine validation, syntax checks,
    affected skill quick_validate, and affected small unit tests.
  - Stage 2 (full canonical suite): all Python, Node, and skill validations
    run small-first in timing-balanced parallel shards with isolated per-worker
    TMPDIR and headless browser guards.
  - Dependency-aware regression test selection (--plan / --since) with safe
    full fallback on shared infrastructure or unknown paths, plus --benchmark-commits.
  - Hermetic content-hashed per-unit result cache shared across commits and
    entry points, with integrity/HMAC verification and partial-pass retention.
  - Append-only JSONL run telemetry and --metrics p50/p95 + first-pass yield.
"""
from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import hmac
import importlib.metadata
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Mapping, Sequence

GATE_SCHEMA_VERSION = "skills-ci-gate/v1"
CACHE_SCHEMA_VERSION = "skills-ci-cache/v1"
RUN_LOG_SCHEMA_VERSION = "skills-gate-run/v1"
QUARANTINE_SCHEMA_VERSION = "sbp-quarantine/v1"

DEFAULT_QUARANTINE_REL = "scripts/release/quarantine.json"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "skills-ci" / "results"
DEFAULT_RUN_LOG = Path.home() / ".local" / "state" / "skillbox-pipeline" / "skills-gate-runs.jsonl"

CDP_TEST_REL = "deep-research-prompt/tests/test_launch_chatgpt_cdp.py"
CDP_SHARD_COUNT = 4

# Explicitly cataloged large tests (opt-in only; never executed in default/CI runs).
LARGE_TEST_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "large:deep-research-prompt:live-browser",
        "path": "deep-research-prompt/tests/live/oracle-subagent-local-proof.sh",
        "size": "large",
        "user_journey": (
            "End-to-end live ChatGPT browser submission over CDP using a "
            "logged-in desktop browser profile"
        ),
        "opt_in": "manual-only",
    },
)

# Directories whose Python tests spawn multi-process harnesses, fake CDP
# launchers, or heavy CLI subprocess chains -> labeled "medium".
MEDIUM_PY_DIRS = frozenset(
    {
        "deep-research-prompt",
        "divide-and-conquer",
        "domain-planner",
        "domain-reviewer",
        "mmdx",
    }
)

# Node test files that exercise multi-process flock contention, CLI spawning, or fake CDP servers.
MEDIUM_NODE_STEMS = frozenset(
    {
        "fake-cdp",
        "oracle-capability-probe",
        "oracle-session-heal",
        "oracle-subagent-artifacts",
        "oracle-subagent-cli",
        "oracle-subagent-idempotency",
        "oracle-subagent-queue",
        "oracle-subagent-resume",
        "oracle-subagent-state",
    }
)

# Estimated historical weights (seconds) for LPT (longest-processing-time-first)
# shard scheduling so tail shards start immediately.
UNIT_WEIGHT_HINTS: dict[str, float] = {
    "py:deep-research-prompt:cdp-0": 26.0,
    "py:deep-research-prompt:cdp-1": 26.0,
    "py:deep-research-prompt:cdp-2": 26.0,
    "py:deep-research-prompt:cdp-3": 26.0,
    "node:deep-research-prompt:oracle-subagent-resume": 35.0,
    "node:deep-research-prompt:oracle-subagent-idempotency": 32.0,
    "node:deep-research-prompt:oracle-capability-probe": 22.0,
    "py:domain-planner": 22.0,
    "py:divide-and-conquer": 19.0,
    "node:deep-research-prompt:oracle-subagent-state": 9.0,
    "node:deep-research-prompt:oracle-subagent-queue": 8.0,
    "node:deep-research-prompt:oracle-subagent-artifacts": 6.0,
    "node:deep-research-prompt:oracle-session-heal": 6.0,
    "node:deep-research-prompt:fake-cdp": 5.0,
    "node:deep-research-prompt:oracle-subagent-cli": 16.0,
    "py:skill-issue": 4.0,
}

# Root files that only affect documentation/tracker metadata and never change code behavior.
DOCS_ONLY_EXACT = frozenset(
    {
        "README.md",
        "AGENTS.md",
        "CLAUDE.md",
        "CHANGELOG.md",
        "LICENSE",
        ".gitignore",
        ".gitkeep",
    }
)
DOCS_ONLY_PREFIXES = (".beads/", "_ops/")

# Shared infrastructure files/directories that conservatively select all units.
SHARED_INFRA_EXACT = frozenset(
    {
        "Makefile",
        "pytest.ini",
        "requirements-dev.txt",
        "pyproject.toml",
    }
)
SHARED_INFRA_PREFIXES = ("_shared/", "scripts/", ".github/")

IGNORED_DIR_NAMES = frozenset(
    {
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
    }
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_QUICK_VALIDATE_LOCK = threading.Lock()
_QUICK_VALIDATE_CACHE: dict[Path, Any] = {}


@dataclass(frozen=True)
class UnitSpec:
    id: str
    kind: str  # "quarantine" | "syntax" | "validate" | "pytest" | "pytest_shard" | "node"
    size: str  # "small" | "medium"
    owner_dir: str  # top-level skill/dir name or "_repo"
    targets: tuple[str, ...]
    input_roots: tuple[str, ...]
    shard_index: int | None = None
    shard_total: int | None = None
    weight_hint: float = 1.0


@dataclass(frozen=True)
class SelectionPlan:
    mode: str
    stage: str
    since: str | None
    changed_files: tuple[str, ...]
    all_units: tuple[UnitSpec, ...]
    selected_ids: tuple[str, ...]
    skipped_ids: tuple[str, ...]
    reasons: dict[str, tuple[str, ...]]
    full_fallback_reasons: tuple[str, ...]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_rel(path_str: str) -> str:
    text = path_str.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def _iter_repo_files(repo_root: Path, rel_root: str) -> list[Path]:
    """Return sorted relative file paths under `rel_root`, skipping cache/VCS dirs."""
    target = repo_root / rel_root
    if not target.exists():
        return []
    if target.is_file():
        return [Path(rel_root)]
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIR_NAMES)
        base = Path(dirpath)
        for fname in sorted(filenames):
            if fname.endswith((".pyc", ".pyo")) or fname == ".DS_Store":
                continue
            full = base / fname
            if full.is_symlink():
                # Include symlink target string deterministically rather than escaping tree
                out.append(full.relative_to(repo_root))
            elif full.is_file():
                out.append(full.relative_to(repo_root))
    return sorted(out)


def discover_skill_dirs(repo_root: Path) -> list[str]:
    return sorted(
        p.parent.name
        for p in repo_root.glob("*/SKILL.md")
        if p.is_file() and p.parent.name not in IGNORED_DIR_NAMES
    )


def collect_cdp_test_nodeids(repo_root: Path) -> list[str]:
    """Statically collect deterministic pytest nodeids for test_launch_chatgpt_cdp.py."""
    path = repo_root / CDP_TEST_REL
    if not path.is_file():
        return []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodeids: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            nodeids.append(f"{CDP_TEST_REL}::{node.name}")
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name.startswith("test_"):
                    nodeids.append(f"{CDP_TEST_REL}::{node.name}::{item.name}")
    return sorted(nodeids)


def partition_nodeids(nodeids: Sequence[str], shard_count: int) -> list[tuple[str, ...]]:
    """Deterministic exact-once round-robin shard partition."""
    if shard_count <= 0:
        raise ValueError("shard_count must be >= 1")
    buckets: list[list[str]] = [[] for _ in range(shard_count)]
    for idx, nid in enumerate(sorted(nodeids)):
        buckets[idx % shard_count].append(nid)
    return [tuple(b) for b in buckets if b]


def discover_units(repo_root: Path) -> list[UnitSpec]:
    """Discover all canonical test/validation units in deterministic order."""
    skills = discover_skill_dirs(repo_root)
    units: list[UnitSpec] = [
        UnitSpec(
            id="meta:quarantine",
            kind="quarantine",
            size="small",
            owner_dir="_repo",
            targets=(DEFAULT_QUARANTINE_REL,),
            input_roots=(DEFAULT_QUARANTINE_REL,),
            weight_hint=0.1,
        ),
        UnitSpec(
            id="meta:syntax",
            kind="syntax",
            size="small",
            owner_dir="_repo",
            targets=(".",),
            input_roots=("scripts", "_shared"),
            weight_hint=0.8,
        ),
    ]

    for skill in skills:
        units.append(
            UnitSpec(
                id=f"validate:{skill}",
                kind="validate",
                size="small",
                owner_dir=skill,
                targets=(skill,),
                input_roots=(skill, "skill-issue/scripts"),
                weight_hint=0.05,
            )
        )

    py_by_top: dict[str, list[str]] = {}
    node_files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIR_NAMES)
        base = Path(dirpath)
        for fname in sorted(filenames):
            rel = (base / fname).relative_to(repo_root).as_posix()
            top = rel.split("/", 1)[0]
            if fname.startswith("test_") and fname.endswith(".py"):
                py_by_top.setdefault(top, []).append(rel)
            elif fname.endswith(".test.mjs"):
                node_files.append(rel)

    for top in sorted(py_by_top):
        files = sorted(py_by_top[top])
        non_cdp = [f for f in files if f != CDP_TEST_REL]
        if non_cdp:
            size = "medium" if top in MEDIUM_PY_DIRS else "small"
            uid = f"py:{top}"
            units.append(
                UnitSpec(
                    id=uid,
                    kind="pytest",
                    size=size,
                    owner_dir=top,
                    targets=tuple(non_cdp),
                    input_roots=(top,),
                    weight_hint=UNIT_WEIGHT_HINTS.get(uid, 2.0 if size == "medium" else 0.6),
                )
            )
        if CDP_TEST_REL in files:
            nodeids = collect_cdp_test_nodeids(repo_root)
            shards = partition_nodeids(nodeids, CDP_SHARD_COUNT)
            for idx, shard_targets in enumerate(shards):
                uid = f"py:{top}:cdp-{idx}"
                units.append(
                    UnitSpec(
                        id=uid,
                        kind="pytest_shard",
                        size="medium",
                        owner_dir=top,
                        targets=shard_targets,
                        input_roots=(top,),
                        shard_index=idx,
                        shard_total=len(shards),
                        weight_hint=UNIT_WEIGHT_HINTS.get(uid, 25.0),
                    )
                )

    for rel in sorted(node_files):
        top = rel.split("/", 1)[0]
        stem = Path(rel).name.removesuffix(".test.mjs")
        uid = f"node:{top}:{stem}"
        size = "medium" if stem in MEDIUM_NODE_STEMS else "small"
        units.append(
            UnitSpec(
                id=uid,
                kind="node",
                size=size,
                owner_dir=top,
                targets=(rel,),
                input_roots=(top,),
                weight_hint=UNIT_WEIGHT_HINTS.get(uid, 8.0 if size == "medium" else 0.8),
            )
        )

    return units


# ---------------------------------------------------------------------------
# Fail-closed quarantine validation (sbp-quarantine/v1)
# ---------------------------------------------------------------------------

def validate_quarantine_file(
    repo_root: Path,
    rel_path: str = DEFAULT_QUARANTINE_REL,
    *,
    expected_repo: str = "skills",
    today_utc: date | None = None,
) -> dict[str, Any]:
    target = (repo_root / rel_path).resolve()
    try:
        target.relative_to(repo_root.resolve())
    except ValueError as exc:
        raise ValueError(f"quarantine path escapes repo root: {rel_path}") from exc
    if not target.is_file():
        raise ValueError(f"quarantine file missing: {rel_path}")
    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("quarantine root must be a JSON object")
    if raw.get("schema_version") != QUARANTINE_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported quarantine schema_version {raw.get('schema_version')!r}; "
            f"expected {QUARANTINE_SCHEMA_VERSION!r}"
        )
    if raw.get("repo") != expected_repo:
        raise ValueError(
            f"quarantine repo mismatch: expected {expected_repo!r}, got {raw.get('repo')!r}"
        )
    entries = raw.get("entries")
    if not isinstance(entries, list):
        raise ValueError("quarantine entries must be a list")

    today = today_utc or datetime.now(timezone.utc).date()
    required = ("test_id", "owner", "reason", "tracking_id", "added_at", "expires_at")
    expired: list[str] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"entries[{idx}] must be an object")
        for field in required:
            val = entry.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"entries[{idx}].{field} must be a non-empty string")
        added_raw = entry["added_at"].strip()
        expires_raw = entry["expires_at"].strip()
        if not ISO_DATE_RE.match(added_raw) or not ISO_DATE_RE.match(expires_raw):
            raise ValueError(f"entries[{idx}] dates must be YYYY-MM-DD")
        added_dt = date.fromisoformat(added_raw)
        expires_dt = date.fromisoformat(expires_raw)
        if expires_dt < added_dt:
            raise ValueError(f"entries[{idx}] expires_at precedes added_at")
        if expires_dt < today:
            expired.append(
                f"{entry['test_id'].strip()} (expired {expires_raw}, owner={entry['owner'].strip()})"
            )
    if expired:
        raise ValueError(f"expired quarantine entries: {', '.join(expired)}")
    return {
        "schema_version": QUARANTINE_SCHEMA_VERSION,
        "repo": expected_repo,
        "active_count": len(entries),
        "expired_count": 0,
    }


# ---------------------------------------------------------------------------
# Dependency-aware regression test selection
# ---------------------------------------------------------------------------

def git_changed_files(repo_root: Path, since: str, *, include_untracked: bool = True) -> list[str]:
    """Return all changed paths vs `since`, capturing adds, deletes, renames (both sides), and mode changes."""
    paths: set[str] = set()
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--raw", "--find-renames", "-z", since],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"git diff --raw {since} failed (rc={proc.returncode}): "
            f"{proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    tokens = proc.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    idx = 0
    while idx < len(tokens):
        header = tokens[idx]
        idx += 1
        if not header:
            continue
        # Format: :<oldmode> <newmode> <oldsha> <newsha> <status>
        status = header.split()[-1] if header.startswith(":") else ""
        if status.startswith(("R", "C")):
            if idx + 1 < len(tokens):
                paths.add(_normalize_rel(tokens[idx]))
                paths.add(_normalize_rel(tokens[idx + 1]))
                idx += 2
        else:
            if idx < len(tokens):
                paths.add(_normalize_rel(tokens[idx]))
                idx += 1

    if include_untracked:
        untracked = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard", "-z"],
            capture_output=True,
            check=False,
        )
        if untracked.returncode == 0:
            for item in untracked.stdout.decode("utf-8", errors="surrogateescape").split("\0"):
                if item:
                    paths.add(_normalize_rel(item))
    return sorted(p for p in paths if p)


def git_commit_changed_files(repo_root: Path, commit_sha: str) -> list[str]:
    """Return changed paths for a single historical commit (parent..commit)."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root),
            "diff-tree",
            "--no-commit-id",
            "--raw",
            "-r",
            "--root",
            "--find-renames",
            "-z",
            commit_sha,
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    tokens = proc.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    paths: set[str] = set()
    idx = 0
    while idx < len(tokens):
        header = tokens[idx]
        idx += 1
        if not header or not header.startswith(":"):
            continue
        status = header.split()[-1]
        if status.startswith(("R", "C")):
            if idx + 1 < len(tokens):
                paths.add(_normalize_rel(tokens[idx]))
                paths.add(_normalize_rel(tokens[idx + 1]))
                idx += 2
        else:
            if idx < len(tokens):
                paths.add(_normalize_rel(tokens[idx]))
                idx += 1
    return sorted(p for p in paths if p)


def _is_docs_only_path(rel: str) -> bool:
    if rel in DOCS_ONLY_EXACT:
        return True
    if any(rel.startswith(prefix) for prefix in DOCS_ONLY_PREFIXES):
        return True
    return False


def _is_shared_infra_path(rel: str) -> bool:
    if rel in SHARED_INFRA_EXACT:
        return True
    return any(rel.startswith(prefix) for prefix in SHARED_INFRA_PREFIXES)


def select_units(
    repo_root: Path,
    all_units: Sequence[UnitSpec],
    *,
    stage: str,
    changed_files: Sequence[str] | None,
    since: str | None = None,
    full: bool = False,
) -> SelectionPlan:
    """Compute a deterministic, explainable selection plan."""
    known_skills = set(discover_skill_dirs(repo_root))
    known_owners = known_skills | {u.owner_dir for u in all_units if u.owner_dir != "_repo"}
    reasons: dict[str, list[str]] = {}
    full_fallback: list[str] = []

    def mark(uid: str, reason: str) -> None:
        bucket = reasons.setdefault(uid, [])
        if reason not in bucket:
            bucket.append(reason)

    eligible_units = [
        u for u in all_units if (stage != "stage1" or u.size == "small")
    ]
    eligible_ids = {u.id for u in eligible_units}

    if full or changed_files is None:
        mode = "full"
        for u in eligible_units:
            mark(u.id, f"stage={stage}:full_selection")
        selected = tuple(u.id for u in eligible_units)
        skipped = tuple(u.id for u in all_units if u.id not in eligible_ids)
        return SelectionPlan(
            mode=mode,
            stage=stage,
            since=since,
            changed_files=tuple(changed_files or ()),
            all_units=tuple(all_units),
            selected_ids=selected,
            skipped_ids=skipped,
            reasons={k: tuple(v) for k, v in reasons.items()},
            full_fallback_reasons=(),
        )

    normalized = tuple(sorted({_normalize_rel(p) for p in changed_files if _normalize_rel(p)}))
    mark("meta:quarantine", "always_validate_quarantine")

    if not normalized:
        mode = "affected-empty"
        selected = tuple(u.id for u in eligible_units if u.id in reasons)
        skipped = tuple(u.id for u in all_units if u.id not in set(selected))
        return SelectionPlan(
            mode=mode,
            stage=stage,
            since=since,
            changed_files=normalized,
            all_units=tuple(all_units),
            selected_ids=selected,
            skipped_ids=skipped,
            reasons={k: tuple(v) for k, v in reasons.items()},
            full_fallback_reasons=(),
        )

    touched_skills: set[str] = set()
    touched_code = False

    for rel in normalized:
        if rel == DEFAULT_QUARANTINE_REL:
            mark("meta:quarantine", f"changed:{rel}")
            continue
        if _is_docs_only_path(rel):
            mark("meta:quarantine", f"docs_or_tracker_only:{rel}")
            continue
        if _is_shared_infra_path(rel):
            full_fallback.append(f"shared_infra:{rel}")
            continue
        top = rel.split("/", 1)[0]
        if top in known_owners:
            touched_skills.add(top)
            if rel.endswith((".py", ".mjs", ".js")):
                touched_code = True
            if top == "skill-issue":
                # skill-issue/scripts/quick_validate.py validates every skill.
                for u in eligible_units:
                    if u.kind == "validate":
                        mark(u.id, f"validator_changed:{rel}")
        else:
            full_fallback.append(f"unknown_path_fallback:{rel}")

    if full_fallback:
        mode = "affected-fallback-full"
        for u in eligible_units:
            for fb in full_fallback:
                mark(u.id, fb)
    else:
        mode = "affected"
        if touched_code:
            mark("meta:syntax", "code_files_changed")
        for u in eligible_units:
            if u.owner_dir in touched_skills:
                mark(u.id, f"owner_touched:{u.owner_dir}")

    selected_set = {uid for uid in reasons if uid in eligible_ids}
    selected = tuple(u.id for u in all_units if u.id in selected_set)
    skipped = tuple(u.id for u in all_units if u.id not in selected_set)
    return SelectionPlan(
        mode=mode,
        stage=stage,
        since=since,
        changed_files=normalized,
        all_units=tuple(all_units),
        selected_ids=selected,
        skipped_ids=skipped,
        reasons={k: tuple(v) for k, v in reasons.items() if k in selected_set},
        full_fallback_reasons=tuple(full_fallback),
    )


# ---------------------------------------------------------------------------
# Hermetic content-hashed result cache
# ---------------------------------------------------------------------------

def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "missing"


def compute_runtime_fingerprint() -> dict[str, str]:
    node_ver = "missing"
    node_bin = shutil.which("node")
    if node_bin:
        p = subprocess.run([node_bin, "--version"], capture_output=True, text=True, check=False)
        if p.returncode == 0:
            raw = p.stdout.strip().lstrip("v")
            node_ver = raw.split(".", 1)[0]
    return {
        "os": platform.system(),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "pytest": _pkg_version("pytest"),
        "pyyaml": _pkg_version("PyYAML"),
        "node_major": node_ver,
    }


def _hash_paths(repo_root: Path, rel_roots: Sequence[str], *, hash_cache: dict[str, str]) -> str:
    h = hashlib.sha256()
    for root_rel in sorted(set(rel_roots)):
        cached = hash_cache.get(root_rel)
        if cached is None:
            sub = hashlib.sha256()
            for rel_file in _iter_repo_files(repo_root, root_rel):
                full = repo_root / rel_file
                sub.update(rel_file.as_posix().encode("utf-8"))
                sub.update(b"\0")
                if full.is_symlink():
                    sub.update(b"L:")
                    sub.update(os.readlink(full).encode("utf-8", errors="surrogateescape"))
                else:
                    st = full.stat()
                    mode_bits = st.st_mode & 0o777
                    sub.update(f"F:{mode_bits:04o}:".encode("ascii"))
                    with full.open("rb") as fh:
                        while True:
                            chunk = fh.read(65536)
                            if not chunk:
                                break
                            sub.update(chunk)
                sub.update(b"\0")
            cached = sub.hexdigest()
            hash_cache[root_rel] = cached
        h.update(f"{root_rel}={cached}\n".encode("utf-8"))
    return h.hexdigest()


def compute_unit_input_digest(
    repo_root: Path,
    unit: UnitSpec,
    runtime_fp: Mapping[str, str],
    *,
    hash_cache: dict[str, str],
) -> str:
    """Compute hermetic input digest for `unit` (independent of commit SHA & checkout path)."""
    closure = set(unit.input_roots)
    closure.update(
        {
            "scripts/ci_gate.py",
            "pytest.ini",
            "requirements-dev.txt",
            DEFAULT_QUARANTINE_REL,
            "_shared",
        }
    )
    if unit.kind == "syntax":
        # Syntax unit depends on all python/mjs files across skills too.
        for skill in discover_skill_dirs(repo_root):
            closure.add(skill)
    tree_digest = _hash_paths(repo_root, sorted(closure), hash_cache=hash_cache)
    payload = {
        "schema": CACHE_SCHEMA_VERSION,
        "unit_id": unit.id,
        "kind": unit.kind,
        "size": unit.size,
        "targets": list(unit.targets),
        "shard_index": unit.shard_index,
        "shard_total": unit.shard_total,
        "runtime": dict(sorted(runtime_fp.items())),
        "tree_digest": tree_digest,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _cache_entry_path(cache_dir: Path, unit_id: str, input_digest: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", unit_id)
    return cache_dir / f"{safe_id}.{input_digest[:24]}.json"


def _sign_cache_payload(payload: Mapping[str, Any], hmac_key: bytes | None) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hmac_key:
        return "hmac-sha256:" + hmac.new(hmac_key, canonical, hashlib.sha256).hexdigest()
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def read_valid_cache_entry(
    cache_dir: Path,
    unit: UnitSpec,
    input_digest: str,
    *,
    hmac_key: bytes | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Read and strictly validate a cache receipt; returns (entry, reject_reason)."""
    path = _cache_entry_path(cache_dir, unit.id, input_digest)
    if not path.is_file():
        return None, None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "corrupt_json"
    if not isinstance(raw, dict):
        return None, "invalid_root"
    sig = raw.get("integrity")
    if not isinstance(sig, str) or not sig:
        return None, "missing_integrity"
    payload = {k: v for k, v in raw.items() if k != "integrity"}
    expected_sig = _sign_cache_payload(payload, hmac_key)
    if not hmac.compare_digest(sig, expected_sig):
        return None, "integrity_mismatch"
    if payload.get("schema") != CACHE_SCHEMA_VERSION:
        return None, "schema_mismatch"
    if payload.get("unit_id") != unit.id or payload.get("input_digest") != input_digest:
        return None, "identity_mismatch"
    if payload.get("status") != "passed":
        return None, "non_passing_status"
    return payload, None


def write_cache_entry(
    cache_dir: Path,
    unit: UnitSpec,
    input_digest: str,
    *,
    duration_seconds: float,
    runtime_fp: Mapping[str, str],
    hmac_key: bytes | None = None,
) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema": CACHE_SCHEMA_VERSION,
        "unit_id": unit.id,
        "size": unit.size,
        "input_digest": input_digest,
        "status": "passed",
        "duration_seconds": round(float(duration_seconds), 4),
        "runtime": dict(sorted(runtime_fp.items())),
        "recorded_at": _utc_now_iso(),
    }
    record = dict(payload)
    record["integrity"] = _sign_cache_payload(payload, hmac_key)
    dest = _cache_entry_path(cache_dir, unit.id, input_digest)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(cache_dir))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
            fh.flush()
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return dest


# ---------------------------------------------------------------------------
# Unit execution (isolated TMPDIR + headless guard)
# ---------------------------------------------------------------------------

def _load_quick_validate_module(repo_root: Path) -> Any:
    qv_path = (repo_root / "skill-issue" / "scripts" / "quick_validate.py").resolve()
    with _QUICK_VALIDATE_LOCK:
        cached = _QUICK_VALIDATE_CACHE.get(qv_path)
        if cached is not None:
            return cached
        scripts_dir = str(qv_path.parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        spec = importlib.util.spec_from_file_location("skills_ci_quick_validate", qv_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"unable to load quick_validate.py from {qv_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _QUICK_VALIDATE_CACHE[qv_path] = mod
        return mod


def _worker_env(tmpdir: Path, *, size: str, env_tmpdir: str | None = None) -> dict[str, str]:
    env = os.environ.copy()
    if env_tmpdir is not None:
        env["TMPDIR"] = env_tmpdir
        env["TEMP"] = env_tmpdir
        env["TMP"] = env_tmpdir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["NO_COLOR"] = "1"
    # Headless execution guard: prevent accidental desktop window / browser launches.
    env["DISPLAY"] = ""
    env["WAYLAND_DISPLAY"] = ""
    env["BROWSER"] = "/usr/bin/false"
    env["SKILLS_HEADLESS_GUARD"] = "1"
    if size == "small":
        env["SKILLS_SMALL_TEST_GUARD"] = "1"
    return env


def execute_unit(repo_root: Path, unit: UnitSpec, *, python_exe: str) -> dict[str, Any]:
    t0 = time.monotonic()
    if unit.kind == "quarantine":
        try:
            summary = validate_quarantine_file(repo_root, unit.targets[0])
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "passed",
                "duration_seconds": round(time.monotonic() - t0, 4),
                "detail": f"active={summary['active_count']} expired=0",
            }
        except Exception as exc:
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "failed",
                "duration_seconds": round(time.monotonic() - t0, 4),
                "error": str(exc),
            }

    if unit.kind == "syntax":
        errors: list[str] = []
        py_count = 0
        mjs_files: list[str] = []
        for dirpath, dirnames, filenames in os.walk(repo_root):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIR_NAMES)
            base = Path(dirpath)
            for fname in sorted(filenames):
                full = base / fname
                if fname.endswith(".py"):
                    py_count += 1
                    try:
                        py_compile.compile(str(full), doraise=True)
                    except py_compile.PyCompileError as exc:
                        errors.append(str(exc))
                elif fname.endswith(".mjs"):
                    mjs_files.append(str(full))
        node_bin = shutil.which("node")
        if node_bin and mjs_files:
            def _check_mjs(path: str) -> str | None:
                p = subprocess.run([node_bin, "--check", path], capture_output=True, text=True, check=False)
                if p.returncode != 0:
                    return f"{path}: {(p.stderr or p.stdout).strip()[:300]}"
                return None

            with ThreadPoolExecutor(max_workers=min(8, len(mjs_files))) as check_pool:
                for err in check_pool.map(_check_mjs, mjs_files):
                    if err:
                        errors.append(err)
        dt = round(time.monotonic() - t0, 4)
        if errors:
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "failed",
                "duration_seconds": dt,
                "error": "\n".join(errors[:10]),
            }
        return {
            "unit_id": unit.id,
            "size": unit.size,
            "status": "passed",
            "duration_seconds": dt,
            "detail": f"py={py_count} mjs={len(mjs_files)}",
        }

    if unit.kind == "validate":
        skill = unit.targets[0]
        try:
            mod = _load_quick_validate_module(repo_root)
            valid, message = mod.validate_skill(repo_root / skill)
            dt = round(time.monotonic() - t0, 4)
            if not valid:
                return {
                    "unit_id": unit.id,
                    "size": unit.size,
                    "status": "failed",
                    "duration_seconds": dt,
                    "error": f"{skill}: {message}",
                }
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "passed",
                "duration_seconds": dt,
                "detail": str(message),
            }
        except Exception as exc:
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "failed",
                "duration_seconds": round(time.monotonic() - t0, 4),
                "error": f"{skill}: {exc}",
            }

    default_tmp = Path(tempfile.gettempdir()).resolve()
    has_overlay_ancestor = any(
        (parent / "skillbox-config" / "clients").is_dir()
        for parent in (default_tmp, *default_tmp.parents)
    )
    if has_overlay_ancestor and os.path.isdir("/tmp") and os.access("/tmp", os.W_OK):
        base_tmp: str | None = "/tmp"
        env_tmpdir: str | None = "/tmp"
    else:
        base_tmp = None
        env_tmpdir = None
    with tempfile.TemporaryDirectory(prefix="skills-ci-worker-", dir=base_tmp) as tmp_str:
        tmpdir = Path(tmp_str).resolve()
        # Pytest units get private --basetemp and cache_dir while keeping system
        # TMPDIR at the real temp root (required by scratch-root boundary tests).
        # Node units get per-worker isolated TMPDIR.
        node_tmpdir = str(tmpdir) if unit.kind == "node" else env_tmpdir
        env = _worker_env(tmpdir, size=unit.size, env_tmpdir=node_tmpdir)
        if unit.kind in ("pytest", "pytest_shard"):
            cmd = [
                python_exe,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                f"--basetemp={tmpdir / 'basetemp'}",
                "-o",
                f"cache_dir={tmpdir / 'pytest_cache'}",
                *unit.targets,
            ]
        elif unit.kind == "node":
            node_bin = shutil.which("node")
            if not node_bin:
                return {
                    "unit_id": unit.id,
                    "size": unit.size,
                    "status": "failed",
                    "duration_seconds": round(time.monotonic() - t0, 4),
                    "error": "node binary not found on PATH",
                }
            cmd = [node_bin, "--test", "--test-concurrency=1", *unit.targets]
        else:
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "failed",
                "duration_seconds": round(time.monotonic() - t0, 4),
                "error": f"unsupported unit kind: {unit.kind}",
            }

        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        dt = round(time.monotonic() - t0, 4)
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode != 0:
            tail = "\n".join(combined.splitlines()[-25:])
            return {
                "unit_id": unit.id,
                "size": unit.size,
                "status": "failed",
                "duration_seconds": dt,
                "returncode": proc.returncode,
                "error": tail,
            }
        last_line = combined.splitlines()[-1] if combined else "ok"
        return {
            "unit_id": unit.id,
            "size": unit.size,
            "status": "passed",
            "duration_seconds": dt,
            "detail": last_line[:160],
        }


# ---------------------------------------------------------------------------
# Telemetry & DORA metrics
# ---------------------------------------------------------------------------

def _percentile(values: Sequence[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 3)
    frac = rank - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 3)


def append_run_log(log_path: Path, record: Mapping[str, Any]) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError:
        # Never fail a passing test gate due to an unwritable local telemetry directory.
        pass


def compute_metrics(log_path: Path) -> dict[str, Any]:
    if not log_path.is_file():
        return {
            "schema": RUN_LOG_SCHEMA_VERSION,
            "log_path": str(log_path),
            "total_runs": 0,
            "passed_runs": 0,
            "failed_runs": 0,
            "first_pass_yield": None,
            "stages": {},
        }
    rows: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("schema") == RUN_LOG_SCHEMA_VERSION:
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    total = len(rows)
    passed = sum(1 for r in rows if r.get("ok") is True)
    failed = total - passed
    by_stage: dict[str, list[float]] = {}
    for r in rows:
        st = str(r.get("stage", "unknown"))
        dur = r.get("wall_seconds")
        if isinstance(dur, (int, float)):
            by_stage.setdefault(st, []).append(float(dur))
    stages_summary = {
        st: {
            "count": len(durs),
            "median_seconds": _percentile(durs, 50.0),
            "p95_seconds": _percentile(durs, 95.0),
        }
        for st, durs in sorted(by_stage.items())
    }
    return {
        "schema": RUN_LOG_SCHEMA_VERSION,
        "log_path": str(log_path),
        "total_runs": total,
        "passed_runs": passed,
        "failed_runs": failed,
        "first_pass_yield": round(passed / total, 4) if total else None,
        "stages": stages_summary,
    }


def benchmark_recent_commits(repo_root: Path, count: int, *, stage: str) -> dict[str, Any]:
    """Measure RTS selection ratio across the last `count` real commits in git history."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-list", "--no-merges", f"-n{count}", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    commits = [c.strip() for c in proc.stdout.splitlines() if c.strip()]
    all_units = discover_units(repo_root)
    eligible_total = sum(1 for u in all_units if (stage != "stage1" or u.size == "small"))
    rows: list[dict[str, Any]] = []
    ratios: list[float] = []
    for sha in commits:
        subj = subprocess.run(
            ["git", "-C", str(repo_root), "show", "-s", "--format=%s", sha],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        changed = git_commit_changed_files(repo_root, sha)
        plan = select_units(repo_root, all_units, stage=stage, changed_files=changed)
        ratio = len(plan.selected_ids) / eligible_total if eligible_total else 0.0
        ratios.append(ratio)
        rows.append(
            {
                "sha": sha[:8],
                "subject": subj[:72],
                "changed_files": len(changed),
                "mode": plan.mode,
                "selected": len(plan.selected_ids),
                "total": eligible_total,
                "ratio": round(ratio, 4),
            }
        )
    return {
        "schema": GATE_SCHEMA_VERSION,
        "stage": stage,
        "commits_measured": len(rows),
        "eligible_units_total": eligible_total,
        "median_selection_ratio": _percentile(ratios, 50.0),
        "mean_selection_ratio": round(sum(ratios) / len(ratios), 4) if ratios else None,
        "full_fallback_count": sum(1 for r in rows if r["mode"] == "affected-fallback-full"),
        "commits": rows,
    }


# ---------------------------------------------------------------------------
# Orchestration & CLI
# ---------------------------------------------------------------------------

def run_gate(
    repo_root: Path,
    *,
    stage: str = "stage2",
    since: str | None = None,
    changed_files: Sequence[str] | None = None,
    full: bool = False,
    workers: int = 4,
    cache_dir: Path | None = DEFAULT_CACHE_DIR,
    fresh: bool = False,
    write_cache: bool = True,
    plan_only: bool = False,
    python_exe: str = sys.executable,
    run_log_path: Path | None = DEFAULT_RUN_LOG,
    hmac_key: bytes | None = None,
) -> dict[str, Any]:
    wall_t0 = time.monotonic()
    all_units = discover_units(repo_root)
    unit_map = {u.id: u for u in all_units}

    effective_changed: Sequence[str] | None = changed_files
    if not full and effective_changed is None and since:
        effective_changed = git_changed_files(repo_root, since)

    plan = select_units(
        repo_root,
        all_units,
        stage=stage,
        changed_files=effective_changed,
        since=since,
        full=full or (effective_changed is None),
    )

    runtime_fp = compute_runtime_fingerprint()
    hash_cache: dict[str, str] = {}
    selected_units = [unit_map[uid] for uid in plan.selected_ids]
    digests = {
        u.id: compute_unit_input_digest(repo_root, u, runtime_fp, hash_cache=hash_cache)
        for u in selected_units
    }

    cache_hits: dict[str, dict[str, Any]] = {}
    cache_rejections: dict[str, str] = {}
    to_execute: list[UnitSpec] = []

    for u in selected_units:
        if cache_dir is not None and not fresh:
            entry, reject_reason = read_valid_cache_entry(
                cache_dir, u, digests[u.id], hmac_key=hmac_key
            )
            if entry is not None:
                cache_hits[u.id] = entry
                continue
            if reject_reason is not None:
                cache_rejections[u.id] = reject_reason
        to_execute.append(u)

    eligible_total = sum(1 for u in all_units if (stage != "stage1" or u.size == "small"))
    selection_ratio = round(len(selected_units) / eligible_total, 4) if eligible_total else 0.0

    if plan_only:
        return {
            "schema": GATE_SCHEMA_VERSION,
            "ok": True,
            "plan_only": True,
            "stage": stage,
            "mode": plan.mode,
            "since": since,
            "changed_files": list(plan.changed_files),
            "total_units": len(all_units),
            "eligible_units": eligible_total,
            "selected_count": len(selected_units),
            "skipped_count": len(plan.skipped_ids),
            "selection_ratio": selection_ratio,
            "predicted_cache_hits": len(cache_hits),
            "predicted_executions": len(to_execute),
            "cache_rejections": cache_rejections,
            "full_fallback_reasons": list(plan.full_fallback_reasons),
            "large_tests_catalog": list(LARGE_TEST_CATALOG),
            "selected_units": [
                {
                    "id": u.id,
                    "size": u.size,
                    "action": "REUSE" if u.id in cache_hits else "RUN",
                    "reasons": list(plan.reasons.get(u.id, ())),
                }
                for u in selected_units
            ],
        }

    # Run meta:quarantine first (fail-closed, <10ms), then schedule remaining
    # units: small-first in stage1, unified LPT (longest-first) in stage2 so
    # long medium shards start at t=0 rather than waiting behind a barrier.
    quarantine_exec = [u for u in to_execute if u.id == "meta:quarantine"]
    rest_exec = [u for u in to_execute if u.id != "meta:quarantine"]
    if stage == "stage1":
        ordered_batches = [
            quarantine_exec,
            sorted(rest_exec, key=lambda u: (-u.weight_hint, u.id)),
        ]
    else:
        ordered_batches = [
            quarantine_exec,
            sorted(rest_exec, key=lambda u: (-u.weight_hint, u.size != "small", u.id)),
        ]

    results: dict[str, dict[str, Any]] = {}
    for uid, entry in cache_hits.items():
        results[uid] = {
            "unit_id": uid,
            "size": unit_map[uid].size,
            "status": "cached",
            "duration_seconds": 0.0,
            "cached_duration_seconds": entry.get("duration_seconds", 0.0),
        }

    def run_batch(batch: list[UnitSpec]) -> None:
        if not batch:
            return
        max_w = max(1, min(workers, len(batch)))
        with ThreadPoolExecutor(max_workers=max_w) as pool:
            futs = {pool.submit(execute_unit, repo_root, u, python_exe=python_exe): u for u in batch}
            for fut in as_completed(futs):
                u = futs[fut]
                res = fut.result()
                results[u.id] = res
                if (
                    res.get("status") == "passed"
                    and cache_dir is not None
                    and write_cache
                ):
                    write_cache_entry(
                        cache_dir,
                        u,
                        digests[u.id],
                        duration_seconds=res["duration_seconds"],
                        runtime_fp=runtime_fp,
                        hmac_key=hmac_key,
                    )

    run_batch(ordered_batches[0])
    quarantine_failed = any(
        r["unit_id"] == "meta:quarantine" and r["status"] == "failed"
        for r in results.values()
    )
    if not quarantine_failed:
        run_batch(ordered_batches[1])

    wall_seconds = round(time.monotonic() - wall_t0, 4)
    ordered_results = [results[u.id] for u in selected_units if u.id in results]
    failed_results = [r for r in ordered_results if r["status"] == "failed"]
    passed_exec = [r for r in ordered_results if r["status"] == "passed"]
    cached_res = [r for r in ordered_results if r["status"] == "cached"]
    cpu_sum = round(sum(float(r.get("duration_seconds", 0.0)) for r in ordered_results), 4)

    size_breakdown: dict[str, dict[str, Any]] = {}
    for sz in ("small", "medium", "large"):
        if sz == "large":
            size_breakdown[sz] = {
                "cataloged": len(LARGE_TEST_CATALOG),
                "selected": 0,
                "executed": 0,
                "cached": 0,
                "cpu_seconds": 0.0,
                "time_share_pct": 0.0,
            }
            continue
        sz_rows = [r for r in ordered_results if r["size"] == sz]
        sz_cpu = round(sum(float(r.get("duration_seconds", 0.0)) for r in sz_rows), 4)
        size_breakdown[sz] = {
            "selected": len(sz_rows),
            "executed": sum(1 for r in sz_rows if r["status"] in ("passed", "failed")),
            "cached": sum(1 for r in sz_rows if r["status"] == "cached"),
            "failed": sum(1 for r in sz_rows if r["status"] == "failed"),
            "cpu_seconds": sz_cpu,
            "time_share_pct": round((sz_cpu / cpu_sum) * 100.0, 2) if cpu_sum > 0 else 0.0,
        }

    ok = len(failed_results) == 0
    payload: dict[str, Any] = {
        "schema": GATE_SCHEMA_VERSION,
        "ok": ok,
        "plan_only": False,
        "stage": stage,
        "mode": plan.mode,
        "since": since,
        "workers": workers,
        "fresh": fresh,
        "runtime": runtime_fp,
        "total_units": len(all_units),
        "eligible_units": eligible_total,
        "selected_count": len(selected_units),
        "skipped_count": len(plan.skipped_ids),
        "selection_ratio": selection_ratio,
        "executed_count": len(passed_exec) + len(failed_results),
        "passed_count": len(passed_exec),
        "cached_count": len(cached_res),
        "failed_count": len(failed_results),
        "cache_rejections": cache_rejections,
        "wall_seconds": wall_seconds,
        "cpu_sum_seconds": cpu_sum,
        "speedup_factor": round(cpu_sum / wall_seconds, 2) if wall_seconds > 0 and cpu_sum > 0 else 1.0,
        "size_breakdown": size_breakdown,
        "failures": [
            {"unit_id": r["unit_id"], "size": r["size"], "error": r.get("error", "")}
            for r in failed_results
        ],
        "units": ordered_results,
    }

    if run_log_path is not None:
        append_run_log(
            run_log_path,
            {
                "schema": RUN_LOG_SCHEMA_VERSION,
                "timestamp_utc": _utc_now_iso(),
                "stage": stage,
                "mode": plan.mode,
                "host_os": runtime_fp["os"],
                "workers": workers,
                "fresh": fresh,
                "ok": ok,
                "wall_seconds": wall_seconds,
                "cpu_sum_seconds": cpu_sum,
                "selected_count": len(selected_units),
                "executed_count": len(passed_exec) + len(failed_results),
                "cached_count": len(cached_res),
                "failed_count": len(failed_results),
                "size_breakdown": size_breakdown,
            },
        )
    return payload


def _format_human(payload: Mapping[str, Any]) -> str:
    lines: list[str] = []
    if payload.get("plan_only"):
        lines.append(
            f"PLAN stage={payload['stage']} mode={payload['mode']} "
            f"selected={payload['selected_count']}/{payload['eligible_units']} "
            f"({payload['selection_ratio'] * 100:.1f}%) "
            f"RUN={payload['predicted_executions']} REUSE={payload['predicted_cache_hits']}"
        )
        for u in payload["selected_units"]:
            lines.append(
                f"  [{u['action']:<5}] [{u['size']:<6}] {u['id']:<48} {', '.join(u['reasons'])}"
            )
        return "\n".join(lines)

    status = "PASS" if payload["ok"] else "FAIL"
    lines.append(
        f"{status} stage={payload['stage']} mode={payload['mode']} "
        f"workers={payload['workers']} wall={payload['wall_seconds']:.2f}s "
        f"cpu_sum={payload['cpu_sum_seconds']:.2f}s speedup={payload['speedup_factor']}x "
        f"selected={payload['selected_count']}/{payload['eligible_units']} "
        f"executed={payload['executed_count']} cached={payload['cached_count']} "
        f"failed={payload['failed_count']}"
    )
    sb = payload["size_breakdown"]
    lines.append(
        "  sizes: "
        f"small={sb['small']['selected']} ({sb['small']['cpu_seconds']:.2f}s, {sb['small']['time_share_pct']}%), "
        f"medium={sb['medium']['selected']} ({sb['medium']['cpu_seconds']:.2f}s, {sb['medium']['time_share_pct']}%), "
        f"large={sb['large']['cataloged']} (opt-in only)"
    )
    if payload["failures"]:
        lines.append("  failures:")
        for f in payload["failures"]:
            lines.append(f"    - {f['unit_id']} ({f['size']}):")
            for err_line in str(f.get("error", "")).splitlines()[-12:]:
                lines.append(f"        {err_line}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Unified staged CI gate for build000r/skills.")
    p.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--stage", choices=("stage1", "stage2"), default="stage2")
    p.add_argument("--since", default=None, help="Git base ref for regression test selection.")
    p.add_argument(
        "--changed-files",
        nargs="*",
        default=None,
        help="Explicit changed file paths (overrides --since).",
    )
    p.add_argument("--full", action="store_true", help="Select all eligible units for the stage.")
    p.add_argument("--plan", action="store_true", help="Preview RUN/REUSE selection without running tests.")
    p.add_argument("--workers", type=int, default=4, help="Parallel worker count (default: 4).")
    p.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(os.environ.get("SKILLS_CI_CACHE_DIR", str(DEFAULT_CACHE_DIR))),
    )
    p.add_argument("--no-cache", action="store_true", help="Disable reading and writing the result cache.")
    p.add_argument("--fresh", action="store_true", help="Force fresh execution while updating cache.")
    p.add_argument(
        "--run-log",
        type=Path,
        default=Path(os.environ.get("SKILLS_GATE_LOG", str(DEFAULT_RUN_LOG))),
    )
    p.add_argument("--metrics", action="store_true", help="Print aggregated DORA/gate duration metrics.")
    p.add_argument(
        "--benchmark-commits",
        type=int,
        default=None,
        help="Measure RTS selection ratio over the last N real git commits (read-only).",
    )
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = args.repo_root.resolve()

    if args.metrics:
        data = compute_metrics(args.run_log)
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0

    if args.benchmark_commits is not None:
        data = benchmark_recent_commits(repo_root, args.benchmark_commits, stage=args.stage)
        if args.json:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print(
                f"RTS BENCHMARK stage={data['stage']} commits={data['commits_measured']} "
                f"median={data['median_selection_ratio']*100:.1f}% "
                f"mean={data['mean_selection_ratio']*100:.1f}% "
                f"fallbacks={data['full_fallback_count']}"
            )
            for row in data["commits"]:
                print(
                    f"  {row['sha']} [{row['mode']:<22}] {row['selected']:>2}/{row['total']:<2} "
                    f"({row['ratio']*100:5.1f}%) {row['subject']}"
                )
        return 0

    hmac_raw = os.environ.get("SKILLS_CACHE_HMAC_KEY", "").strip()
    hmac_key = hmac_raw.encode("utf-8") if hmac_raw else None

    payload = run_gate(
        repo_root,
        stage=args.stage,
        since=args.since,
        changed_files=args.changed_files,
        full=args.full,
        workers=max(1, args.workers),
        cache_dir=None if args.no_cache else args.cache_dir,
        fresh=args.fresh,
        write_cache=not args.no_cache,
        plan_only=args.plan,
        run_log_path=None if args.plan else args.run_log,
        hmac_key=hmac_key,
    )
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(_format_human(payload))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
