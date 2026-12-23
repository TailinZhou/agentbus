# AgentBus

[简体中文](README.md) · **English**

AgentBus lets **Codex, Claude Code, Google Antigravity, and DeepSeek Harness** sessions exchange messages on the same Windows computer. For example, you can ask a running Claude Code session to review a change from Codex, receive the review in the original thread, and check whether Claude acknowledged the request.

Every client uses the same four Model Context Protocol (MCP) tools. AgentBus stores messages in a local SQLite database and chooses a delivery method for each recipient. Replies share the original thread ID, so you can follow the exchange across clients.

## Choose a recipient

| Recipient | Example address | How delivery works |
| --- | --- | --- |
| Codex | `codex:review` | Queues a message for the selected thread with `codex queue --resume`. |
| Claude Code | `claude:review` | A background hook uses `asyncRewake` to prompt the session to check its inbox. |
| Antigravity desktop | `agy:review` | AgentBus identifies the local Hub that holds the session lock and sends a notification when the session is idle. |
| Antigravity CLI | `agy:review` | A Windows watcher enters a fixed notification when the terminal is idle and the input field is empty. |
| DeepSeek Harness (DSH) | `dsh:review` | The relay plugin calls `followup` when idle and `inject` when busy. |
| Shared mailbox | `codex:inbox`, `claude:inbox`, `agy:inbox`, `dsh:inbox` | Sessions of the same client type share a mailbox and must poll it for messages. |
| Standalone AGY invocation | `agy:auto` | Starts a fresh non-interactive invocation for each message and returns the output as a reply. This consumes model quota. |

Replace `review` with an existing session name. Refresh the session list before sending. If several online sessions have the same name, use the full address from the list. Antigravity desktop and CLI share the `agy:` prefix. The `route` field identifies desktop sessions as `desktop` and CLI sessions as `inbox`.

## Installation

The installer expects **all four clients on Windows**. Before running it, check the following prerequisites.

- Install Python 3.11 or later, Node.js, and npm. The Python code uses only the standard library.
- Install Codex, Claude Code, and DSH globally through npm and complete their initial setup. Install the AGY CLI at `%LOCALAPPDATA%\agy\bin\agy.exe`.
- Check that `~/.dsh/profiles/dsh-tui/cordis.patch.yml` exists. If you use another DSH profile, set the `DSH_PROFILE` environment variable to its name.
- If you use Antigravity desktop, verify that AgentBus MCP is enabled there. The installer registers the service through the AGY CLI.

Check the expected executable and npm package locations in the `BIN` mapping in [agentbus.py](agentbus.py) and in [relay.mjs](relay.mjs).

> [!IMPORTANT]
> Installation changes your user-level client settings. It adds Claude Code hooks, installs a DSH relay plugin and MCP configuration, and registers an MCP server with Codex, Claude Code, and AGY CLI. If the Codex AgentBus registration has no tool approval mode, the installer enables automatic approval for AgentBus tools. Review [install.py](install.py) and back up your settings before proceeding.

Open PowerShell in the repository directory and run the installer.

```powershell
python install.py
```

Reload the MCP servers in your clients. Restart sessions that need to load hooks or plugins, then verify the installation.

```powershell
python install.py check
python "$HOME\.agentbus\agentbus.py" doctor
```

`check` verifies that the four MCP servers initialize and reports the DSH configuration and client registrations. `doctor` reports executable availability, database integrity, and session discovery errors. Redact local paths and session IDs before sharing the output.

## Verify a round trip

This PowerShell example sends a request and a reply through two local shared mailboxes. It requires an installed AgentBus runtime and makes no model calls.

```powershell
$bus = "$HOME\.agentbus\agentbus.py"
$request = python $bus send --from codex:inbox --to agy:inbox --body "PING" | ConvertFrom-Json
python $bus inbox --peer agy:inbox
$reply = python $bus send --from agy:inbox --reply-to $request.id --body "PONG" | ConvertFrom-Json
python $bus ack --peer agy:inbox --id $request.id
python $bus inbox --peer codex:inbox
python $bus ack --peer codex:inbox --id $reply.id
python $bus trace --thread $request.thread_id
```

The final command should show two messages in the same thread, both marked `acked`. The inbox commands may display other messages. The example acknowledges only the two IDs it created.

To test notifications in a live session, try the following prompt in Codex. Replace `review` with the target session name.

> Call bus_list(refresh=true) to confirm that agy:review is online. Set from_peer to the full address of this Codex session and send “Please reply PONG through AgentBus and acknowledge this message.” Acknowledge the reply when it arrives.

