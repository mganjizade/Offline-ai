"""No test makes a network request or opens a browser."""

import io
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import desktop_io
import project_calendar as cal
import project_harness as tools

AI = Path(__file__).resolve().with_name("ai")


class HarnessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name))
        self.enterContext(patch("project_harness.notify"))
        self.enterContext(patch("project_calendar.notify"))

    def test_denial_prevents_any_web_fetch(self):
        events = io.StringIO()
        with (
            patch.object(desktop_io, "channel", events),
            patch("sys.stdin", io.StringIO("")),
            patch.object(tools, "fetch") as send,
        ):
            result = tools.web_context("آخرین نسخه Qt چیست؟", "code")
            send.assert_not_called()
            self.assertIn("No live", result)
            event = json.loads(events.getvalue())
            self.assertEqual(event["action"], "web")
            self.assertIn("آخرین نسخه Qt چیست؟", event["text"])

    def test_web_model_decision_and_single_consent(self):
        with (
            patch("project_agents.chat", return_value='{"web":true}'),
            patch("project_internet.default_engine", return_value="Google"),
            patch.object(tools, "approve", side_effect=[True, False]) as consent,
            patch.object(
                tools, "fetch", return_value=[["https://example.org", "Example", "snippet"]]
            ) as send,
        ):
            self.assertIn("snippet", tools.web_context("آیا هنوز پشتیبانی دارد؟", "code"))
            self.assertNotIn("snippet", tools.web_context("/web public query", "code"))
            send.assert_called_once_with("آیا هنوز پشتیبانی دارد؟", "Google")
            self.assertEqual(consent.call_count, 2)

    def test_offline_private_and_error(self):
        with (
            patch.object(tools, "approve", return_value=True) as consent,
            patch.object(tools, "fetch", side_effect=OSError),
        ):
            self.assertEqual(tools.web_context("آخرین نسخه بدون اینترنت", "code"), "")
            self.assertIn("No live", tools.web_context("/web token=mysecret", "code"))
            consent.assert_not_called()
            self.assertIn("No live", tools.web_context("/web test", "code"))

    def test_html_fixture(self):
        parser = tools.Results()
        parser.feed(
            '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org">A <b>title</b></a><a class="result__snippet">summary</a>'
        )
        self.assertEqual(parser.results(), [["https://example.org", "A title", "summary"]])

    def test_local_calendar_cli_without_a_model(self):
        cmd = [AI, "--calendar", "local 2027-01-02 ۱۰:۳۰ نمونه"]
        subprocess.run(cmd, input="n\n", text=True, capture_output=True, check=True)
        listing = [AI, "--desktop", "--calendar", "2027-01-02"]
        self.assertNotIn("نمونه", json.loads(subprocess.check_output(listing))["text"])
        for _ in range(2):
            subprocess.run(cmd, input="y\n", text=True, capture_output=True, check=True)
        result = json.loads(subprocess.check_output(listing))
        self.assertEqual(result["text"].count("10:30  نمونه"), 1)
        self.assertEqual(cal.calendar_intent("فردا چه برنامه‌ای دارم؟"), "فردا")
        self.assertEqual(
            cal.calendar_intent("فردا ساعت ۱۰ جلسه تیم رو ثبت کن"), "فردا ۱۰:00 جلسه تیم"
        )

    def test_calendar_rejection_and_google_fixture(self):
        with patch.object(cal, "approve", return_value=False), patch.object(cal, "access") as auth:
            cal.calendar("google فردا")
            auth.assert_not_called()
        with (
            patch.object(cal, "approve", return_value=True),
            patch.object(cal, "access", return_value="fake"),
            patch.object(
                cal,
                "request",
                return_value={
                    "items": [{"start": {"date": "2027-01-02"}, "summary": "mock event"}]
                },
            ) as request,
        ):
            self.assertIn("mock event", cal.calendar("google 2027-01-02"))
            cal.calendar("google 2027-01-02 10:30 demo")
            data = json.loads(request.call_args.args[1])
            self.assertEqual(data["summary"], "demo")
            self.assertEqual(
                datetime.fromisoformat(data["end"]["dateTime"])
                - datetime.fromisoformat(data["start"]["dateTime"]),
                timedelta(hours=1),
            )

    def test_oauth_token_is_private_and_cached(self):
        (cal.directory() / "google-client.json").write_text(
            json.dumps({"installed": {"client_id": "test", "client_secret": "demo"}})
        )
        with (
            patch.object(cal, "authorize", return_value={"code": "demo"}),
            patch.object(
                cal,
                "request",
                return_value={
                    "access_token": "fake",
                    "expires_in": 3600,
                    "refresh_token": "refresh",
                },
            ) as exchange,
        ):
            self.assertEqual(cal.access(), "fake")
            self.assertEqual(cal.access(), "fake")
            self.assertEqual(exchange.call_count, 1)
            self.assertEqual((cal.directory() / "google-token.json").stat().st_mode & 0o777, 0o600)


