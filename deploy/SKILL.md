---
name: deploy
description: Deploy, rollback, debug, and operate Docker or VPS stacks, Pages or edge frontends, packages, and app-store releases using a skillbox client overlay. Complete project deployments across all declared machines unless the user narrows the target scope. Also coordinate serialized landing queues, sibling-session batching, and repo-owned local self-test and self-release paths that move avoidable build, test, and deploy work off paid GitHub Actions. Use when deploying code, updating all machines to the latest release, queueing or batching landings across active agent sessions, reducing Actions spend, creating a self-deploy or self-test path, checking health, reviewing logs, comparing env rollout plans, validating package publishing, or working in SSH dev environments where production constraints matter.
---

# Deploy

Operate a live stack without hardcoding one portfolio's topology into the tracked skill.

Start the first progress update with:

`Using deploy to load the client overlay, choose the local self-release or operational branch, run preflight, and execute the smallest safe step.`

## Use This For

- Deploys, rollbacks, migrations, and post-deploy verification
- Local self-test and self-release design or cutover from paid push-triggered Actions
- Production debugging, health checks, backups, env drift checks, and restart decisions
- Pages or edge-frontdoor deploys that sit in front of API services
- Package-registry and app-store release validation
- SSH dev work under `<ssh-dev-root>/*` where deploy context and prod safety rules matter

## Do Not Use This For

- Pure connection lookup with no operational action
- Generic product planning or implementation design
- Local-only debugging when no deploy, infra, or shared runtime concern is involved

## Client Overlay Contract

This skill is public and generic. Real topology belongs in
`skillbox-config/clients/{client}/overlay.yaml`; do not use legacy private modes.

Load release context before execution (diagnostics may omit `--require-release`):

```bash
# Set from the actual loaded skill path, including project-scoped installations.
SKILL_DIR="<directory containing this SKILL.md>"
mode_exports="$(python3 "$SKILL_DIR/scripts/select_mode.py" "$PWD" --require-release --format shell)" || exit $?
eval "$mode_exports"
```

`select_mode.py` resolves the matching client overlay, then narrows the deploy
payload to the current repo when the overlay carries a shared `deploy.services`
or `deploy.packages` portfolio. The emitted `MODE_*` vars should describe the
repo under the current cwd, not the entire portfolio.

Strict release selection refuses missing, ambiguous or stale context with no
exports. Diagnostic selection (omit `--require-release`) can print:

- read-only probe output for inferable values such as `repo_slug`, compose
  services, and CI workflow path
- a valid `overlay.yaml` stub you can paste into `skillbox-config/clients/{id}/overlay.yaml`
- the bootstrap command for `manage_overlays.py create`

If you need to bootstrap a new overlay directly:

```bash
python3 ~/.claude/skills/skill-issue/scripts/manage_overlays.py create --client-id {CLIENT_ID} --cwd "$PWD" --json
```

Then re-resolve deploy context. Do not guess hosts, repo paths, or deploy
roots.

See [references/mode-template.md](references/mode-template.md) for the overlay
key reference.

## Local Self-Release Is The Default

For build, test, and production release work, prefer one repo-owned command such
as `make release` or `scripts/release/self-release.sh` on a trusted release host.
GitHub remains the source forge; paid push-triggered Actions is not the default
build or deploy machine.

Read [references/self-release.md](references/self-release.md) before creating or
converting a release lane. Its load-bearing invariants are:

1. release a clean detached full SHA from the documented protected ref
2. run the canonical full gate for that exact SHA; do not trust a bypassable hook alone
3. build once and deploy the exact gated artifact
4. transport directly by authenticated SSH, immutable registry digest, provider CLI, or store API
5. never rebuild on the production host
6. prove local credentials with a real release before removing the last automatic deploy trigger
7. close with behavior proof, state proof, a release manifest, retained artifacts, and a compatible rollback path

Preserve the tested inputs when moving from push validation into native release
setup, as detailed in the canonical-gate guidance in the self-release reference.

Keep `workflow_dispatch` as an optional break-glass fallback. Retain hosted jobs
when they provide a real boundary, such as untrusted contributor checks or a
platform unavailable on the trusted host. The objective is near-zero avoidable
Actions spend, not indiscriminate workflow deletion.

### Actions Migration Priority Score

