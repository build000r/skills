# build000r/skills

<p align="center">
  <img alt="Catalog" src="https://img.shields.io/badge/catalog-48_skills-111111?style=for-the-badge" />
  <img alt="Works with Claude Code, Codex, and Cursor" src="https://img.shields.io/badge/agents-Claude_Code%20%7C%20Codex%20%7C%20Cursor-2f6feb?style=for-the-badge" />
  <img alt="Licensing is skill-specific" src="https://img.shields.io/badge/license-skill--specific-6b7280?style=for-the-badge" />
</p>

<p align="center">
  Reusable agent workflows for planning, verification, coding, operations, and content.
</p>

<p align="center">
  Install the full tracked catalog with:
</p>

```bash
npx skills add build000r/skills --all
```

## TL;DR

### The Problem

Most agent setups collapse into one of two bad patterns:

- giant system prompts that try to do everything
- one-off prompt snippets that solve one task once and then disappear

That usually means weak reuse, inconsistent quality, poor discoverability, and
no clean place for helper scripts, templates, or private local overlays.

### The Solution

This repo is a skill monorepo. Each top-level skill packages a durable workflow
in `SKILL.md`, with optional `references/`, `scripts/`, `assets/`, app code, and
private skillbox client overlays where needed.

Use it when you want agents to follow repeatable operating procedures instead of
re-inventing the same workflow on every run.

### Why Use This Repo?

| Need | What this repo gives you |
| --- | --- |
| Reusable engineering workflows | Skills for planning, review, reproduction, mutation testing, and commits |
| Structured local context | Skillbox client overlays for skills that need private portfolio, repo, or deployment context |
| Deterministic helpers where prompts are not enough | App-backed helpers can live beside the monorepo when they need their own runtime or release cadence |
| Pick-your-surface installs | Install one skill, a lane, the whole catalog, or symlink a local checkout |
| Honest boundaries | Skill-specific licensing, local package builds, and explicit limitations |

## Quick Example

The fastest way to get value is to install a few workflows you will actually use:

```bash
# Install a small engineering stack from GitHub
npx skills add build000r/skills -s describe
npx skills add build000r/skills -s reproduce
npx skills add build000r/skills -s commit

# Clone the repo locally if you want to inspect or iterate on the skills
git clone git@github.com:build000r/skills.git
cd skills

# Link the local checkout into Claude + Codex
./scripts/link-skills.sh

# Add a private client overlay for skills that need local context
# (writes ~/repos/skillbox-config/clients/my-portfolio/overlay.yaml, then fill in your project paths)
python3 skill-issue/scripts/manage_overlays.py --config-root ~/repos/skillbox-config/clients \
  create --client-id my-portfolio --cwd ~/repos

# If you use the sibling clawgs repo locally, install and verify it separately
../clawgs/scripts/install.sh
../clawgs/scripts/check.sh
```

## Local Checks

```bash
make test
make coverage.xml
make crap
```

`make coverage.xml` keeps the normal pytest lane intact while writing the
machine-readable coverage artifact used by the CRAP hotspot analyzer.

## Design Philosophy

### 1. Workflows, Not Prompt Scrapbooks

Each skill is meant to encode a repeatable decision process, not just a catchy
prompt. The point is to preserve operating discipline.

### 2. Prompt First, Runtime When Necessary

Most skills are plain instruction packs. When deterministic behavior matters,
the repo allows app-backed helpers, scripts, or asset bundles to sit beside the
workflow.

### 3. Public Core, Private Overlays

Tracked files stay reusable. Local portfolio paths, internal domains, server
IPs, or customer-specific rules belong in skillbox client overlays (`skillbox-config/clients/{client}/overlay.yaml`).

### 4. Small, Composable Units

The default install surface is the set of tracked top-level directories that
contain `SKILL.md`. You can install one skill, a lane, or the full catalog.

## Comparison

