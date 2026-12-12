"""Windows AGY inbox notifier. Only fixed text and a UUID reach the terminal."""
import ctypes as c
import fnmatch
import os
from pathlib import Path
import time
from uuid import UUID

import agentbus as bus

PRESENCE = bus.HOME / ".gemini/antigravity-cli/presence"


def owners(file):
    """Find processes with an open handle to this exact presence file."""
    import msvcrt
    with file.open("rb") as f:
        handle = c.c_void_p(msvcrt.get_osfhandle(f.fileno()))
        io = (c.c_size_t * 2)()
        buf = (c.c_size_t * 128)()
        status = c.windll.ntdll.NtQueryInformationFile(handle, io, buf, c.sizeof(buf), 47)
        if status:
            raise OSError(hex(status))
        return set(buf[1:1+buf[0]]) - {os.getpid()}


def target(sid):
    if str(UUID(sid)) != sid:
        raise ValueError("Invalid conversation ID")
    file = PRESENCE / (sid + ".lock")
    if not bus.locked(file):
        return None
    k = c.windll.kernel32
    k.OpenProcess.restype = c.c_void_p
    matches = []
    for pid in owners(file):
        proc = c.c_void_p(k.OpenProcess(0x1000, False, pid))
        if not proc:
            continue
        try:
            size = c.c_uint(32768)
            exe = c.create_unicode_buffer(size.value)
            if k.QueryFullProcessImageNameW(proc, 0, exe, c.byref(size)) and Path(exe.value) == bus.BIN["agy"]:
                matches.append(pid)
        finally:
            k.CloseHandle(proc)
    return matches[0] if len(matches) == 1 else None


def empty_prompt(x, before, line, after, footer):
    return (footer.startswith("? for shortcuts") and x == 2 and before.startswith("─"*8) and after.startswith("─"*8)
            and (line == ">" or line.startswith(("> Auto mode:", "> Ask anything",
                                                  "> Plan mode:", "> Type your message"))))


class Key(c.Structure):
    _fields_ = [("type", c.c_uint), ("down", c.c_int), ("repeat", c.c_ushort),
                ("vk", c.c_ushort), ("scan", c.c_ushort), ("char", c.c_wchar),
                ("flags", c.c_uint)]


def notify(sid, reserve):
    """Attach from a dedicated worker. Never send Enter over an unverified draft."""
    pid = target(sid)
    if not pid:
        return
    k = c.windll.kernel32
    k.CreateFileW.restype = c.c_void_p
    k.FreeConsole()
    if not k.AttachConsole(pid):
        return
    handles = []

    def console(name):
        h = c.c_void_p(k.CreateFileW(name, 0xc0000000, 3, None, 3, 0, None))
        if h.value == c.c_void_p(-1).value:
            raise OSError("Missing console")
        handles.append(h)
        return h

    def screen():
        info = (c.c_short * 11)()
        if not k.GetConsoleScreenBufferInfo(out, info):
            raise OSError("Console unavailable")
        w, _, x, y = info[:4]
        lines = []
        for row in range(y-1, y+3):
            buf = c.create_unicode_buffer(w+1)
            count = c.c_uint()
            if not k.ReadConsoleOutputCharacterW(out, buf, w, row << 16, c.byref(count)):
                raise OSError("Unreadable prompt")
            lines.append(buf.value.rstrip())
        return w, y, x, *lines

    def write(text):
        events = [Key(1, down, 1, 13 if ch == "\r" else 0, 0, ch, 0)
                  for ch in text for down in (1, 0)]
        n = c.c_uint()
        if not k.WriteConsoleInputW(inp, (Key * len(events))(*events), len(events), c.byref(n)) or n.value != len(events):
            raise OSError("Console write incomplete")

    try:
        out, inp = console("CONOUT$"), console("CONIN$")
        prompt = f'AgentBus: bus_inbox(peer="agy:{sid}"), read, reply via bus_send(reply_to), bus_ack.'
        first = screen()
        if first[0] < len(prompt)+4:
            prompt = f'AgentBus: bus_inbox(peer="agy:{sid}")'
        if first[0] < len(prompt)+4 or not empty_prompt(*first[2:]):
            return
        time.sleep(.35)
        if target(sid) != pid or screen() != first or not reserve():
            return
        write(prompt)
        for _ in range(30):
            time.sleep(.1)
            current = screen()
            if current[4] == "> " + prompt and current[1] == first[1]:
                time.sleep(.2)
                if target(sid) == pid and screen() == current:
                    write("\r")
                    return True
                break
        raise OSError("Prompt changed or echo missing; Enter withheld")
    finally:
        for h in handles:
            k.CloseHandle(h)
        k.FreeConsole()


def poll(db, since):
    cfg = bus.config()
    if not cfg.get("agy_tui", True):
        return
    rows = db.execute("""SELECT m.* FROM messages m LEFT JOIN agy_notices n ON m.id=n.id
        WHERE m.to_peer LIKE 'agy:%' AND m.to_peer NOT IN ('agy:inbox','agy:auto')
        AND m.state='pending' AND n.id IS NULL AND m.created>=? ORDER BY m.created""",
        (max(since, time.time()-cfg["max_message_age_seconds"]),)).fetchall()
    seen = set()
    for row in rows:
        peer = row["to_peer"]
        policy = cfg["allow_from"].get(peer, ["*"])
        if peer in seen or not any(fnmatch.fnmatchcase(row["from_peer"], p) for p in policy):
            continue
        seen.add(peer)
        mid = row["id"]

        def reserve():
            with db:
                return db.execute("""INSERT OR IGNORE INTO agy_notices
                    SELECT id,? FROM messages WHERE id=? AND state='pending'""",
                    (time.time(), mid)).rowcount

        try:
            if notify(peer[4:], reserve):
                with db:
                    db.execute("UPDATE messages SET last_error=NULL WHERE id=?", (mid,))
        except (OSError, ValueError) as exc:
            with db:
                db.execute("UPDATE messages SET last_error=? WHERE id=? AND last_error IS NOT ?",
                           (str(exc), mid, str(exc)))


def watch():
    import msvcrt
    db = bus.connect()
    with (bus.ROOT / "agy-watcher.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        db.execute("CREATE TABLE IF NOT EXISTS agy_notices(id TEXT PRIMARY KEY, notified REAL)")
        until = time.time()+60
        since = time.time()
        while time.time() < until:
            if any(bus.locked(p) for p in PRESENCE.glob("*.lock")):
                until = time.time()+60
                try:
                    poll(db, since)
                except (ValueError, OSError, bus.sqlite3.Error) as exc:
                    (bus.ROOT / "agy-watcher.error").write_text(str(exc), encoding="utf8")
            time.sleep(2)


if __name__ == "__main__":
    watch()