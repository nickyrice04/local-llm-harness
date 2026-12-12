# Seymour Desk on Eyelinux

**Built, awaiting native verification.** The browser uses the same backend as Chat.
The app needs one server process and one resident chat model. This directory
contains per-user integration files. It never edits Omarchy packages, the
existing bar, key bindings, boot files or system services.

## Try Desk on an existing Seymour installation

From this checkout, use the existing environment. The compiled frontend is
included. Start a single worker and open [Desk](http://127.0.0.1:8765/#desk).
If you already have Seymour running, restart that process with the updated
code and append `#desk` to its URL. Never run two processes on one database.

```sh
.venv/bin/python -m uvicorn seymour.app:app --host 127.0.0.1 --port 8765 --no-access-log
```

- Select a model under **Models**. GGUF uses llama.cpp. The existing MLX
  route requires a supported MLX installation. Native Linux MLX inference
  has not been verified. Desk shares the live conversation tier, slot pool,
  soul and retrieval store. It has no tool loop. Use **Chat** for tools
  and **Primary** for long jobs.
- Try a task such as *Give me two ways to measure the energy used by one
  answer*. Press **Ctrl+Enter** or **⌘+Enter**. A conversation in Desk is
  explicit. **Follow up** quotes the previous exchange into the draft.
  Edit it before sending. The arrows to **Codex CLI** or **Claude CLI**
  prepare a draft the same way. Choosing several text recipients starts
  parallel turns. Use the Team icon for a desktop app handoff.
- The sidebar shows real availability. **CLI found** means the command
  is present. Sign-in remains unverified. Select an agent in the sidebar
  to target it alone or use the recipient checkboxes for multiple agents.
  The engine status at the upper right opens the scheduler and pixel scene.
  Settings can pin a persistent monitor beside Chat.
- **New task** starts a blank draft. **All activity** shows recent work.
  Select a recent task to see its linked follow-ups. Opening a task
  changes only the view. Use **Follow up** to include its text in a draft.
  **⌘K** or **Ctrl+K** searches loaded prompts, replies and actions.
  The columns button compares replies to the same prompt side by side.
  Swipe horizontally in comparison mode on a narrow screen.
- **Memory** lets you add, correct, pin and forget entries. Editing preserves
  the original source, category and use count. A correction replaces the
  previous search vector. A stale edit is refused if the content changed.
- Text channel turns time out after six minutes. Press **Stop** to cancel.
  Closing the tab leaves work running. A server restart marks unfinished turns
  interrupted and never resends them. The latest 20 per agent appear in
  Desk. Earlier text stays in the local SQLite database until **Clear desk**
  deletes all turns. This does not clear chat, memory or provider records.

### Desktop apps and Team

Use **Apps** to open or focus [Claude Desktop or ChatGPT · Codex](../docs/native-apps.md).
No task is sent by launching a window. Apps manage their own accounts and
can resume online activity. The experimental [Linux host](host/README.md)
groups native Wayland clients in one window. Window management and message
sharing work independently. After checking the host prerequisites and saving
and quitting existing standalone app windows, use `omarchy/summon apps` to
start the service and request all three native panes. This can resume both
online accounts. Plain `omarchy/summon` keeps its existing local behavior.

**Team** starts off. Follow the [Team setup guide](../docs/team.md) to
prepare the Claude extension and Codex MCP settings locally. No global
configuration changes happen automatically. You can select **Enable Team**
and try **Ask locally** with only Seymour connected. Local Team requests
use the resident model without workspace access, private memory or tools.

With Team enabled, connected apps can ask Seymour for short text tasks
and read his replies directly. Review every handoff to a desktop app in
Desk. Approval adds that text to its inbox. Ask the receiving agent to
call `team_inbox` to collect it. No agent wakes automatically.
**Turn off** clears the board and closes the local sockets. Previously
read messages may remain in the apps.

### Optional CLI text channels

External CLI turns start **off**. To enable them, use up-to-date,
official [Claude Code](https://code.claude.com/docs/en/cli-reference) and
[Codex CLI](https://developers.openai.com/codex/noninteractive/) on the
server's PATH, already signed in by their own account flows. Set
`SEYMOUR_DESK_CLOUD=1` in the server environment and restart the server.
Desk never requests, extracts or stores login tokens.

The review dialog shows the exact prompt and destinations. Each request
starts from a fresh temporary directory. The prompt goes to stdin. No
memory, attachment, workspace path or prior messages are appended to an
external request by Desk. Quoted outputs may contain private information.
Review them carefully. The CLIs supply their own system context and are
subject to provider policies, plan limits and managed configuration. Stopping
a turn cannot recall text already sent.

Claude runs in safe mode with built-in tools disabled and strict MCP
configuration. Codex requests an ephemeral, read-only session that ignores
user configuration, with shell and web search disabled. This relies on the
installed CLI and its supported options. Old versions may fail. Desk shows
a generic failure and never retries with wider permissions. External replies show only final text. The cloud
flow has been tested with stand-ins only.

Keep uvicorn on loopback. These checks are for a single trusted user.
The local HTTP API is not an authentication boundary against other
programs on the same machine. Never expose or reverse-proxy it.

### Per-user Linux setup

1. Use a reviewed AGPL checkout at `~/.local/share/seymour`, with its own
   Linux Python 3.11+ virtual environment and the dependencies in
   `pyproject.toml`. Keep the checkout separate from the agent's writable
   workspace. Use a Linux build of llama-server on PATH and
   `/usr/bin/bwrap` for shell tools. No downloads or package changes are
   part of this setup. A macOS virtual environment is not portable.
2. After reviewing the file, copy `omarchy/seymour.service` into
   `~/.config/systemd/user/`. The unit runs as the desktop user and
   reads optional overrides in `~/.config/seymour/desk.env`. Use this
   to set the Linux model directory and, if chosen, the CLI opt-in.
   No login credentials belong there. Ensure the user service manager
   inherits the graphical session's `HYPRLAND_INSTANCE_SIGNATURE` and
   `XDG_RUNTIME_DIR` for the window switcher.
3. Run `systemctl --user daemon-reload` then `omarchy/summon` from the
   checkout. It starts the one service on demand. Chromium app mode
   is preferred. The default browser is the fallback. **Windows**
   presents mapped app classes and workspace numbers without window
   titles. Focus acts only on a currently listed address. The organisation
   button drafts a question for Seymour and leaves sending to you.
4. In the owner's Hyprland bindings file, source
   `~/.local/share/seymour/omarchy/bindings.conf` after checking
   **Super+Ctrl+Y** for conflicts. In the owner's Waybar JSONC,
   include the module object from `waybar.json` and put
   `image#seymour` in `modules-right` where the agent icon belongs.
   Preserve the previous files for undo. Reload the bar and bindings
   through your normal desktop controls.
5. Check a local reply, a chat approval, a model change and a completed
   task. Waybar should move from CRT to waving to sleepy to tea as the
   corresponding events occur. When the API is unreachable the tooltip
   says offline or starting. The [Waybar image module](https://man.archlinux.org/man/waybar-image.5.en)
   reads a tiny cached SVG and a tooltip. The palette follows
   `~/.config/omarchy/current/theme/colors.toml`. Set `SEYMOUR_STILL=1`
   for the Waybar command for still frames. The two-second polling cost
   has not yet been measured on battery.
6. For undo, restore the two user configuration files, stop
   `seymour.service` with `systemctl --user stop seymour.service`,
   remove only the new unit, and reload the user service manager.
   Your data and models remain.

The integration stays under the user's directories. After a desktop
upgrade, verify the binding and module are still included. Automated
migration of an existing Omarchy configuration has not been tested.

### Shell boundary

On Linux all three shell paths now require bubblewrap. The intended
namespace contains read-only runtime trees, private networking and one
writable host workspace, even in full mode. Jobs have private loopback,
so a dev server in one job cannot currently be previewed by the host.
Treat the entire selected tree as accessible to shell commands. Keep
secrets, credentials, sockets and unrelated projects out of it.
Test namespace availability and confinement on Linux before permitting
commands. The macOS path still uses sandbox-exec. Neither backend falls
back to an unrestricted shell if the sandbox executable is missing.

### Reproduction and credits

```sh
.venv/bin/python -m pytest -q tests/test_desk.py tests/test_eyelinux.py \
  tests/test_native_apps.py tests/test_team.py
.venv/bin/python -I -B scripts/check_desk.py
npm run typecheck
npm run build
```

The browser check needs Playwright's Chromium already present. It runs on
loopback with an isolated database, a synthetic scheduler input and two
in-process test providers. It checks opt-in, approval, cancellation, search,
handoffs, code wrapping, history, narrow screens and memory edits. It also
checks Team review and inbox access on a temporary local service. The
`out/desk-empty.png`, `out/desk-turn.png`, `out/desk-compare.png` and
`out/desk-team.png` previews show synthetic test data. No provider signs
in or receives a message.

[T3 Code](https://github.com/pingdotgg/t3code) inspired the single service
and side-by-side comparison. The sidebar and shared reading width draw
on the local DeepSeek Harness web client. The default dark theme draws
on Omarchy’s Tokyo Night palette. The DeepSeek Harness subagent packages,
[Oh My Pi's Agent Hub](https://github.com/can1357/oh-my-pi/blob/main/docs/agent-hub.md)
and [Odysseus](https://github.com/odysseus-dev/odysseus) informed the
separation of jobs and providers, individual stop controls and memory
reindexing. The implementation is original AGPL-3.0-or-later code.
Seymour's existing art drives the engine status panel. The miniature Waybar
sprites are newly drawn for this size.

### Local Qwen4 35B preview on macOS

Use an existing Python environment with Seymour, MLX, mlx-lm and NumPy.
Set `REPO` to the trusted [Eyelinux checkout](https://github.com/nickyrice04/eyelinux)
and `MODEL` to the separately
verified Qwen4-35B-A3B-oQ8e-mtp checkpoint matching its manifest. The
decoder is executable Python. Review the source before running it and
keep it separate from the data. The launcher downloads nothing.

```sh
caffeinate -i .venv/bin/python -I -B scripts/check_desk_qwen4.py \
  --decoder "$REPO/benchmarks/eyelinux/qwen4" --model "$MODEL"
```

Open [Desk](http://127.0.0.1:8765/#desk) after startup. Use `--port`
to choose another loopback port. One resident text decoder serves one
request at a time. A single worker loads and evaluates the model so
the web server can process events and Stop while a prompt runs. Stopping
drains the current step before the next turn. The 2,048-token window
includes instructions, memory and up to 256 greedy reply tokens.
Desk, Memory, preferences and local status work in this preview. **Apps**
can open or focus the two recognized desktop apps on your explicit click.
[Team](../docs/team.md) is optional. Local Team tasks share the decoder
and omit private memory. Connected apps can collect approved messages
and ask Seymour for help. For a fully local test, leave Team off and avoid
opening external apps. CLI turns, general window management, agent tools
and model management stay disabled.

Ctrl+C discards this run’s database, memory and Team board. Browser
preferences, connector files, app settings and any copies already read
by an app can persist. Run `.venv/bin/python -m pytest -q tests/test_desk_qwen4.py`
to exercise the adapter with stand-ins and no model or listening socket.

**Optional instruction reuse.** The default reads the whole prompt each
time. Add `--reuse-system` to split it after the first system message
and retain that one instruction block in process memory. A hit requires
an exact token match. A different system message replaces the snapshot.
Desk's retrieved memory, user text and replies stay outside it. Team
supplies its own instructions. Exiting the preview drops the snapshot.
The split can [change greedy output](https://github.com/nickyrice04/eyelinux/blob/main/benchmarks/eyelinux/qwen4/README.md#run),
so this is an experiment. The generic prompt-cache capability remains off.

See [timings and reproduction](../docs/qwen4-desk.md) for the 35B test.

### Offline MLX acceptance check on macOS

Use a trusted local checkpoint with a matching installed MLX environment.

```sh
caffeinate -i .venv/bin/python -I -B scripts/check_desk_mlx.py /path/to/verified/checkpoint
```

The script creates temporary project-local state, runs Seymour's real
startup probes and scheduler with a fresh loopback MLX server, and posts
a copy check and two wordings of one arithmetic question through Desk's
ASGI endpoint at temperature 0. It requires exact answers and returns
nonzero for any mismatch. It removes its database, logs and caches on exit.
Short-answer latency is a functional check only.

For a temporary interactive session, add `--serve` before the checkpoint
path. Open [Desk](http://127.0.0.1:8765/#desk). Use Desk and Memory only
in this preview. Team and external CLI turns are disabled. Native app
buttons can still open separate online apps, so skip those for an offline
check. Replies are capped at 64 tokens. Stop with Ctrl+C. Temporary
server data is deleted on exit. The browser's UI preferences may persist.

The suggested shortcut avoids the YouTube binding in
[Omarchy's default configuration](https://github.com/omacom/omarchy/blob/master/config/hypr/bindings.conf).
Check the actual installed bindings before enabling it.

**Measured on macOS, December 11, 2026.** Qwen2.5-0.5B-Instruct 4-bit,
mlx-lm 0.31.3, AC, 64-token cap, no draft, greedy decoding. The first
Desk build copied `blue` in 0.095 seconds and answered `17 + 25` with
`32` in 0.079 seconds. The same incorrect sum occurred at temperature 0.7.
These are individual completed-turn times, including the scheduler.
The harness completed the request correctly even when the answer was wrong.

Using one resident model at temperature 0, the words *17 plus 25*
returned `17 + 25 = 42` without a system prompt, `42` with Seymour's
default persona and `32` with additional peer instructions. The symbolic
form gave `32` in all three cases. Eight more sums compared the persona
with and without the extra instructions, using the same
*What is A plus B? Give only the number.* template.

| Inputs | Persona only | With peer instructions |
|---|---:|---:|
| 14 and 27 | 31 | 31 |
| 24 and 33 | 57 | 57 |
| 26 and 17 | 33 | 33 |
| 8 and 13 | 11 | 11 |
| 48 and 15 | 63 | 53 |
| 35 and 22 | 57 | 57 |
| 3 and 9 | 12 | 12 |
| 19 and 25 | 44 | 44 |
| Exact answers | 5/8 | 4/8 |

Keep peer instructions for actual handoffs. The small sample shows
sensitivity to wording. It cannot establish a general quality advantage.
This checkpoint is useful for testing the plumbing and unreliable for arithmetic.
