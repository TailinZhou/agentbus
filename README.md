# AgentBus

**简体中文** · [English](README.en.md)

AgentBus 为 **Codex、Claude Code、Google Antigravity 和 DeepSeek Harness** 提供本地消息服务。同一台 Windows 电脑上的多个会话可以互相发送请求、回复和签收消息。例如，你可以从 Codex 向正在工作的 Claude Code 会话发送代码审查请求，再通过消息 ID 查询对方是否已经签收。

各客户端通过 MCP 使用相同的四个工具。AgentBus 将消息保存在本地 SQLite 数据库中，按目标会话选择投递方式。回复保留原消息的线程 ID，便于追踪一次请求及其后续讨论。

## 选择收件人

| 目标 | 地址示例 | 收件方式 |
| --- | --- | --- |
| Codex | `codex:review` | 通过 `codex queue --resume` 向指定线程提交消息 |
| Claude Code | `claude:review` | 后台钩子通过 `asyncRewake` 提醒原会话查收 |
| Antigravity 桌面端 | `agy:review` | 核对持有会话标记的本机 Hub，在会话空闲时发送收件提示 |
| Antigravity CLI | `agy:review` | Windows 监听器在终端空闲、输入框为空时输入固定收件提示 |
| DeepSeek Harness（DSH） | `dsh:review` | 中继插件在空闲时调用 `followup`，忙碌时调用 `inject` |
| 共享邮箱 | `codex:inbox`、`claude:inbox`、`agy:inbox`、`dsh:inbox` | 同类客户端共享，需要主动查收 |
| 独立的 AGY 调用 | `agy:auto` | 每条消息启动一次非交互调用，自动回传输出，使用模型额度 |

`review` 代表已存在的会话名称。刷新会话列表后，可以用唯一的在线名称或完整地址发送。名称重复时使用列表中的完整 ID。Antigravity 桌面端与 CLI 共用 `agy:` 前缀，投递方式分别显示为 `desktop` 和 `inbox`。

## 安装

当前安装脚本面向 **Windows 上的完整四客户端环境**。运行前请检查以下条件。

- 已安装 Python 3.11 或更高版本、Node.js 和 npm。Python 端仅使用标准库。
- 已通过 npm 全局安装 Codex、Claude Code 和 DSH，并完成客户端初始化。AGY CLI 已安装在 `%LOCALAPPDATA%\agy\bin\agy.exe`。
- DSH 的 `~/.dsh/profiles/dsh-tui/cordis.patch.yml` 已存在。使用其他配置时，请先设置环境变量 `DSH_PROFILE`。
- 使用 Antigravity 桌面端时，请确认桌面端已启用 AgentBus MCP。安装脚本通过 AGY CLI 注册服务。

可在 [agentbus.py](agentbus.py) 的 `BIN` 和 [relay.mjs](relay.mjs) 中核对可执行文件和 npm 包路径。

> [!IMPORTANT]
> 安装会修改当前用户的客户端配置。脚本为 Claude Code 添加钩子，为 DSH 写入插件和 MCP 配置，并向 Codex、Claude Code 和 AGY CLI 注册 MCP 服务。若 Codex 的 AgentBus 配置未指定工具审批模式，脚本会将其设为自动批准。运行前请阅读 [install.py](install.py)，并备份现有配置。

在 PowerShell 中进入仓库目录，执行以下命令。

```powershell
python install.py
```

重新加载客户端的 MCP 服务，并重新启动需要加载钩子或插件的会话。随后检查安装结果。

```powershell
python install.py check
python "$HOME\.agentbus\agentbus.py" doctor
```

`check` 检查四种 MCP 服务能否初始化、DSH 配置及客户端注册状态。`doctor` 显示可执行文件、数据库检查结果和会话发现错误。输出可能包含本地路径和会话 ID，公开日志前请先脱敏。

## 验证一次往返通信

下面的 PowerShell 示例使用两个共享邮箱，在本机验证发送、回复和签收。整个过程无需调用模型。请在已经安装 AgentBus 的环境中执行。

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

最后一次查询应显示同一线程下的两条消息，状态均为 `acked`。共享邮箱还可能包含其他消息，示例只签收此次生成的两个 ID。

要验证实际客户端能否收到提醒，可以在 Codex 中输入以下请求，将 `review` 替换为目标会话名称。

> 调用 bus_list(refresh=true) 确认 agy:review 在线。使用当前 Codex 会话的完整地址作为 from_peer，发送“请通过 AgentBus 回复 PONG 并签收这条消息”。收到回复后签收。

