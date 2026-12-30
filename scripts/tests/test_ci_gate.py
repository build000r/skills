from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_GATE_PATH = REPO_ROOT / "scripts" / "ci_gate.py"
MANIFEST_PATH = REPO_ROOT / "scripts" / "release" / "release_manifest.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ci_gate = _load("test_ci_gate_mod", CI_GATE_PATH)
release_manifest = _load("test_release_manifest_mod", MANIFEST_PATH)


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return p.stdout.strip()


def _make_mini_repo(base: Path) -> Path:
    """Create a self-contained mini skills git repo for planted-change & cache tests."""
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test Runner")

    # Minimal files needed by ci_gate
    (repo / "README.md").write_text("# Mini Skills\n", encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\naddopts = --import-mode=importlib\n", encoding="utf-8")
    (repo / "requirements-dev.txt").write_text("pytest==8.4.2\nPyYAML==6.0.2\n", encoding="utf-8")
    (repo / "_shared").mkdir()
    (repo / "_shared" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "scripts" / "release").mkdir(parents=True)
    (repo / "scripts" / "ci_gate.py").write_text("# stub runner\n", encoding="utf-8")
    (repo / "scripts" / "release" / "quarantine.json").write_text(
        json.dumps({"schema_version": "sbp-quarantine/v1", "repo": "skills", "entries": []}) + "\n",
        encoding="utf-8",
    )

    # Copy real quick_validate helper so validate:<skill> works cleanly
    si_scripts = repo / "skill-issue" / "scripts" / "lib"
    si_scripts.mkdir(parents=True)
    for rel in (
        "skill-issue/scripts/quick_validate.py",
        "skill-issue/scripts/lib/__init__.py",
        "skill-issue/scripts/lib/skill_bundle_filter.py",
    ):
        src = REPO_ROOT / rel
        if src.is_file():
            dst = repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
    (repo / "skill-issue" / "SKILL.md").write_text(
        "---\nname: skill-issue\ndescription: Validates skill bundles.\n---\n\n# Skill Issue\n\n"
        "Using skill-issue to validate.\n\n## Verification\n\nRun `quick_validate.py`.\n",
        encoding="utf-8",
    )

    for sname in ("alpha", "beta"):
        sdir = repo / sname
        (sdir / "tests").mkdir(parents=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: {sname}\ndescription: Sample {sname} skill.\n---\n\n# {sname}\n",
            encoding="utf-8",
        )
        (sdir / "helper.py").write_text(f"NAME = '{sname}'\n", encoding="utf-8")
        (sdir / "tests" / f"test_{sname}.py").write_text(
            f"def test_{sname}_ok():\n    assert '{sname}' == '{sname}'\n",
            encoding="utf-8",
        )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init mini repo")
    return repo


class RegressionTestSelectionTests(unittest.TestCase):
    def test_planted_changes_add_modify_delete_rename_and_mode(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_mini_repo(Path(td))
            units = ci_gate.discover_units(repo)

            # 1. Docs-only change skips skill unit tests
            (repo / "README.md").write_text("# Updated\n", encoding="utf-8")
            changed = ci_gate.git_changed_files(repo, "HEAD")
            plan = ci_gate.select_units(repo, units, stage="stage2", changed_files=changed)
            self.assertEqual(plan.mode, "affected")
            self.assertEqual(plan.selected_ids, ("meta:quarantine",))
            _git(repo, "checkout", "--", "README.md")

            # 2. Added untracked file inside alpha selects alpha only
            (repo / "alpha" / "extra.py").write_text("X = 2\n", encoding="utf-8")
            changed = ci_gate.git_changed_files(repo, "HEAD")
            plan = ci_gate.select_units(repo, units, stage="stage2", changed_files=changed)
            self.assertIn("py:alpha", plan.selected_ids)
            self.assertIn("validate:alpha", plan.selected_ids)
            self.assertNotIn("py:beta", plan.selected_ids)
            (repo / "alpha" / "extra.py").unlink()

            # 3. Deleted file inside beta selects beta
            (repo / "beta" / "helper.py").unlink()
            changed = ci_gate.git_changed_files(repo, "HEAD")
            plan = ci_gate.select_units(repo, units, stage="stage2", changed_files=changed)
            self.assertIn("py:beta", plan.selected_ids)
            self.assertNotIn("py:alpha", plan.selected_ids)
            _git(repo, "checkout", "--", "beta/helper.py")

            # 4. File-mode-only change (chmod +x, identical bytes) is detected
            helper = repo / "alpha" / "helper.py"
            os.chmod(helper, (helper.stat().st_mode & 0o777) | stat.S_IXUSR)
            changed = ci_gate.git_changed_files(repo, "HEAD")
            self.assertIn("alpha/helper.py", changed)
            plan = ci_gate.select_units(repo, units, stage="stage2", changed_files=changed)
            self.assertIn("py:alpha", plan.selected_ids)
            _git(repo, "checkout", "--", "alpha/helper.py")

            # 5. Renamed file across skills selects BOTH old and new owners
            _git(repo, "mv", "alpha/helper.py", "beta/moved_helper.py")
            changed = ci_gate.git_changed_files(repo, "HEAD")
            self.assertIn("alpha/helper.py", changed)
            self.assertIn("beta/moved_helper.py", changed)
            plan = ci_gate.select_units(repo, units, stage="stage2", changed_files=changed)
            self.assertIn("py:alpha", plan.selected_ids)
            self.assertIn("py:beta", plan.selected_ids)

    def test_shared_infra_and_unknown_paths_fall_back_to_full(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_mini_repo(Path(td))
            units = ci_gate.discover_units(repo)

            plan_shared = ci_gate.select_units(
                repo, units, stage="stage2", changed_files=["_shared/helper.py"]
            )
            self.assertEqual(plan_shared.mode, "affected-fallback-full")
            self.assertEqual(len(plan_shared.selected_ids), len(units))

            plan_unknown = ci_gate.select_units(
                repo, units, stage="stage2", changed_files=["unknown-root-dir/file.txt"]
            )
            self.assertEqual(plan_unknown.mode, "affected-fallback-full")
            self.assertEqual(len(plan_unknown.selected_ids), len(units))

            # skill-issue change triggers all validate:* units
            plan_si = ci_gate.select_units(
                repo, units, stage="stage2", changed_files=["skill-issue/scripts/quick_validate.py"]
            )
            self.assertEqual(plan_si.mode, "affected")
            self.assertIn("validate:alpha", plan_si.selected_ids)
            self.assertIn("validate:beta", plan_si.selected_ids)
            self.assertNotIn("py:alpha", plan_si.selected_ids)


class HermeticCacheAndRetentionTests(unittest.TestCase):
    def test_hit_cross_commit_invalidation_tamper_and_partial_retention(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = _make_mini_repo(base)
            cache_dir = base / "cache"
            key = b"test-hmac-secret-key"

            # 1. Cold run populates cache
            r1 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r1["ok"], r1["failures"])
            self.assertGreater(r1["executed_count"], 0)
            self.assertEqual(r1["cached_count"], 0)

            # 2. Warm run reuses 100% of units
            r2 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["executed_count"], 0)
            self.assertEqual(r2["cached_count"], r1["selected_count"])

            # 3. Cross-commit reuse: new commit SHA touching README keeps alpha/beta cached
            (repo / "README.md").write_text("# New commit SHA\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "docs: bump readme")
            r3 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r3["ok"])
            self.assertEqual(r3["executed_count"], 0)
            self.assertEqual(r3["cached_count"], r1["selected_count"])

            # 4. Invalidation on file mode change in alpha invalidates alpha only
            helper = repo / "alpha" / "helper.py"
            os.chmod(helper, (helper.stat().st_mode & 0o777) | stat.S_IXUSR)
            r4 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r4["ok"])
            executed_ids = {u["unit_id"] for u in r4["units"] if u["status"] == "passed"}
            self.assertIn("py:alpha", executed_ids)
            self.assertNotIn("py:beta", executed_ids)

            # 5. Tampered cache record is rejected and rerun fresh
            alpha_cache_files = list(cache_dir.glob("py_alpha.*.json"))
            self.assertEqual(len(alpha_cache_files), 2)
            newest = max(alpha_cache_files, key=lambda p: p.stat().st_mtime_ns)
            tampered = json.loads(newest.read_text(encoding="utf-8"))
            tampered["duration_seconds"] = 999.0
            newest.write_text(json.dumps(tampered), encoding="utf-8")

            r5 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r5["ok"])
            self.assertEqual(r5["cache_rejections"].get("py:alpha"), "integrity_mismatch")
            self.assertEqual(r5["executed_count"], 1)

            # 6. Partial-pass retention: break beta, edit alpha -> alpha passes & caches,
            #    beta fails; fix beta -> retry reuses alpha and only executes beta!
            (repo / "alpha" / "helper.py").write_text("NAME = 'alpha-v2'\n", encoding="utf-8")
            (repo / "beta" / "tests" / "test_beta.py").write_text(
                "def test_beta_broken():\n    assert False\n", encoding="utf-8"
            )
            r6 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertFalse(r6["ok"])
            status_map6 = {u["unit_id"]: u["status"] for u in r6["units"]}
            self.assertEqual(status_map6["py:alpha"], "passed")
            self.assertEqual(status_map6["py:beta"], "failed")

            (repo / "beta" / "tests" / "test_beta.py").write_text(
                "def test_beta_ok():\n    assert True\n", encoding="utf-8"
            )
            r7 = ci_gate.run_gate(
                repo,
                stage="stage2",
                full=True,
                workers=2,
                cache_dir=cache_dir,
                run_log_path=None,
                hmac_key=key,
            )
            self.assertTrue(r7["ok"])
            status_map7 = {u["unit_id"]: u["status"] for u in r7["units"]}
            self.assertEqual(status_map7["py:alpha"], "cached")
            self.assertEqual(status_map7["py:beta"], "passed")