Objective: remove avoidable hosted minutes without weakening release trust or recovery.
Score five weighted criteria from 0 to 1000: observed cost 300, duplicate local work 250, local release readiness 200, recovery reliability 150, and lack of a justified hosted exception 100.
Scale: 0 means absent or contradicted, 500 means partial or indirectly evidenced, and 1000 means directly measured and proven.
Formula: `migration_score = sum(weight * dimension_score) / 1000`; loss is `1000 - score`, and the decision thresholds are 700 and 500.
Prioritize candidates at 700 or above; at 500-699 build the missing local lane first; below 500 keep measuring or retain the justified exception.
Missing credential proof, exact-artifact identity, behavior/state verification, or rollback is a hard gate regardless of score.
Anti-gaming: reject boilerplate compliance and false precision. Use workflow minutes, duplicate-SHA runs, local gate receipts, live release manifests, and rollback tests as evidence.

## Required Preflight

Run this checklist before any irreversible step:

1. Load overlay values and confirm the target environment. Before building or changing a target, read [all-target rollout](references/all-target-rollout.md) and record the complete declared target set, roles, platforms, and runtime expectations. Apply any explicit user target restriction.
2. Identify the deploy surface (`docker_compose`, `package_publish`, `app_store`, `pages_edge`, or `ssh_dev`).
3. For a release, identify the overlay's canonical gate, release command, ref
   policy, artifact transport, manifest location, and rollback target.
4. Check the landing queue (`MODE_QUEUE_STATUS_COMMAND`), shared test runner
   (`MODE_QUEUE_SHARED_RUNNER`), and active sibling sessions before queueing or
   deploying; follow [landing queue and batching](references/landing-queue-and-batching.md).
5. Compare the code change to one-phase vs. two-phase rollout (env, schema, or
   auth changes land first), check current health/version, and confirm post-deploy
   behavior and state proofs.
6. For browser-facing API/auth flows, map every canonical frontend origin,
   first-party alias, browser-called API/auth backend, exact `OPTIONS` preflight
   route/method/headers, and callback/redirect allowlists from the overlay.
7. For login/auth facade releases, prove public auth endpoints remain
   unauthenticated at the frontdoor and browser bundles contain only
   browser-safe credentials.

For auth, env, or schema changes, explicitly answer:

- Which secret or env source is authoritative?
- Which credential source does the local release command use?
- Does a retained hosted fallback need secret parity work?
- Does rollout require two phases so old and new code can coexist briefly?

### Release Credential And Fallback Parity

The local release credential is authoritative for self-release. Before removing
an automatic deploy trigger, prove it from the release host with the overlay's
credential probe, a dry run where supported, and a real local release with
behavior and state receipts.

For example, start with the overlay's identity probe:
```bash
npx wrangler whoami
```

