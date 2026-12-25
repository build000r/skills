import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path


SCRIPTS_DIR = (Path(__file__).resolve().parent.parent / "scripts").resolve()
REVIEW_MODULE = SourceFileLoader(
    "skill_review_lineage",
    str((SCRIPTS_DIR / "lib" / "skill_review.py").resolve()),
).load_module()
QUICK_VALIDATE = SCRIPTS_DIR / "quick_validate.py"
CHECK_DEPS = SCRIPTS_DIR / "check_skill_deps.py"
SHOW_TREND = SCRIPTS_DIR / "show_skill_trend.py"


class SkillReviewLineageAndBugFixTests(unittest.TestCase):
    def write_jsonl(self, path: Path, entries: list[dict], mtime: datetime) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        ts = mtime.timestamp()
        os.utime(path, (ts, ts))

    def test_exact_token_matching_prevents_prefix_collisions(self) -> None:
        self.assertFalse(REVIEW_MODULE.is_assistant_ack("Using beads-br to list ready work.", "beads"))
        self.assertFalse(REVIEW_MODULE.is_assistant_ack("Using `beads-workflow` now.", "beads"))
        self.assertTrue(REVIEW_MODULE.is_assistant_ack("Using beads (br) to list ready work.", "beads"))
        self.assertTrue(REVIEW_MODULE.is_assistant_ack("Using `beads` for this task.", "beads"))

        self.assertFalse(REVIEW_MODULE.has_user_trigger("run $beads-br now", "beads"))
        self.assertFalse(REVIEW_MODULE.has_user_trigger("check /workspace/repos/opensource/skills/deploy/SKILL.md", "deploy"))
        self.assertTrue(REVIEW_MODULE.has_user_trigger("/reconcile skills please", "reconcile"))
        self.assertTrue(REVIEW_MODULE.has_user_trigger("please run $reconcile", "reconcile"))

    def test_extract_assistant_ack_mode(self) -> None:
        self.assertEqual(
            REVIEW_MODULE.extract_assistant_ack_mode("Using git-hygiene (stash) to retire settled stashes.", "git-hygiene"),
            "stash",
        )
        self.assertEqual(
            REVIEW_MODULE.extract_assistant_ack_mode("Using `ship` (inspect) on prod.", "ship"),
            "inspect",
        )
        self.assertEqual(
            REVIEW_MODULE.extract_assistant_ack_mode("Using eli-me — tldr.", "eli-me"),
            "tldr",
        )
        self.assertIsNone(
            REVIEW_MODULE.extract_assistant_ack_mode("Using skill-issue for this review.", "skill-issue")
        )
        self.assertIsNone(
            REVIEW_MODULE.extract_assistant_ack_mode("Using beads-br (ready).", "beads")
        )

    def test_normalize_user_message_filters_synthetic_and_cross_session_noise(self) -> None:
        noisy_messages = [
            "Reply with the single word pong.",
            "pong",
            "<local-command-stdout>Set model to `Opus 5.5` and saved as your default</local-command-stdout>",
            'Another Claude session sent a message: <cross-session-message from="uds:/tmp/x.sock">STOP</cross-session-message>',
            '<cross-session-message from="uds:/tmp/x.sock">wrong output failed</cross-session-message>',
            '<agent-message from="abc">STOP on item 3</agent-message>',
            "<artifact-content-authored-by-others/> summary text",
            "(Reload of /skill-issue: nothing was run.)",
        ]
        for msg in noisy_messages:
            with self.subTest(msg=msg[:40]):
                self.assertIsNone(REVIEW_MODULE.normalize_user_message(msg))
                self.assertFalse(REVIEW_MODULE.is_error_signature_correction(msg))

        self.assertEqual(
            REVIEW_MODULE.normalize_user_message("Actually the review crashed with FileNotFoundError."),
            "Actually the review crashed with FileNotFoundError.",
        )

    def test_antigravity_transcript_ingestion_and_mode_extraction(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        with tempfile.TemporaryDirectory() as tmpdir:
            brain_dir = Path(tmpdir) / "brain"
            conv_id = "11111111-2222-3333-4444-555555555555"
            transcript = brain_dir / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
            entries = [
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "created_at": now.isoformat().replace("+00:00", "Z"),
                    "content": (
                        "<USER_REQUEST>\nRun /git-hygiene to clean stashes\n</USER_REQUEST>\n"
                        "<ADDITIONAL_METADATA>\nlocal time\n</ADDITIONAL_METADATA>"
                    ),
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "created_at": (now + timedelta(seconds=5)).isoformat().replace("+00:00", "Z"),
                    "content": "Using git-hygiene (stash) to inspect and retire settled stashes.",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {"Path": '"/workspace/.gemini/skills/git-hygiene/SKILL.md"'},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": '"pytest /workspace/repos/opensource/skills/skill-issue/tests"'},
                        },
                    ],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "created_at": (now + timedelta(seconds=15)).isoformat().replace("+00:00", "Z"),
                    "content": "Done cleaning stashes.",
                },
            ]
            self.write_jsonl(transcript, entries, mtime=now)

            orig_agy = REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR
            REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR = brain_dir
            try:
                report = REVIEW_MODULE.scan_skill_invocations(
                    skill="git-hygiene",
                    source="antigravity",
                    since=now - timedelta(days=1),
                    until=now + timedelta(days=1),
                    limit=10,
                )
            finally:
                REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR = orig_agy

        self.assertEqual(report["invocations_found"], 1)
        self.assertEqual(report["summary"]["providers"], {"antigravity": 1})
        self.assertEqual(report["summary"]["ack_modes"], {"stash": 1})
        self.assertEqual(report["summary"]["metrics"]["validation_rate"], 1.0)
        self.assertEqual(report["summary"]["metrics"]["completion_rate"], 1.0)
        inv = report["invocations"][0]
        self.assertEqual(inv["session_id"], f"antigravity:{conv_id}")
        self.assertEqual(inv["ack_mode"], "stash")
        self.assertEqual(inv["project"], "/workspace/repos/opensource/skills")
        self.assertIn("user_trigger", inv["matched_on"])
        self.assertIn("assistant_ack", inv["matched_on"])
        self.assertIn("skill_path", inv["matched_on"])

    def test_trigger_leaks_and_legacy_predecessor_leaks_are_captured(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        with tempfile.TemporaryDirectory() as tmpdir:
            brain_dir = Path(tmpdir) / "brain"

            # 1. Target skill activated properly -> normal invocation, NOT a leak
            good_tx = brain_dir / "conv-good" / ".system_generated" / "logs" / "transcript.jsonl"
            self.write_jsonl(
                good_tx,
                [
                    {
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": now.isoformat().replace("+00:00", "Z"),
                        "content": "<USER_REQUEST>\n/frankenterm inspect panes\n</USER_REQUEST>",
                    },
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "created_at": now.isoformat().replace("+00:00", "Z"),
                        "content": "Using frankenterm (observe) to inspect panes.",
                    },
                ],
                mtime=now,
            )

            # 2. Legacy predecessor triggered & used without target activating -> legacy_trigger_leak
            legacy_tx = brain_dir / "conv-legacy" / ".system_generated" / "logs" / "transcript.jsonl"
            self.write_jsonl(
                legacy_tx,
                [
                    {
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
                        "content": "<USER_REQUEST>\nUse vibing-with-ntm to check swarm panes\n</USER_REQUEST>",
                    },
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "created_at": (now - timedelta(minutes=4)).isoformat().replace("+00:00", "Z"),
                        "content": "Using vibing-with-ntm to inspect panes.",
                    },
                ],
                mtime=now - timedelta(minutes=4),
            )

            # 3. Target trigger fired but model never acked or touched path (score 1) -> target_trigger_miss
            miss_tx = brain_dir / "conv-miss" / ".system_generated" / "logs" / "transcript.jsonl"
            self.write_jsonl(
                miss_tx,
                [
                    {
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
                        "content": "<USER_REQUEST>\n/frankenterm check why pane died\n</USER_REQUEST>",
                    },
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "created_at": (now - timedelta(minutes=9)).isoformat().replace("+00:00", "Z"),
                        "content": "I checked ps aux and nothing is running.",
                    },
                ],
                mtime=now - timedelta(minutes=9),
            )

            orig_agy = REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR
            REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR = brain_dir
            try:
                report = REVIEW_MODULE.scan_skill_invocations(
                    skill="frankenterm",
                    source="antigravity",
                    since=now - timedelta(days=1),
                    until=now + timedelta(days=1),
                    limit=10,
                    supersedes=["vibing-with-ntm", "ntm"],
                )
            finally:
                REVIEW_MODULE.ANTIGRAVITY_BRAIN_DIR = orig_agy

        self.assertEqual(report["invocations_found"], 1)
        self.assertEqual(report["trigger_leaks_found"], 2)
        self.assertEqual(report["summary"]["legacy_trigger_leaks_found"], 1)
        self.assertEqual(report["summary"]["target_trigger_misses_found"], 1)
        leaks_by_id = {item["session_id"]: item for item in report["trigger_leaks"]}
        self.assertEqual(leaks_by_id["antigravity:conv-legacy"]["leak_kind"], "legacy_trigger_leak")
        self.assertEqual(leaks_by_id["antigravity:conv-legacy"]["leaked_predecessors"], ["vibing-with-ntm"])
        self.assertEqual(
            leaks_by_id["antigravity:conv-legacy"]["predecessor_signals"]["vibing-with-ntm"],
            ["assistant_ack", "user_trigger"],
        )
        self.assertEqual(leaks_by_id["antigravity:conv-miss"]["leak_kind"], "target_trigger_miss")

    def test_quick_validate_accepts_supersedes_and_rejects_self_supersession(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            good = root / "git-hygiene"
            good.mkdir()
            (good / "SKILL.md").write_text(
                "\n".join(
                    [
                        "---",
                        "name: git-hygiene",
                        "description: Clean branches, stashes, and repo leftovers safely.",
                        "supersedes:",
                        "  - branch-triage",
                        "  - git-stash-janitor",
                        "---",
                        "# Git Hygiene",
                    ]
                ),
                encoding="utf-8",
            )
            res_good = subprocess.run(
                [sys.executable, str(QUICK_VALIDATE), str(good)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_good.returncode, 0, res_good.stdout + res_good.stderr)

            bad = root / "self-loop"
            bad.mkdir()
            (bad / "SKILL.md").write_text(
                "\n".join(
                    [
                        "---",
                        "name: self-loop",
                        "description: Invalid self-superseding skill.",
                        "supersedes:",
                        "  - self-loop",
                        "---",
                        "# Self Loop",
                    ]
                ),
                encoding="utf-8",
            )
            res_bad = subprocess.run(
                [sys.executable, str(QUICK_VALIDATE), str(bad)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("own name", res_bad.stdout + res_bad.stderr)

    def test_check_skill_deps_reports_superseded_by(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            old_skill = root / "git-stash-janitor"
            new_skill = root / "git-hygiene"
            old_skill.mkdir()
            new_skill.mkdir()
            (old_skill / "SKILL.md").write_text(
                "---\nname: git-stash-janitor\ndescription: Old stash helper.\n---\n",
                encoding="utf-8",
            )
            (new_skill / "SKILL.md").write_text(
                "---\nname: git-hygiene\ndescription: Unified helper.\nsupersedes:\n  - git-stash-janitor\n---\n",
                encoding="utf-8",
            )
            res = subprocess.run(
                [
                    sys.executable,
                    str(CHECK_DEPS),
                    "--changed-skill",
                    "git-stash-janitor",
                    "--roots",
                    str(root),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["superseded_by"], ["git-hygiene"])

    def test_load_history_supports_lineage_skill_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            hist = Path(tmpdir) / "history.jsonl"
            hist.write_text(
                json.dumps({"skill": "branch-triage", "week": "2026-W50", "invocations": 4, "metrics": {"ack_rate": 0.75}})
                + "\n"
                + json.dumps({"skill": "git-hygiene", "week": "2026-W52", "invocations": 6, "metrics": {"ack_rate": 1.0}})
                + "\n"
                + json.dumps({"skill": "unrelated", "week": "2026-W52", "invocations": 9, "metrics": {"ack_rate": 0.5}})
                + "\n",
                encoding="utf-8",
            )
            orig = REVIEW_MODULE.REVIEW_HISTORY_FILE
            REVIEW_MODULE.REVIEW_HISTORY_FILE = hist
            try:
                rows = REVIEW_MODULE.load_history(skills=["git-hygiene", "branch-triage"])
            finally:
                REVIEW_MODULE.REVIEW_HISTORY_FILE = orig
            self.assertEqual({row["skill"] for row in rows}, {"branch-triage", "git-hygiene"})

    def test_antigravity_task_complete_tracks_final_turn_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            brain = Path(tmpdir) / "sess-incomplete" / ".system_generated" / "logs"
            brain.mkdir(parents=True)
            transcript = brain / "transcript.jsonl"
            lines = [
                {
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-12-24T10:00:00Z",
                    "content": "<USER_REQUEST>Use /git-hygiene to inspect stashes</USER_REQUEST>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-24T10:00:05Z",
                    "content": "Using git-hygiene (stash) — do you want inspection only?",
                    "tool_calls": [],
                },
                {
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-12-24T10:01:00Z",
                    "content": "<USER_REQUEST>Yes, run the inspection now.</USER_REQUEST>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-24T10:01:05Z",
                    "content": "Running stash discovery now.",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {"CommandLine": '"bash scripts/discover-stashes.sh /tmp/repo"'},
                        }
                    ],
                },
            ]
            transcript.write_text("\n".join(json.dumps(row) for row in lines) + "\n", encoding="utf-8")
            raw = REVIEW_MODULE.collect_session_data(
                "antigravity", transcript, datetime(2026, 12, 24, 10, 2, tzinfo=timezone.utc)
            )
            self.assertFalse(raw["task_complete"])

            # Appending a clean final text response with no pending tool calls flips task_complete True
            lines.append(
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-24T10:02:00Z",
                    "content": "Found 0 stashes.",
                    "tool_calls": [],
                }
            )
            transcript.write_text("\n".join(json.dumps(row) for row in lines) + "\n", encoding="utf-8")
            raw_done = REVIEW_MODULE.collect_session_data(
                "antigravity", transcript, datetime(2026, 12, 24, 10, 2, tzinfo=timezone.utc)
            )
            self.assertTrue(raw_done["task_complete"])


if __name__ == "__main__":
    unittest.main()