class ShardingQuarantineAndManifestTests(unittest.TestCase):
    def test_cdp_shard_partition_runs_every_test_exactly_once(self) -> None:
        all_nodeids = ci_gate.collect_cdp_test_nodeids(REPO_ROOT)
        self.assertGreater(len(all_nodeids), 20)
        shards = ci_gate.partition_nodeids(all_nodeids, ci_gate.CDP_SHARD_COUNT)
        self.assertEqual(len(shards), ci_gate.CDP_SHARD_COUNT)
        flattened = [nid for shard in shards for nid in shard]
        self.assertEqual(len(flattened), len(all_nodeids))
        self.assertEqual(sorted(flattened), sorted(all_nodeids))
        sizes = [len(s) for s in shards]
        self.assertLessEqual(max(sizes) - min(sizes), 1)

    def test_quarantine_validator_fails_closed_on_expiry_and_schema(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            q = repo / "scripts" / "release" / "quarantine.json"
            q.parent.mkdir(parents=True)

            q.write_text(
                json.dumps(
                    {
                        "schema_version": "sbp-quarantine/v1",
                        "repo": "skills",
                        "entries": [
                            {
                                "test_id": "alpha/tests/test_alpha.py::test_x",
                                "owner": "maintainer",
                                "tracking_id": "skills-123",
                                "added_at": "2026-12-01",
                                "expires_at": "2026-12-15",
                                "reason": "timing flake",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            # Active before expiry -> passes
            summary = ci_gate.validate_quarantine_file(repo, today_utc=date(2026, 12, 10))
            self.assertEqual(summary["active_count"], 1)

            # Expired -> raises ValueError
            with self.assertRaisesRegex(ValueError, "expired quarantine entries"):
                ci_gate.validate_quarantine_file(repo, today_utc=date(2026, 12, 20))

    def test_release_manifest_build_and_verify_detects_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = _make_mini_repo(base)
            mpath = base / "manifest.json"
            manifest = release_manifest.build_manifest(repo, sha="deadbeef")
            release_manifest.write_manifest_atomic(manifest, mpath)

            ok_res = release_manifest.verify_manifest(repo, mpath)
            self.assertTrue(ok_res["ok"])
            self.assertEqual(ok_res["mismatches"], [])

            (repo / "alpha" / "SKILL.md").write_text("---\nname: alpha\ndescription: drifted\n---\n", encoding="utf-8")
            bad_res = release_manifest.verify_manifest(repo, mpath)
            self.assertFalse(bad_res["ok"])
            self.assertTrue(any("alpha" in m for m in bad_res["mismatches"]))


if __name__ == "__main__":
    unittest.main()