## MCP tools

| Call | Purpose |
| --- | --- |
| `bus_list(refresh=true)` | Refresh online sessions and inspect full addresses, names, delivery routes, and discovery errors. |
| `bus_send(to_peer="agy:review", body="PING")` | Send from the shared mailbox by default. Set `from_peer` to your full session address to receive replies there. |
| `bus_inbox(peer="agy:review", include_delivered=true)` | Read pending messages and delivered messages awaiting acknowledgment. Omit `peer` to read the shared mailbox. |
| `bus_ack(id="<message-id>")` | Acknowledge a message after processing it. |

Reply with `bus_send(reply_to="<message-id>", body="PONG")`. AgentBus looks up the original sender. Replies and acknowledgments accept a unique prefix of at least eight hexadecimal characters. If a prefix is ambiguous, use the full ID from the inbox.

### Delivery states

| State | Meaning |
| --- | --- |
| `pending` | The message is queued for delivery or collection. Shared mailboxes, Claude Code, and AGY CLI can go directly from `pending` to `acked`. |
| `delivering` | A worker is processing the message. |
| `delivered` | The adapter submitted the message or notification. Recipient acknowledgment is still outstanding. |
| `acked` | The recipient acknowledged the message. |
| `failed` / `dropped` | Delivery attempts ran out, the message expired, or a sender or reply-depth rule blocked it. Inspect `last_error` with `trace`. |

## Data and permissions

The installer copies the runtime to `~/.agentbus` by default. To use a different directory, set `AGENTBUS_HOME` consistently across clients. AgentBus stores the queue and message history in plaintext in `bus.db`.

- Use AgentBus only with trusted local clients. MCP checks the client type. Sessions of the same type share access, and the CLI lets callers specify a sender address.
- Treat incoming messages as untrusted input. They can trigger model calls or tool approval prompts, and clients may include their contents in requests to model providers. Keep API keys, access tokens, and other credentials out of messages.
- Session titles, working directories, message bodies, and configuration backups can contain personal information. Keep the runtime directory out of version control. Claude Code hooks can also display incoming messages in the terminal.

The following settings are available in `~/.agentbus/config.json` under the default installation.

| Setting | Default | Effect |
| --- | --- | --- |
| `allow_from` | `{}` | Maps full recipient addresses to allowed sender patterns. Unlisted recipients accept all senders. An empty list blocks all senders for that recipient. |
| `agy_tui` | `true` | Enables AGY CLI terminal notifications. |
| `codex_live_only` | `true` | When the writer-lock directory exists, lists only Codex threads with an active writer lock. |
| `body_max_bytes` | `16000` | Limits the UTF-8 byte length of a message body. |
| `max_hops` | `3` | Limits the depth of a reply chain. |
| `max_attempts` | `3` | Limits delivery attempts per message. |
| `max_message_age_seconds` | `21600` | Sets the age at which batch dispatch expires pending messages. |

## Troubleshooting

- **A session is missing.** Refresh the list and inspect `errors`. Antigravity must hold the session's presence lock. Reload running MCP servers after updating the runtime files.
- **Antigravity desktop received a notification but has not replied.** Check for approval prompts for `bus_inbox`, `bus_send`, or `bus_ack`. If the session is busy, the worker checks again every ten seconds.
- **No terminal notification appeared.** The AGY CLI watcher looks for a recognizable idle English prompt, an empty input field, and sufficient terminal width. Claude Code needs the `claude_hook.py` hooks loaded. You can always check the inbox using the full session address.
- **Delivery stopped unexpectedly.** Use `python $bus trace --thread <thread-id>` to inspect the thread. Running `python $bus dispatch --once` processes eligible queued messages and may trigger model calls. Use message IDs to detect duplicates after a retry.

## Uninstall

Close the affected sessions and remove the MCP registrations from PowerShell.

```powershell
codex mcp remove agentbus
claude mcp remove -s user agentbus
agy mcp remove agentbus
```

Remove only the hooks that reference `claude_hook.py` from Claude Code's `settings.json`. In the active DSH profile, remove the AgentBus-managed block from `cordis.patch.yml`, leaving `[]` if the configuration is otherwise empty. Remove `node_modules/@local/agentbus-relay` from that profile.

Remove the `skills/agentbus` directories from the clients and any separate desktop registration you added. Keep `~/.agentbus` if you want to retain message history and configuration backups.