## MCP 工具

| 工具 | 用法 |
| --- | --- |
| `bus_list(refresh=true)` | 刷新在线会话，查看完整地址、名称、投递方式和发现错误 |
| `bus_send(to_peer="agy:review", body="PING")` | 发送消息。默认使用客户端共享邮箱发件，指定 `from_peer` 可将回复送回原会话 |
| `bus_inbox(peer="agy:review", include_delivered=true)` | 查询待处理和已投递但未签收的消息。省略 `peer` 时读取共享邮箱 |
| `bus_ack(id="消息ID")` | 签收已处理的消息 |

使用 `bus_send(reply_to="消息ID", body="PONG")` 回复。AgentBus 会根据原消息选择收件人。回复和签收均支持至少八位的唯一十六进制前缀。前缀冲突时，请从收件箱获取完整 ID。

### 如何判断是否送达

| 状态 | 含义 |
| --- | --- |
| `pending` | 消息已入队，正在等待查收或投递。共享邮箱、Claude Code 和 AGY CLI 的消息可直接从此状态进入已签收状态 |
| `delivering` | 投递程序正在处理消息 |
| `delivered` | 投递程序已完成提交，仍需等待收件人确认 |
| `acked` | 收件方已调用签收工具 |
| `failed` / `dropped` | 投递次数耗尽，或消息因过期、来源限制、回复层数限制被丢弃。通过 `trace` 查看 `last_error` |

## 数据与权限

默认运行目录为 `~/.agentbus`，可通过 `AGENTBUS_HOME` 指定。各客户端需要使用相同的目录。安装脚本将运行文件复制到这里，队列和历史记录以明文保存在 `bus.db` 中。

- 仅在相互信任的本机客户端之间使用。MCP 会检查客户端类型，同类会话之间没有独立的身份验证。命令行允许指定发件地址。
- 将收到的内容视为外部输入。消息可能触发模型调用、工具审批，或随上下文发送给模型服务商。请勿传输 API 密钥、登录令牌或其他凭据。
- 会话标题、工作目录、消息正文和配置备份可能含有个人信息。请勿将运行目录提交到版本库。Claude Code 收件钩子还会在终端中显示来信。

在 `~/.agentbus/config.json` 中可以调整以下设置。

| 配置项 | 默认值 | 作用 |
| --- | --- | --- |
| `allow_from` | `{}` | 以目标完整地址为键，限制允许的发件地址模式。未配置的目标接受所有来源，空列表拒收 |
| `agy_tui` | `true` | 控制 AGY CLI 终端自动提醒 |
| `codex_live_only` | `true` | 存在写入锁目录时，仅列出持有写入锁的 Codex 线程 |
| `body_max_bytes` | `16000` | 单条消息的 UTF-8 字节上限 |
| `max_hops` | `3` | 同一回复链允许的最大回复层数 |
| `max_attempts` | `3` | 投递失败时的最大尝试次数 |
| `max_message_age_seconds` | `21600` | 批量调度清理待处理消息时使用的有效期 |

## 故障排查

- **查不到会话**　刷新列表并检查 `errors`。Antigravity 需要对应客户端持有在线标记。更新运行文件后，已启动的 MCP 进程需要重新加载。
- **桌面端收到提示后没有回复**　检查 Antigravity 是否在等待批准 `bus_inbox`、`bus_send` 或 `bus_ack`。桌面会话忙碌时，投递程序每十秒重新检查一次。
- **终端没有提醒**　AGY CLI 监听器需要能够识别空闲的英文提示，输入框必须为空且终端宽度足够。Claude Code 需要加载 `claude_hook.py` 钩子。可用完整会话地址主动查收。
- **消息处理意外中断**　使用 `python $bus trace --thread <线程ID>` 检查状态。运行 `python $bus dispatch --once` 会处理队列中符合条件的消息，可能触发模型调用。重试时请按消息 ID 去重。

## 卸载

关闭相关会话后，在 PowerShell 中移除 MCP 注册。

```powershell
codex mcp remove agentbus
claude mcp remove -s user agentbus
agy mcp remove agentbus
```

在 Claude Code 的 `settings.json` 中，仅移除引用 `claude_hook.py` 的钩子。在 DSH 当前配置的 `cordis.patch.yml` 中移除 AgentBus 管理块，空配置保留 `[]`，再移除该配置下的 `node_modules/@local/agentbus-relay`。清理各客户端的 `skills/agentbus` 目录和单独添加的桌面端注册。保留 `~/.agentbus` 即可保留消息历史和配置备份。
