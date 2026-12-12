# Desktop apps in Desk

Open `/#desk` and choose **Claude Desktop** or **ChatGPT · Codex** under
**Apps**. These buttons open or focus separate native windows. Desk sends no
message, path, clipboard data or keystrokes. Opening an app can resume that
app's own online activity. Sign-in and account settings stay with the app.

**Team** provides a separate opt-in channel. Follow the [Team setup guide](team.md)
to connect each app. Approval releases the exact reviewed text to that app’s
inbox. Ask the agent in the receiving app to call `team_inbox` to collect it.
The local text model accepts focused tasks without workspace tools or private
memory. Turning off Team clears the shared board and closes the socket.

**Text channels** shows Seymour and the optional Claude and Codex CLI
integrations. Their availability is independent of the native launch buttons
and Team. The isolated Qwen4 session disables external CLI requests.

## How app access works

- **macOS** checks two fixed bundle identities in `/Applications`. The
  OpenAI app may be named `ChatGPT.app` or `Codex.app`. Desk verifies
  each vendor signature with Apple’s `codesign` before asking Launch Services
  to activate that exact bundle. A successful request confirms acceptance by
  the OS. It cannot verify sign-in or inspect a conversation. See the
  [OpenAI desktop guide](https://learn.chatgpt.com/docs/app) and
  [Claude Desktop guide](https://support.claude.com/en/articles/10065433-install-claude-desktop).
- **Linux** supports system-installed `/usr/bin/chatgpt` and
  `/usr/bin/claude-desktop` launched through the systemd user session. A
  root-owned executable and trusted parent directories are required. OpenAI
  documents [Arch and ARM64 preview support](https://learn.chatgpt.com/docs/linux/linux-app).
  Anthropic’s [Linux beta](https://support.claude.com/en/articles/10065433-install-claude-desktop)
  lists Ubuntu and Debian. Claude availability on Omarchy remains unverified.
- **Hyprland** with `SEYMOUR_DESKTOP=1` first checks mapped app classes.
  Clicking the name focuses an existing window. The adjacent window icon
  brings a window from another workspace to the current one using
  [Hyprland dispatchers](https://wiki.hypr.land/0.49.0/configuring/dispatchers/).
  Only its app and workspace are reported. The disposable Qwen4 preview
  keeps desktop management off.
- **Missing** means no recognized bundle, executable or mapped window was found.
  The inventory may take up to a few seconds to refresh. Desk never substitutes
  a CLI session or web page for a missing app.

## Verification

```sh
.venv/bin/python -B -m pytest -q tests/test_native_apps.py
.venv/bin/python -I -B scripts/check_desk.py
```

The tests use simulated launches and providers. Chromium exercises a real
temporary Team service, confirmation, inbox visibility and cleanup. The native
launch and focus actions still need a real desktop check after installation.
