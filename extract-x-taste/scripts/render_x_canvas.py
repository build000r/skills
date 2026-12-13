#!/usr/bin/env python3
"""Render a self-contained visual X Taste Canvas HTML board from taste.md + metrics.json."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

from check_x_taste import extract_application_items, parse_header, split_sections

MIX_PALETTE = ["#f97316", "#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#f472b6"]


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def render_inline(text: str) -> str:
    s = esc(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def parse_mix_items(mix_body: str) -> list[tuple[int, str]]:
    items: list[tuple[int, str]] = []
    for line in mix_body.splitlines():
        m = re.match(r"^\s*[-*]\s*\**(\d{1,3})%\**\s*[—:\-–]?\s*(.+)$", line.strip())
        if m:
            items.append((int(m.group(1)), m.group(2).strip()))
    return items


def render_markdown_simple(body: str) -> str:
    """Convert headings, bullets, code blocks, and paragraphs into clean HTML."""
    out: list[str] = []
    in_list = False
    in_code = False
    code_buf: list[str] = []

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for raw in body.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                out.append(f"<pre class='snippet'>{esc(chr(10).join(code_buf))}</pre>")
                code_buf = []
                in_code = False
            else:
                close_list()
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        s = line.strip()
        if not s:
            close_list()
            continue
        if s.startswith("### "):
            close_list()
            out.append(f"<h4>{render_inline(s[4:])}</h4>")
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{render_inline(s[2:])}</li>")
        elif s.startswith("> "):
            close_list()
            out.append(f"<blockquote>{render_inline(s[2:])}</blockquote>")
        elif s.startswith("|") and s.endswith("|"):
            close_list()
            # Skip markdown divider lines
            if re.match(r"^\|[\s:\-|]+\|$", s):
                continue
            cells = [render_inline(c.strip()) for c in s.strip("|").split("|")]
            out.append("<div class='trow'>" + "".join(f"<span>{c}</span>" for c in cells) + "</div>")
        else:
            close_list()
            out.append(f"<p>{render_inline(s)}</p>")
    close_list()
    return "\n".join(out)


def build_html(md_text: str, metrics: dict | None) -> str:
    preamble, sections = split_sections(md_text)
    fields, rules = parse_header(preamble)
    title_match = re.search(r"(?m)^#\s+(.+)$", preamble)
    title = title_match.group(1).strip() if title_match else "X Taste Canvas"

    mix_items = parse_mix_items(sections.get("Mix", ""))
    strip_html = "".join(
        f"<div class='band' style='flex:{pct};background:{MIX_PALETTE[i % len(MIX_PALETTE)]}' "
        f"title='{pct}% {esc(label)}'><span>{pct}%</span></div>"
        for i, (pct, label) in enumerate(mix_items)
    )
    mix_legend = "".join(
        f"<li><i style='background:{MIX_PALETTE[i % len(MIX_PALETTE)]}'></i>"
        f"<strong>{pct}%</strong> — {render_inline(label)}</li>"
        for i, (pct, label) in enumerate(mix_items)
    )

    rules_html = "".join(f"<li>{render_inline(r)}</li>" for r in rules)

    originals, replies = extract_application_items(sections.get("Application", ""))
    app_cards: list[str] = []
    for idx, post in enumerate(originals, 1):
        app_cards.append(
            f"<div class='tweet-card'>"
            f"<div class='tweet-meta'><span>Original #{idx}</span>"
            f"<span class='chars'>{len(post)} chars</span>"
            f"<button type='button' class='copy-btn' onclick='copyPost(this)'>Copy</button></div>"
            f"<pre class='tweet-body'>{esc(post)}</pre></div>"
        )
    for idx, reply in enumerate(replies, 1):
        app_cards.append(
            f"<div class='tweet-card reply'>"
            f"<div class='tweet-meta'><span>Reply #{idx}</span>"
            f"<span class='chars'>{len(reply)} chars</span>"
            f"<button type='button' class='copy-btn' onclick='copyPost(this)'>Copy</button></div>"
            f"<pre class='tweet-body'>{esc(reply)}</pre></div>"
        )

    telemetry_html = ""
    if metrics and metrics.get("blend"):
        b = metrics["blend"]
        stats = [
            ("Sample", f"{b.get('total_posts', 0)} posts"),
            ("Median len", f"{b['chars']['median']:.0f} ch"),
            ("p25 – p75", f"{b['chars']['p25']:.0f}–{b['chars']['p75']:.0f} ch"),
            ("Hook median", f"{b['words']['hook_median']:.0f} words"),
            ("Proof rate", f"{b['proof_and_voice']['proof_any_rate']*100:.0f}%"),
            ("Emoji rate", f"{b['hygiene']['emoji_rate']*100:.0f}%"),
            ("Hashtag rate", f"{b['hygiene']['hashtag_rate']*100:.0f}%"),
            ("Single block", f"{b['structure']['single_block_rate']*100:.0f}%"),
        ]
        telemetry_html = (
            "<div class='telemetry'>"
            + "".join(
                f"<div class='stat'><div class='k'>{esc(k)}</div><div class='v'>{esc(v)}</div></div>"
                for k, v in stats
            )
            + "</div>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
  :root {{
    --bg: #0b0b0d;
    --panel: #131317;
    --panel-2: #19191f;
    --ink: #ececef;
    --ink-soft: #9a9aa6;
    --line: rgba(255,255,255,0.09);
    --accent: #f97316;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", system-ui, sans-serif;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 36px 24px 72px;
    background: var(--bg); color: var(--ink);
    font: 14px/1.55 var(--sans);
  }}
  .page {{ max-width: 1240px; margin: 0 auto; }}
  header {{
    border: 1px solid var(--line); background: var(--panel);
    border-radius: 14px; padding: 24px 28px; margin-bottom: 20px;
  }}
  header h1 {{ margin: 0 0 10px; font-size: 26px; font-weight: 600; letter-spacing: -0.02em; }}
  .feels {{ color: #fff; font-size: 15px; margin-bottom: 14px; }}
  .meta-grid {{ display: grid; gap: 6px; font-size: 13px; color: var(--ink-soft); }}
  .meta-grid strong {{ color: var(--ink); font-weight: 500; }}
  .telemetry {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr));
    gap: 10px; margin: 18px 0 0;
  }}
  .stat {{
    background: var(--panel-2); border: 1px solid var(--line);
    border-radius: 10px; padding: 10px 12px;
  }}
  .stat .k {{ font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--ink-soft); }}
  .stat .v {{ font: 600 16px/1.3 var(--mono); margin-top: 3px; color: var(--ink); }}
  .grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
    gap: 18px; align-items: start;
  }}
  .card {{
    background: var(--panel); border: 1px solid var(--line);
    border-radius: 14px; padding: 20px 22px;
  }}
  .card.wide {{ grid-column: 1 / -1; }}
  .card-label {{
    font: 500 11px/1 var(--mono); text-transform: uppercase; letter-spacing: .08em;
    color: var(--accent); margin-bottom: 12px;
  }}
  .strip {{
    display: flex; height: 42px; border-radius: 10px; overflow: hidden;
    border: 1px solid var(--line); margin-bottom: 14px;
  }}
  .band {{
    display: flex; align-items: center; justify-content: center;
    font: 600 12px/1 var(--mono); color: #09090b; min-width: 28px;
  }}
  ul {{ margin: 0; padding-left: 18px; }}
  li {{ margin: 6px 0; color: var(--ink); }}
  .legend {{ list-style: none; padding: 0; }}
  .legend li {{ display: flex; gap: 10px; align-items: baseline; }}
  .legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; flex: 0 0 10px; }}
  .rules-list li {{ font: 400 13px/1.5 var(--mono); margin: 8px 0; }}
  h4 {{ margin: 14px 0 6px; font-size: 13px; color: #fff; font-weight: 600; }}
  p {{ margin: 6px 0; color: var(--ink-soft); }}
  code {{ font: 12px var(--mono); background: var(--panel-2); padding: 2px 5px; border-radius: 4px; color: #fdba74; }}
  pre.snippet {{
    background: var(--panel-2); border: 1px solid var(--line); border-radius: 10px;
    padding: 12px 14px; white-space: pre-wrap; font: 13px/1.5 var(--sans); color: var(--ink);
    margin: 8px 0 12px;
  }}
  blockquote {{
    margin: 8px 0; padding: 8px 12px; border-left: 2px solid var(--accent);
    background: var(--panel-2); border-radius: 0 8px 8px 0; color: var(--ink);
  }}
  .trow {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
    gap: 8px; padding: 6px 0; border-bottom: 1px solid var(--line); font-size: 12px;
  }}
  .tweets-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 14px;
  }}
  .tweet-card {{
    background: var(--panel-2); border: 1px solid var(--line);
    border-radius: 12px; padding: 14px 16px;
  }}
  .tweet-card.reply {{ border-color: rgba(56, 189, 248, 0.25); }}
  .tweet-meta {{
    display: flex; align-items: center; gap: 10px; margin-bottom: 10px;
    font: 500 11px/1 var(--mono); color: var(--ink-soft);
  }}
  .tweet-meta .chars {{ margin-left: auto; color: #fdba74; }}
  .copy-btn {{
    background: transparent; color: var(--ink); border: 1px solid var(--line);
    border-radius: 6px; padding: 4px 8px; font: 500 11px var(--mono); cursor: pointer;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .tweet-body {{
    margin: 0; white-space: pre-wrap; font: 400 14px/1.5 var(--sans); color: var(--ink);
  }}
</style>
</head>
<body>
<div class="page">
  <header>
    <h1>{esc(title)}</h1>
    <div class="feels">{render_inline(fields.get("Feels", ""))}</div>
    <div class="meta-grid">
      <div><strong>Source:</strong> {render_inline(fields.get("Source", ""))}</div>
      <div><strong>Target:</strong> {render_inline(fields.get("Target", ""))}</div>
      <div><strong>Swaps:</strong> {render_inline(fields.get("Swaps", ""))}</div>
      <div><strong>Avoid:</strong> {render_inline(fields.get("Avoid", ""))}</div>
    </div>
    {telemetry_html}
  </header>

  <div class="grid">
    <section class="card">
      <div class="card-label">Rules · Measured constraints</div>
      <ul class="rules-list">{rules_html}</ul>
    </section>

    <section class="card">
      <div class="card-label">Mix · Content ratio</div>
      <div class="strip">{strip_html}</div>
      <ul class="legend">{mix_legend}</ul>
    </section>

    <section class="card">
      <div class="card-label">Lexicon · Register &amp; banned words</div>
      {render_markdown_simple(sections.get("Lexicon", ""))}
    </section>

    <section class="card">
      <div class="card-label">Signature · The unmistakable move</div>
      {render_markdown_simple(sections.get("Signature", ""))}
    </section>

    <section class="card wide">
      <div class="card-label">Cadence · Format scale</div>
      {render_markdown_simple(sections.get("Cadence", ""))}
    </section>

    <section class="card wide">
      <div class="card-label">Elements · Hooks, proof, replies &amp; handoff</div>
      {render_markdown_simple(sections.get("Elements", ""))}
    </section>

    <section class="card wide">
      <div class="card-label">Application · Blind operator posts</div>
      <div class="tweets-grid">{"".join(app_cards)}</div>
    </section>

    <section class="card wide">
      <div class="card-label">Source · Sample ledger</div>
      {render_markdown_simple(sections.get("Source", ""))}
    </section>
  </div>
</div>
<script>
function copyPost(btn) {{
  const pre = btn.closest('.tweet-card').querySelector('.tweet-body');
  navigator.clipboard.writeText(pre.textContent).then(() => {{
    const old = btn.textContent;
    btn.textContent = 'Copied';
    setTimeout(() => btn.textContent = old, 1200);
  }});
}}
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Render an HTML X Taste Canvas.")
    parser.add_argument("taste_md", type=Path, help="Path to taste.md")
    parser.add_argument("--metrics", type=Path, help="Optional path to metrics.json")
    parser.add_argument("--out", type=Path, required=True, help="Output index.html path")
    args = parser.parse_args()

    if not args.taste_md.exists():
        print(f"ERROR: taste.md not found: {args.taste_md}", file=sys.stderr)
        return 2

    md_text = args.taste_md.read_text(encoding="utf-8")
    metrics = json.loads(args.metrics.read_text(encoding="utf-8")) if args.metrics and args.metrics.exists() else None
    out_html = build_html(md_text, metrics)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(out_html, encoding="utf-8")
    print(f"Rendered X Taste Canvas -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
