# Landing Queue, Sibling-Session Awareness, And Batching

Use this reference whenever the client overlay declares a landing queue
(`MODE_QUEUE_TOOL` / `queue.*`) or a repository owns a queue pipeline contract
(`MODE_QUEUE_CONTRACT_PATH`, such as `scripts/release/pipeline_contract.json`).

The goal is simple: serialize shared test/release compute, prevent sibling
sessions from colliding on one checkout or test box, and avoid double-running
expensive full suites when rapid follow-up edits belong in one pass.

## Non-Negotiable Rules

1. **Inspect the queue and sibling sessions before queueing or deploying.**
   Never push, submit, or start a heavy test run blind.
2. **Never bypass a serialized shared runner.** When `MODE_QUEUE_SHARED_RUNNER`
   is declared with `MODE_QUEUE_RUNNER_ISOLATION` prohibiting direct runs, do
   not SSH onto that runner to invoke `make test`, package gates, or container
   teardowns outside the queue. Direct runs race the queue's git checkout and
   database locks and can invalidate an in-flight test suite mid-run.
3. **Separate landing to the protected branch from production release.**
   Default to `MODE_QUEUE_SUBMIT_LAND_COMMAND` (`MODE_QUEUE_DEFAULT_THROUGH`,
   typically Stage 2 qualification only) for ordinary code changes. Run
   `MODE_QUEUE_SUBMIT_RELEASE_COMMAND` only when production release is
   explicitly authorized.
4. **Never supersede or cancel a live production mutation.** Superseding is
   valid for queued or pre-release validation items on the same workstream, not
   an active deploy, migration, backup, or publish.

## Queue And Sibling-Session Preflight

Run these read-only checks before submitting to the queue or starting a release:

1. **Read queue state:** run `MODE_QUEUE_STATUS_COMMAND` (for example
   `<queue-tool> status --json`). Record any `queued`, `stage1`, `stage2`, or
   `releasing` item in this repo or in any sibling repo sharing
   `MODE_QUEUE_SHARED_RUNNER`.
2. **Inspect active sibling sessions:** check your terminal multiplexer or
   session list (for example `ft robot state`) and `git worktree list
   --porcelain` for active writers in the same repo or on the same shared
   runner host.
3. **Check shared-runner occupancy before any unavoidable out-of-band job:**
   if a specialized task (such as packaging a signed artifact) is not yet
   supported by the queue and must touch `MODE_QUEUE_SHARED_RUNNER`, verify
   zero active queue items and zero active runner test processes first, and
   announce the window to active sibling sessions before starting.
4. **Confirm cache and host-load health:** if a fast local Stage 1 check times
   out under heavy host CPU load while another heavy job runs, inspect the step
   log before assuming a code failure and re-queue once load drops.

## Ship Now vs. Batch / Supersede Decision

Decide explicitly before submitting instead of firing one full-suite run per
micro-commit.

### Hard Triggers (Override Score)

- **Ship now (never delay for batching):**
  - active production outage, security/auth/billing breakage, or user-blocking
    hotfix
  - another repo, test, or human review is actively blocked waiting on this
    exact SHA on the protected branch
- **Keep as a solo release unit (never bundle with unrelated work):**
  - destructive or multi-phase schema migration, auth/secret cutover, or high
    blast-radius infra change that needs clean 1-change rollback attribution
- **Never supersede mid-flight:**
  - any item already in `releasing` / production activation, or another
    agent's active work without explicit coordination

### Batching Priority Score

Objective: minimize wasted shared-runner minutes and double-testing without
delaying urgent fixes or tangling unrelated rollback units.

Score four weighted dimensions from 0 to 1000 (0 = strongly favors shipping
solo now; 500 = mixed/moderate; 1000 = strongly favors batching/superseding):

| Dimension | Weight | 0 (Ship now) | 500 (Mixed) | 1000 (Batch / supersede) |
| --- | ---: | --- | --- | --- |
| Urgency and blocker cost | 350 | Urgent fix or blocking downstream work | Normal feature with moderate wait sensitivity | Non-urgent polish, docs, or follow-up cleanup |
| Runner contention and gate cost | 300 | Fast isolated local gate (<= 3 min, no shared runner) | Moderate gate (3-12 min) or light contention | Heavy gate (> 12 min) or contended `MODE_QUEUE_SHARED_RUNNER` |
| Sibling convergence proximity | 200 | No sibling or follow-up edit expected soon | Follow-up likely within 15-30 min | Active sibling commit or own follow-up ready within `MODE_QUEUE_BATCH_WINDOW_MINUTES` |
| Rollback isolation safety | 150 | Schema, auth, or env cutover needing solo rollback | Multi-module behavior change | Independent low-risk code/docs/test edits safe to verify together |

Formula: `batch_score = sum(weight * dimension_score) / 1000`;
`batch_loss = 1000 - batch_score`.

Thresholds:

- **`>= 650` — Batch or supersede:** wait briefly (up to
  `MODE_QUEUE_BATCH_WINDOW_MINUTES`) for an imminent same-repo commit, or
  submit with `MODE_QUEUE_SUPERSEDE_FLAG` so the queue coalesces queued
  revisions on the same branch into one Stage 2 pass.
- **`400-649` — Land now, batch the release:** submit through
  `MODE_QUEUE_DEFAULT_THROUGH` (Stage 2 land to protected branch) so changes
  integrate cleanly, then defer production release until the short burst of
  landings settles into one converged SHA.
- **`< 400` — Ship now:** queue immediately without waiting for siblings.

Anti-gaming: base scores on observed queue status, measured Stage 2 duration
from recent deploy logs, and verified sibling session state — never guesses.
Never batch unrelated risky migrations merely to raise the score.

## Avoiding Double Full-Suite Runs And Cache Starvation

1. **Land slices first, release once:** when several small commits land in a
   short window, let each pass Stage 2 via `MODE_QUEUE_SUBMIT_LAND_COMMAND`
   (fast when test-group caches are warm), then run ONE authorized production
   release (`MODE_QUEUE_SUBMIT_RELEASE_COMMAND`) on the final protected-branch
   SHA.
2. **Reuse authenticated Stage 2 proofs when inputs match:** if a landing
   already produced a valid SHA-bound Stage 2 proof and no source, env, or
   dependency input changed before release, prefer proof reuse or cached group
   verification over repeating an uncached full suite.
3. **Watch for cache starvation on fast-fallback runners:** if a runner uses an
   uncached sharded fallback whenever many test groups miss, verify it has a
   bounded cache-refresh trigger (by consecutive sharded runs or receipt age)
   and deterministic runtime `PATH`/environment pinning so receipts cannot stay
   permanently stale.
4. **Retire temporary worktrees only after landing:** keep the submitted branch
   and worktree intact until the queue reports `landed` (or `verified`) on the
   protected branch, then remove the temporary worktree cleanly.
