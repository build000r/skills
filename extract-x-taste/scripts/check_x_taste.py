#!/usr/bin/env python3
"""Deterministic checker for an extracted X taste kit directory.

Validates:
- Required files (taste.md, metrics.json, index.html, .gitignore ignoring source.*)
- Header fields (Source, Target, Feels, Rules, Swaps, Avoid)
- 3-6 rules, <=140 chars each, each containing a number
- Required atomic piece sections (Mix, Lexicon, Cadence, Signature, Elements, Application, Source)
- Mix percentages sum to 100%
- Application section contains >=5 original posts and >=2 replies
- Zero placeholders and zero banned AI-slop phrases in Application posts
- Numeric rule adherence in Application posts (emoji/hashtag/question-CTA caps)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED_SECTIONS = [
    "Mix",
    "Lexicon",
    "Cadence",
    "Signature",
    "Elements",
    "Application",
    "Source",
]

REQUIRED_HEADER_KEYS = ["Source", "Target", "Feels", "Rules", "Swaps", "Avoid"]

PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME|Lorem ipsum)\b|\[(?:insert|placeholder|your [^\]]+)\]",
    re.IGNORECASE,
)

AI_SLOP_PHRASES = [
    "delve",
    "game-changer",
    "game changer",
    "unlock the power",
    "supercharge",
    "in today's fast-paced",
    "let's dive in",
    "here's why that matters",
    "buckle up",
    "a thread 🧵",
    "1/🧵",
    "revolutionary",
    "synergy",
    "unleash",
]

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]"
)
HASHTAG_RE = re.compile(r"(?:^|\s)#[A-Za-z0-9_]+")
NUMBER_RE = re.compile(r"\d")


def split_sections(md: str) -> tuple[str, dict[str, str]]:
    """Split markdown into preamble (before first ##) and section map keyed by first token."""
    matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", md))
    if not matches:
        return md, {}
    preamble = md[: matches[0].start()]
    sections: dict[str, str] = {}
    for idx, m in enumerate(matches):
        heading = m.group(1).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md)
        key = re.split(r"[\s·:|—-]+", heading)[0].strip()
        sections[key] = md[start:end].strip()
    return preamble, sections


def parse_header(preamble: str) -> tuple[dict[str, str], list[str]]:
    """Extract key: value fields and Rules bullet list from the preamble."""
    fields: dict[str, str] = {}
    rules: list[str] = []
    in_rules = False
    for raw_line in preamble.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("```"):
            if stripped.startswith("```"):
                in_rules = False
            continue
        m = re.match(r"^(Source|Target|Feels|Rules|Swaps|Avoid)\s*:\s*(.*)$", stripped)
        if m:
            key, val = m.group(1), m.group(2).strip()
            fields[key] = val
            in_rules = key == "Rules"
            if in_rules and val.startswith("- "):
                rules.append(val[2:].strip())
            continue
        if in_rules and stripped.startswith("- "):
            rules.append(stripped[2:].strip())
        elif stripped.startswith("- "):
            in_rules = False
    return fields, rules


def extract_application_items(app_body: str) -> tuple[list[str], list[str]]:
    """Parse original posts and replies from fenced text blocks or blockquotes under ### headings."""
    originals: list[str] = []
    replies: list[str] = []
    sub_matches = list(re.finditer(r"(?m)^###\s+(.+?)\s*$", app_body))
    for idx, m in enumerate(sub_matches):
        title = m.group(1).strip().lower()
        start = m.end()
        end = sub_matches[idx + 1].start() if idx + 1 < len(sub_matches) else len(app_body)
        chunk = app_body[start:end].strip()

        # Prefer fenced code block; fall back to blockquote lines
        fence = re.search(r"```(?:text|txt)?\n(.*?)\n```", chunk, re.DOTALL)
        if fence:
            body = fence.group(1).strip()
        else:
            bq_lines = [
                re.sub(r"^>\s?", "", ln)
                for ln in chunk.splitlines()
                if ln.lstrip().startswith(">")
            ]
            body = "\n".join(bq_lines).strip()

        if not body:
            continue
        if "reply" in title:
            replies.append(body)
        else:
            originals.append(body)
    return originals, replies


