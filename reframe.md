# Reframe: skills

_Source description_, from `README.md` ("The Problem" and "The Solution"):

> Most agent setups collapse into one of two bad patterns: giant system prompts that try to do everything; one-off prompt snippets that solve one task once and then disappear. That usually means weak reuse, inconsistent quality, poor discoverability, and no clean place for helper scripts, templates, or private local overlays. This repo is a skill monorepo. Each top-level skill packages a durable workflow in `SKILL.md`, with optional `references/`, `scripts/`, `assets/`, app code, and private skillbox client overlays where needed. Use it when you want agents to follow repeatable operating procedures instead of re-inventing the same workflow on every run.

**What the code actually does.** The repo holds 48 tracked skills in the Agent Skills format. It links them into Claude Code and Codex (`scripts/link-skills.sh`), packages them as `.skill` zips, and resolves per-repo overlay settings into environment variables. Its largest in-house code is `skill-issue/scripts/`. That code mines Claude, Codex and Grok session logs for skill invocations, missed activations, overlapping skills and repeated manual work. It also lints skill structure, scores skill text with a regex rubric, and sorts SKILL.md edits into low, medium and high risk tiers.

Where the description and the code disagree (the code wins):

- The badge says 44 skills. Git tracks 48. `reframe`, `amp-orb`, `suite-refactoring` and `scope-pruner` are missing from the README tables.
- The README names Cursor as a supported agent. `link-skills.sh` only targets `~/.claude/skills` and `~/.codex/skills`.
- "Most skills are plain instruction packs" is true by count: 25 of 48 skills ship no code. It is not true by weight. The repo tracks about 62,600 lines of code against about 47,500 lines of Markdown. One skill, `deep-research-prompt`, holds about 29,000 of those code lines in browser-automation scripts.

## Which problem is this?

The description names three problems in one sentence. They need different builds.

1. **Packaging and distribution.** Term: **Agent Skills format** (a package format). Telling sign: the pain is "I can't install, share or update this procedure." The repo has largely solved this already. It follows an open standard, and every `name` matches its directory with a description under 1,024 characters.
2. **Selection.** Term: **triggering accuracy** (tool selection). Telling sign: the pain is "the right skill existed but never loaded" or "the wrong skill loaded." That is the README's "poor discoverability."
3. **Quality under change.** Term: **regression evals**. Telling sign: the pain is "the skill loaded, but the agent did the job worse than last month" after a skill edit or a model upgrade. That is the README's "inconsistent quality."

**Pick: selection (2), with quality (3) right behind it.** The packaging problem is mostly handed to the standard now. The repo's own code keeps working on selection: `skill_portfolio.py` guesses missed activations from word overlap, and it flags overlapping skills for merging. With 48 skills, about 21,000 characters of descriptions compete for every request in a full install. Selection and quality share one tool, a labeled test set run against the real agent, so the terms below cover both.

## Expert terms

Ranked by how much each would change what gets built.

