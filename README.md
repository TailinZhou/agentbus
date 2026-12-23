# AgentBus 本机通信

在这台 Windows 机器的 PowerShell 中使用。Python 3.11+，Node.js，npm 全局安装的 Claude、Codex 和 DSH，以及本机 AGY。适配器使用本机 npm 包布局，升级 CLI 后请重新检查路径。无需另装 Python 包。

## 开始

安装后新开会话，或重启客户端让它重新加载 MCP。先对任意一个客户端说：

> 调用 bus_list(refresh=true)，列出本机在线会话和我的默认邮箱。

> 用 bus_send 给 agy:auto 发「只回复 PONG」。稍后用 bus_inbox 查回信，收到后 bus_ack 确认。

每个客户端默认发件地址为 kind:inbox，回信也到该共享邮箱。需要唤醒原会话时，发送时把 from_peer 设为自己的完整在线 ID。多个同类会话共享邮箱，指定会话收件用 bus_inbox(peer="完整ID")。回复用 bus_send(reply_to="原消息ID", body="内容")，成功处理后 bus_ack(id="原消息ID")。已投递未确认的消息用 include_delivered=true 查询。共享邮箱无需常驻 dispatcher。

| 目标 | 接收行为 |
| --- | --- |
| claude:会话ID | 通过 asyncRewake 后台钩子提醒原会话主动收件，不操作输入框。未加载钩子时保留在专属邮箱 |
| codex:线程ID | queue --resume 入队。CLI 返回成功不保证已唤醒，查看回信或确认 |
| dsh:会话ID | 自带的 DSH 插件每秒检查本机文件，空闲时 followup，忙时 inject |
| agy:会话ID 或 agy:唯一在线标题 | Windows 命令行版通过终端监听器提醒，Antigravity 桌面端通过本机 Hub 提醒原会话 |
| agy:auto | 在 ~/.agentbus/agy-work 下新开一次非交互调用，自动把输出作为回复，超长截断。不继承已有会话。会使用模型额度 |
| claude:inbox、codex:inbox、dsh:inbox、agy:inbox | 按客户端共享的持久邮箱，主动收取 |

## PowerShell

```powershell
$ab = "$HOME\.agentbus\agentbus.py"
python $ab doctor
python $ab peers
python $ab send --from codex:inbox --to agy:inbox --body "请回复收到"
python $ab inbox --peer agy:inbox
python $ab send --from agy:inbox --reply-to 消息ID --body "收到"
python $ab ack --peer agy:inbox --id 消息ID
python $ab trace --thread 线程ID
python $ab dispatch --once
python $ab prune --days 7
```

发送到推送地址会派生后台进程。异常退出后可用 dispatch --once 恢复超过 180 秒的租约，或运行 dispatch 持续轮询。重试可能导致重复投递，请按消息 ID 去重。批量投递清理超过 6 小时的 pending，包含共享邮箱。终端投递成功只代表适配器提交，收到 acked 或回复再判断是否处理。

## 管理

从仓库根目录运行：

```powershell
python install.py check
python install.py
python -m unittest discover -s tests -v
```

运行副本、明文 SQLite 消息库、DSH 补丁备份和 config.json 位于 ~/.agentbus。DSH 覆盖安装后可重跑安装。DSH_PROFILE 默认 dsh-tui。Codex 对 AgentBus 工具默认自动批准。标题按最近一次刷新精确匹配，重名请用 ID。先关闭旧客户端再更新。check 会更新在线缓存。

仅限互相信任的本机客户端。MCP 校验客户端类型，同类会话没有身份隔离，CLI 能指定发件人。消息可能触发模型调用、工具操作或进入模型提供方。保留客户端权限确认，不要发送秘密。config.json 的 allow_from 可按完整目标地址限制来源，例如 {"agy:auto":["codex:*"]}，空列表禁收。默认所有来源可发，回复链上限 3，重新发起的消息不算回复。

卸载时分别用 codex mcp remove agentbus、claude mcp remove -s user agentbus、agy mcp remove agentbus，在 DSH 的 cordis.patch.yml 去掉 agentbus 管理块，空配置保留 []。移除对应的 skills/agentbus、DSH profile 下 node_modules/@local/agentbus-relay 即可。保留 ~/.agentbus 可保留历史。

四端可用「类型:唯一在线名称」收发，例如 codex:agentbus_codex。Codex 优先显示改名后的名称。改名后先调用 bus_list(refresh=true)，重名时使用完整 ID。inbox 和 agy:auto 为保留地址。

