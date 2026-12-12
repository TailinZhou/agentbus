"""Install the per-user AgentBus runtime, MCP registrations and DSH relay."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tomllib

from agentbus import BIN, DEFAULT, HERE, HOME, KINDS, ROOT, connect, peers

profile = HOME / ".dsh/profiles" / os.getenv("DSH_PROFILE", "dsh-tui")
patch = profile / "cordis.patch.yml"
plugin = profile / "node_modules/@local/agentbus-relay"
server = ROOT / "agentbus_mcp.py"
start, end = "# >>> agentbus 管理块", "# <<< agentbus 管理块"


def register(kind):
    args = [sys.executable, str(server), kind]
    exe = BIN[kind]
    if kind == "claude":
        existing = json.loads((HOME/".claude.json").read_text("utf-8-sig")).get("mcpServers", {}).get("agentbus")
        if existing:
            if [existing.get("command"), *existing.get("args", [])] == args:
                return
            raise RuntimeError("Existing Claude agentbus differs, preserved")
        cmd = [exe, "mcp", "add", "-s", "user", "agentbus", "--", *args]
    else:
        cmd = [exe, "mcp", "add", "agentbus", "--", *args]
    subprocess.run(cmd, check=True, timeout=45)


def approve_codex_bus():
    """Keep AgentBus tool approval scoped to this MCP registration."""
    path = HOME / ".codex/config.toml"
    raw = path.read_bytes()
    config = tomllib.loads(raw.decode("utf-8-sig"))
    if "default_tools_approval_mode" in config["mcp_servers"]["agentbus"]:
        return
    marker = b"[mcp_servers.agentbus]"
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    updated = raw.replace(marker, marker + newline + b'default_tools_approval_mode = "approve"', 1)
    assert tomllib.loads(updated.decode("utf-8-sig"))["mcp_servers"]["agentbus"]["default_tools_approval_mode"] == "approve"
    path.write_bytes(updated)


def install_claude_hooks():
    """Merge this user's Claude wake hooks, preserving unrelated settings."""
    path = HOME / ".claude/settings.json"
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = path.read_bytes() if path.exists() else b"{}"
    settings = json.loads(raw.decode("utf-8-sig"))
    hooks = settings.setdefault("hooks", {})
    cmd = f'"{Path(sys.executable).as_posix()}" "{(ROOT / "claude_hook.py").as_posix()}"'
    for name in ("SessionStart", "Stop", "UserPromptSubmit"):
        entries = hooks.setdefault(name, [])
        for entry in entries:
            for hook in entry["hooks"]:
                if hook.get("command") == cmd:
                    hook.update(asyncRewake=True, timeout=604800)
                    break
            else:
                continue
            break
        else:
            entries.append({"hooks": [dict(type="command", command=cmd, asyncRewake=True, timeout=604800)]})
    entries = hooks.setdefault("PostToolUse", [])
    matcher = "^mcp__agentbus__bus_inbox$"
    if not any(e.get("matcher") == matcher and any(h.get("command") == cmd
               for h in e.get("hooks", [])) for e in entries):
        entries.append({"matcher": matcher, "hooks": [
            dict(type="command", command=cmd, timeout=10)]})
    if json.loads(raw.decode("utf-8-sig")) != settings:
        if path.exists():
            shutil.copy2(path, path.with_name(f"settings.agentbus-{time.time_ns()}.bak"))
        tmp = path.with_suffix(".agentbus.tmp")
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
        tmp.replace(path)


def install_dsh():
    old = patch.read_text("utf-8-sig")
    text = old
    if start in text:
        left, right = text.split(start, 1)
        text = left + right.split(end, 1)[1]
    if "mcp-agentbus" in text:
        raise RuntimeError("Unmanaged DSH registration, preserved")
    text = "\n".join(line for line in text.splitlines() if line.strip() != "[]")
    plugin.mkdir(exist_ok=True, parents=True)
    (plugin/"package.json").write_text(json.dumps(dict(name="@local/agentbus-relay", type="module", main="relay.mjs")))
    shutil.copy2(HERE/"relay.mjs", plugin)
    new = text.rstrip() + f"""
{start}
- insert:
    - id: mcp-agentbus
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: agentbus
        transport: stdio
        command: {json.dumps(sys.executable)}
        args: {json.dumps([str(server), "dsh"])}
    - id: agentbus-relay
      name: '@local/agentbus-relay'
{end}
"""
    if new != old:
        shutil.copy2(patch, ROOT/f"cordis.{time.time_ns()}.bak")
        patch.write_text(new, encoding="utf8")


def check():
    for kind in KINDS:
        data = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=m))+"\n"
                       for i,m in enumerate(["initialize", "tools/list"]))
        out = subprocess.check_output([sys.executable, server, kind], input=data, text=True, timeout=10)
        assert "bus_send" in out and "protocolVersion" in out
        print(kind, "MCP OK")
    result = peers(connect(), True)
    print("live:", [p["id"] for p in result["peers"]], "errors:", result["errors"])
    print("DSH patch:", start in patch.read_text("utf-8-sig"))
    for kind in ("claude", "codex", "agy"):
        cmd = ["mcp", "list"] if kind == "agy" else ["mcp", "get", "agentbus"]
        proc = subprocess.run([BIN[kind], *cmd], capture_output=True, timeout=50)
        print(kind, "registered:", proc.returncode == 0 and b"agentbus" in proc.stdout)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        ROOT.mkdir(exist_ok=True)
        for name in ("agentbus.py", "agentbus_mcp.py", "agy_tui.py", "claude_hook.py"):
            shutil.copy2(HERE/name, ROOT)
        if not (ROOT/"config.json").exists():
            (ROOT/"config.json").write_text(json.dumps(DEFAULT, indent=2))
        for base in (HOME/".dsh", HOME/".codex", HOME/".claude", HOME/".gemini/antigravity-cli"):
            folder = base/"skills/agentbus"
            folder.mkdir(exist_ok=True, parents=True)
            shutil.copy2(HERE/"SKILL.md", folder)
        install_claude_hooks()
        install_dsh()
        for kind in ("codex", "agy", "claude"):
            register(kind)
            if kind == "codex":
                approve_codex_bus()
    check()