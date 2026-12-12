import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentbus as bus
import agy_tui
import claude_hook


class BusTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = patch.object(bus, "ROOT", Path(folder.name))
        root.start()
        self.addCleanup(root.stop)
        self.db = bus.connect()
        self.addCleanup(self.db.close)

    def test_four_clients(self):
        clients = {}
        for kind in bus.KINDS:
            child = subprocess.Popen([sys.executable, bus.HERE/"agentbus_mcp.py", kind],
                                     env=os.environ | {"AGENTBUS_HOME":str(bus.ROOT)},
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.addCleanup(child.communicate)
            clients[kind] = child

        def call(kind, name, **args):
            client = clients[kind]
            req = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name="bus_"+name, arguments=args))
            client.stdin.write(json.dumps(req)+"\n")
            client.stdin.flush()
            result = json.loads(client.stdout.readline())["result"]
            self.assertFalse(result.get("isError"), result)
            return json.loads(result["content"][0]["text"])

        for a in clients:
            for b in clients:
                if a == b:
                    continue
                sent = call(a, "send", to_peer=b+":inbox", body="你好")
                msg, = call(b, "inbox")
                self.assertEqual(msg["id"], sent["id"])
                reply = call(b, "send", reply_to=msg["id"], body="收到")
                self.assertEqual(sent["thread_id"], reply["thread_id"])
                self.assertTrue(call(b, "ack", id=msg["id"])["acked"])
                answer, = call(a, "inbox")
                self.assertEqual(answer["body"], "收到")
                self.assertTrue(call(a, "ack", id=answer["id"])["acked"])

    def test_agy_title(self):
        db = self.db
        insert = "INSERT INTO peers VALUES(?,'agy','loopkit_agy','','inbox',1,0)"
        with db:
            db.execute(insert, ("agy:first",))
        m = bus.send(db, "codex:inbox", "hi", "agy:loopkit_agy")
        self.assertEqual(bus.inbox(db, "agy:loopkit_agy")[0]["to_peer"], "agy:first")
        bus.send(db, "agy:loopkit_agy", "ok", reply_to=m["id"])
        self.assertTrue(bus.ack(db, m["id"], "agy:loopkit_agy")["acked"])
        with db:
            db.execute(insert, ("agy:second",))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            bus.send(db, "codex:inbox", "hi", "agy:loopkit_agy")

    def test_codex_rename(self):
        root = bus.ROOT / ".codex"
        root.mkdir()
        state = bus.sqlite3.connect(root / "state_5.sqlite")
        self.addCleanup(state.close)
        state.executescript("""
            CREATE TABLE threads(id,title,cwd,archived);
            INSERT INTO threads VALUES('one','original','.',0);
            INSERT INTO threads VALUES('two','fallback','.',0);
        """)
        with patch.object(bus, "HOME", bus.ROOT), patch.object(bus, "KINDS", ("codex",)):
            self.assertEqual(bus.sync(self.db), {})
            self.assertEqual(bus.resolve_peer(self.db, "codex:original"), "codex:one")
            state.executescript("""
                ALTER TABLE threads ADD COLUMN name;
                UPDATE threads SET name='agentbus_codex' WHERE id='one';
            """)
            self.assertEqual(bus.sync(self.db), {})
            self.assertEqual(bus.resolve_peer(self.db, "codex:fallback"), "codex:two")
            with self.assertRaisesRegex(ValueError, "Unknown"):
                bus.resolve_peer(self.db, "codex:original")
            msg = bus.send(self.db, "codex:inbox", "hi", "codex:agentbus_codex", background=False)
            with patch.object(bus, "run") as run:
                bus.dispatch(self.db, msg["id"])
                self.assertEqual(run.call_args.args[0][2:4], ["--thread", "one"])
            bus.send(self.db, "codex:agentbus_codex", "ok", reply_to=msg["id"])
            self.assertEqual(bus.inbox(self.db, "codex:inbox")[0]["from_peer"], "codex:one")

    def test_agy_prompt_guard(self):
        bar = chr(9472)*90
        footer = "? for shortcuts"
        self.assertTrue(agy_tui.empty_prompt(2, bar, ">", bar, footer))
        self.assertFalse(agy_tui.empty_prompt(2, bar, ">", bar, "esc to cancel"))
        self.assertFalse(agy_tui.empty_prompt(2, bar, "> draft", bar, footer))
        self.assertFalse(agy_tui.empty_prompt(2, bar, "> Allow?", bar, footer))

    def test_agy_notify_once(self):
        db = self.db
        with db:
            db.execute("CREATE TABLE agy_notices(id TEXT PRIMARY KEY, notified REAL)")
            db.execute("INSERT INTO peers VALUES('agy:one','agy','one','','inbox',1,0)")
        bus.send(db, "codex:inbox", "old", "agy:one")
        since = bus.time.time() + 1
        with patch.object(bus.time, "time", return_value=since+1):
            m = bus.send(db, "codex:inbox", "new", "agy:one")
        with patch.object(agy_tui, "notify", side_effect=lambda sid, reserve: reserve()) as mock:
            agy_tui.poll(db, since)
            agy_tui.poll(db, since)
            mock.assert_called_once()
        self.assertEqual(db.execute("SELECT id FROM agy_notices").fetchone()[0], m["id"])
        self.assertEqual(len(bus.inbox(db, "agy:one")), 2)

    def test_claude_hook_preserves_inbox_and_skips_legacy_attach(self):
        db = self.db
        with db:
            db.execute("CREATE TABLE claude_notices(id TEXT PRIMARY KEY, notified REAL)")
            db.execute("INSERT INTO peers VALUES('claude:one','claude','one','','attach:old',1,0)")
        with patch.object(bus.subprocess, "Popen") as spawn:
            m = bus.send(db, "codex:inbox", "hello", "claude:one")
            self.assertEqual(m["delivery"], "inbox")
            self.assertFalse(bus.dispatch(db, m["id"]))
            spawn.assert_not_called()
        self.assertIsNone(claude_hook.claim(db, "claude:two"))
        self.assertEqual(claude_hook.claim(db, "claude:one"), m["id"])
        self.assertIsNone(claude_hook.claim(db, "claude:one"))
        self.assertEqual(bus.inbox(db, "claude:one")[0]["id"], m["id"])
        self.assertTrue(bus.ack(db, m["id"], "claude:one")["acked"])
        next_msg = bus.send(db, "codex:inbox", "next", "claude:one")
        self.assertEqual(claude_hook.claim(db, "claude:one"), next_msg["id"])

    def test_hops(self):
        a,b = "agy:inbox","codex:inbox"
        m = bus.send(self.db,a,"x",b)
        for i in range(4):
            a,b = b,a
            m = bus.send(self.db,a,"x",reply_to=m["id"])
            self.assertEqual(m["state"], "pending" if i < 3 else "dropped")

    def test_retry_and_lease(self):
        db = self.db
        db.execute("INSERT INTO peers VALUES('codex:test','codex','','','queue',1,0)")
        db.commit()
        bus.send(db,"agy:inbox","hi","codex:test",background=False)
        with patch.object(bus,"deliver",side_effect=RuntimeError()):
            self.assertTrue(bus.dispatch(db))
            self.assertFalse(bus.dispatch(db))
        db.execute("UPDATE messages SET state='delivering',lease_at=0,next_attempt_at=0")
        db.commit()
        with patch.object(bus,"deliver") as send:
            self.assertTrue(bus.dispatch(db))
            self.assertFalse(bus.dispatch(db))
            send.assert_called_once()
        self.assertEqual(bus.inbox(db,"codex:test",True)[0]["attempts"],2)