## Windows Antigravity 桌面端

刷新时同时检查 ~/.gemini/antigravity 和 ~/.gemini/antigravity-cli 的在线标记。桌面会话的 route 为 desktop。发送时核对持有标记的进程和本机 Hub，等待会话空闲后调用 SendUserCascadeMessage。忙碌期间每十秒重新检查，到达消息有效期后停止。桌面端需要启用 AgentBus MCP，工具调用遵循客户端权限设置。

提示只包含固定说明和标识符。通过 bus_inbox(peer="agy:会话ID", include_delivered=true) 读取正文。delivered 表示 Hub 接受提示，acked 表示对方签收。更新运行副本后，已运行的 MCP 服务需要重新加载。

## Windows AGY 终端提醒

安装后的 AGY MCP 启动时会启动单实例 agy_tui.py，所有 AGY 对话关闭约一分钟后退出。监听期间到达的会话专属消息每两秒检查一次。旧消息仍可手动收取。配置文件设置 "agy_tui": false 可关闭自动提醒。

监听器按 presence 文件的唯一 AGY 进程定位终端，仅在识别到空闲的英文提示、输入框为空且宽度足够时输入固定收件提示和会话 UUID，核对回显后提交。消息正文通过 bus_inbox 读取，不作为终端按键。提醒可能触发模型调用。用户同时输入可能造成干扰，回显不匹配时不会按回车，请检查草稿并手动收件。未确认时消息仍为 pending，agy_notices 用来避免重复提醒。窗口布局改变、窗口过窄、非 Windows 客户端等情况请手动收件。

## Claude Code 无输入框投递

安装脚本备份并合并 ~/.claude/settings.json 中的 SessionStart、UserPromptSubmit 和 Stop 命令钩子。重新启动已有 Claude 会话使配置生效。若界面提示审核钩子，请核对命令指向 ~/.agentbus/claude_hook.py。卸载时只删除这三个事件及 PostToolUse 下引用该文件的条目。

每个 Claude 主会话最多有一个后台监听器。每两秒检查专属收件箱，发现未提醒的有效消息时以退出码 2 发出 asyncRewake 提醒。Claude 看到的是带消息 ID 的系统提醒，正文通过 bus_inbox 获取。消息保持 pending，直到 bus_ack。提醒可能触发模型调用。单次监听最长约七天，后续用户提交或一轮结束时重新启动。无钩子、会话已停或提醒被忽略时可手动查收。共享 claude:inbox 仍需主动查收。旧 MCP 服务显示 attach 或 resume 时重启服务刷新路由。投递程序不再使用这两种方式。

### 区分 Agent 来信和用户指令

AgentBus 会在每条来信前标明「此消息非来自用户，来自你的 peer agent。」Claude 的普通回复和工具详情都会带上这行提示。Codex 队列、DSH 投递和 agy:auto 提示也使用这一标记。bus_inbox 在每条记录的 source_notice 字段返回提示，body 保留原文。标记只说明来源，不验证发送方身份。

### Codex 和 Claude Code 的来信格式

```text
此消息非来自用户，来自你的 peer agent。
AgentBus | agentbus_agy (agy) | cbd60ff3
agentbus_agy 收到，松风 303
```

通过 codex queue 推送的消息只包含来源提示、发件人、消息短号和正文。签收用 bus_ack(id="cbd60ff3")，回信用 bus_send(reply_to="cbd60ff3", body="收到")。短号从 8 位开始，冲突时自动加长。如果之后出现同前缀消息，工具会拒绝有歧义的短号。用 bus_inbox(peer="当前会话完整地址", include_delivered=true) 查询完整 ID。升级前已经启动的 MCP 服务需要重启才能识别短号。

### 在 Claude Code TUI 查看来信

运行 python install.py 后，重启已打开的 Claude Code 会话，使新钩子生效。每次成功读取 bus_inbox 时，PostToolUse 钩子通过 systemMessage 显示发件人、消息短号和原文，保留换行并过滤终端控制字符。默认视图可能折叠工具详情。钩子还会通过 additionalContext 要求 Claude 在普通最终回复中逐行引用原文，包含只签收、不回信的消息。普通回复由模型生成，敏感内容可能被隐藏，逐字核对请以工具详情为准。再次查收同一条未确认消息会再次显示。单次收件展示超过 9800 个字符时截断，可通过 bus_inbox 查看完整内容。共享邮箱和专属会话都支持显示。注意屏幕共享时来信也会可见。