| Approach | Good for | Breaks down when | Why this repo exists |
| --- | --- | --- | --- |
| Ad-hoc prompt snippets in notes | Tiny one-off tasks | Nothing is standardized, searchable, or reusable | Skills give each workflow a stable home |
| One giant agent prompt | Opinionated personal setup | Too much context, weak discoverability, hard to maintain | Each workflow becomes independently installable |
| Full custom app/plugin only | Deterministic heavy lifting | Overkill for mostly-instructional workflows | Skills keep the simple cases lightweight |
| This repo | Agent workflows with optional code, templates, and private overlays | You still need skillbox client overlays for context-heavy skills | Best middle ground for reusable agent operations |

## Skill Lanes

### Engineering And Workflow

| Skill | What it does |
| --- | --- |
| [`ask-cascade`](./ask-cascade/) | Orders user-facing questions from high-level dependencies down to details |
| [`audit-plans`](./audit-plans/) | Audits plans, order, focus, and backlog state |
| [`build-vs-clone`](./build-vs-clone/) | Decides whether work belongs in an existing repo, shared home, or new build |
| [`claude-clone`](./claude-clone/) | Recreates features from high-signal upstream tools by minimal porting |
| [`cli-ergonomics`](./cli-ergonomics/) | Builds and reviews agent-facing CLIs for compact shell UX |
| [`codex-tmux`](./codex-tmux/) | Runs Codex in persistent tmux sessions for long jobs |
| [`commit`](./commit/) | Batches working changes into clean, high-level commits |
| [`crap`](./crap/) | Ranks risky hotspots with CRAP-style scoring |
| [`describe`](./describe/) | Turns bugs or features into pass/fail test cases before patching |
| [`dev-sanity`](./dev-sanity/) | Checks local dev ecosystem health across services and logs |
| [`divide-and-conquer`](./divide-and-conquer/) | Splits complex work into parallel, non-overlapping sub-agents |
| [`domain-planner`](./domain-planner/) | Plans multi-repo domain slices and implementation contracts |
| [`domain-reviewer`](./domain-reviewer/) | Audits live work against a plan and retires completed slices |
| [`domain-scaffolder`](./domain-scaffolder/) | Scaffolds backend or frontend domain code from accepted slice plans |
| [`drift-detector`](./drift-detector/) | Detects UI drift and produces ranked consolidation plans |
| [`eli-me-maker`](./eli-me-maker/) | Creates a private `eli-me` skill for personalized explanation preferences |
| [`escalate`](./escalate/) | Routes strategic calls through bounded external-reality checks |
| [`ios-surface-hardening`](./ios-surface-hardening/) | Hardens SwiftUI iOS surfaces with shared visual language and analytics contracts |
| [`lube`](./lube/) | Runs friction-removal retrospectives for agent sessions |
| [`mmdx-registry-usage-audit`](./mmdx-registry-usage-audit/) | Audits MMDX index freshness, tracker placement, chart links, and preflight validity |
| [`mutate`](./mutate/) | Runs mutation testing and triages surviving mutants |
| [`oss-doc-audit`](./oss-doc-audit/) | Audits public docs for drift, grades OSS readiness, and builds ranked cleanup queues |
| [`prompt-reviewer`](./prompt-reviewer/) | Scores prompting quality from Claude/Codex session history |
| [`reframe`](./reframe/) | Teaches the expert terms for what you are building and rewrites your description with them (explicit `/reframe` only) |
| [`reproduce`](./reproduce/) | Uses a command-first QA ladder before handing testing back |
| [`scope-pruner`](./scope-pruner/) | Judges features against the project vision and recommends keep, sharpen, park, or cut |
| [`skill-issue`](./skill-issue/) | Creates, validates, improves, and packages skills |
| [`skill-registry-usage-audit`](./skill-registry-usage-audit/) | Audits skill manifests, skill-repos.yaml, SBP/MCP visibility, bundles, and placement scope |
| [`skillbox-quickstart`](./skillbox-quickstart/) | Assesses environments and provisions working skillbox setups |
| [`smart`](./smart/) | Chooses the single highest-leverage next move or goal contract from repo evidence |
| [`suite-refactoring`](./suite-refactoring/) | Moves a test suite from a serial baseline toward safe parallelism without weakening assertions |
| [`wiki`](./wiki/) | Maintains a Karpathy-style LLM Wiki in an Obsidian vault |
| [`wiki-dry`](./wiki-dry/) | Applies DRY refactoring to wiki concepts and skill bundles |
| [`wiki-duel`](./wiki-duel/) | Runs adversarial idea generation grounded in wiki context |
| [`wiki-forge`](./wiki-forge/) | Stress-tests the highest-lever wiki concept adversarially |

