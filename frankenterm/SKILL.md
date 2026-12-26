---
name: frankenterm
description: Operate, spawn, observe, triage, and coordinate AI coding agent panes through FrankenTerm (`ft`, `frankenterm-gui`, `frankenterm-mux-server`) across local and remote SSH domains. Replaces legacy NTM and tmux swarm workflows. Use when spawning parallel agent panes, running a terminal swarm, inspecting pane state, triaging waiting/errored/rate-limited agents, sending verified prompts to panes, waiting on pane output, searching cross-pane scrollback, or opening/managing multi-machine terminal tabs.
license: MIT
supersedes:
  - codex-tmux
---

# FrankenTerm Swarm & Terminal Control Plane

`ft` + `FrankenTerm.app` + `frankenterm-mux-server` is the canonical terminal and multi-agent pane control plane across local (`mac-laptop`) and remote devboxes (`devbox` / `skillbox-portfolio-devbox`, `conference1` / `conference1-wsl`). It replaces legacy `ntm` and `tmux` swarm workflows.

## First Progress Marker

Start the first progress update with the exact prefix:

`Using frankenterm to <goal>. First I will <next concrete step>.`

## Non-Negotiable Rules

1. **No `ntm`, no nested `tmux`.** Do not launch `ntm` or wrap new agent panes in `tmux`. Put one agent per native FrankenTerm pane so `ft` observes its PTY, `cwd`, composer state, and policy gate directly.
2. **Verify on the read surface.** Never treat `spawn` or `send` exit code `0` as proof of execution. Always confirm via `ft robot state`, `ft robot wait-for`, `ft get-text`, or `ft robot events`.
3. **Respect prod boundaries.** Never install or run `frankenterm-mux-server` on production hosts (`sweet-potato-prod`, `jeremy-vps`). Prod hosts stay plain SSH (`multiplexing = "None"`) or read-only `/ssh-info`.
4. **Launch real CLIs directly.** Inside worker panes, invoke `command claude ...`, `command codex ...`, `command grok ...` directly (never through interactive `caam` shell wrappers that can drop back to `zsh`).
5. **Keep panes wide.** Prefer tabs or 2–4 splits per tab over cramped split grids so agent TUIs do not reflow-corrupt prompt/composer detection.
6. **Mac panes go to the headless mux server: name no domain.** On the Mac, `frankenterm-gui cli spawn` with no `--domain-name` lands in the launchd `frankenterm-mux-server` and survives quitting `FrankenTerm.app`. `--domain-name local` sent to the window app makes a pane the app owns, and that pane dies when the app quits. Never send `--domain-name unix` to the server's own socket. Proof of headless: the pane's shell is a child of `frankenterm-mux-server`. Quitting the app is safe only when no tab's process chain reaches `frankenterm-gui`: app-owned Mac tabs and plain-SSH tabs (`sweet`, `conference1-ssh`) die with it. On `devbox` and `conference1` every pane already lives in that host's mux server.

## Quick Action Loop

```text
DISCOVER -> SPAWN / BOOKMARK -> WATCH -> SEND (VERIFIED) -> WAIT / TRIAGE -> CLOSEOUT
```

### 1. Discover live fleet state (no daemon required)

```bash
ft doctor --json                          # health & backend check
ft robot state                            # structured pane list (pane_id, domain, title, cwd)
ft robot state --format toon --stats      # low-token serialization for AI-to-AI use
ft status                                 # human-readable fleet overview
```

### 2. Spawn and organize panes across machines

- **Mac or remote domain tab:**
  ```bash
  frankenterm-gui cli spawn --cwd ~/repos/<repo>                        # this Mac: no domain = headless server (rule 6)
  frankenterm-gui cli spawn --domain-name devbox --cwd /srv/skillbox/repos/<repo>
  frankenterm-gui cli spawn --domain-name conference1 --cwd /srv/repos/<repo>
  # Or connect/open a new tab using operator launcher:
  ft-open l ~/repos/<repo>                                              # this Mac, headless
  ft-open devbox <label>
  ft-open conf <label>
  ft-open sweet
  ```
- **Bookmark & prioritize active panes (persists in `ft` DB):**
  ```bash
  ft panes bookmark add <PANE_ID> --alias <task-name>
  ft panes bookmark list
  ft panes priority <PANE_ID> --weight 10 --ttl-secs 600
  ```
- **Reserve a pane for exclusive orchestrator ownership:**
  ```bash
  ft reserve <PANE_ID>
  ft reservations
  ```

### 3. Observe, triage, and search

Start the watcher daemon once per workspace (`ft watch`, or `ft watch --foreground` when debugging):