class WebTests(unittest.TestCase):
    def setUp(self):
        from project_web import Approvals

        self.approvals = Approvals()
        self.lookup = self.enterContext(
            patch.object(
                tools, "fetch", return_value=[["https://example.org", "demo", "fixture only"]]
            )
        )

    def test_price_needs_one_consent_per_request(self):
        question = "برو مادربورد نمونه رو قیمتشو پیدا کن"
        pending = self.approvals.propose(question, "code")
        self.assertEqual(pending["query"], "مادربورد نمونه")
        self.assertEqual(pending["engine"], "ترب")
        self.lookup.assert_not_called()
        result = self.approvals.decide(pending["token"], True)
        self.assertIn("fixture only", result["context"])
        self.assertIn("https://example.org", result["note"])
        self.approvals.decide(pending["token"], True)
        self.lookup.assert_called_once_with("مادربورد نمونه", "ترب")

    def test_no_web_on_dismiss_unknown_token_or_expiry(self):
        self.approvals.decide("wrong", True)
        for choice in (False, None, "true", 1):
            token = self.approvals.propose("/web demo", "code")["token"]
            self.approvals.decide(token, choice)
            self.approvals.decide(token, True)
        token = self.approvals.propose("/web demo", "code")["token"]
        with patch("project_web.time.monotonic", return_value=float("inf")):
            self.approvals.decide(token, True)
        self.lookup.assert_not_called()

    def test_plain_chat_and_private_query(self):
        self.assertEqual(self.approvals.propose("سلام", "code"), {})
        self.assertIn("error", self.approvals.propose("/web token=mysecret", "code"))
        self.lookup.assert_not_called()

    def test_second_provider_needs_fresh_consent(self):
        self.lookup.side_effect = tools.SearchError("challenge")
        plan = self.approvals.propose("قیمت B650", "code")
        result = self.approvals.decide(plan["token"], True)
        retry = result["retry"]
        self.assertIn("challenge", result["note"])
        self.assertEqual(retry["engine"], "Bing")
        self.assertNotEqual(retry["token"], plan["token"])
        self.approvals.decide(retry["token"], False)
        self.approvals.decide(retry["token"], True)
        self.lookup.assert_called_once_with("B650", "ترب")

    def test_failed_second_search_offers_manual_input(self):
        self.lookup.side_effect = tools.SearchError("unavailable")
        plan = self.approvals.propose("/web B650", "code")
        retry = self.approvals.decide(plan["token"], True)["retry"]
        manual = self.approvals.decide(retry["token"], True)
        self.assertEqual(manual["manual"], "B650")
        self.assertEqual(self.lookup.call_count, 2)
        self.lookup.assert_called_with("B650", "Bing")

    def test_challenge_and_irrelevant_results(self):
        with self.assertRaisesRegex(tools.SearchError, "تأیید انسانی"):
            tools.parse_page("DuckDuckGo", "query", '<div class="anomaly-modal">challenge</div>')
        page = '<li class="b_algo"><h2><a href="https://example.org">قیمت طلا</a></h2><div class="b_caption"><p>نرخ ارز</p></div></li>'
        with self.assertRaisesRegex(tools.SearchError, "تطابق"):
            tools.parse_page("Bing", "قیمت مادربرد ASUS B650", page)
        matched = page.replace("طلا", "مادربرد ASUS B650")
        self.assertEqual(
            tools.parse_page("Bing", "قیمت B650", page + matched),
            [["https://example.org", "قیمت مادربرد ASUS B650", "نرخ ارز"]],
        )