### Domain Slice Loop

The `domain-*` family works best as a two-layer system:

- **Planning layer**: [`domain-planner`](./domain-planner/) defines the slice, locks the contract, and settles the Core Value Gate.
- **Execution layer**: the slice's `br` epic and child issues, [`divide-and-conquer`](./divide-and-conquer/), [`describe`](./describe/), [`commit`](./commit/), and [`domain-reviewer`](./domain-reviewer/) walk that accepted slice to done. `WORKGRAPH.md` is only an optional generated view of Beads state.

The important boundary is this: once the plan is accepted, execution should stop re-litigating the 80/20 slice. Core value discipline belongs in planning. Execution should focus on sequencing, implementation, validation, and audit.

#### Who Owns What

| Tool | Job in the loop |
| --- | --- |
| [`domain-planner`](./domain-planner/) | Creates the 6 plan files, runs deep review plus the fresh-worker plan quality loop to `100/100`, then mints a `br` epic with child issues for post-sign-off execution |
| `br` epic + child issues | Durable execution graph, ready frontier, ownership, dependencies, validation, and risk gates |
| `WORKGRAPH.md` | Optional rendered view of the `br` epic; never scaffolded or edited as source state |
| [`divide-and-conquer`](./divide-and-conquer/) | Reads the current ready frontier from `br ready --json` / `br scheduler --json`, launches safe swarm waves, and handles the final integration review |
| [`describe`](./describe/) | Tightens one fuzzy node when its completion rule or validation path is still ambiguous |
| [`commit`](./commit/) | Leaves a clean checkpoint after the reviewed wave |
| [`domain-reviewer`](./domain-reviewer/) | Audits the implemented slice against the accepted plan and writes `AUDIT_REPORT.md` |

#### Flow

```text
[H] user request / slice intent
              |
              v
        [A] domain-planner
              |
              |  6 plan files + Core Value Gate + quality loop
              v
      [H] accept plan / save location
              |
              v
    [A] domain-planner -> br epic + child issues
              |
              v
      [A] br ready frontier only
              |
              v
      [A] divide-and-conquer
              |
              +---- fuzzy node? ---- yes ---> [H] describe that node
              |                                 |
              |                                 v
              |<--------------------------------+
              |
              v
         [A] execution wave
              |
              v
      [A] divide-and-conquer review wave
              |
              v
            [A] commit
              |
              v
      [A] update br issues / close completed nodes
              |
      more ready nodes?
         |           |
        yes          no
         |           |
         v           v
   loop next wave   [A] domain-reviewer
                          |
                          v
                    AUDIT_REPORT.md
                          |
                 findings / blocked risk?
                          |
                   yes -> [H] triage / answer
                          |
                          v
                   add remediation nodes
                          |
                          +----> back to ready frontier
```

#### Human-In-The-Loop Touchpoints

- **Slice intent**: only when the requested slice or business value is unclear.
- **Planning ambiguity**: real scope or contract decisions during `domain-planner`.
- **Plan acceptance**: `planned/` vs `released/`, after which the planning contract is considered settled.
- **Node-level ambiguity**: use [`describe`](./describe/) only when one `br` child issue still has fuzzy acceptance criteria or validation notes.
- **Audit or risk escalation**: re-enter only when [`domain-reviewer`](./domain-reviewer/) finds a real blocker, risk gate, or unresolved tradeoff.

#### Short Mental Model

```text
human decides the slice
agents execute the accepted slice
human re-enters only for ambiguity, risk, or escalation
```

### Ops And Operator Tools

| Skill | What it does |
| --- | --- |
| [`amp-orb`](./amp-orb/) | Launches, continues, and polls Amp Orb (E2B cloud sandbox) threads and delivers files to them |
| [`deploy`](./deploy/) | Deploys, debugs, and operates multi-service infrastructure with mode-driven safety rails |
| [`hire-human-operator`](./hire-human-operator/) | Decides when to book the human operator for expert help |
| [`spaps-feedback`](./spaps-feedback/) | Pulls and triages user-reported issues from the SPAPS platform |
| [`ssh-info`](./ssh-info/) | Provides mode-driven server connection references and targeted live status checks |