1. **Trigger eval.** A labeled set of realistic requests, each marked "should trigger" or "should not trigger," run several times each to get a trigger rate per skill.
   - Names: "poor discoverability."
   - Example: the Agent Skills guide [Optimizing skill descriptions](https://agentskills.io/skill-creation/optimizing-descriptions) defines `should_trigger` queries and near-miss negatives. It runs each query several times to get a trigger rate, with a fixed train/validation split.
   - Why it ranks first: it replaces the guessing in `skill_portfolio.py` with a direct measurement.
   - Ask an agent for: "Write 20 trigger queries for `wiki-dry`, with near-misses taken from `wiki`, `wiki-duel` and `wiki-forge`. Run each 3 times and report the false triggers."

2. **Eval harness (tasks, graders, regression vs. capability evals).** An eval harness runs fixed tasks through the agent, scores them with graders, and logs the full transcript. Regression evals should pass close to 100% of the time. Capability evals start low.
   - Names: "inconsistent quality."
   - Example: Anthropic's [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) defines task, grader, transcript, evaluation harness, and capability versus regression evals.
   - Why it ranks here: today `score_skill_contract.py` scores the text of a skill, not what the agent did. A harness scores outcomes.
   - Ask an agent for: "Give `commit` five fixed tasks with code-based graders, and fail if the regression pass rate drops below 100%."

3. **Progressive disclosure.** An agent loads only each skill's name and description at startup. It loads the body when the skill activates, and loads files under `references/` only when the body points to them.
   - Names: "giant system prompts that try to do everything."
   - Example: the [Agent Skills specification](https://agentskills.io/specification) lists the three levels (about 100 tokens, under 5,000 tokens, as needed) and says "Keep your main `SKILL.md` under 500 lines."
   - Why it ranks here: nine skills break that limit. `divide-and-conquer/SKILL.md` has 2,269 lines and `skill-issue/SKILL.md` has 1,227.
   - Ask an agent for: "Split `divide-and-conquer/SKILL.md` below 500 lines. Move the branch detail into `references/` and keep every trigger and stop rule in the body."

4. **Tool selection under prompt bloat.** As the list of available tools grows, the model picks the right one less often. Retrieving a short list before the model chooses can restore accuracy.
   - Names: "poor discoverability" at catalog scale.
   - Example: [RAG-MCP](https://arxiv.org/abs/2505.03275) names "prompt bloat and selection complexity." It reports that retrieval more than triples tool-selection accuracy (43.13% vs. 13.62%).
   - Why it ranks here: it tells you whether to keep adding skills or to add bundles and retrieval.
   - Ask an agent for: "Run the trigger eval with 10, 25 and all 48 skills installed, and plot accuracy against catalog size."

5. **Prompt regression testing in CI.** Every change to a prompt runs the eval suite before merge, and the change is blocked if scores drop.
   - Names: "inconsistent quality," plus what `skill_risk_classifier.py` tries to guard with risk tiers.
   - Example: promptfoo's [CI/CD integration](https://www.promptfoo.dev/docs/integrations/ci-cd/) is built to "Catch regressions early - Test prompt changes before they reach production."
   - Why it ranks here: the risk tiers become a measured gate, not a human flip.
   - Ask an agent for: "On any diff to a `SKILL.md`, run that skill's trigger and task evals, and post the before/after table."

6. **Trace (with GenAI semantic conventions).** A trace is a structured record of one agent run, with a named span for each model call, tool call and skill load.
   - Names: nothing in the description. This is code-only: `skill-issue/scripts/lib/skill_review.py` hand-parses three vendors' log formats.
   - Example: OpenTelemetry's [GenAI execute-tool conventions](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md) define a "load skill" span and attributes such as `gen_ai.skill.name` and `gen_ai.skill.resource.name`.
   - Why it ranks here: one normalized trace schema replaces three parsers and the "Using <skill>" text marker the review tools grep for.
   - Ask an agent for: "Normalize the Claude, Codex and Grok transcripts into spans with `gen_ai.skill.name`, then rebuild `review_skill_usage.py` on top of them."

7. **Semantic versioning (a declared public API).** Version numbers tell dependents whether a change breaks them, but only once the interface they depend on has been declared.
   - Names: "small, composable units." Eight skills declare `depends_on`, and `check_skill_deps.py` already diffs their interfaces.
   - Example: [Semantic Versioning 2.0.0](https://semver.org/) says "Software using Semantic Versioning MUST declare a public API."
   - Ask an agent for: "Define the public interface of `describe` and `commit` (phases, commands, file paths), add a version, and make `check_skill_deps.py` require a major bump when that interface drifts."

8. **Prompt optimization.** Software rewrites the instructions, scores each variant against a metric on training examples, and keeps the best one.
   - Names: `score_skill_contract.py`, which checks whether a skill has a "scoring/loss model." This is code, not the description.
   - Example: DSPy's [GEPA optimization guide](https://dspy.ai/current/getting-started/gepa-optimization/): "We give DSPy a training set and a metric."
   - Why it ranks here: it only pays once terms 1 and 2 exist.
   - Ask an agent for: "Use the `wiki-dry` trigger eval as the metric and search description variants under 1,024 characters. Pick the winner by validation pass rate."

9. **Skill library.** A growing store of verified, reusable behaviors that an agent retrieves by description and composes. New skills are added only after they pass a check.
   - Names: "packages a durable workflow." `skill_portfolio.py` already proposes new skills from repeated manual workflows.
   - Example: [Voyager](https://arxiv.org/abs/2305.16291) keeps "an ever-growing skill library of executable code for storing and retrieving complex behaviors."
   - What it adds: a skill is admitted only after self-verification.
   - Ask an agent for: "For each skill proposed by `generate_skill_portfolio_opportunities.py`, write two passing eval tasks before creating it."

10. **Base and overlay.** A public base never knows about its overlays, and each overlay declares only its changes on top of the base.
    - Names: "private local overlays."
    - Example: the Kubernetes [Kustomize docs](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/): "A base has no knowledge of an overlay and can be used in multiple overlays."
    - Why it ranks low: this mostly renames what `manage_overlays.py` already does. It still adds one rule: no public skill should hard-code knowledge of a specific overlay.
    - Ask an agent for: "Grep the public skills for overlay-specific names or paths and move them into overlay sections."

11. **Context rot.** Model accuracy drops as input grows, even on simple tasks, and even when the window is far from full.
    - Names: "too much context" in the "giant system prompts" pattern.
    - Example: Chroma's report [Context Rot: How Increasing Input Tokens Impacts LLM Performance](https://www.trychroma.com/research/context-rot): "model performance consistently degrades with increasing input length."
    - Why it ranks last: it is the reason behind term 3, not a separate build.
    - Ask an agent for: "Run the `skill-issue` task evals with the full 1,227-line body and with a split body, and compare pass rates."

## Neighboring fields

**Information retrieval (search relevance).**
- What carries over: user requests are queries, skill descriptions are documents, and session logs are query logs. Search teams judge relevance against labeled sets, use hard negatives, and track precision and recall. That is exactly a trigger eval.
- Where it breaks: you cannot tune the ranker, because the ranker is the model. You can only edit the documents. Results also vary from run to run. And the model may skip every skill when a task looks easy.
- Terms that come back: trigger eval, tool selection under prompt bloat, prompt optimization.

**Package management.**
- What carries over: a manifest, versions, a dependency graph, a registry, and "link a local checkout for development" (`link-skills.sh` works like `npm link`).
- Where it breaks: the runtime is a model, so compatibility cannot be type-checked. A skill with a broken dependency still "runs" and quietly does worse. The platform also changes under you: a model upgrade changes behavior when no file changed.
- Terms that come back: semantic versioning, prompt regression testing in CI.

**Operations runbooks and checklists (SRE, aviation).**
- What carries over: these are procedures written for a reader under load. Each has a clear trigger condition. Short checklists beat manuals. Runbooks rot unless someone exercises them on a schedule.
- Where it breaks: a human learns and remembers, while the agent rereads from zero every run and pays context for every word. A human can also ask the author what a step meant.
- Terms that come back: progressive disclosure, context rot, eval harness (drills are evals).

## What you didn't mention but should care about

- **Skill supply-chain security.** A study of 31,132 marketplace skills found "26.1% of skills contain at least one vulnerability." It also found skills that bundle scripts "2.12x more likely to contain vulnerabilities" ([Agent Skills in the Wild](https://arxiv.org/abs/2601.10338)). Here, 23 skills ship scripts and `--all` installs them all. `skill_risk_classifier.py` checks only your own diffs, not what users install.
- **Model drift.** Recent commits change default models. Every model change is an untested change to all 48 skills until regression evals exist.
- **Startup cost of the full catalog.** About 21,000 characters of descriptions load into every session after `--all`. That cost is paid before any skill helps.
- **Self-collision.** Families like `wiki` / `wiki-dry` / `wiki-duel` / `wiki-forge` and the `domain-*` skills are each other's near-miss negatives. Test them as a group.
- **Cross-runtime behavior.** `disable-model-invocation` is a Claude Code field, and `agents/openai.yaml` is for Codex. The same skill can trigger differently on each runtime, and Cursor support is claimed but not wired. Run evals per runtime.
- **Transcript privacy.** The review tools read full session logs. Any eval set built from them must be scrubbed before it lands in this public repo.
- **Doc drift.** The skill count, the missing README rows and the Cursor claim are already stale. A check that counts tracked `SKILL.md` files against the README would keep them honest.

## Rewritten description

> Agent setups fail in two ways: one giant system prompt that loads everything (context rot), or loose prompt snippets that never get reused. This repo is a skill library in the Agent Skills format. Each skill is a `SKILL.md` built for progressive disclosure, with optional `references/`, `scripts/` and `assets/`. Private settings live in overlays on top of a public base. The hard problems are selection and regression. Does the right skill trigger, measured by trigger evals with near-miss negatives? Does it still do the job after a skill edit or a model upgrade, measured by regression evals in CI over normalized traces? Skills that others depend on declare a versioned public interface.