class PriceTests(unittest.TestCase):
    @patch("project_internet.default_engine", return_value="DuckDuckGo")
    def test_exact_model_and_price_terms(self, engine):
        message = "قیمت امروز مادربورد ASUS ROG Strix B650E-F رو تو بازار ایران پیدا کن."
        self.assertEqual(tools.proposal(message, "code"), ("ASUS ROG Strix B650E-F", "ترب"))
        self.assertEqual(tools.proposal("/torob ASUS B650", "code"), ("ASUS B650", "ترب"))
        self.assertEqual(tools.proposal("قیمت امروز طلا", "code")[1], "DuckDuckGo")
        self.assertEqual(tools.proposal("/web قیمت مادربورد ASUS B650", "code")[1], "DuckDuckGo")
        self.assertFalse(tools.proposal("بدون اینترنت قیمت ASUS B650", "code")[0])

    def test_prices_are_supported_by_matching_active_listings(self):
        from project_prices import products

        board = dict(
            name1="مادربرد ایسوس مدل B650E-F",
            price=12300000,
            price_text="از ۱۲٫۳۰۰٫۰۰۰ تومان",
            price_text_mode="active",
            shop_text="در ۳ فروشگاه",
            web_client_absolute_url="/p/abc/board/",
        )
        data = {"results": [board, board]}
        for i, changes in enumerate(
            [
                dict(name1="ASUS B650M-K"),
                dict(name1="ASUS H610"),
                dict(name1="MSI B650E-F"),
                dict(price_text_mode="inactive"),
                dict(price=0),
                dict(is_adv=True),
                dict(stock_status="کارکرده"),
                dict(price_text="۱۰۰ ریال"),
                dict(web_client_absolute_url="https://example.org/"),
            ]
        ):
            data["results"].append(
                {**board, "web_client_absolute_url": f"/p/other-{i}/board/", **changes}
            )
        self.assertEqual(
            products("ASUS B650E-F", data),
            [
                [
                    "https://torob.com/p/abc/board/",
                    board["name1"],
                    "از 12,300,000 تومان · در ۳ فروشگاه",
                ]
            ],
        )

    def test_approval_displays_exact_product_data(self):
        from project_web import Approvals

        approvals = Approvals()
        row = ["https://torob.com/p/abc/", "ASUS B650", "۱۲۳ تومان"]
        with patch.object(tools, "fetch", return_value=[row]) as fetch:
            plan = approvals.propose("قیمت مادربرد ASUS B650", "code")
            fetch.assert_not_called()
            result = approvals.decide(plan["token"], True)
            fetch.assert_called_once_with("ASUS B650", "ترب")
            self.assertEqual(result["products"], [row])
            self.assertIn("۱۲۳ تومان", result["context"])
            self.assertIn(row[0], result["note"])


class GeneralSearchTests(unittest.TestCase):
    def test_no_question_mark_needed_and_no_implicit_search(self):
        from project_web import Approvals

        approvals = Approvals()
        text = "بازی بعدی پرسپولیس با کیه"
        with (
            patch("project_agents.chat", side_effect=['{"web":true}', '{"web":false}']) as model,
            patch("project_internet.default_engine", return_value="Google"),
            patch.object(tools, "fetch") as send,
        ):
            plan = approvals.propose(text, "code")
            self.assertEqual((plan["engine"], plan["query"]), ("Google", text))
            self.assertFalse(approvals.propose("تابع جمع دو عدد رو توضیح بده", "code"))
            self.assertFalse(approvals.propose("بدون اینترنت اخبار امروز", "code"))
            self.assertEqual(model.call_count, 2)
            approvals.decide(plan["token"], False)
            send.assert_not_called()

    def test_brave_key_is_local_and_results_validated(self):
        import project_internet as net
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, XDG_CONFIG_HOME=tmp):
            key = net.key_path()
            key.parent.mkdir()
            key.write_text("test-only")
            key.chmod(0o600)
            opener = MagicMock()
            opener.open.return_value = io.BytesIO(
                json.dumps(
                    {
                        "web": {
                            "results": [
                                {"url": "javascript:test", "title": "test", "description": "wrong"},
                                {
                                    "url": "https://example.org/",
                                    "title": "Topic",
                                    "description": "Useful <strong>text</strong>.",
                                },
                            ]
                        }
                    }
                ).encode()
            )
            self.assertEqual(net.default_engine(), net.BRAVE)
            self.assertEqual(
                net.brave("topic", opener), [["https://example.org/", "Topic", "Useful text."]]
            )
            self.assertNotIn("test-only", opener.open.call_args.args[0].full_url)

    def test_explicit_and_unavailable_routes(self):
        with (
            patch("project_agents.chat", side_effect=OSError) as model,
            patch("project_internet.default_engine", return_value="Google"),
        ):
            self.assertEqual(tools.proposal("/web geology", "code"), ("geology", "Google"))
            self.assertEqual(tools.proposal("سؤال مبهم", "code")[0], "")
            self.assertEqual(model.call_count, 1)


class ParallelTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=home))
        self.key = Path(home) / "offline-ai/parallel.key"

    def test_denial_before_query(self):
        from urllib.error import HTTPError

        with patch.object(tools, "build_opener") as build:
            op = build.return_value
            op.open.side_effect = HTTPError(
                "https://mcp.parallel.ai/mcp", 403, "private", {}, io.BytesIO(b"private")
            )
            with self.assertRaisesRegex(
                tools.SearchError, "اتصال اولیه.*403.*عبارت ارسال نشد"
            ) as err:
                tools.lookup("private", "Parallel MCP")
            self.assertNotIn("private", str(err.exception))
            op.open.assert_called_once()
            self.assertNotIn(b"private", op.open.call_args.args[0].data)

    def test_denial_during_search_no_retry(self):
        import project_mcp as m
        from urllib.error import HTTPError
        from unittest.mock import Mock

        op = Mock()
        with patch.object(m.Session, "rpc", return_value={"protocolVersion": m.VERSION}):
            client = m.Session(op)
        op.open.side_effect = HTTPError(
            "https://mcp.parallel.ai/mcp", 403, "private", {}, io.BytesIO()
        )
        with self.assertRaisesRegex(m.AccessError, "جست‌وجو.*403.*تکرار نشد"):
            client.search("demo")
        op.open.assert_called_once()

    def test_optional_private_parallel_key(self):
        import project_mcp as m
        from unittest.mock import Mock
        from urllib.error import HTTPError

        self.key.parent.mkdir()
        self.key.write_text("test-only")
        self.key.chmod(0o644)
        op = Mock()
        with self.assertRaises(m.AccessError):
            m.Session(op)
        op.open.assert_not_called()
        self.key.chmod(0o600)
        op.open.side_effect = HTTPError(
            "https://mcp.parallel.ai/mcp", 401, "test-only", {}, io.BytesIO()
        )
        with self.assertRaisesRegex(m.AccessError, "401") as err:
            m.Session(op)
        request = op.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-only")
        self.assertNotIn("test-only", request.full_url + str(err.exception))
        self.assertNotIn(b"test-only", request.data)

    def test_permission_and_single_use(self):
        import project_web

        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, XDG_CONFIG_HOME=home),
            patch.object(
                tools, "fetch", return_value=[["https://example.org", "title", "abc"]]
            ) as fetch,
        ):
            app = project_web.Approvals()
            plan = app.propose("/web widgets", "code")
            self.assertEqual(plan["engine"], "Parallel MCP")
            self.assertIn("دو نتیجه", tools.approval_preview(plan["query"], plan["engine"]))
            app.decide(plan["token"], False)
            app.decide(plan["token"], True)
            fetch.assert_not_called()
            plan = app.propose("/web widgets", "code")
            result = app.decide(plan["token"], True)
            app.decide(plan["token"], True)
            fetch.assert_called_once_with("widgets", "Parallel MCP")
            self.assertEqual(result["excerpts"], ["abc"])
            self.assertIn("[1] example.org", result["context"])
            self.assertIn("https://example.org", result["note"])
            self.assertEqual(tools.proposal("/google widgets", "code"), ("widgets", "Google"))

    def test_protocol_and_page_selection(self):
        from email.message import Message
        from unittest.mock import Mock
        import project_mcp as m

        def reply(i, result, stream=False):
            body = json.dumps(dict(jsonrpc="2.0", id=i, result=result)).encode()
            r = io.BytesIO(b": ping\r\n\r\ndata: " + body + b"\r\n\r\n" if stream else body)
            r.headers = Message()
            if i == 1:
                r.headers["Mcp-Session-Id"] = "example"
            r.headers["Content-Type"] = "text/event-stream" if stream else "application/json"
            return r

        def row(url, text="summary"):
            return dict(url=url, title="test", excerpts=[text])

        a, b, c = "https://a.org/1", "https://a.org/2", "https://c.org/"
        search = [
            row(u) for u in ["file:///tmp/x", "http://127.0.0.1", "https://user@a.org", a, b, a, c]
        ]
        opener = Mock()
        opener.open.side_effect = [
            reply(1, dict(protocolVersion=m.VERSION)),
            reply(None, {}),
            reply(2, dict(structuredContent=dict(results=search)), True),
            reply(3, dict(structuredContent=dict(results=[row(c, "more"), row(b, "unexpected")]))),
        ]
        rows = m.lookup("widgets", opener)
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual([r[0] for r in rows], [a, b, c])
        self.assertIn("more", rows[2][2])
        self.assertEqual(rows[1][2], "summary")
        self.assertEqual(requests[2].get_header("Mcp-session-id"), "example")
        self.assertEqual(
            json.loads(requests[2].data)["params"]["arguments"],
            {"objective": "widgets", "search_queries": ["widgets"]},
        )
        self.assertEqual(json.loads(requests[3].data)["params"]["arguments"]["urls"], [a, c])

    def test_extract_failure_keeps_search(self):
        import project_mcp as m

        with patch.object(m, "Session") as session:
            client = session.return_value
            data = {"results": [dict(url="https://a.org", excerpts=["sample"])]}
            client.search.return_value = dict(content=[dict(type="text", text=json.dumps(data))])
            client.fetch.side_effect = TimeoutError
            self.assertEqual(m.lookup("test", None)[0][2], "sample")
            client.search.assert_called_once()