```bash
ft attention                              # prioritized attention queue
ft triage                                 # issues needing operator/orchestrator action
ft tui                                    # interactive attention dashboard (bound to F12 in GUI)
ft events                                 # pattern detections (rate limits, errors, prompts)
ft robot events --unhandled --limit 20    # machine-readable unhandled detections
ft search "error"                         # cross-pane full-text search
ft get-text <PANE_ID>                     # read recent pane output
```

### 4. Send prompts safely & block on completion

Always prefer policy-gated sends with submit verification when orchestrating agents:

```bash
# Default send (bracketed paste + Enter, policy-gated):
ft robot send <PANE_ID> "<prompt>" --verify-submit

# Send + wait for concrete completion signal:
ft robot send <PANE_ID> "<prompt>" --verify-submit --wait-for "<pattern>" --timeout-secs 60

# Wait independently without sending:
ft robot wait-for <PANE_ID> "<pattern>" --timeout-secs 120

# Send text without submitting Enter (e.g. staging or path injection):
ft send <PANE_ID> "<text>" --no-newline
```

If a send is policy-gated for approval, inspect the reason with `ft why` or `ft approvals`; do not bypass policy checks.

### 4b. Cross-pane links, Creep nesting (`waiting`), and dirty-repo coordination

Creep builds its pane graph deterministically: passive `ft get-text` reads never create links, and `[from pane ...]` handoffs only draw hover wires — they do **not** nest/tuck a pane behind its upstream root:

1. **Cross-pane sends (`handoff` wire):** Start any agent-to-agent prompt sent to another pane with `[from pane $WEZTERM_PANE]` (or `[from devbox pane $WEZTERM_PANE]` / `[from mac pane $WEZTERM_PANE]` across hosts).
2. **Blocking waits (Creep nesting — `waiting` edge):**
   - **Preferred:** Block with `ft robot wait-for <PANE_ID> ...` (or `ft-mac robot wait-for ...` cross-host); the relay detects live `wait-for` processes and nests the waiting pane automatically until it unblocks.
   - **Timer / schedule / subagent waits:** Declare the wait explicitly so Creep nests this pane behind its upstream root:
     ```bash
     vtt link add --to <PANE_ID> --kind waiting --reason "<short reason>"
     # Cross-host shorthand: --to devbox:<ID>, --to mac:<ID>, --to conference1:<ID>
     # Clear early when done (also auto-clears on a new active turn or TTL, default 3600s; pass --ttl <secs> for longer waits):
     vtt link remove --to <PANE_ID>
     ```
     Do **not** write `[waiting on pane ...]` as a self-note or chat reply — Creep ignores raw scrollback and never parses self-notes. Never add a `waiting` link for passive reads (`ft get-text`); a false `waiting` edge hides a pane that actually needs the operator.
3. **Sibling panes in the same dirty repo:** Before editing a repo where another pane has active work or uncommitted diffs, check its state (`ft get-text <PANE_ID> --tail 40`). If a sibling is actively writing to overlapping files, coordinate via `ft robot send` + `wait-for` / `vtt link add --kind waiting`, or isolate in a separate git worktree; only layer directly onto the shared checkout when sibling panes are confirmed idle/handed off and non-conflicting.

### 5. Recover wedged or rate-limited panes

1. Inspect state and recent output: `ft show <PANE_ID>` and `ft get-text <PANE_ID>`.
2. Check unhandled detections: `ft robot events --unhandled`.
3. For rate-limited/context-full panes, send a recovery command (e.g. `/compact`) with `--verify-submit --wait-for` or intervene via `ft intervene`.
4. Never send `/exit` blindly while work is uncommitted; verify `git status` / Beads closeout first.

## Multi-Machine Domains, Policy Defaults & Smart Clipboard

- GUI config: `~/.config/frankenterm/frankenterm.toml` (`devbox` & `conference1` use native `WezTerm` mux; `sweet` & `conference1-ssh` use `None`).
- Machine themes & mobile export: `~/.config/frankenterm/machines.toml` (`ft mobile show`, `ft mobile export`).
- Policy config (`ft.toml`, mode `0600`):
  - Precedence: `$FT_WORKSPACE/.ft/ft.toml` overrides `~/.config/ft/ft.toml` (Linux) / `~/Library/Application Support/ft/ft.toml` (macOS).
  - Operator fleet default (canonical template in `skillbox-config/templates/frankenterm/ft.toml`, applied on Mac, `devbox`, and `conference1`): `safety.require_prompt_active = false`, `safety.block_recent_gap = false`, `safety.block_alt_screen = false`, plus a `deny-prod-domains` rule blocking `sweet` and `ssh:sweet-potato-prod`. Destructive Command Guard (`[safety.command_gate]`), Trauma Guard, and rate limits stay enabled.