### Tooling, Docs, And Creative Systems

| Skill | What it does |
| --- | --- |
| [`chart-crimes`](./chart-crimes/) | Builds persuasion-forward charts that keep underlying numbers honest |
| [`deep-research-prompt`](./deep-research-prompt/) | Builds Oracle-ready Deep Research and image-creation prompts for external research tools, ChatGPT image generation, visual reference sheets, and "make a prompt for another agent" handoffs; its bundled scripts can also ask GPT-5 Pro directly and execute Deep Research runs |
| [`mmdx`](./mmdx/) | Authors, encodes, stacks, and previews Mermaid/MMDX diagrams |
| [`project-status-mmdx`](./project-status-mmdx/) | Builds and updates repo-local linked MMDX "where are we" project-status stacks, then publishes them to the operator's mmdx account |
| [`remotion`](./remotion/) | Encodes practical Remotion guidance for React video work and SVG-first motion architecture |
| [`research-paper`](./research-paper/) | Produces dense research pages plus social companions |
| [`shadcn-data-table`](./shadcn-data-table/) | Designs data-intensive shadcn/ui tables with UX-grounded column plans |
| [`trend-to-content`](./trend-to-content/) | Turns search and social trends into research, PSEO, and video ideas |

`clawgs` now lives as a sibling repo at `../clawgs/` when you need the Rust-backed
log extraction and thought-emission helper.

## Installation

### 1. Install The Full Tracked Catalog

This installs the tracked top-level directories that contain `SKILL.md`.

```bash
npx skills add build000r/skills --all
```

### 2. Install Only What You Need

```bash
npx skills add build000r/skills -s describe
npx skills add build000r/skills -s reproduce
npx skills add build000r/skills -s commit
```

### 3. Install By Lane

Engineering core:

```bash
for skill in \
  crap \
  mutate \
  ask-cascade \
  commit \
  describe \
  divide-and-conquer \
  domain-planner \
  domain-reviewer \
  domain-scaffolder \
  reproduce \
  skill-issue
do
  npx skills add build000r/skills -s "$skill"
done
```

Install only `domain-scaffolder`.

Tooling:

```bash
for skill in \
  deep-research-prompt \
  prompt-reviewer 
do
  npx skills add build000r/skills -s "$skill"
done
```

Install `clawgs` separately from the sibling checkout when you need it locally:

```bash
../clawgs/scripts/install.sh
../clawgs/scripts/check.sh
```

### 4. Use A Local Checkout During Development

```bash
git clone git@github.com:build000r/skills.git
cd skills
./scripts/link-skills.sh
```

That script creates or updates symlinks in:

- `~/.claude/skills/`
- `~/.codex/skills/`

You can also point it at a checkout explicitly:

```bash
./scripts/link-skills.sh /path/to/skills
```

### 5. Build `.skill` Artifacts Locally

Packaged `.skill` files are generated locally and ignored by git. Build them
from the source checkout when you need a distributable artifact:

```bash
python3 skill-issue/scripts/package_skill.py describe ./dist
```

```bash
ls dist/*.skill
```

Do not expect a public clone to contain prebuilt `dist/*.skill` files. The
source directories are the install surface.

## Quick Start

1. Install one or two skills you will genuinely use.
2. Clone the repo if you want local inspection, editing, or symlinked dev.
3. Run [`scripts/link-skills.sh`](./scripts/link-skills.sh) to point Claude and Codex at your checkout.
4. If a skill needs private context, create a client overlay in `skillbox-config/clients/{client}/overlay.yaml` and fill it in.
5. If a skill ships app code, run its own install and check scripts after linking.

## Command Reference