class WebDateTests(unittest.TestCase):
    def evidence(self, excerpt):
        import project_dates as dates

        with patch.object(
            tools, "fetch", return_value=[["https://a.org", "article (2026-06-11)", excerpt]]
        ):
            context = tools.approved_context("calendar", lambda s: None, "Parallel MCP")
        body = json.dumps({"messages": [{"role": "user", "content": context}]}).encode()
        return dates.evidence_dates(body)

    def test_calendar_boundaries(self):
        import project_dates as dates
        from datetime import date

        for civil, solar in [
            (date(2025, 3, 20), (1403, 12, 30)),
            (date(2025, 3, 21), (1404, 1, 1)),
            (date(2026, 6, 11), (1405, 3, 21)),
            (date(2026, 1, 1), (1404, 10, 11)),
        ]:
            self.assertEqual(dates.jalali(civil), solar)
            self.assertEqual(dates.gregorian(*solar), civil)
        with self.assertRaises(ValueError):
            dates.gregorian(1404, 12, 30)

    def test_excerpts_not_publication_or_today(self):
        import project_dates as d

        known = self.evidence("۱۱ ژوئن | ۲۱ خرداد")
        self.assertEqual(known, set())
        self.assertEqual(d.correct("۲۱ خرداد ۲۰۲۶ (۱۱ ژوئن) [1]", known), "۲۱ خرداد (۱۱ ژوئن) [1]")
        self.assertEqual(
            d.correct("۲۱ خرداد ۱۴۰۵ و ۱۱ ژوئن ۲۰۲۶", known), "۲۱ خرداد ۱۴۰۵ و ۱۱ ژوئن ۲۰۲۶"
        )
        self.assertIsNone(d.evidence_dates(b'{"messages":[]}'))

    def test_complete_source_and_json(self):
        import project_dates as d

        for text in ["2026-06-11", "۱۱ ژوئن ۲۰۲۶", "۲۱ خرداد ۱۴۰۵", "۱۴۰۵/۰۳/۲۱"]:
            known = self.evidence(text)
            raw = json.dumps(
                {"choices": [{"message": {"content": "۲۱ خرداد ۲۰۲۶ و 11 ژوئن 1405"}}]}
            )
            result = json.loads(d.completion(raw, known))
            self.assertEqual(
                result["choices"][0]["message"]["content"], "۲۱ خرداد ۱۴۰۵ و 11 ژوئن 2026"
            )

    def test_parenthetical_equivalents(self):
        import project_dates as d

        for pair in ["۲۱ خرداد ۱۴۰۵ (۱۱ ژوئن)", "۱۹ ژوئیه ۲۰۲۶ (۲۸ تیر)", "۱۱ ژوئن (۲۱ خرداد)"]:
            self.assertEqual(d.correct(pair, set()), pair)
        for pair in ["۴ تیر (۴ ژوئیه)", "۱ ژانویه ۲۰۲۶ (۱۱ دی ۱۴۰۵)"]:
            self.assertIn("معادل نیستند", d.correct(pair, set()))

    def test_stream_split_dates(self):
        import project_dates as d

        known = self.evidence("2026-06-11")
        text = "۴ تیر (۴ ژوئیه) و تاریخ **۲۱ خرداد ۲۰۲۶** و ۲۵ خرداد ۲۰۲۶ [1] و ۱۱ ژوئن ۱۴۰۵"

        def chunk(part, stop=None):
            return (
                b"data: "
                + json.dumps(
                    {"choices": [{"delta": {"content": part}, "finish_reason": stop}]}
                ).encode()
                + b"\n"
            )

        for pieces in [list(text)] + [[text[:i], text[i:]] for i in range(len(text))]:
            for stop in [[], [chunk("", "stop")]]:
                lines = [chunk(p) for p in pieces] + stop + [b"data: [DONE]\n"]
                output = list(d.stream(lines, known))
                value = "".join(
                    json.loads(line[5:])["choices"][0]["delta"]["content"] for line in output[:-1]
                )
                self.assertEqual(
                    value,
                    "۴ تیر (۴ ژوئیه) ⚠️ این دو تاریخ معادل نیستند. و تاریخ **۲۱ خرداد ۱۴۰۵** و ۲۵ خرداد [1] و ۱۱ ژوئن ۲۰۲۶",
                )


