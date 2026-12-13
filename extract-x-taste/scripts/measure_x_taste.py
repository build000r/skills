#!/usr/bin/env python3
"""Deterministic telemetry extractor for X/Twitter reference post corpora.

Reads a JSON (or JSONL) source file containing one or more profiles and their
posts, computes exact per-profile and weighted-blend distributions, and emits
structured metrics JSON plus a concise stdout summary.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

URL_RE = re.compile(r"https?://\S+|\b[a-z0-9-]+\.(?:com|dev|io|org|ai|sh|app)\b", re.IGNORECASE)
HASHTAG_RE = re.compile(r"(?:^|\s)#[A-Za-z0-9_]+")
NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?(?:[%kKmMbBxX+]|ms|s|min|hr|hrs|px|gb|mb)?\b")
CODE_HINT_RE = re.compile(
    r"(`[^`]+`|\b(?:npx|npm|uv|pip|git|curl|ssh|docker|wrangler|pytest|SELECT|POST|GET)\b|--[a-z0-9-]+)"
)
# Broad Unicode emoji matcher covering emoticons, pictographs, symbols, dingbats.
EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]+"
)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'-]{2,}")
FIRST_PERSON_RE = re.compile(r"\b(i|i'm|i've|i'd|my|mine|we|we're|we've|our)\b", re.IGNORECASE)
SECOND_PERSON_RE = re.compile(r"\b(you|you're|you've|your|yours)\b", re.IGNORECASE)
BULLET_RE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+")

STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "have", "are", "was",
    "were", "been", "being", "will", "would", "could", "should", "can", "not",
    "but", "you", "your", "they", "their", "them", "our", "out", "about", "into",
    "just", "more", "some", "than", "then", "when", "what", "which", "who", "how",
    "why", "all", "any", "one", "two", "now", "new", "use", "using", "used", "get",
    "got", "make", "made", "like", "really", "very", "much", "also", "here", "there",
    "don't", "it's", "that's", "i'm", "you're", "we're", "can't", "won't", "isn't",
    "https", "http", "com", "www", "t.co",
}


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    k = (len(ordered) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(ordered[int(k)])
    return float(ordered[f] + (ordered[c] - ordered[f]) * (k - f))


def first_line_or_sentence_words(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        return 0
    first_line = stripped.splitlines()[0].strip()
    first_sent = re.split(r"(?<=[.!?])\s+", first_line)[0]
    return len(first_sent.split())


def opening_shape(text: str) -> str:
    s = text.strip()
    if not s:
        return "empty"
    low = s.lower()
    if s.startswith(("http://", "https://")):
        return "url-first"
    if low.startswith(("i ", "i'm ", "i've ", "we ", "we're ", "we've ", "my ", "our ")):
        return "first-person-action"
    if re.match(r"^(?:just |new |shipped |released |built |launched |wrote |published )", low):
        return "ship-announcement"
    if s.endswith("?") or "?" in s.splitlines()[0]:
        return "question-hook"
    if re.match(r"^(?:the |a |an |most |every |if |when |why |how |stop |don't |never )", low):
        return "thesis-or-rule"
    if NUMBER_RE.match(s):
        return "number-led"
    return "direct-statement"


def load_source(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"Empty source file: {path}")
    if path.suffix.lower() == ".jsonl":
        posts = [json.loads(line) for line in raw.splitlines() if line.strip()]
        by_handle: dict[str, list[dict[str, Any]]] = {}
        for post in posts:
            handle = str(post.get("handle") or post.get("author") or "@unknown")
            if not handle.startswith("@"):
                handle = f"@{handle}"
            by_handle.setdefault(handle, []).append(post)
        weight = round(1.0 / max(len(by_handle), 1), 4)
        return {
            "captured_at": "",
            "capture_method": "jsonl-import",
            "profiles": [
                {"handle": h, "weight": weight, "role": "", "posts": ps}
                for h, ps in by_handle.items()
            ],
        }
    data = json.loads(raw)
    if isinstance(data, list):
        return {
            "captured_at": "",
            "capture_method": "json-list",
            "profiles": [{"handle": "@unknown", "weight": 1.0, "role": "", "posts": data}],
        }
    if "profiles" not in data or not isinstance(data["profiles"], list):
        raise ValueError("Source JSON must contain a top-level 'profiles' list.")
    return data


def analyze_profile(profile: dict[str, Any]) -> dict[str, Any]:
    handle = str(profile.get("handle") or "@unknown")
    if not handle.startswith("@"):
        handle = f"@{handle}"
    posts = [p for p in (profile.get("posts") or []) if str(p.get("text") or "").strip()]
    n = len(posts)
    if n == 0:
        return {
            "handle": handle,
            "weight": float(profile.get("weight", 1.0)),
            "role": str(profile.get("role", "")),
            "sample_count": 0,
            "degraded_small_sample": True,
        }

    kinds = Counter(str(p.get("kind") or "original").lower() for p in posts)
    char_lens = [len(str(p["text"]).strip()) for p in posts]
    word_lens = [len(str(p["text"]).strip().split()) for p in posts]
    hook_words = [first_line_or_sentence_words(str(p["text"])) for p in posts]
    line_counts = [len([ln for ln in str(p["text"]).splitlines() if ln.strip()]) for p in posts]

    def rate(pred) -> float:
        return round(sum(1 for p in posts if pred(p)) / n, 4)

    def has_link(p: dict[str, Any]) -> bool:
        return bool(p.get("has_link")) or bool(URL_RE.search(str(p["text"])))

    def has_media(p: dict[str, Any]) -> bool:
        return bool(p.get("has_media"))

    def has_code(p: dict[str, Any]) -> bool:
        return bool(CODE_HINT_RE.search(str(p["text"])))

    def has_number(p: dict[str, Any]) -> bool:
        return bool(NUMBER_RE.search(str(p["text"])))

    def has_proof(p: dict[str, Any]) -> bool:
        return has_link(p) or has_media(p) or has_code(p) or has_number(p)

    def is_lowercase_start(p: dict[str, Any]) -> bool:
        text = str(p["text"]).lstrip()
        for ch in text:
            if ch.isalpha():
                return ch.islower()
        return False

    openings = Counter(opening_shape(str(p["text"])) for p in posts)
    vocab: Counter[str] = Counter()
    for p in posts:
        cleaned = URL_RE.sub(" ", str(p["text"]))
        for w in WORD_RE.findall(cleaned.lower()):
            if w not in STOPWORDS and not w.startswith("@"):
                vocab[w] += 1

    dates = sorted(str(p.get("created_at") or "") for p in posts if p.get("created_at"))
    date_window = {"earliest": dates[0], "latest": dates[-1]} if dates else {}

    return {
        "handle": handle,
        "weight": float(profile.get("weight", 1.0)),
        "role": str(profile.get("role", "")),
        "sample_count": n,
        "degraded_small_sample": n < 15,
        "date_window": date_window,
        "kinds": dict(kinds),
        "chars": {
            "p25": round(percentile(char_lens, 0.25), 1),
            "median": round(statistics.median(char_lens), 1),
            "p75": round(percentile(char_lens, 0.75), 1),
            "max": max(char_lens),
        },
        "words": {
            "median": round(statistics.median(word_lens), 1),
            "hook_median": round(statistics.median(hook_words), 1),
        },
        "structure": {
            "single_block_rate": round(sum(1 for c in line_counts if c == 1) / n, 4),
            "multi_line_rate": round(sum(1 for c in line_counts if c >= 2) / n, 4),
            "median_nonempty_lines": round(statistics.median(line_counts), 1),
            "bullet_list_rate": rate(lambda p: bool(BULLET_RE.search(str(p["text"])))),
            "short_punch_le_140_rate": round(sum(1 for c in char_lens if c <= 140) / n, 4),
            "medium_141_280_rate": round(sum(1 for c in char_lens if 141 <= c <= 280) / n, 4),
            "long_gt_280_rate": round(sum(1 for c in char_lens if c > 280) / n, 4),
        },
        "hygiene": {
            "emoji_rate": rate(lambda p: bool(EMOJI_RE.search(str(p["text"])))),
            "hashtag_rate": rate(lambda p: bool(HASHTAG_RE.search(str(p["text"])))),
            "exclamation_rate": rate(lambda p: "!" in str(p["text"])),
            "question_end_rate": rate(lambda p: str(p["text"]).strip().endswith("?")),
            "lowercase_start_rate": rate(is_lowercase_start),
            "em_dash_rate": rate(lambda p: "—" in str(p["text"]) or " -- " in str(p["text"])),
        },
        "proof_and_voice": {
            "proof_any_rate": rate(has_proof),
            "link_rate": rate(has_link),
            "media_rate": rate(has_media),
            "number_or_metric_rate": rate(has_number),
            "code_or_cli_rate": rate(has_code),
            "first_person_rate": rate(lambda p: bool(FIRST_PERSON_RE.search(str(p["text"])))),
            "second_person_rate": rate(lambda p: bool(SECOND_PERSON_RE.search(str(p["text"])))),
        },
        "opening_shapes": dict(openings.most_common(6)),
        "top_terms": [term for term, _ in vocab.most_common(15)],
    }


def weighted_blend(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [p for p in profiles if p.get("sample_count", 0) > 0]
    if not valid:
        return {}
    total_w = sum(p["weight"] for p in valid)
    if total_w <= 0:
        weights = [1.0 / len(valid)] * len(valid)
    else:
        weights = [p["weight"] / total_w for p in valid]

    def wavg(getter) -> float:
        return round(sum(w * getter(p) for w, p in zip(weights, valid)), 4)

    return {
        "total_posts": sum(p["sample_count"] for p in valid),
        "any_degraded_small_sample": any(p["degraded_small_sample"] for p in valid),
        "weights_normalized": {p["handle"]: round(w, 4) for w, p in zip(weights, valid)},
        "chars": {
            "p25": round(wavg(lambda p: p["chars"]["p25"]), 1),
            "median": round(wavg(lambda p: p["chars"]["median"]), 1),
            "p75": round(wavg(lambda p: p["chars"]["p75"]), 1),
        },
        "words": {
            "median": round(wavg(lambda p: p["words"]["median"]), 1),
            "hook_median": round(wavg(lambda p: p["words"]["hook_median"]), 1),
        },
        "structure": {
            key: wavg(lambda p, k=key: p["structure"][k])
            for key in valid[0]["structure"]
        },
        "hygiene": {
            key: wavg(lambda p, k=key: p["hygiene"][k])
            for key in valid[0]["hygiene"]
        },
        "proof_and_voice": {
            key: wavg(lambda p, k=key: p["proof_and_voice"][k])
            for key in valid[0]["proof_and_voice"]
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure X/Twitter corpus telemetry.")
    parser.add_argument("source", type=Path, help="Path to source.json or source.jsonl")
    parser.add_argument("--out", type=Path, help="Optional path to write metrics JSON")
    args = parser.parse_args()

    if not args.source.exists():
        print(f"ERROR: source file not found: {args.source}", file=sys.stderr)
        return 2

    data = load_source(args.source)
    profiles = [analyze_profile(p) for p in data["profiles"]]
    blend = weighted_blend(profiles)

    report = {
        "captured_at": data.get("captured_at", ""),
        "capture_method": data.get("capture_method", "unknown"),
        "profile_count": len(profiles),
        "profiles": profiles,
        "blend": blend,
    }

    encoded = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded, encoding="utf-8")

    # Compact stdout summary for agent inspection
    print(f"Measured {blend.get('total_posts', 0)} posts across {len(profiles)} profile(s) [{report['capture_method']}]:")
    for p in profiles:
        if p["sample_count"] == 0:
            print(f"  - {p['handle']}: 0 posts (DEGRADED)")
            continue
        flag = " [DEGRADED <15]" if p["degraded_small_sample"] else ""
        print(
            f"  - {p['handle']} (w={p['weight']:.2f}, n={p['sample_count']}{flag}): "
            f"med={p['chars']['median']:.0f}ch (p75={p['chars']['p75']:.0f}), "
            f"hook={p['words']['hook_median']:.0f}w, "
            f"proof={p['proof_and_voice']['proof_any_rate']*100:.0f}%, "
            f"emoji={p['hygiene']['emoji_rate']*100:.0f}%, "
            f"hashtag={p['hygiene']['hashtag_rate']*100:.0f}%"
        )
    if blend:
        print(
            f"  BLEND: med={blend['chars']['median']:.0f}ch (p25={blend['chars']['p25']:.0f}, "
            f"p75={blend['chars']['p75']:.0f}), hook={blend['words']['hook_median']:.0f}w, "
            f"single_block={blend['structure']['single_block_rate']*100:.0f}%, "
            f"proof={blend['proof_and_voice']['proof_any_rate']*100:.0f}%, "
            f"emoji={blend['hygiene']['emoji_rate']*100:.0f}%, "
            f"hashtag={blend['hygiene']['hashtag_rate']*100:.0f}%"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
