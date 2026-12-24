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

    def test_live_tools_use_only_approved_structured_data(self):
        for question, term, provider, link, body in [
            (
                "قیمت امروز مادربرد ASUS B650 چنده؟",
                "ASUS B650",
                "ترب",
                "https://torob.com/p/test/",
                "از 10,000 تومان",
            ),
            (
                "/web اخبار فناوری امروز رو بگو",
                "فناوری",
                t.online.NEWS,
                "https://digiato.com/item",
                "دیجیاتو · انتشار 12:00",
            ),
        ]:
            with (
                self.subTest(question=question),
                patch.object(t.web, "fetch", return_value=[[link, "Example", body]]) as send,
            ):
                self.confirm.reset_mock()
                a = self.make()
                answer = a.run(question)
                self.assertIn(body, answer)
                self.assertIn("[S1]", answer)
                self.assertEqual(len(a.sources), 1)
                self.confirm.assert_called_once()
                send.assert_called_once_with(term, provider)
                a.model.assert_not_called()

    def test_no_news_transfer_without_approval(self):
        self.confirm.return_value = False
        with patch.object(t.web, "fetch") as send:
            self.make().run("اخبار امروز رو بگو")
            self.confirm.assert_called_once()
            self.make(offline=True, verify=False).run("/web_news موضوع")
            send.assert_not_called()

    def test_feed_day_is_tehran_and_urls_bound_to_publisher(self):
        now = t.datetime(2026, 1, 2, 1, tzinfo=t.online.TEHRAN)

        def entry(time, host="www.mehrnews.com"):
            return f"<item><title>خبر {time}</title><link>https://{host}/{time}</link><pubDate>Thu, 01 Jan 2026 {time}:00 GMT</pubDate></item>"

        raw = (
            "<rss><channel>"
            + entry("20:29")
            + entry("20:30") * 2
            + entry("21:00")
            + entry("22:30")
            + entry("21:11", "other.example")
            + "</channel></rss>"
        ).encode()
        rows = t.online.news(raw, "عمومی", t.online.NEWS, now)
        self.assertEqual([r[1] for r in rows], ["خبر 21:00", "خبر 20:30"])
        self.assertIn("2026-01-02 00:00", rows[1][2])
        with self.assertRaises(ValueError):
            t.online.news(b"<!DOCTYPE rss><rss/>", "عمومی", t.online.NEWS, now)

    def test_news_fallback_needs_separate_approval(self):
        self.confirm.side_effect = [True, False]
        with patch.object(t.web, "fetch", return_value=[]) as send:
            self.make().run("اخبار فناوری امروز رو بگو")
            send.assert_called_once_with("فناوری", t.online.NEWS)
            self.assertEqual(self.confirm.call_count, 2)
            self.assertIn("Google News", self.confirm.call_args.args[1])
            self.assertIn("فناوری when:1d", self.confirm.call_args.args[1])

    def test_news_filter_excludes_ads(self):
        now = t.datetime(2026, 1, 2, 1, tzinfo=t.online.TEHRAN)
        raw = "<rss><channel><item><title>خبر</title><link>https://digiato.com/p</link><pubDate>Thu, 01 Jan 2026 21:00:00 GMT</pubDate><category>رپورتاژ آگهی</category></item></channel></rss>"
        self.assertEqual(t.online.news(raw.encode(), "فناوری", t.online.NEWS, now), [])
        self.assertEqual(
            len(
                t.online.news(
                    raw.replace("رپورتاژ آگهی", "علمی").encode(), "فناوری", t.online.NEWS, now
                )
            ),
            1,
        )

    def test_catalog_unsupported_models_are_not_generated(self):
        with patch.object(
            t.web, "fetch", return_value=[["https://example.org", "SDR", "Generic SDR receivers"]]
        ):
            a = self.make("Unsupported-123 [S1]")
            answer = a.run("چند مدل sdr بران پیدا کن")
            self.assertNotIn("Unsupported-123", answer)
            a.model.assert_not_called()

    def test_general_search_result_parsers(self):
        opener = Mock()
        from contextlib import nullcontext

        def lookup(provider, response):
            opener.open.return_value = nullcontext(io.BytesIO(response))
            return t.online.lookup("Qt QCalendarWidget documentation", provider, opener)

        raw = b'<div id="web"><ol><li><a href="https://doc.qt.io">Qt <b>QCalendarWidget</b></a><div>widget</div></li><li><a href="https://example.org">ovens</a><div>sale</div></li></ol></div>'
        self.assertEqual(
            lookup(t.online.JP, raw), [("https://doc.qt.io", "Qt QCalendarWidget", "widget")]
        )
        data = [
            dict(
                url="https://doc.qt.io",
                title=[dict(value="QCalendarWidget")],
                extract=[dict(value="calendar")],
            )
        ]
        self.assertEqual(lookup(t.online.MW, json.dumps(data).encode())[0][2], "calendar")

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
            b = self.make("follow-up [S1]", verify=False)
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
        a = self.make("Hello [S1]")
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
                t.web, "fetch", return_value=[["https://example.org", "SDR", "HackRF One, RTL-SDR"]]
            ) as send:
                self.assertIn("HackRF", agent.run(question))
                send.assert_called_once_with(t.web.SDR_HARDWARE, t.online.JP)
                self.confirm.assert_called_once()
                self.assertIn(t.web.SDR_HARDWARE, self.confirm.call_args.args[1])
                self.assertIn("approved", [name for name, _ in self.events])
                agent.model.assert_not_called()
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
            self.assertEqual(self.confirm.call_count, 3)
            self.assertEqual(send.call_count, 3)
            self.assertIn(t.online.MW, answer)

    def test_radio_denied_and_offline(self):
        self.confirm.return_value = False
        with patch.object(t.web, "fetch") as send:
            a = self.make(step("finish"), "offline", verify=False)
            self.assertIn("ارسال نشد", a.run("چند مدل SDR بران پیدا کن"))
            self.assertEqual(a.run("چند مدل SDR بدون اینترنت"), "offline")
            self.confirm.assert_called_once()
            send.assert_not_called()

    def test_resume_after_observation(self):
        import project_v2_runs as runs

        a = self.make(step("calculate", "12*5"), verify=False, steps=2)

        def interrupt(kind, value):
            if kind == "result":
                raise BrokenPipeError()

        a.emit = interrupt
        with self.assertRaises(BrokenPipeError):
            a.run("math")
        pending = runs.listing(a.memory)
        self.assertEqual(pending[0]["step"], 1)
        b = self.make(step("calculate", "12*5"), "60", verify=False)
        with patch.object(t, "calculate") as calc:
            self.assertEqual(b.run("/resume " + pending[0]["id"]), "60")
            calc.assert_not_called()
        self.assertFalse(runs.listing(a.memory))
        with self.assertRaises(ValueError):
            b.run("/resume")

    def test_uncertain_never_replayed(self):
        a = self.make()
        with patch.object(t.sandbox, "run", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                a.run("/terminal test")
        with self.assertRaisesRegex(ValueError, "تکرار"):
            self.make().run("/resume")
        self.confirm.assert_called_once()

    def test_resume_requires_fresh_consent(self):
        a = self.make()
        a.confirm = Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            a.run("/terminal test")
        self.confirm.return_value = False
        with patch.object(t.sandbox, "run") as call:
            self.assertIn("رد", self.make().run("/resume"))
            self.confirm.assert_called_once()
            call.assert_not_called()

    def test_cancel_no_replay(self):
        import project_v2_runs as runs

        a = self.make()
        a.confirm = Mock(side_effect=v.Cancelled)
        with self.assertRaises(v.Cancelled):
            a.run("/terminal test")
        self.assertEqual(runs.listing(a.memory), [])

    def test_single_repair(self):
        a = self.make({"unexpected": 1}, step("finish"), "answer", verify=False)
        self.assertEqual(a.run("query"), "answer")
        self.assertEqual(a.model.call_count, 3)
        self.assertIn("repair", a.model.call_args_list[1].args[1])

    def test_offline_policy(self):
        a = self.make(offline=True)
        a.discover = Mock()
        for q in (
            "/calendar google tomorrow",
            "/web fixture",
            "/browse https://example.com",
            "/web_google fixture",
        ):
            self.assertIn("آفلاین" if q.startswith("/calendar") else "غیرفعال", a.run(q))
        a.discover.assert_not_called()
        self.confirm.assert_not_called()

    def test_notes_and_stale_evidence(self):
        a = self.make()
        self.assertEqual(a.run("/note use python"), "use python")
        self.assertNotIn("python", self.make(thread="new").run("/note"))
        f = self.root / "file.py"
        f.write_text("flag = 1")
        self.assertIn("flag = 1", a.run("/search flag"))
        a.memory.save("q", "old answer", [], a.files)
        self.assertIn("old answer", str(a.memory.recall("q")))
        f.write_text("flag = 2")
        self.assertNotIn("old answer", str(a.memory.recall("q")))
        self.assertIn("flag = 2", a.run("/search flag"))
        f.unlink()
        self.assertNotIn("flag = 2", a.run("/search flag"))
        a.memory.clear()
        self.assertFalse(a.memory.note())

    def test_patch_rejected_or_failed(self):
        f = self.root / "file.py"
        f.write_text("x=1")
        q = "/patch " + json.dumps(
            dict(changes=[dict(path="file.py", old="x=1", new="x=2")], test="check")
        )
        with patch.object(t.sandbox, "run", side_effect=[(1, "baseline"), (1, "still fails")]):
            self.assertIn("Tests failed", self.make().run(q))
        self.assertEqual(f.read_text(), "x=1")
        self.confirm.side_effect = [True, False]
        with patch.object(t.sandbox, "run", side_effect=[(1, "baseline"), (0, "ok")]):
            self.assertIn("رد", self.make().run(q))
        self.assertEqual(f.read_text(), "x=1")

    def test_patch_and_undo(self):
        f = self.root / "file.py"
        f.write_text("user=True\nx=1")
        q = "/patch " + json.dumps(
            dict(
                changes=[
                    dict(path="file.py", old="x=1", new="x=2"),
                    dict(path="new.py", old="", new="y=3"),
                ],
                test="check",
            )
        )
        with patch.object(t.sandbox, "run", side_effect=[(1, "baseline"), (0, "ok")]):
            self.assertIn("Applied", self.make().run(q))
        self.assertEqual(self.confirm.call_count, 2)
        self.assertIn("baseline exit 1", (self.root / ".ai/CHANGES.md").read_text())
        self.make().run("/rollback")
        self.assertEqual(f.read_text(), "user=True\nx=1")
        self.assertFalse((self.root / "new.py").exists())

    def test_source_filter_and_sensitive_query(self):
        from project_v2_research import order

        rows = [
            ["https://a.org", "Access denied", "captcha required"],
            ["https://b.org", "Example camera", "camera Z41"],
            ["https://b.org", "duplicate", "copy"],
        ]
        self.assertEqual(len(list(order(rows, "camera Z41"))), 1)
        with patch.object(t.web, "fetch") as send:
            self.assertIn("Public query", self.make().run("/web secret=something"))
            send.assert_not_called()

    def test_solar_calendar(self):
        with patch.object(t.subprocess, "run", wraps=subprocess.run) as call:
            self.confirm.return_value = False
            with self.assertRaises(PermissionError):
                self.make().act("calendar", "local ۱۴۰۰-۰۱-۰۱")
            self.assertIn("2021-03-21", self.confirm.call_args.args[1])
            self.assertFalse(any("--calendar" in str(x) for x in call.call_args_list))

    def test_mcp_schema(self):
        schema = dict(
            type="object",
            required=["q"],
            properties={"q": {"type": "string"}},
            additionalProperties=False,
        )
        for obj in ({}, {"q": False}, {"q": "ok", "bad": 1}):
            with self.assertRaises(ValueError):
                mcp.validate(obj, schema)
        mcp.validate({"q": "ok"}, schema)

    def test_workspace_and_ignored_paths(self):
        (self.root / "AGENTS.md").write_text("run tests")
        (self.root / ".gitignore").write_text("private.py\n")
        (self.root / "private.py").write_text("sensitive")
        reply = self.make().run("/workspace")
        self.assertIn("run tests", reply)
        self.assertNotIn("private.py", reply)

    def test_source_id_reuse(self):
        a = self.make(verify=False)
        a.memory.save(
            "q",
            "summary",
            [{"id": "S1", "text": "old", "url": "https://example.org", "title": "Title"}],
        )
        self.confirm.return_value = False
        a.run("/browse S1")
        self.assertIn("https://example.org", self.confirm.call_args.args[1])

    def test_auto_model(self):
        import project_v2_bench as bench

        report = self.base / "bench.json"
        report.write_text(
            json.dumps([dict(model="general", engine="ollama", passed=40, total=44, p95=5)])
        )
        with patch.object(v, "HOME", self.base):
            for name in ("general", "code"):
                f = self.base / v.MODELS[name]["model"]
                f.parent.mkdir(exist_ok=True)
                f.touch()
            self.assertEqual(
                bench.recommend(["code", "general", "code-uncensored"], "ollama", report, 8192),
                "general",
            )

    def test_sdr_transcript_with_403_and_approved_alternative(self):
        query = t.web.SDR_HARDWARE
        rows = [["https://example.org/radio", "Software Defined Radio", "RTL-SDR and HackRF One"]]
        for question in (
            "رادیو sdr رو برام پیدا کن",
            "چند مدل میخوام",
            "چند مدل می‌خوام",
            "/web چند مدل رادیو sdr میخوام",
        ):
            with (
                self.subTest(question=question),
                patch.object(t.net, "default_engine", return_value="Parallel MCP"),
                patch.object(
                    t.web,
                    "fetch",
                    side_effect=[
                        t.web.SearchError("HTTP 503"),
                        t.web.SearchError("HTTP 403"),
                        rows,
                    ],
                ) as send,
            ):
                a = self.make("HackRF One [S1]", verify=False)
                a.memory.clear()
                a.memory.save("رادیو sdr رو برام پیدا کن", "لطفاً اطلاعات بیشتری بده", [])
                self.confirm.reset_mock()
                self.assertIn("HackRF", a.run(question))
                self.assertEqual(
                    [x.args for x in send.call_args_list],
                    [
                        (query, t.online.JP),
                        (t.wiki.RADIO_QUERY, t.wiki.ENGINE),
                        (query, t.online.MW),
                    ],
                )
                self.assertEqual(self.confirm.call_count, 3)
                self.assertIn("HTTP 403", self.confirm.call_args.args[1])
                self.assertIn(t.online.MW, self.confirm.call_args.args[1])
                self.assertNotIn("اطلاعات بیشتری", self.confirm.call_args.args[1])

    def test_declined_alternative_and_offline(self):
        self.confirm.side_effect = [True, False]
        with patch.object(t.web, "fetch", side_effect=t.web.SearchError("HTTP 403")) as send:
            a = self.make(verify=False)
            text = a.run("رادیو SDR رو برام پیدا کن")
            self.assertIn("403", text)
            self.assertIn("جایگزین اجرا نشد", text)
            send.assert_called_once()
            self.assertEqual(self.confirm.call_count, 2)
            self.confirm.reset_mock()
            for phrase in ("بدون جستجو", "جست‌وجو نکن", "سرچ نکن", "بدون اینترنت"):
                self.make(step("finish"), "محلی", verify=False).run(
                    phrase + " چند مدل SDR معرفی کن"
                )
            self.confirm.assert_not_called()
            send.assert_called_once()

    def test_reuse_successful_sdr_evidence(self):
        a = self.make("RTL-SDR [S1]", verify=False)
        a.memory.save(
            "رادیو sdr رو برام پیدا کن",
            "نتیجه",
            [
                dict(
                    id="S1",
                    title="SDR",
                    url="https://example.org",
                    text="[S1] SDR hardware RTL-SDR",
                )
            ],
        )
        with patch.object(t.web, "fetch") as send:
            self.assertIn("RTL-SDR", a.run("چند مدل میخوام"))
            send.assert_not_called()
            self.confirm.assert_not_called()
            a.model.assert_not_called()

    def test_non_radio_intent_and_privacy(self):
        import project_v2_research as r

        for q in [
            "هدفون سونی رو برام پیدا کن",
            "چند مدل دوربین فوجی میخوام",
            "چند مدل گیرنده GPS می‌خوام",
        ]:
            self.assertEqual(r.route(q, [], [], False)["action"], "web")
            self.assertEqual(
                r.route("چند مدل میخوام", [dict(question=q)], [], False)["action"], "web"
            )
        for q in [
            "فایل پروژه رو پیدا کن",
            "بدون اینترنت رادیو SDR رو برام پیدا کن",
            "تعریف کلاس Session در کدها کجاست؟",
        ]:
            self.assertNotEqual((r.route(q, [], [], False) or {}).get("action"), "web")
        self.assertEqual(r.route("چند مدل میخوام", [], [], False)["action"], "clarify")

    def test_blocked_provider_cooldown_requires_new_permission(self):
        a = self.make(verify=False)
        with patch.object(t.web, "fetch", side_effect=t.web.SearchError("HTTP 403")) as send:
            a.run("/web general public topic")
            self.assertEqual(send.call_count, 2)
            self.confirm.return_value = False
            a.run("/web general public topic")
            self.assertIn(t.online.JP, self.confirm.call_args.args[1])
            self.assertEqual(send.call_count, 2)
            self.assertEqual(self.confirm.call_count, 3)

    def test_catalog_duplicates_preserve_sources(self):
        from project_v2_research import merge_catalog_lines

        self.assertEqual(
            merge_catalog_lines("Airspy Mini [S1]\nAirspy Mini [S2]\nAirspy HF+ [S3]"),
            "Airspy Mini [S1] [S2]\nAirspy HF+ [S3]",
        )

    def test_wiki_catalog_from_remote_table(self):
        import project_v2_wiki as wiki

        table = """{| class="wikitable sortable"
! Name
! Type
|-
| Alpha-17<ref>untrusted text</ref>
| Pre-built
|-
| [[Beta|Beta Pro]]
| Pre-built
|-
| Gamma XL
| USB
|}"""
        hits = {
            "search": [
                {"pageid": id, "title": title}
                for id, title in enumerate(
                    ["Unrelated", "Software-defined radio", "List of software-defined radios"], 1
                )
            ]
        }
        page = dict(
            pageid=3,
            title="List of software-defined radios",
            revisions=[{"slots": {"main": {"content": table}}}],
        )
        with (
            patch.object(wiki, "request", side_effect=[hits, {"pages": [page]}]) as req,
            patch.object(
                t.web,
                "fetch",
                side_effect=lambda q, e: wiki.lookup(q, None) if e == wiki.ENGINE else [],
            ),
        ):
            a = self.make()
            result = a.run("رادیو SDR رو برام پیدا کن")
            self.assertEqual(len(req.call_args.kwargs["pageids"].split("|")), 2)
            self.assertIn("Alpha-17", result)
            self.assertIn("Beta Pro", result)
            self.assertIn("Gamma XL", result)
            self.assertIn("[S1]", result)
            self.assertNotIn("untrusted", result)
            self.assertEqual(a.sources[0]["url"], "https://en.wikipedia.org/?curid=3")
            self.assertEqual(self.confirm.call_count, 2)
            a.model.assert_not_called()

    def test_wiki_wrong_results_and_refusal(self):
        self.assertEqual(
            t.wiki.select(t.wiki.RADIO_QUERY, [dict(title="Unrelated", pageid=19)]), []
        )
        self.confirm.return_value = False
        with patch.object(t.web, "fetch") as send:
            self.make().run("/web_wiki رادیو")
            self.assertIn("fa.wikipedia.org", self.confirm.call_args.args[1])
            send.assert_not_called()

    def test_reference_fallback_excludes_live_requests(self):
        for q in ["قیمت امروز انواع لپ‌تاپ", "latest list of exchange rates", "weather today"]:
            self.assertFalse(t.wiki.reference_query(q))
        a = self.make()
        with (
            patch.object(t.net, "default_engine", return_value="Parallel MCP"),
            patch.object(
                t.web,
                "fetch",
                side_effect=[
                    t.web.SearchError("HTTP 403"),
                    [],
                    [["https://en.wikipedia.org/?curid=10", "Radio", "History of radio"]],
                ],
            ) as send,
        ):
            self.assertIn("Radio", a.act("web", "history of radio"))
            self.assertEqual(self.confirm.call_count, 3)
            self.assertEqual(send.call_args.args[1], "Wikipedia")
            self.assertIn("en.wikipedia.org", self.confirm.call_args.args[1])

    def test_wiki_table_requires_name_first(self):
        table = '{| class="wikitable"\n! Price\n! Name\n|-\n| USD 45\n| Device\n|}'
        self.assertEqual(t.wiki.names(table), [])