class CatalogTests(unittest.TestCase):
    def test_public_model_request(self):
        with patch("project_agents.chat") as classify:
            for question in (
                "مدل های sdr تو دنیا چیا هستن پیداش کن",
                "انواع مدل‌های SDR رو بگو؟",
                "مدل‌های رادیوی نرم‌افزاری SDR",
            ):
                self.assertEqual(tools.proposal(question, "code")[0], tools.SDR_HARDWARE)
            self.assertEqual(tools.proposal("مدل های SDR بدون اینترنت", "code")[0], "")
            self.assertEqual(tools.proposal("/web SDR sales models", "code")[0], "SDR sales models")
            other = "مدل های لپتاپ تو دنیا چیا هستن پیداش کن"
            self.assertEqual(tools.proposal(other, "code")[0], other)
            classify.assert_not_called()
        for topic in [
            "کارشناس فروش SDR",
            "مدل های SDR در فروش",
            "مدل های SDR تا ۳ میلیون",
            "SDR چیست؟",
        ]:
            self.assertFalse(tools.hardware_catalog(topic))

    def test_irrelevant_results_do_not_reach_model(self):
        notes = []
        unrelated = ["https://example.org/sdr", "SDR", "sales development representative"]
        hardware = ["https://example.org/radios", "Software Defined Radio", "ExampleBoard"]
        with patch.object(tools, "fetch", side_effect=[[unrelated], [unrelated, hardware]]):
            self.assertEqual(
                tools.approved_context(tools.SDR_HARDWARE, notes.append, "Parallel MCP"),
                tools.UNAVAILABLE,
            )
            excerpts = []
            result = tools.approved_context(
                tools.SDR_HARDWARE, notes.append, "Parallel MCP", excerpts=excerpts
            )
            self.assertIn("رادیوی نرم‌افزاری", result)
            self.assertIn("ExampleBoard", result)
            self.assertNotIn("sales", result)
            self.assertEqual(excerpts, ["ExampleBoard"])
            self.assertIn("[1] Software Defined Radio", notes[-1])