| Command | What it does | Example |
| --- | --- | --- |
| `npx skills add build000r/skills --all` | Installs the full tracked catalog | `npx skills add build000r/skills --all` |
| `npx skills add build000r/skills -s <skill>` | Installs one named skill | `npx skills add build000r/skills -s describe` |
| `./scripts/link-skills.sh` | Symlinks top-level skills from a local checkout into Claude and Codex | `./scripts/link-skills.sh` |
| `./scripts/link-skills.sh /path/to/skills` | Links a different checkout path explicitly | `./scripts/link-skills.sh ~/repos/skills` |
| `./scripts/link-skills.sh --skill <skill>` | Links only one skill | `./scripts/link-skills.sh --skill describe` |
| `./scripts/link-skills.sh --replace-copies` | Moves existing non-symlink installs to `NAME.bak.TIMESTAMP`, then links | `./scripts/link-skills.sh --replace-copies` |
| `python3 skill-issue/scripts/manage_overlays.py <cmd>` | Lists, validates, creates, or matches client overlays (`list`, `validate`, `create`, `match`, `migrate`) | `python3 skill-issue/scripts/manage_overlays.py match --cwd ~/repos/my-project` |
| `../clawgs/scripts/install.sh` | Installs the sibling `clawgs` helper app | `../clawgs/scripts/install.sh` |
| `../clawgs/scripts/check.sh` | Verifies the sibling `clawgs` install | `../clawgs/scripts/check.sh` |
| `python3 skill-issue/scripts/package_skill.py <skill> ./dist` | Builds a local `.skill` package | `python3 skill-issue/scripts/package_skill.py describe ./dist` |
| `ls dist/*.skill` | Shows locally generated packaged artifacts | `ls dist/*.skill` |

## Configuration

There is no single repo-wide config file.

Most skills are usable immediately after install. The ones that need private
local knowledge use skillbox client overlays, defined in
`skillbox-config/clients/{client}/overlay.yaml` in the current directory or any
parent. The overlay whose `client.context.cwd_match` is the longest prefix of
the current directory wins.

Example client overlay:

```yaml
# skillbox-config/clients/my-portfolio/overlay.yaml

# Example private overlay for skills that need repo or portfolio context.
version: 1
client:
  id: my-portfolio
  label: My Portfolio
  default_cwd: ~/repos
  repos:
    - id: product-repo
      path: ~/repos/product-repo
    - id: marketing-repo
      path: ~/repos/marketing-repo
  context:
    cwd_match:
      - ~/repos
```

Skill-specific settings live under `client.context` (for example `plans`,
`deploy`, or `oracle`). Check an overlay root with
`python3 skill-issue/scripts/manage_overlays.py --config-root <clients-dir> validate`.

Skills that commonly rely on client overlays include:

- [`build-vs-clone`](./build-vs-clone/)
- [`deploy`](./deploy/)
- [`dev-sanity`](./dev-sanity/)
- [`audit-plans`](./audit-plans/)
- [`domain-planner`](./domain-planner/)
- [`domain-reviewer`](./domain-reviewer/)
- [`domain-scaffolder`](./domain-scaffolder/)
- [`mmdx-registry-usage-audit`](./mmdx-registry-usage-audit/)
- [`prompt-reviewer`](./prompt-reviewer/)
- [`research-paper`](./research-paper/)
- [`skill-registry-usage-audit`](./skill-registry-usage-audit/)
- [`ssh-info`](./ssh-info/)
- [`trend-to-content`](./trend-to-content/)

## Architecture

```text
                    GitHub repo / local checkout
                               |
                               v
        +--------------------------------------------------+
        | top-level skill directories with SKILL.md        |
        | ask-cascade/  describe/  deploy/  divide-and-conquer/ ...|
        +--------------------------------------------------+
             |                |                 |
             |                |                 |
             v                v                 v
      references/        scripts/         assets/ or app code
   templates, docs    install/check      templates and
   examples, guides   helpers, glue      helper scripts
             \                |                 /
              \               |                /
               +--------------+----------------+
                              |
                              v
                    agent runtime loads skill
                  (Claude Code / Codex / Cursor)
                              |
                              v
          optional client overlay from skillbox-config/clients/
                              |
                              v
               repeatable workflow with repo-specific context
```

## Repo Patterns

### Standard Skill Pack

```text
some-skill/
├── SKILL.md
├── references/
├── scripts/
└── assets/
```