def check_kit(kit_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    taste_md = kit_dir / "taste.md"
    metrics_json = kit_dir / "metrics.json"
    index_html = kit_dir / "index.html"
    gitignore = kit_dir / ".gitignore"

    for required_file in (taste_md, metrics_json, index_html, gitignore):
        if not required_file.exists():
            errors.append(f"Missing required file: {required_file.name}")

    if gitignore.exists():
        gi_text = gitignore.read_text(encoding="utf-8")
        if not re.search(r"(?m)^\s*source\.(?:\*|json|jsonl)\s*$", gi_text):
            errors.append(".gitignore must ignore source.* (or source.json) so raw third-party posts are not committed.")

    if metrics_json.exists():
        try:
            metrics = json.loads(metrics_json.read_text(encoding="utf-8"))
            if not metrics.get("profiles") or not metrics.get("blend"):
                errors.append("metrics.json missing 'profiles' or 'blend' telemetry.")
            elif metrics["blend"].get("any_degraded_small_sample"):
                warnings.append("metrics.json flags degraded_small_sample (<15 posts on at least one profile).")
        except json.JSONDecodeError as exc:
            errors.append(f"metrics.json invalid JSON: {exc}")

    if not taste_md.exists():
        return errors, warnings

    md_text = taste_md.read_text(encoding="utf-8")

    # Placeholders check
    ph = PLACEHOLDER_RE.findall(md_text)
    if ph:
        errors.append(f"Placeholder text found in taste.md: {', '.join(sorted(set(ph)))}")

    preamble, sections = split_sections(md_text)
    fields, rules = parse_header(preamble)

    for key in REQUIRED_HEADER_KEYS:
        if key not in fields:
            errors.append(f"Header missing required field: {key}:")
        elif key != "Rules" and not fields[key]:
            errors.append(f"Header field '{key}:' is empty.")

    if not (3 <= len(rules) <= 6):
        errors.append(f"Expected 3-6 Rules bullets, found {len(rules)}.")
    for idx, rule in enumerate(rules, 1):
        if len(rule) > 140:
            errors.append(f"Rule {idx} exceeds 140 chars ({len(rule)} chars): {rule[:60]}...")
        if not NUMBER_RE.search(rule):
            errors.append(f"Rule {idx} lacks a concrete number: {rule}")

    for sec in REQUIRED_SECTIONS:
        if sec not in sections:
            errors.append(f"Missing required section heading: ## {sec} · ...")

    # Mix sum check
    if "Mix" in sections:
        pcts = [
            int(m.group(1))
            for m in re.finditer(r"(?m)^\s*[-*|]\s*\**(\d{1,3})%\**", sections["Mix"])
        ]
        if not pcts:
            errors.append("Mix section must list percentage bands (e.g. '- **35%** ...').")
        elif sum(pcts) != 100:
            errors.append(f"Mix percentages sum to {sum(pcts)}%, expected 100%.")

    # Application checks
    if "Application" in sections:
        originals, replies = extract_application_items(sections["Application"])
        if len(originals) < 5:
            errors.append(f"Application requires at least 5 original posts, found {len(originals)}.")
        if len(replies) < 2:
            errors.append(f"Application requires at least 2 replies, found {len(replies)}.")

        all_rules_lower = " ".join(rules).lower()
        forbid_emoji = bool(re.search(r"\b0\s+emojis?\b", all_rules_lower))
        forbid_hashtag = bool(re.search(r"\b0\s+hashtags?\b", all_rules_lower))
        forbid_q_cta = bool(re.search(r"\b0\s+question[- ]cta", all_rules_lower))

        all_posts = [(f"Original #{i}", p) for i, p in enumerate(originals, 1)] + [
            (f"Reply #{i}", p) for i, p in enumerate(replies, 1)
        ]
        for label, body in all_posts:
            low = body.lower()
            for slop in AI_SLOP_PHRASES:
                if slop in low:
                    errors.append(f"{label} contains banned AI-slop phrase '{slop}'.")
            if forbid_emoji and EMOJI_RE.search(body):
                errors.append(f"{label} uses an emoji despite a '0 emojis' rule.")
            if forbid_hashtag and HASHTAG_RE.search(body):
                errors.append(f"{label} uses a hashtag despite a '0 hashtags' rule.")
            if forbid_q_cta and body.strip().endswith("?"):
                errors.append(f"{label} ends with '?' despite a '0 question-CTA' rule.")

    if index_html.exists():
        html_text = index_html.read_text(encoding="utf-8")
        if "<html" not in html_text.lower() or "Application" not in html_text:
            errors.append("index.html appears incomplete or missing Application cards.")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an extracted X taste kit directory.")
    parser.add_argument("kit_dir", type=Path, help="Path to taste/x/<slug> directory")
    args = parser.parse_args()

    if not args.kit_dir.is_dir():
        print(f"FAIL: directory does not exist: {args.kit_dir}", file=sys.stderr)
        return 2

    errors, warnings = check_kit(args.kit_dir)
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"FAIL: {e}")

    if errors:
        print(f"\nResult: FAILED ({len(errors)} error(s), {len(warnings)} warning(s))")
        return 1
    print(f"Result: PASSED (0 errors, {len(warnings)} warning(s)) for {args.kit_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
