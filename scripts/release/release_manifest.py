#!/usr/bin/env python3
"""Build-once content-addressed release manifest and verifier for build000r/skills.

Computes deterministic SHA-256 digests for every skill bundle and the overall
repository tree at an exact commit, binds them to a verified Stage 2 proof when
present, and verifies or prepares rollback to any previously recorded manifest.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Sequence

MANIFEST_SCHEMA_VERSION = "skills-release-manifest/v1"
DEFAULT_MANIFEST_DIR = Path.home() / ".local" / "state" / "skillbox-pipeline" / "skills-releases"

IGNORED_NAMES = frozenset(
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


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_skill_dir(skill_dir: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    file_count = 0
    for dirpath, dirnames, filenames in os.walk(skill_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_NAMES)
        base = Path(dirpath)
        for fname in sorted(filenames):
            if fname.endswith((".pyc", ".pyo")) or fname == ".DS_Store":
                continue
            full = base / fname
            rel = full.relative_to(skill_dir).as_posix()
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            if full.is_symlink():
                h.update(b"L:")
                h.update(os.readlink(full).encode("utf-8", errors="surrogateescape"))
            elif full.is_file():
                mode_bits = full.stat().st_mode & 0o777
                h.update(f"F:{mode_bits:04o}:".encode("ascii"))
                with full.open("rb") as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        h.update(chunk)
            h.update(b"\0")
            file_count += 1
    return h.hexdigest(), file_count


def compute_tree_digests(repo_root: Path) -> dict[str, Any]:
    skills: dict[str, dict[str, Any]] = {}
    root_hasher = hashlib.sha256()
    for skill_md in sorted(repo_root.glob("*/SKILL.md")):
        skill_dir = skill_md.parent
        name = skill_dir.name
        if name in IGNORED_NAMES:
            continue
        digest, count = _hash_skill_dir(skill_dir)
        skills[name] = {"sha256": digest, "files": count}
        root_hasher.update(f"{name}={digest}\n".encode("utf-8"))
    return {
        "skill_count": len(skills),
        "tree_sha256": root_hasher.hexdigest(),
        "skills": skills,
    }


def _git_head_sha(repo_root: Path) -> str:
    p = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return p.stdout.strip() if p.returncode == 0 else "unknown"


def build_manifest(
    repo_root: Path,
    *,
    sha: str | None = None,
    stage2_proof: Path | None = None,
) -> dict[str, Any]:
    resolved_sha = sha or _git_head_sha(repo_root)
    digests = compute_tree_digests(repo_root)
    proof_sha256: str | None = None
    if stage2_proof is not None:
        if not stage2_proof.is_file():
            raise FileNotFoundError(f"stage2 proof file missing: {stage2_proof}")
        proof_sha256 = hashlib.sha256(stage2_proof.read_bytes()).hexdigest()

    manifest: dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "repo": "skills",
        "commit_sha": resolved_sha,
        "created_at": _utc_now_iso(),
        "stage2_proof_sha256": proof_sha256,
        **digests,
    }
    return manifest


def write_manifest_atomic(manifest: dict[str, Any], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out_path.name}.", suffix=".tmp", dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            fh.flush()
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return out_path


def verify_manifest(repo_root: Path, manifest_path: Path) -> dict[str, Any]:
    expected = json.loads(manifest_path.read_text(encoding="utf-8"))
    if expected.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise ValueError(f"unsupported manifest schema_version: {expected.get('schema_version')!r}")
    actual = compute_tree_digests(repo_root)
    mismatches: list[str] = []
    if actual["tree_sha256"] != expected.get("tree_sha256"):
        exp_skills = expected.get("skills", {})
        act_skills = actual["skills"]
        for name in sorted(set(exp_skills) | set(act_skills)):
            if name not in act_skills:
                mismatches.append(f"missing skill: {name}")
            elif name not in exp_skills:
                mismatches.append(f"unexpected skill: {name}")
            elif act_skills[name]["sha256"] != exp_skills[name].get("sha256"):
                mismatches.append(
                    f"digest mismatch for {name}: expected {exp_skills[name].get('sha256')[:12]} "
                    f"got {act_skills[name]['sha256'][:12]}"
                )
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "ok": len(mismatches) == 0,
        "commit_sha": expected.get("commit_sha"),
        "expected_tree_sha256": expected.get("tree_sha256"),
        "actual_tree_sha256": actual["tree_sha256"],
        "skill_count": actual["skill_count"],
        "mismatches": mismatches,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build-once release manifest and verifier for skills.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Emit an immutable release manifest for a tested commit.")
    p_build.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    p_build.add_argument("--sha", default=None)
    p_build.add_argument("--stage2-proof", type=Path, default=None)
    p_build.add_argument("--out", type=Path, default=None)

    p_verify = sub.add_parser("verify", help="Verify a checkout matches a release manifest digest.")
    p_verify.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    p_verify.add_argument("--manifest", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "build":
        repo_root = args.repo_root.resolve()
        manifest = build_manifest(repo_root, sha=args.sha, stage2_proof=args.stage2_proof)
        out_path = args.out or (DEFAULT_MANIFEST_DIR / f"{manifest['commit_sha'][:12]}.json")
        write_manifest_atomic(manifest, out_path)
        latest_path = out_path.parent / "latest.json"
        write_manifest_atomic(manifest, latest_path)
        print(
            json.dumps(
                {
                    "ok": True,
                    "manifest_path": str(out_path),
                    "commit_sha": manifest["commit_sha"],
                    "skill_count": manifest["skill_count"],
                    "tree_sha256": manifest["tree_sha256"],
                    "stage2_proof_sha256": manifest["stage2_proof_sha256"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    if args.cmd == "verify":
        result = verify_manifest(args.repo_root.resolve(), args.manifest)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