`_shared/` is not a skill. It holds references (such as the Beads and
orchestration contracts) and helper scripts that `divide-and-conquer`, the
`domain-*` skills, and `ssh-info` link to.

### App-Backed Skill Repo

`clawgs` now lives as a sibling repo at `../clawgs/`:

```text
../clawgs/
├── SKILL.md
├── Cargo.toml
├── src/
├── tests/
└── scripts/
```

## Troubleshooting

### `npx skills add build000r/skills --all` did not install everything I see locally

`--all` installs the tracked top-level directories that contain `SKILL.md`. It
does not promise every private, gitignored, or incubating directory from a
developer's local checkout.

### `link-skills.sh` says a destination already exists and is not a symlink

The script intentionally skips non-symlink targets in `~/.claude/skills/` or
`~/.codex/skills/`. Rename or remove the existing directory, then run the
script again, or rerun it with `--replace-copies` to move the existing copy to
`NAME.bak.TIMESTAMP` first.

### A skill asks for a client overlay I do not have

Create a client overlay at `skillbox-config/clients/{client}/overlay.yaml`
and fill in your private context. Some skills ship a `references/mode-template.md`
that shows the expected fields (several still describe the older `modes/` layout).

### An app-backed skill still does not work after linking

Linking only exposes the skill directory to the agent. App-backed skills may
need their own install and verification steps. For the sibling `clawgs` repo, run:

```bash
../clawgs/scripts/install.sh
../clawgs/scripts/check.sh
```

### I want packaged artifacts for every skill

That is not the current shape of the repo. `dist/` is a local generated output
directory and is not tracked in the public clone. Use the GitHub install path,
local symlink workflow, or `skill-issue/scripts/package_skill.py` to build the
artifacts you need.

## Limitations

- This is a mixed-mode monorepo, not a polished package registry or docs site.
- Some skills depend on private local context, so they are incomplete until you add a skillbox client overlay.
- Some skills are personal or operator-heavy by design and may not generalize cleanly outside the author's environment.
- Packaged `.skill` builds are local generated artifacts, not tracked source.
- Licensing is skill-specific rather than centrally normalized.
- The contribution policy is intentionally closed.

## FAQ

### Is this a prompt library?

Not really. The repo is closer to an operations catalog for agents. Many skills
ship references, scripts, assets, client overlay templates, or app code next to the core
instructions.

### What is the install surface?

The default public install surface is the set of tracked top-level directories
that contain `SKILL.md`.

### Do I need the whole repo?

No. Installing a few skills you actually use is usually better than installing
everything blindly.

### When should I clone the repo locally?

Clone it when you want to inspect instructions, edit a skill, symlink a local
checkout into Claude/Codex, or work on app-backed helpers.

### What are client overlays for?

They hold private local context such as repo maps, domains, deployment notes,
or portfolio rules that should not live in the tracked public skill files.
Client overlays are managed through skillbox at
`skillbox-config/clients/{client}/overlay.yaml`.

### Are these skills only for Codex?

No. The repo is meant to work with Claude Code, Codex, Cursor, and similar
agentic environments.

### Is there one license for the whole repo?

No. Check each skill directory's frontmatter plus any bundled `LICENSE` or
`LICENSE.txt` file before redistributing or packaging it.

## About Contributions

> *About Contributions:* Please don't take this the wrong way, but I do not accept outside contributions for any of my projects. I simply don't have the mental bandwidth to review anything, and it's my name on the thing, so I'm responsible for any problems it causes; thus, the risk-reward is highly asymmetric from my perspective. I'd also have to worry about other "stakeholders," which seems unwise for tools I mostly make for myself for free. Feel free to submit issues, and even PRs if you want to illustrate a proposed fix, but know I won't merge them directly. Instead, I'll have Claude or Codex review submissions via `gh` and independently decide whether and how to address them. Bug reports in particular are welcome. Sorry if this offends, but I want to avoid wasted time and hurt feelings. I understand this isn't in sync with the prevailing open-source ethos that seeks community contributions, but it's the only way I can move at this velocity and keep my sanity.

## License

Licensing is skill-specific. Check each skill directory's frontmatter and any
bundled `LICENSE` or `LICENSE.txt` file before redistributing, packaging, or
embedding a skill elsewhere.