For Cloudflare, read `MODE_RELEASE_ACCESS_RUNBOOK` (`release.access_runbook`;
expand `~`) or the matched config repo's access docs before asking for access.
Reuse a scoped child; the documented token issuer can mint one within existing
authorization. Never deploy with the issuer. Follow the
[Cloudflare access preflight](references/self-release.md#cloudflare-access-preflight)
before expensive builds: `whoami` alone does not prove Worker access.

If the local proof fails, keep the existing deploy trigger and leave the local
lane ready-but-not-cut-over. If a manual hosted fallback remains, inspect its
exact secret names and test it separately. Unknown fallback parity does not
block a proven local release; it means the fallback is not yet dependable and
must be reported as such.

Browser CORS/auth probe:

When users are blocked by a browser login or app API call, prove CORS with a
real browser-shaped `OPTIONS` request before blaming application auth. Health
checks and server-to-server `GET` requests do not prove browser preflight.

```bash
FRONTEND_ORIGIN="https://www.example.com"
API_ORIGIN="https://api.example.com"

curl -i -X OPTIONS "$API_ORIGIN/api/auth/login" \
  -H "Origin: $FRONTEND_ORIGIN" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: content-type,authorization,x-api-key"
```

Use the exact route, method, and custom headers from the browser request. Repeat
the probe for every canonical frontend origin, first-party alias, and
browser-called API/auth backend in the overlay. For credentialed requests, the
response must include `access-control-allow-origin` matching the request origin
and `access-control-allow-credentials: true`; the allowed headers must include
each requested non-simple header. A passing preflight followed by `401` or
`403` is not a CORS failure: split stale-token/session refresh from route
authorization and role/scope checks.

Auth facade regression probe:

When the frontend logs in through a same-origin or API-fronted auth facade,
health checks are not enough. Before declaring a browser-facing auth deploy
healthy, run a real unauthenticated login probe against the public production
route and inspect the response shape.

```bash
AUTH_ORIGIN="https://api.example.com"
LOGIN_PATH="/api/auth/login"

curl -sS -i -X POST "${AUTH_ORIGIN}${LOGIN_PATH}" \
  -H "content-type: application/json" \
  --data '{"email":"__probe_invalid__@example.invalid","password":"__probe_invalid__"}' \
  | sed -n '1,80p'
```

Expected result: the request reaches the auth service and returns the auth
service's invalid-credentials response. Block the deploy if the response is a
generic protected-route failure such as `Authorization header missing`,
`Bearer token is required`, a proxy auth challenge, or a route-not-found from
the application API. That means the login path is mounted behind the wrong
middleware or frontdoor route.

Browser bundle secret probe:

For Pages, static, or edge frontends, fetch the production HTML and bundled JS
after deploy. Block the deploy if browser assets contain secret-prefixed API
keys, private tokens, or server-only env values. Prefer project-specific
patterns from the overlay, but always include obvious secret prefixes used by
the auth provider.

```bash
FRONTEND_ORIGIN="https://www.example.com"
html="$(curl -fsS "$FRONTEND_ORIGIN/")"
printf '%s\n' "$html" | rg -o '/assets/[^"]+\.js' | sort -u | while read -r asset; do
  curl -fsS "${FRONTEND_ORIGIN}${asset}" |
    rg -n '(_sec_|secret|private|sk_live|BEGIN [A-Z ]*PRIVATE KEY)' && exit 1
done
```

If this catches a secret in an already-deployed bundle, rotate the exposed
credential before redeploying with a browser-safe publishable/public key.

## Permission Model

Honor authorization already provided in this session for the named target and
operation. Read-only inspection and reversible local preparation may proceed.
Ask only when a proposed write, restart, push, release, or destructive operation
exceeds that scope; explain the concrete new effect. Do not ask again merely
because a command failed or the workflow advanced to an already authorized step.
Authorization to deploy does not authorize blind retries after uncertain activation.

## Default Flow

### 1. Load overlay

Resolve the client overlay first. Use overlay vars instead of hardcoded literals
everywhere. For release design or execution, read the self-release reference
and require the `MODE_RELEASE_*` contract described by the mode template.

Overlay variables include repo roots/slugs, SSH identity, deploy roots, health
URLs, Compose/edge project names, frontdoor paths, and the canonical release
gate, command, ref policy, transport, and manifest locations.

### 2. Run the smallest credible diagnostic

Pick the least invasive read-only check first (health endpoint, `docker compose ps`,
targeted logs, landing-queue status, release manifest/fallback status, package
version, or provider identity such as `npx wrangler whoami`). Do not jump to
restarts or rollbacks when logs or health output answer the question first.

### 3. Execute the workflow branch

Use the branch matching the task: local self-release or Actions cutover,
landing-queue submission, Docker/Compose deploy, Pages/edge deploy, rollback,
env/auth drift, backup/restore, or package/app-store publish.

### 4. Verify behavior and state

Every deploy/debug run must close with one behavior check, one state check, and
(for a release) a manifest tied to the full SHA and exact artifact identity.

## Landing Queue And Multi-Agent Batching

When the overlay declares `MODE_QUEUE_TOOL` or the repo owns
`MODE_QUEUE_CONTRACT_PATH`, treat the landing queue as the serialization boundary:

- Inspect `MODE_QUEUE_STATUS_COMMAND`, active sibling sessions, and worktrees
  before queueing, pushing, or touching a shared test runner.
- Never bypass a serialized `MODE_QUEUE_SHARED_RUNNER` with direct SSH test runs
  or container teardowns; direct runs race queue checkouts and database locks.
- Default routine changes to `MODE_QUEUE_SUBMIT_LAND_COMMAND` (Stage 2 land);
  run `MODE_QUEUE_SUBMIT_RELEASE_COMMAND` only with explicit release approval.
- Use the batching priority score and hard triggers in
  [references/landing-queue-and-batching.md](references/landing-queue-and-batching.md)
  to decide ship-now vs. batch/supersede (`MODE_QUEUE_SUPERSEDE_FLAG`) and avoid
  back-to-back full-suite runs when multiple slices are landing together.

## Required Closeout Verification Contract

Default a project deployment to every declared installation/runtime target unless the user narrows the scope. Include development/build hosts declared to consume the application. Resolve "latest" to one tested protected-ref SHA and keep that identity fixed during delivery.
Follow [all-target rollout](references/all-target-rollout.md): inventory each target, install the matching checked artifact, update active managed runtimes, and verify the changed behavior on each machine. A source push, one upgraded host, or an install-only receipt cannot establish fleet completion.
Report every target and any incomplete phase. An unreachable or unverified target keeps the overall result incomplete; preserve its evidence and continue independent authorized work. Do not omit targets or terminate active work to manufacture convergence.

Before handing the run back, rerun both checks after the final deploy/debug
change:

- Behavior check: `curl -fsS "$MODE_HEALTH_URL"` returns `200` (or the
  branch-specific smoke endpoint when health lives elsewhere).
- State check: running container/image tag/commit hash in the target runtime
  matches the expected rollout target.
- Release record: manifest identifies the clean full SHA, gate result, artifact
  digest or build ID, target state, previous release, and rollback eligibility.
- For browser auth surfaces: unauthenticated login reaches the auth service,
  not protected application middleware, and production bundles contain no
  server-only secret patterns.

Report a terminal failure or unknown outcome promptly; do not loop until green.
Use `Native`, `Result`, `Evidence`, and `Next` from
[release outcomes](references/release-outcomes.md). Preserve native exit status
separately from activation, behavior, state, and recovery evidence. A timeout or
nonzero exit after possible activation requires inspection of the existing run
before any retry. HTTP 200 alone never establishes the expected release SHA.

## Docker / Compose Deploy

Use the overlay's repo-owned `MODE_RELEASE_COMMAND`. Do not fall back to
a source push plus hosted-run watcher when that contract is missing; inspect the
repo's existing gate and deploy scripts, then add or repair the overlay contract.

The release command must serialize releases, create a clean detached worktree,
run `MODE_RELEASE_GATE` for the exact full SHA, build the image once, run any
migration gate against that image, and promote the same image. Prefer
registryless `docker save` over authenticated private SSH when eliminating
avoidable registry dependencies. Use registry-by-digest when offsite retention
or multi-host rollout outweighs the extra dependency. The production host may
load or pull the artifact, but must not build it.

After activation, use SSH for state proof:

```bash
ssh "$MODE_DROPLET_SSH" "cd '$MODE_DEPLOY_ROOT' && docker compose ps"
ssh "$MODE_DROPLET_SSH" "cd '$MODE_DEPLOY_ROOT' && docker compose logs --tail=100 $MODE_COMPOSE_SERVICE"
```

## Pages / Edge Frontends

Use this branch when the user is working on a frontend served by Pages, edge
runtime, or a worker frontdoor.

Typical checks:

- current public bundle hash
- current Pages deployment status
- current edge route or origin config
- post-deploy health or smoke check
- current auth identity for the local deploy actor
- immutable deployment URL, provider deployment ID, and embedded full SHA

Before the local provider deploy, answer these explicitly:

- Which repo command owns the full gate and release?
- Did the build run from a clean worktree at the intended full SHA?
- Did the provider credential probe report the intended account and project?
- Where will the deployment ID, immutable URL, and build identity be recorded?
- Is the optional hosted fallback proven, unknown, or intentionally absent?

If local provider auth fails, do not retire the existing automatic deploy path.
If local auth works but the hosted fallback fails, the local release can remain
authoritative; report the fallback as degraded until its separate secrets are
repaired.

Use overlay values for project name, public origin, and worker config path.
For `pages_edge` targets, the overlay should be the source of truth for:

- `project` / Pages project name
- `pages_origin` / `*.pages.dev` origin
- `production_domain` / canonical public origin
- `production_aliases` / first-party aliases that must be redirected or allowed
- `canonical_redirect` / expected alias-to-canonical redirect
- `required_github_secrets` / optional break-glass auth, never local release authority
- `wrangler_config`
- `smoke` / post-deploy commands

Deploy is not complete unless the canonical origin serves successfully and each
declared alias behaves according to the overlay policy. If an API consumes that
frontend, compare the same alias set against CORS, auth callback, and checkout
redirect allowlists before rollout.

## Package Or App-Store Publish

Build the package, archive, or signed bundle once from the exact release SHA.
Run package-install, signature, metadata, secret-boundary, or no-sign readiness
checks locally before upload. Record the checksum plus registry digest, package
version, or store build ID and processing state. External processing and review
are post-upload gates; they do not justify rebuilding the artifact in Actions.

## Rollback

Rollback requires a concrete target plus a verification path.

Before rolling back:

1. identify the last known good release or image
2. capture current logs and health state
3. prove the retained artifact or immutable digest still exists
4. note whether migrations were already applied and whether the current schema
   is compatible with the target artifact
5. state whether rollback is code-only, code-plus-config, or backup/restore

After rollback:

- re-run health
- confirm the runtime reports the expected version
- note any follow-up remediation still required

## Auth / Env Drift

Treat auth and env drift as first-class deploy issues.

Checklist:

- compare local env source vs deployed env file / CI secrets
- note any new headers, scopes, or callback URLs
- explicitly compare browser origin allowlists against every public hostname and
  alias in the overlay (`example.com`, `www.example.com`, Pages/Vercel aliases)
- for each browser-called API/auth backend, run an explicit `OPTIONS` preflight
  with the real route, method, origin, and non-simple request headers
- for public login/auth facade routes, run the unauthenticated auth-facade
  regression probe and confirm protected-route middleware is not intercepting
  login, refresh, magic-link, device-flow, or callback routes
- for browser bundles, fetch production assets and scan for server-only secret
  prefixes before and after frontend deploy
- for checkout or billing flows, compare redirect allowlists against the
  canonical origin and first-party aliases in the overlay, then test one
  rejected lookalike host
- decide whether old and new values must overlap temporarily
- verify both behavior and state after sync

See [references/troubleshooting.md](references/troubleshooting.md) for concrete
failure signatures.

## Backups And Migrations

Before a risky migration or restore:

1. capture or verify a fresh backup
2. identify the DB/service/container to touch
3. confirm restore command path before running the change
4. run a minimal post-change query or health check

Prefer overlay variables for DB names, deploy roots, and backup locations.

## SSH Dev Environments

When cwd is `<ssh-dev-root>/*`, switch into the SSH-dev guidance in
[references/ssh-dev-guide.md](references/ssh-dev-guide.md).

Key rule: treat `<ssh-dev-root>/*` as editable dev space and deployed roots such as
`/opt/...` as managed production artifacts unless the user explicitly asks for a
prod operation.

## Failure Signatures

Use the exact failure signature instead of generic “unauthorized” summaries:

| Signature | Likely Cause | Next Check |
| --- | --- | --- |
| `401` + auth error code | missing or stale credential/header | compare env source and deployed secret |
| `401` + `Authorization header missing` on unauthenticated login | auth facade route is behind protected app middleware or wrong frontdoor route | inspect route ordering/proxy config, then rerun the auth-facade regression probe |
| `403` + permission code | role/scope mismatch | inspect auth config and subject role |
| Cloudflare `10000` / `9109` | stale or invalid CI token | compare `npx wrangler whoami` locally vs workflow secret source, then rotate/sync the GitHub secret before the next push |
| `400` + `Disallowed CORS origin` on `OPTIONS` | browser origin allowlist drift | diff deployed env/secret allowlist against all public hostnames and aliases, then rerun preflight |
| `OPTIONS` passes but browser `401` persists | stale token/session/header issue | clear or refresh the session, compare auth headers/cookies, then retry the authenticated route |
| `OPTIONS` passes but authenticated route returns `403` | application authorization or role/scope mismatch | inspect route guards and the subject's app/company/project access |
| `OPTIONS` omits a requested custom header | header allowlist drift | add the exact browser-sent header to the deployed CORS config and rerun preflight |
| `404` on health URL | wrong route/origin/frontdoor | check overlay host/path values |
| `502` / `503` at proxy | upstream container down or wrong upstream port | check compose status and container-local health |
| migration command fails | schema drift or wrong DB target | verify DB name, container, and current revision |

## References

- [references/mode-template.md](references/mode-template.md)
- [references/landing-queue-and-batching.md](references/landing-queue-and-batching.md)
- [references/architecture.md](references/architecture.md)
- [references/self-release.md](references/self-release.md)
- [references/troubleshooting.md](references/troubleshooting.md)
- [references/ssh-dev-guide.md](references/ssh-dev-guide.md)

## Rules

- Never hardcode real hosts, domains, repo names, or server paths in tracked files.
- Use overlay values for deployment-specific details.
- Route gated landings through the declared landing queue; never bypass a serialized shared test runner.
- Prefer repo-owned local self-release; hosted build/test/deploy is a measured exception.
- Never remove the last working deploy trigger before a live local release proves credentials and target identity.
- Never rebuild the production artifact on the production host.
- Prefer the smallest safe operational step before escalations.
- Always call out one-phase vs two-phase rollout when env, auth, or schema changes are involved.
- Always end with one behavior check and one state check.

## Related

- [[skill-issue]]