- Image/screenshot paste across domains: `ft-smart-paste [--pane <id>] [--dry-run]` transfers Mac clipboard images to the owning SSH domain via `clipboard-artifact-receive` and injects the remote path with `ft send --no-newline`.
- **Devbox-to-Mac reverse `ft` talk (`ft-mac`):** On `devbox` (`skillbox-portfolio-devbox`), `com.frankenterm.devbox-mac-mux-tunnel` on the Mac forwards both the Mac headless mux socket (`/run/user/1000/frankenterm/mac-mux.sock`) and Mac watcher IPC socket (`/run/user/1000/frankenterm/mac-ipc.sock`). Use `ft-mac robot state`, `ft-mac get-text <MAC_PANE_ID> --tail 40`, and `ft-mac robot send <MAC_PANE_ID> "[from devbox pane $WEZTERM_PANE] ..." --verify-submit` to coordinate directly with Mac panes under full Mac policy and DCG enforcement.

## Stop Conditions

Stop and report the exact blocker if:
- `ft robot state` fails with `robot.mux_version_skew` (align client and remote `ft` + `frankenterm-mux-server` release).
- `ft doctor` reports no reachable mux socket and `FrankenTerm.app` / `frankenterm-mux-server` cannot start.
- A policy gate denies a send (`robot.policy_denied` / `robot.require_approval`) and operator approval is required.
- A remote host is a production box (`sweet-potato-prod`) and a workflow attempts to install a mux daemon there.

## Degraded-Mode Guidance

When a prerequisite is unavailable, fail closed or degrade explicitly without falling back to `ntm` or nested `tmux`:

- **Watcher daemon (`ft watch`) not running:** `ft robot state`, `ft send`, `ft get-text`, and `frankenterm-gui cli spawn` still work directly against the mux; report that pattern detection (`ft events`) and scrollback FTS (`ft search`) are degraded until `ft watch` is started.
- **Mac socket and pane-id mismatch:** `frankenterm-gui cli` reads `$FRANKENTERM_UNIX_SOCKET` first and `ft` reads `$WEZTERM_UNIX_SOCKET`. The window app and the headless server number the same pane differently, so an id from one socket addresses a different pane on the other. Print both variables before the first spawn. If they differ, the mismatch is silent: pin every call to the headless server with `ft_mux() { env -u WEZTERM_PANE FRANKENTERM_UNIX_SOCKET="$HOME/.local/share/frankenterm/sock" WEZTERM_UNIX_SOCKET="$HOME/.local/share/frankenterm/sock" "$@"; }`, then `ft_mux frankenterm-gui cli spawn --new-window --cwd <dir>` for the first pane, `ft_mux frankenterm-gui cli spawn --pane-id <that id> --cwd <dir>` for more tabs in its window, and `ft_mux ft get-text <id>` / `ft_mux ft robot send <id> ...` to read and send.
- **Mac `cli spawn` fails:** `no pane to act on` means no focused pane (the window app is closed or in the background): retry on the same socket with `--window-id <id from cli list>`. `pane N does not exist on this mux` means `$WEZTERM_PANE` belongs to the other socket: use the pinned form above. `indeterminate_mutation ... reconcile_before_retry` from the window app's socket means the app's link to the headless server is stale: use the pinned form and report it to the operator. A tab made on the server socket may not show in an attached window app until the app re-attaches. Never restart the app yourself (rule 6).
- **Remote mux server unreachable or version-skewed:** For `conference1-wsl` or `devbox`, report the exact `ft doctor --json` / `robot.mux_version_skew` error; do not silently spawn nested `tmux`. Only plain SSH (`multiplexing = "None"`, e.g. `conference1-ssh` or `sweet`) is permitted as an explicit non-mux fallback for one-off diagnostics.
- **OSC 133 shell markers absent or pane unwatched (`unknown_pane`):** With the fleet default `ft.toml`, watched panes allow non-destructive `ft robot send` without idle OSC 133 prompts while still gating destructive commands via DCG. However, `ft robot send` still fails closed with `policy.alt_screen_unknown` on panes not observed by `ft watch` (`unknown_pane`), even when `block_alt_screen = false`. Align `ft watch` to the active mux socket, or use `ft send <PANE_ID> "<prompt>" --verify-submit` (which still enforces DCG and rate limits) rather than disabling DCG.

## Verification & Closeout

Before claiming a swarm or pane operation complete:

1. Verify live pane topology and ownership with `ft robot state` (confirm expected `pane_id`, `domain`, and `cwd`).
2. Confirm every submitted prompt was accepted (`--verify-submit` receipt or observed state change in `ft get-text <PANE_ID>` / `ft robot events`).
3. Confirm no unhandled failure/stuck events remain (`ft robot events --unhandled --limit 20` and `ft triage`).
4. Release any exclusive reservations (`ft reservations`), clear any finished `vtt link` waits (`vtt link remove --to <PANE_ID>`), and record durable findings or task status in Beads rather than leaving ad hoc summary files on disk.

```bash
ft --version
ft doctor --json
ft robot state
git status --short
```
