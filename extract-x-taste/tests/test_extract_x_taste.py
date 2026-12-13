"""Unit tests for extract-x-taste measurement, rendering, and validation scripts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"


def sample_source() -> dict:
    posts_a = [
        {
            "id": f"a{i}",
            "url": f"https://x.com/alice/status/{i}",
            "created_at": f"2026-12-0{(i % 9) + 1}T12:00:00Z",
            "kind": "original" if i % 4 else "reply",
            "text": f"Shipped v{i}.2 of our edge parser. Cold start dropped from 180ms to 24ms. https://example.dev/v{i}",
            "has_media": i % 2 == 0,
            "has_link": True,
        }
        for i in range(1, 17)
    ]
    posts_b = [
        {
            "id": f"b{i}",
            "url": f"https://x.com/bob/status/{i}",
            "created_at": f"2026-12-0{(i % 9) + 1}T15:00:00Z",
            "kind": "original",
            "text": f"Most teams add 4 services before they fix 1 slow query.\n\nMeasure p95 first: `npm run bench`.",
            "has_media": False,
            "has_link": False,
        }
        for i in range(1, 17)
    ]
    return {
        "captured_at": "2026-12-10T17:40:00Z",
        "capture_method": "unit-test",
        "profiles": [
            {"handle": "@alice", "weight": 0.6, "role": "artifact proof", "posts": posts_a},
            {"handle": "@bob", "weight": 0.4, "role": "sharp takes", "posts": posts_b},
        ],
    }


VALID_TASTE_MD = """# X Taste · Test Operator

Source:   60% @alice + 40% @bob (N=32 posts, unit-test, 2026-12-10)
Target:   @testop — solo edge engineer shipping tools
Feels:    calm practitioner; receipts over slogans; zero bait
Rules:
  - Median 90-180 chars (p75 <= 240); >= 65% single-block or 2-line contrast
  - Proof density >= 70%: include a URL, CLI command, or concrete number in 7 of 10 posts
  - Hook <= 12 words naming the concrete mechanism or metric
  - Hygiene: 0 emojis, 0 hashtags, 0 question-CTA endings
Swaps:    Drop Bob's snark; keep his 2-line contrast rhythm.
Avoid:    emoji hooks, hashtags, vague teasers, engagement questions

## Mix · Content ratio

- **40%** Shipped artifacts and live demos
- **30%** Field notes and measurements
- **20%** Sharp mechanism takes
- **10%** High-signal replies

## Lexicon · Register, signals and banned words

Plain technical English, sentence case. Anchor terms: cold start, p95, receipt, diff, monolith. Banned: delve, supercharge, game-changer.

## Cadence · Format scale

### One-line verdict (60-110 chars)
```text
One repo, one deploy beats four synced pipelines every week of the year.
```

## Signature · The unmistakable move

```text
Cut cold start from 180ms to 24ms by deleting two middleware layers. Live trace: https://example.dev/trace
```

## Elements · Hooks, proof, replies and launch handoff

- **Hooks**: Start with the artifact or metric, never a warm-up clause.
- **Proof**: URL, command, or concrete before/after number.
- **Replies**: One concrete validation + one mechanism.

## Application · Blind operator posts

### Original 1 · Artifact drop
```text
Moved our billing webhooks and auth into one control plane. Cut 410 lines of glue code across two repos. https://example.dev/proof
```

### Original 2 · Two-line contrast
```text
Teams love adding a fifth microservice when one p95 trace would solve it.

Run the profiler before drawing a new box.
```

### Original 3 · Field note
```text
Tested three edge bundles at 140KB, 210KB, and 380KB. Interaction latency on mid-tier Android doubled past 250KB.
```

### Original 4 · Mechanism take
```text
An agent with shell write access and no approval queue is not autonomy. It is an unpaged 2am incident waiting for a prompt.
```

### Original 5 · CLI proof
```text
One command to verify staging credentials before touching production: `npx spaps verify --json`. Exit 0 or stop.
```

### Reply 1 · On agent write access
```text
The risk is rarely model intelligence. Put a hard approval step in front of prod mutations and 90% of horror stories vanish.
```

### Reply 2 · On web bloat
```text
Check long tasks on a mid-tier phone, not just TTFB from a fiber connection. That usually exposes the real culprit fast.
```

## Source · Sample ledger

| Handle | Weight | Posts | Capture |
| --- | --- | --- | --- |
| @alice | 60% | 16 | unit-test |
| @bob | 40% | 16 | unit-test |
"""


def test_end_to_end_measure_render_check(tmp_path: Path) -> None:
    kit = tmp_path / "test-op"
    kit.mkdir()
    (kit / ".gitignore").write_text("source.*\n", encoding="utf-8")
    source_path = kit / "source.json"
    source_path.write_text(json.dumps(sample_source()), encoding="utf-8")

    # 1. Measure
    m_res = subprocess.run(
        [sys.executable, str(SCRIPTS / "measure_x_taste.py"), str(source_path), "--out", str(kit / "metrics.json")],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Measured 32 posts across 2 profile(s)" in m_res.stdout
    metrics = json.loads((kit / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["blend"]["total_posts"] == 32
    assert metrics["blend"]["hygiene"]["emoji_rate"] == 0.0
    assert metrics["blend"]["proof_and_voice"]["proof_any_rate"] == 1.0

    # 2. Write taste.md and render canvas
    (kit / "taste.md").write_text(VALID_TASTE_MD, encoding="utf-8")
    subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "render_x_canvas.py"),
            str(kit / "taste.md"),
            "--metrics",
            str(kit / "metrics.json"),
            "--out",
            str(kit / "index.html"),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert (kit / "index.html").exists()

    # 3. Check passes
    c_res = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_x_taste.py"), str(kit)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert c_res.returncode == 0, c_res.stdout + c_res.stderr
    assert "Result: PASSED" in c_res.stdout


def test_checker_catches_slop_and_rule_violations(tmp_path: Path) -> None:
    kit = tmp_path / "bad-op"
    kit.mkdir()
    (kit / ".gitignore").write_text("source.*\n", encoding="utf-8")
    source_path = kit / "source.json"
    source_path.write_text(json.dumps(sample_source()), encoding="utf-8")
    subprocess.run(
        [sys.executable, str(SCRIPTS / "measure_x_taste.py"), str(source_path), "--out", str(kit / "metrics.json")],
        check=True,
        capture_output=True,
    )
    broken = VALID_TASTE_MD.replace(
        "Moved our billing webhooks and auth into one control plane. Cut 410 lines of glue code across two repos. https://example.dev/proof",
        "Let's dive in! 🔥 Supercharge your stack #buildinpublic — ready to try it?",
    )
    (kit / "taste.md").write_text(broken, encoding="utf-8")
    (kit / "index.html").write_text("<html><body>Application</body></html>", encoding="utf-8")

    c_res = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_x_taste.py"), str(kit)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert c_res.returncode == 1
    assert "banned AI-slop phrase" in c_res.stdout
    assert "emoji" in c_res.stdout
    assert "hashtag" in c_res.stdout
    assert "ends with '?'" in c_res.stdout
