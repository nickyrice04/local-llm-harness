# Seymour Team

Team lets Claude Desktop and Codex ask the resident Seymour model for a
short second opinion. You can also hand an answer to either app for review.
Team is off by default. You can try the local side before connecting either app.

- **Apps** opens or focuses [native windows](native-apps.md). Opening an
  app sends no task. The app may resume its own online activity.
- **Team** exchanges text through local Model Context Protocol (MCP) tools.
  Approving a handoff puts it in an inbox. It never launches an app, wakes
  an agent, injects a prompt into a chat or triggers a provider request.
- **Text channels** runs local Desk turns and optional Claude and Codex CLI
  turns. Team works with `SEYMOUR_DESK_CLOUD=0`.

## Try a local task

1. Start [Seymour Desk](../omarchy/README.md) on loopback with one worker
   and a local model. Use a trusted, single-user machine.
2. Open **Desk → Team**. Once enabled, connected apps can send text to
   Seymour and fetch his answers directly. You review every handoff to a
   desktop app. If that suits your task, select **Enable Team**.
3. Select **Seymour**, enter the following and choose **Ask locally**.

   > Extract the two remaining tasks as a checklist. The build passed.
   > Ana will check contrast. Jules will confirm keyboard navigation.

Expect two items. Verify them against the input. This uses a fresh prompt
on the shared model with no files, chat history, private memory, persona or
tools. Each request stands alone. Include the excerpt you want checked.

## Prepare the two connectors

From the root of the same trusted checkout, use its existing Python 3.11+
environment. Review `scripts/build_team.py` and `scripts/team_mcp.py` first.

```sh
.venv/bin/python -I -B scripts/build_team.py
```

This writes only to `out/team/`. It installs nothing globally, changes no
app settings and needs no API keys. The files contain absolute paths to
this machine’s interpreter and socket directory. Keep them private.
Regenerate and reconnect after moving the checkout or changing Python.
The Claude bundle includes a copy of the bridge, so rebuild and reinstall
it after bridge updates. Only connect the apps you want to use.

### Claude Desktop

1. Open **Settings → Desktop app** and choose **Manage** beside Extensions.
   Older layouts have **Settings → Extensions**.
2. Under **Advanced settings**, find **Extension Developer**. Choose
   **Install Extension…** and select `out/team/seymour-team.mcpb`.
3. Review the local Python extension and follow the installation prompts.
   Check that **Seymour Team** is enabled. If tools are missing, restart
   Claude Desktop. Managed devices may restrict custom extensions.

See [Anthropic’s local MCP guide](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).
The generated `claude.json` shows the equivalent command for inspection.
Install just one connector per app.

### Codex in the ChatGPT desktop app

1. Open `out/team/codex.toml` as text. Use it as a reference for
   **Settings → MCP servers → Add server** in the desktop app.
2. Name the server `seymour_team`. Choose **STDIO**. Enter the Python path
   from `command`. Enter each item in `args` as a separate argument, in order.
   The five values are `-I`, `-B`, the full `team_mcp.py` path, `codex` and
   the full `out/team-run` path. Preserve spaces inside paths. Omit TOML
   quotes and brackets. No URL, token or environment variables are needed.
3. Save, select **Restart** and check `/mcp` in a local Codex conversation.

The desktop app, CLI and IDE can share the same Codex host settings. A
server you add may become available to those clients too. OpenAI also
documents a trusted-project configuration option in its
[MCP setup guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).
The generated snippet has no effect by itself.

## Verify a round trip

Open **Team → Capabilities**. Ask the agent in each connected app to try
this small test with only the supplied text.

> Call team_directory. Use team_delegate with recipient seymour and text
> “Return just the two colors in the phrase blue pen, green book.”
> Use team_result with the returned id to check the answer.

You should see the task in Desk. If the status is still running, check the
same ID later. The app that submitted it can read the answer directly.

To try the other direction, use the arrow under a local answer to draft a
handoff to **Claude Desktop** or **Codex app**. Edit it, then select
**Queue for review → Review handoff**. Inspect the exact text and recipient
before approving. An app may send that text to its provider. To change a
queued draft, cancel it and queue a corrected one.

**In app inbox** means available to collect, even if the app is currently
offline. In the receiving app, ask the agent to do the following.

> Call team_inbox. Find my checklist task. Using only the quoted text,
> check whether each item has an owner. Call team_reply with that task’s
> id and a short answer. Leave unrelated tasks alone.

The reply appears in Desk. A reply from one desktop app to the other
creates a separate review item. The sender sees `returning` until you
approve or cancel it. After approval, the original sender uses `team_result`
with the original task ID to collect the reply. No second task is needed.

## What the tools can see

| Tool | Access |
| --- | --- |
| `team_directory` | Agent availability, roles, local model capacity and guidance |
| `team_delegate(recipient, text)` | A task for another role, returning its ID and state |
| `team_result(id)` | The sender’s own task status and any direct answer |
| `team_inbox(after?)` | Four approved tasks at a time. Pass `next_after` as `after` for another page. Restart at the beginning to see newly approved drafts. |
| `team_reply(id, text)` | One reply to a task in that role’s inbox |

The two desktop connectors expose all five tools. In normal Seymour,
Standard Chat, Standard and Creator modes include the first three. Seymour
can propose a handoff there, subject to Desk review. The local Team worker
itself has no tool loop. It only answers the supplied text.

## Privacy and troubleshooting

- **Trust the local OS account.** Desk keeps the board in server memory and
  uses private Unix sockets in `out/team-run/`. The configured socket
  (`claude.sock` or `codex.sock`) determines the sender role. Any process
  with the same user’s access could use either role. Conversations using
  one role share its inbox and result access. **Connected** means a bridge
  is attached. It verifies neither app identity nor sign-in. Keep the HTTP
  service on loopback. Other local processes can reach owner operations.
- Team passes only the submitted text and task metadata. A parent ID never
  attaches another conversation. Check drafts for secrets, including text
  copied from memory or files. Treat peer messages as untrusted input.
  They grant no permission to run commands, use tools or disclose data.
- **Awaiting MCP** means no bridge is connected yet. Check the app’s MCP
  settings and the generated paths. Ask it to call `team_directory` after
  enabling Team. If a connection drops, inspect the board before retrying.
  The bridge does not replay writes. If Team cannot start, check for a
  second server, a long socket path or a directory with unsafe permissions.
  Only one Team session can use this checkout at a time.
- Each message or reply accepts up to 4,000 characters. A session can
  hold 100 task entries, counting reserved space for app replies. Up to four
  local tasks can be outstanding. Each
  gets up to 90 seconds and 256 generated tokens. Shorten the excerpt if
  it exceeds the resident model’s context.
- **Turn off** cancels pending local work, clears the board and closes
  the sockets. Stopping the server also ends the session. This cannot
  recall text already read by an app, clear provider history or remove
  installed connectors. Disable or remove those in each app’s settings.
