"""Contracts for the isolated v2 entry point. No external searches or model calls."""

import io
import json
import sys
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import project_v2 as v
import project_v2_tools as t
import project_v2_mcp as mcp


def step(action, arg=""):
    return {"action": action, "input": arg}


class AgentTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(tmp)
        self.root = self.base / "work"
        self.root.mkdir()
        self.events = []
        self.confirm = Mock(return_value=True)
        self.enterContext(redirect_stdout(io.StringIO()))

    def make(self, *outputs, **kwargs):
        agent = v.Agent(
            self.root,
            Mock(side_effect=outputs),
            lambda k, d: self.events.append((k, d)),
            self.confirm,
            state=self.base / "store",
            semantic=False,
            **kwargs,
        )
        t.install(agent)
        return agent

    def test_multiple_steps_and_verification(self):
        a = self.make(
            step("calculate", "۵*۴"), step("calculate", "20/2"), step("finish"), "11", "wrong", "10"
        )
        self.assertEqual(a.run("math"), "10")
        self.assertEqual([r["output"] for r in a.records], ["20", "10.0"])
        self.assertIn(("revision", "wrong"), self.events)

    def test_no_permission_no_external(self):
        self.confirm.return_value = False
        with patch.object(t.web, "fetch") as send:
            a = self.make(step("web", "public"), "declined", verify=False)
            a.run("search")
            self.confirm.assert_called_once()
            send.assert_not_called()
            self.assertFalse(a.records[0]["success"])

    def test_offline(self):
        a = self.make("blocked", verify=False)
        with patch.object(t.web, "fetch") as send:
            a.run("/web test بدون اینترنت")
            self.confirm.assert_not_called()
            send.assert_not_called()

    def test_public_research_and_source_memory(self):
        rows = [["https://a.org/", "Example", "public text"]]
        with patch.object(t.web, "fetch", return_value=rows) as send:
            a = self.make(
                step("web", "first"),
                step("web_bing", "second"),
                step("finish"),
                "result [S1] [S9]",
                verify=False,
            )
            answer = a.run("public question")
            self.assertEqual(self.confirm.call_count, 2)
            self.assertEqual(send.call_count, 2)
            self.assertNotIn("[S9]", answer)
            b = self.make(step("finish"), "follow-up [S1]", verify=False)
            b.run("خب چیا هستن")
            self.assertEqual(send.call_count, 2)
            self.assertEqual(len(b.sources), 2)
            self.assertIn("public text", b.model.call_args.args[1]["sources"][0])
            self.assertEqual(self.make(thread="other").memory.recall("a"), ([], []))
            b.memory.clear()
            self.assertEqual(b.memory.recall("a"), ([], []))

    def test_expired_evidence(self):
        a = self.make()
        with patch("project_v2.time.time", return_value=100):
            a.memory.save("q", "summary", [{"id": "S1"}])
        hist, rows = a.memory.recall("q")
        self.assertTrue(hist)
        self.assertFalse(rows)

    def test_read_edit_reject_and_restore(self):
        f = self.root / "file.py"
        f.write_text("demo=1\n")
        arg = json.dumps({"path": "file.py", "old": "demo=1", "new": "demo=2"})
        a = self.make()
        with self.assertRaises(ValueError):
            a.act("edit", arg)
        self.confirm.return_value = False
        a = self.make()
        a.act("read", "file.py")
        with self.assertRaises(PermissionError):
            a.act("edit", arg)
        self.assertEqual(f.read_text(), "demo=1\n")
        self.confirm.return_value = True
        a = self.make()
        a.act("read", "file.py")
        a.act("edit", arg)
        self.assertIn("+demo=2", self.confirm.call_args.args[1])
        self.assertEqual(f.read_text(), "demo=2\n")
        self.assertTrue((self.root / ".ai/CHANGES.md").exists())
        a.act("rollback", "")
        self.assertEqual(f.read_text(), "demo=1\n")

    def test_paths_and_calculator(self):
        (self.root / "link").symlink_to("/etc/hosts")
        a = self.make()
        for name in (".env", "../oops", "/tmp/x", "link", "a.key", ".git/config"):
            with self.assertRaises(ValueError):
                a.act("read", name)
        self.assertEqual(t.calculate("۱۲۳۴۵ × ۶۷۸۹"), "83810205")
        for value in ("open('x')", "2**1234567", "1j"):
            with self.assertRaises(ValueError):
                t.calculate(value)

    def test_document(self):
        with ZipFile(self.root / "demo.docx", "w") as z:
            z.writestr("word/document.xml", "<doc><p><t>Hello</t></p></doc>")
        with ZipFile(self.root / "demo.xlsx", "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", '<doc><row><c r="A1"><v>42</v></c></row></doc>')
        a = self.make()
        self.assertIn("Hello", a.act("read", "demo.docx"))
        self.assertIn("A1=42", a.act("read", "demo.xlsx"))

    def test_retrieval_and_ranking(self):
        (self.root / "math.py").write_text("def load_items(): pass")
        self.assertIn("math.py:1", self.make().act("search", "load_items"))

    def test_duplicate_and_budget(self):
        a = self.make(
            step("calculate", "2+2"), step("calculate", "2+2"), "4", steps=2, verify=False
        )
        self.assertEqual(a.run("test"), "4")
        self.assertEqual(len(a.records), 1)
        self.assertIn("skip", [k for k, _ in self.events])

    def test_team(self):
        a = self.make(
            "Checklist", step("finish"), "facts", "counterexample", "answer", "OK", team=True
        )
        self.assertEqual(a.run("test"), "answer")
        self.assertEqual(
            a.model.call_args.args[1]["independent_reviews"], ["facts", "counterexample"]
        )

    def test_no_invented_reference(self):
        a = self.make(step("finish"), "Hello [S1]")
        self.assertEqual(a.run("hello"), "Hello")

    def test_direct_and_history(self):
        a = self.make()
        self.assertEqual(a.run("/calculate 123 * 45"), "5535")
        self.assertIn("5535", a.run("/history"))
        a.model.assert_not_called()

    def test_direct_read_keeps_original_text(self):
        a = self.make()
        (self.root / "example.txt").write_text("۲۱ خرداد ۲۰۲۶ [S1]")
        self.assertIn("۲۱ خرداد ۲۰۲۶ [S1]", a.run("/read example.txt"))
        self.assertIn("Unsafe", a.run("/read ../bad"))
        a.model.assert_not_called()

    def test_calendar_is_gated(self):
        self.confirm.return_value = False
        a = self.make()
        with patch.object(a.work, "guard"), patch.object(t.subprocess, "run") as run:
            with self.assertRaises(PermissionError):
                a.act("calendar", "جلسه‌های فردا")
            run.assert_not_called()
            self.assertIn("local tomorrow", self.confirm.call_args.args[1])

    def test_git_commit_local(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.org")
        (self.root / "hello.txt").write_text("One")
        git("add", "hello.txt")
        a = self.make()
        a.act("commit", "Example")
        self.assertIn("Example", a.act("git", "log"))

    def test_mcp_mock_stdio(self):
        path = self.base / "server.py"
        path.write_text("""import json,sys
for line in sys.stdin:
 msg=json.loads(line)
 if 'id' not in msg:continue
 result={'initialize':{'protocolVersion':'2025-06-18'},'tools/list':{'tools':[{'name':k,'inputSchema':{'type':'object'}} for k in ['echo','hidden']]},'tools/call':{'structuredContent':msg['params'].get('arguments',{})}}[msg['method']]
 print(json.dumps(dict(jsonrpc="2.0",id=msg["id"],result=result)),flush=True)
""")
        cfg = self.base / "mcp.json"
        cfg.write_text(
            json.dumps(
                {
                    "servers": {
                        "demo": {"command": [sys.executable, "-I", str(path)], "allow": ["echo"]}
                    }
                }
            )
        )
        cfg.chmod(0o600)
        clients = []
        a = self.make()
        try:
            mcp.connect(a, clients, cfg)
            self.assertNotIn("mcp.demo.hidden", a.tools)
            self.assertEqual(json.loads(a.act("mcp.demo.echo", '{"msg":"abc"}')), {"msg": "abc"})
            self.assertEqual(self.confirm.call_count, 2)
        finally:
            for c in clients:
                c.close()

    def test_mcp_https_session_and_sse(self):
        from email.message import Message

        def reply(seq, result, stream=False):
            body = json.dumps({"id": seq, "jsonrpc": "2.0", "result": result}).encode()
            r = io.BytesIO(b"data: " + body + b"\n\n" if stream else body)
            r.headers = Message()
            if seq == 1:
                r.headers["Mcp-Session-Id"] = "fixture"
            r.headers["Content-Type"] = "text/event-stream" if stream else "application/json"
            return r

        client = mcp.Client({"url": "https://example.org/mcp"})
        with patch.object(mcp, "build_opener") as build:
            op = build.return_value
            op.open.side_effect = [
                reply(1, {"protocolVersion": mcp.VERSION}),
                reply(2, {}),
                reply(3, {"tools": [], "nextCursor": "more"}),
                reply(4, {"tools": [{"name": "demo"}]}, True),
                reply(5, {"content": [{"type": "text", "text": "done"}]}),
            ]
            self.assertEqual(list(client.discover()), [{"name": "demo"}])
            self.assertEqual(client.invoke("demo", "{}"), "done")
            self.assertEqual(op.open.call_args.args[0].get_header("Mcp-session-id"), "fixture")
        with self.assertRaises(ValueError):
            mcp.Client({"url": "http://example.org"})

    def test_ollama_local_models(self):
        import project_ollama as o

        tags = {
            "models": [
                {"name": o.ALIASES["general"]},
                {"name": o.ALIASES["code"], "remote_host": "example.org"},
                {"name": "unregistered"},
            ]
        }
        with patch.object(o, "api", return_value=tags):
            self.assertEqual(o.installed(), ["general"])

    def test_ollama_planner(self):
        import project_ollama as o

        answer = step("calculate", "123*45")
        with (
            patch.object(v.Path, "is_file", return_value=True),
            patch.object(
                o, "api", return_value={"message": {"content": json.dumps(answer)}}
            ) as api,
        ):
            m = v.Local("general", "ollama")
            self.assertEqual(m("plan", {}, actions=["calculate", "finish"], limit=100), answer)
            route, payload = api.call_args.args
            self.assertEqual(route, "chat")
            self.assertEqual(payload["options"]["num_predict"], 100)
            self.assertIn("oneOf", payload["format"])
            self.assertFalse(payload["think"])
            api.return_value = {"message": {"content": "  "}}
            with self.assertRaises(ValueError):
                m("answer", {})

    def test_gateway_config_and_malformed_approval(self):
        import project_v2_ui as ui
        from types import SimpleNamespace

        opts = SimpleNamespace(
            project=self.root, port=8082, model="general", thread="test", fast=True, no_memory=True
        )
        with patch.object(ui, "ThreadingHTTPServer") as make:
            ui.server(opts, Mock())
            handler = make.call_args.args[1]

        def request(path, origin="http://127.0.0.1:8082"):
            client = Mock()
            client.makefile.return_value = io.BytesIO(
                (
                    f"POST /{path} HTTP/1.0\r\nHost: 127.0.0.1:8082\r\nOrigin: {origin}\r\nX-AI2: 1\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n"
                    + "{}"
                ).encode()
            )
            handler(client, ("127.0.0.1", 1), SimpleNamespace(server_port=8082))
            return b"".join(c.args[0] for c in client.sendall.call_args_list)

        result = request("config")
        self.assertIn(b"200 OK", result)
        self.assertNotIn("DEFAULT", json.loads(result.split(b"\r\n\r\n")[1])["models"])
        self.assertIn(b"403", request("config", "http://example.org"))
        self.assertIn(b"409", request("decision"))
        self.assertIn(b"400", request("threads"))
        self.assertIn(b"400", request("messages"))
        opts.no_memory = False
        a = self.make(thread="default")
        a.memory.save("q", "summary", [])
        self.make(thread="other").memory.save("other question", "private", [])
        with patch.object(ui, "Agent", return_value=a):
            self.assertEqual(len(json.loads(request("threads").split(b"\r\n\r\n")[1])), 2)
            self.assertEqual(
                json.loads(request("messages").split(b"\r\n\r\n")[1]),
                [{"question": "q", "answer": "summary"}],
            )

    def test_direct_command_single_effect(self):
        a = self.make()
        with patch.object(t.sandbox, "run", return_value=(0, "hello")) as isolated:
            self.assertEqual(a.run("/terminal echo hello"), "hello")
            isolated.assert_called_once()
            self.confirm.assert_called_once()
            a.model.assert_not_called()

    def test_budget_and_unknown_actions(self):
        a = self.make(step("destroy", "anything"), step("finish"), "nothing", verify=False)
        self.assertEqual(a.run("test"), "nothing")
        self.assertFalse(a.records[0]["success"])
        self.confirm.assert_not_called()
        a = self.make()
        with patch.object(t.web, "fetch", return_value=[["https://a.org", "x", "y"]]) as send:
            for n in range(3):
                a.act("web", str(n))
            with self.assertRaises(ValueError):
                a.act("web", "4")
            self.assertEqual(send.call_count, 3)

    def test_radio_lookup_and_short_clarification(self):
        for question in ("چند مدل sdr بران پیدا کن", "رادیو sdr", "چند مدل SDR برام پیدا کن"):
            self.confirm.reset_mock()
            agent = self.make("HackRF One [S1]", verify=False, memory=False)
            with patch.object(
                t.web, "fetch", return_value=[["https://example.org", "SDR", "HackRF One"]]
            ) as send:
                self.assertIn("HackRF", agent.run(question))
                send.assert_called_once_with(t.web.SDR_HARDWARE, t.net.default_engine())
                self.confirm.assert_called_once()
                self.assertIn("Software Defined Radio", self.confirm.call_args.args[1])
                self.assertIn("approved", [name for name, _ in self.events])
                agent.model.assert_called_once()
        self.assertFalse(v.catalog_intent("SDR در فروش", []))
        self.assertFalse(v.catalog_intent("رادیو", []))
        self.assertTrue(v.catalog_intent("رادیو", [{"question": "چند مدل sdr بران پیدا کن"}]))

    def test_granted_then_failed_is_not_denial(self):
        a = self.make(verify=False)
        with patch.object(t.web, "fetch", side_effect=t.web.SearchError("HTTP 403")) as send:
            answer = a.run("چند مدل sdr بران پیدا کن")
            self.assertIn("HTTP 403", answer)
            self.assertIn("ثبت شد", answer)
            self.assertNotIn("رد شد", answer)
            self.confirm.assert_called_once()
            send.assert_called_once()

    def test_radio_denied_and_offline(self):
        self.confirm.return_value = False
        with patch.object(t.web, "fetch") as send:
            a = self.make(step("finish"), "offline", verify=False)
            self.assertIn("ارسال نشد", a.run("چند مدل SDR بران پیدا کن"))
            self.assertEqual(a.run("چند مدل SDR بدون اینترنت"), "offline")
            self.confirm.assert_called_once()
            send.assert_not_called()
