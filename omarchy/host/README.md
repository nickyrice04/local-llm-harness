# One Wayland window for Desk, Claude Desktop and Codex

This is an optional Linux host, built with the [Qt Wayland Compositor](https://doc.qt.io/qt-6/qtwaylandcompositor-index.html).
It presents three independent Wayland displays inside one window. Desk uses Chromium
in application mode and an isolated temporary browser profile. The other two panes
host the installed desktop clients with their normal profiles. Switch with Ctrl+1,
Ctrl+2 and Ctrl+3. Ctrl+4 shows all three. The top controls remain available when a
child handles a shortcut itself. The [Team connection](../../docs/team.md) is
independent of the window layout. Each app still owns its sign-in.

## Before launch

Run as your regular user in a graphical Wayland session. The check needs Python 3.11+
and reports missing programs. It never installs software or changes Omarchy settings.

```sh
python3 -I -B omarchy/host/start.py
```

Once the local Seymour service is running on 127.0.0.1 port 8765, save your work and
quit any standalone copies of the two desktop apps normally. Applications that keep
a single instance can send a new launch to an existing window outside this host.
Use the following only when ready to launch the selected apps and resume their sessions.

```sh
python3 -I -B omarchy/host/start.py --open desk claude codex
```

For a single shortcut once the user service is configured and all clients
are installed, `omarchy/summon apps` starts the service, waits for Desk and runs
the same command. Only bind it to a key if opening both apps is desired.
The regular shortcut stays local. Use the direct Python command to
omit unavailable clients, for example `--open desk`. Only the named clients run.
The first one is selected at startup. For example, `--open codex desk` starts on
Codex. Use the tabs at the top to switch apps. Inside the host, Desk replaces
the usual desktop launch buttons with shortcut hints for the requested tabs
and hides the outer window switcher. A listed shortcut does not confirm the
client launched or signed in. To add a missing app, close the host normally
and include it in the next launch.

Use **Close** after saving. Each client gets a normal close request. If an app asks for
confirmation, deal with that prompt before closing. A host crash can disconnect its
clients. Use the regular [native launch controls](../../docs/native-apps.md) for critical
sessions or for clients that rely on X11, do not support Wayland or ignore their display.
The launcher does not take over existing windows. No protocol here inspects account state,
extracts session data, types into a chat or copies content between apps. As with any display
server, use only code and clients you trust. The host provides window management without sandbox isolation.

## What was tested

On December 11, 2026 in a disposable ARM Linux VM, Qt 6.12 displayed three separate
Qt processes through three sockets in one offscreen window. Every process reported
focus and resizing from width 1,500 to 399 after switching from tabs to tiles. The
image showed all three surfaces together. A second test ran the installed
Chromium in Wayland app mode with the built Desk page and synthetic loopback
responses. Desk filled its tab, then resized beside two separate Qt test clients.
The host requests [server-side decorations](https://doc.qt.io/qt-6/qtwaylandcompositor-server-side-decoration-example.html)
for the Desk pane, which eliminated the stacked title bars in this test. Other
apps keep their own controls. Chromium attempted background registration
with a fresh profile in the initial trial. The final launcher restricts name
resolution in the temporary Desk browser. The registration message disappeared
in the repeat. This is no guarantee of network isolation. Use a regular browser
for external links. These browser flags do not apply to the two native apps. Qt used software rendering. Hardware EGL,
text input methods, accelerated Chromium, system dialogs, the two vendor clients,
account sessions, drag and drop, clipboard and native Hyprland are unverified.
The VM had Chromium and Qt but lacked both vendor clients. macOS uses separate
native windows.

The two VM runs selected the Desk pane by default and the Codex pane
when requested first. Both used synthetic clients. To repeat the initial selection, focus and
width checks on Linux, run the following from the checkout. Each temporary
directory gets four logs and a PNG. Production Desk.qml contains no capture path.

```sh
src="$PWD/omarchy/host"
work=$(mktemp -d)
(cd "$work" && bash "$src/test.sh")
other=$(mktemp -d)
(cd "$other" && bash "$src/test.sh" codex)
```

With Playwright and Chromium already available, run the hosted browser check
from the repository root. The check intercepts all requests. No live service,
desktop clients or accounts are needed.

```sh
.venv/bin/python -I -B omarchy/host/check_ui.py
```
