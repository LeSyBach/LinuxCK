"""Regression checks for Telegram job cards and private saved jobs."""

import json
import os
import unittest
from unittest.mock import Mock, patch

import httpx
import psycopg
from psycopg.types.json import Jsonb

from recruitment.server import SCHEMA, deliver, process, recover_deliveries
from recruitment.telegram import PAGE_SIZE, TELEGRAM_SCHEMA, Telegram
from recruitment.translation import TRANSLATION_MODEL, VietnameseDescription


CHAT_ID = 1234567890
JOB = {
    "id": "a" * 64,
    "title": "Java <Backend> Intern",
    "company": "A & B",
    "location": "TP.HCM",
    "level": "Intern",
    "description": "Java và Spring Boot " * 50,
    "url": "https://example.invalid/jobs/1?query=a&sort=b",
}


class TelegramTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.client = httpx.Client(transport=httpx.MockTransport(self.telegram_response))
        self.addCleanup(self.client.close)

    def telegram_response(self, request):
        self.assertEqual(request.url.host, "api.telegram.org")
        self.requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    def bot(self, chat_id=CHAT_ID, enabled=True):
        env = {
            "TELEGRAM_ENABLED": str(enabled).lower(),
            "TELEGRAM_BOT_TOKEN": "test-only",
            "TELEGRAM_CHAT_ID": str(chat_id),
        }
        with patch.dict(os.environ, env):
            return Telegram(self.client)

    def test_private_card_is_readable_and_callback_fits_telegram_limit(self):
        self.assertEqual(self.bot().send(JOB, "backend"), "sent")
        method, card = self.requests[0]
        self.assertEqual(method, "sendMessage")
        self.assertIn("<b>Java &lt;Backend&gt; Intern</b>", card["text"])
        self.assertIn("🏢 A &amp; B\n📍 TP.HCM\n🏷 Backend · Intern", card["text"])
        self.assertIn("<b>Mô tả công việc</b>", card["text"])
        self.assertIn("Spring Boot", card["text"])
        self.assertLess(len(card["text"]), 490)
        self.assertEqual(card["parse_mode"], "HTML")
        self.assertTrue(card["link_preview_options"]["is_disabled"])
        buttons = card["reply_markup"]["inline_keyboard"]
        self.assertEqual(buttons[0], [{"text": "Xem tin gốc", "url": JOB["url"], "style": "primary"}])
        self.assertEqual(buttons[1][0]["text"], "Lưu tin")
        self.assertLessEqual(len(buttons[1][0]["callback_data"].encode()), 64)
        self.assertEqual(buttons[1][1]["text"], "Tin đã lưu")

    def test_channel_has_source_button_and_no_private_actions(self):
        bot = self.bot("@recruitment")
        self.assertEqual(bot.send(JOB, "backend"), "sent")
        self.assertEqual(self.requests[0][1]["reply_markup"]["inline_keyboard"],
                         [[{"text": "Xem tin gốc", "url": JOB["url"], "style": "primary"}]])

    def test_english_description_can_be_translated_with_technical_terms(self):
        job = JOB | {
            "title": "Fresher Embedded Software",
            "location": "Ho Chi Minh, Vietnam",
            "level": "Fresher Full-time",
            "description": "Join the Embedded Software team to develop and test C/C++ code.",
        }
        translated = "Ứng viên Fresher tham gia phát triển và kiểm thử Embedded Software bằng C/C++ & Python full-time."

        def generate(request):
            self.assertEqual(request.url.path, "/api/generate")
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], TRANSLATION_MODEL)
            self.assertIn("Fresher, Embedded Software, C/C++", payload["prompt"])
            self.assertFalse(payload["think"])
            return httpx.Response(200, json={"response": translated})

        with httpx.Client(transport=httpx.MockTransport(generate)) as client:
            summary = VietnameseDescription(client)(job)
        self.assertEqual(summary, translated)
        self.assertEqual(self.bot().send(job, "backend", description_vi=summary), "sent")
        card = self.requests[0][1]["text"]
        self.assertIn("📍 TP.HCM, Việt Nam", card)
        self.assertIn("Backend · Fresher Toàn thời gian", card)
        self.assertIn("kiểm thử Embedded Software bằng C/C++ &amp; Python toàn thời gian.", card)
        self.assertNotIn("full-time", card)
        self.assertNotIn(job["description"], card)

    def test_unavailable_translation_keeps_source_button_and_vietnamese_fallback(self):
        job = JOB | {"description": "Build tests and deploy them on Linux."}
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as client:
            summary = VietnameseDescription(client)(job)
        self.assertEqual(summary, "")
        self.assertEqual(self.bot().send(job, "backend", description_vi=summary), "sent")
        card = self.requests[0][1]
        self.assertIn("Xem mô tả đầy đủ ở tin gốc.", card["text"])
        self.assertNotIn(job["description"], card["text"])
        self.assertEqual(card["reply_markup"]["inline_keyboard"][0][0]["url"], job["url"])

    def test_preview_sends_nothing(self):
        self.assertEqual(self.bot(enabled=False).send(JOB, "backend"), "preview")
        self.assertEqual(self.requests, [])

    def test_start_works_in_each_private_chat(self):
        bot = self.bot()
        db = Mock()
        db.execute.return_value.fetchone.return_value = None
        for text, chat_id, chat_type in (
            ("/start", CHAT_ID, "private"), ("/start jobs", CHAT_ID + 1, "private"),
            ("/starter", CHAT_ID, "private"), ("/start", -1234, "group"),
        ):
            bot.handle_update(db, {"message": {
                "chat": {"id": chat_id, "type": chat_type}, "text": text,
            }})
        self.assertEqual(len(self.requests), 2)
        for (method, message), chat_id, action in zip(
            self.requests, (CHAT_ID, CHAT_ID + 1), ("unsubscribe", "subscribe"), strict=True,
        ):
            self.assertEqual(method, "sendMessage")
            self.assertEqual(message["chat_id"], chat_id)
            buttons = message["reply_markup"]["inline_keyboard"]
            self.assertEqual(buttons[0][0]["callback_data"], action)
            if action == "subscribe":
                self.assertEqual(buttons[0][0]["style"], "success")
            self.assertEqual(buttons[1][0]["text"], "Tin đã lưu")
            self.assertEqual(buttons[1][1]["text"], "Xem tin gần đây")

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires a disposable PostgreSQL test database")
    def test_recent_windows_page_in_place_without_subscribing_or_sending_old_cards(self):
        guest = CHAT_ID + 11
        bot = self.bot()
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            fixtures = [
                ("Recent", 0.25, "backend"), ("Yesterday", 1.5, "qa"),
                ("Last week", 6.5, "mobile"), ("Too old", 7.1, "backend"),
                ("Outside groups", 0.5, "other"), ("Awaiting classification", 0.5, None),
            ]
            fixtures += [(f"Page fixture {i}", 0.4 + i / 20, "frontend") for i in range(PAGE_SIZE)]
            for i, (title, age, category) in enumerate(fixtures):
                job = JOB | {"id": f"{i:064x}", "title": title}
                db.execute(
                    """INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id, received_at)
                       VALUES (%s,%s,%s,%s,now()-%s*interval '1 day')""",
                    (job["id"], job["id"], Jsonb(job), category, age),
                )
            self.callback(db, bot, "recent", sender=guest, chat_id=guest)
            self.assertEqual([method for method, _ in self.requests], ["answerCallbackQuery", "sendMessage"])
            keyboard = self.requests[-1][1]["reply_markup"]["inline_keyboard"]
            self.assertEqual([button["text"] for button in keyboard[0]], ["1 ngày", "2 ngày", "7 ngày"])

            def all_pages(days):
                action = f"recent:{days}"
                collected = []
                while action:
                    self.requests.clear()
                    self.callback(db, bot, action, sender=guest, chat_id=guest)
                    self.assertEqual([method for method, _ in self.requests],
                                     ["answerCallbackQuery", "editMessageText"])
                    payload = self.requests[-1][1]
                    self.assertEqual(payload["message_id"], 9)
                    collected.append(payload["text"])
                    keyboard = payload["reply_markup"]["inline_keyboard"]
                    action = next((button["callback_data"] for row in keyboard for button in row
                                   if button["text"] == "Trang sau"), None)
                return "\n".join(collected)

            for days in (1, 2, 7):
                content = all_pages(days)
                self.assertIn("Recent", content)
                self.assertIn("Page fixture 4", content)
                self.assertEqual("Yesterday" in content, days >= 2)
                self.assertEqual("Last week" in content, days == 7)
                for excluded in ("Too old", "Outside groups", "Awaiting classification"):
                    self.assertNotIn(excluded, content)
            self.assertIsNone(db.execute("SELECT enabled FROM telegram_subscribers WHERE chat_id=%s",
                                         (guest,)).fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM telegram_deliveries").fetchone(), (0,))
            db.rollback()

    def callback(self, db, bot, action, sender=CHAT_ID, chat_id=CHAT_ID):
        bot.handle_update(db, {"callback_query": {
            "id": "test-query",
            "from": {"id": sender},
            "data": action,
            "message": {"chat": {"id": chat_id, "type": "private"}, "message_id": 9},
        }})

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires a disposable PostgreSQL test database")
    def test_delivery_and_saved_job_lifecycle_on_postgres(self):
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            db.execute("INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id) VALUES (%s, %s, %s, %s)",
                       (JOB["id"], JOB["id"], Jsonb(JOB), "backend"))
            bot = self.bot()
            self.assertTrue(process(db, bot))
            self.assertTrue(deliver(db, bot))
            state = db.execute("SELECT notify_state FROM recruitment_jobs WHERE id = %s", (JOB["id"],)).fetchone()
            self.assertEqual(state, ("sent",))

            save = self.requests[-1][1]["reply_markup"]["inline_keyboard"][1][0]["callback_data"]
            self.requests.clear()
            self.callback(db, bot, save, sender=CHAT_ID + 1)
            self.callback(db, bot, save, chat_id=CHAT_ID + 1)
            self.assertEqual(self.requests, [])
            self.callback(db, bot, save)
            self.callback(db, bot, save)
            count = db.execute("SELECT count(*) FROM telegram_saved_jobs WHERE job_id = %s", (JOB["id"],)).fetchone()
            self.assertEqual(count, (1,))
            self.assertEqual(self.requests[-2][0], "answerCallbackQuery")
            self.assertEqual(self.requests[-1][0], "editMessageReplyMarkup")
            remove = self.requests[-1][1]["reply_markup"]["inline_keyboard"][1][0]["callback_data"]

            # A fresh instance reads the list from PostgreSQL.
            bot = self.bot()
            self.callback(db, bot, "saved")
            self.assertIn("Java &lt;Backend&gt; Intern", self.requests[-1][1]["text"])
            self.assertIn("query=a&amp;sort=b", self.requests[-1][1]["text"])
            for i in range(PAGE_SIZE):
                job = JOB | {"id": f"{i:064x}", "title": f"Intern {i}"}
                db.execute("INSERT INTO recruitment_jobs (id, dedupe_key, job) VALUES (%s, %s, %s)",
                           (job["id"], job["id"], Jsonb(job)))
                db.execute("INSERT INTO telegram_saved_jobs (chat_id, job_id) VALUES (%s, %s)",
                           (CHAT_ID, job["id"]))
            self.callback(db, bot, "saved")
            self.assertIn("Trang sau", str(self.requests[-1][1]["reply_markup"]))
            self.callback(db, bot, "page:1")
            self.assertEqual(self.requests[-1][0], "editMessageText")
            self.assertIn("Trang 2", self.requests[-1][1]["text"])
            self.callback(db, bot, remove)
            count = db.execute("SELECT count(*) FROM telegram_saved_jobs WHERE job_id = %s", (JOB["id"],)).fetchone()
            self.assertEqual(count, (0,))
            self.assertEqual(self.requests[-2][1]["text"], "Đã bỏ lưu tin.")
            db.rollback()

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires a disposable PostgreSQL test database")
    def test_subscriptions_delivery_and_private_bookmarks(self):
        other_chat = CHAT_ID + 1
        stopped_chat = CHAT_ID + 2
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            bot = self.bot()
            self.callback(db, bot, "subscribe", sender=other_chat, chat_id=other_chat)
            self.callback(db, bot, "subscribe", sender=other_chat, chat_id=other_chat)
            self.callback(db, bot, "subscribe", sender=stopped_chat, chat_id=stopped_chat)
            self.callback(db, bot, "unsubscribe", sender=stopped_chat, chat_id=stopped_chat)
            self.assertEqual(db.execute("SELECT count(*) FROM telegram_subscribers WHERE enabled").fetchone(), (1,))
            old = JOB | {"id": "b"*64, "title": "Legacy position"}
            db.execute(
                """INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id, received_at)
                   VALUES (%s, %s, %s, 'backend', now()-interval '1 minute')""",
                (old["id"], old["id"], Jsonb(old)),
            )
            db.execute(
                "INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id) VALUES (%s, %s, %s, 'backend')",
                (JOB["id"], JOB["id"], Jsonb(JOB)),
            )
            self.assertTrue(process(db, bot))
            self.assertTrue(process(db, bot))
            self.assertFalse(process(db, bot))
            self.requests.clear()
            translated = "Ứng viên Intern sẽ phát triển REST API bằng Java và Spring Boot."
            translate = Mock(return_value=translated)
            for _ in range(3):
                self.assertTrue(deliver(db, bot, translate))
            self.assertEqual(translate.call_count, 2)
            self.assertEqual(db.execute(
                "SELECT telegram_description_vi FROM recruitment_jobs WHERE id=%s", (JOB["id"],),
            ).fetchone(), (translated,))
            self.assertFalse(deliver(db, bot))
            calls = [item for method, item in self.requests if method == "sendMessage"]
            self.assertCountEqual([item["chat_id"] for item in calls], [str(CHAT_ID), str(CHAT_ID), str(other_chat)])
            guest_message = next(item for item in calls if item["chat_id"] == str(other_chat))
            self.assertNotIn("Legacy position", guest_message["text"])
            self.assertIn(translated, guest_message["text"])
            save = guest_message["reply_markup"]["inline_keyboard"][1][0]["callback_data"]
            self.callback(db, bot, save, sender=other_chat, chat_id=other_chat)
            self.callback(db, bot, "saved", sender=other_chat, chat_id=other_chat)
            self.assertIn("Java &lt;Backend&gt; Intern", self.requests[-1][1]["text"])
            self.assertEqual(self.requests[-1][1]["chat_id"], other_chat)
            self.callback(db, bot, "saved")
            self.assertIn("Bạn chưa lưu tin nào", self.requests[-1][1]["text"])
            db.rollback()

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires a disposable PostgreSQL test database")
    def test_deliveries_do_not_resend_on_retry_restart_or_opt_out(self):
        other_chat = CHAT_ID + 1
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            bot = self.bot()
            self.callback(db, bot, "subscribe", sender=other_chat, chat_id=other_chat)
            db.execute(
                "INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id) VALUES (%s, %s, %s, 'backend')",
                (JOB["id"], JOB["id"], Jsonb(JOB)),
            )
            self.assertTrue(process(db, bot))
            with patch.object(bot, "send", return_value="retry") as send:
                self.assertTrue(deliver(db, bot))
                send.assert_called_once_with(JOB, "backend", str(CHAT_ID), description_vi=None)
            self.callback(db, bot, "unsubscribe", sender=other_chat, chat_id=other_chat)
            with patch.object(bot, "send") as send:
                self.assertTrue(deliver(db, bot))
                send.assert_not_called()
                self.assertFalse(deliver(db, bot))
            db.execute("UPDATE telegram_deliveries SET state='sending' WHERE chat_id=%s", (str(CHAT_ID),))
            recover_deliveries(db)
            self.assertEqual(db.execute("SELECT notify_state FROM recruitment_jobs").fetchone(), ("delivery_unknown",))
            self.assertFalse(process(db, bot))
            self.assertFalse(deliver(db, bot))
            db.rollback()


if __name__ == "__main__":
    unittest.main()
