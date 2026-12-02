"""Checks for heartbeat accounting and the read-only dashboard."""
import os
import sqlite3
import tempfile
import time
from hashlib import sha256
from contextlib import closing
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx
import psycopg
from fastapi.testclient import TestClient

from recruitment.admin import ASSETS, activity, create_app, overview, sessions, stored_jobs
from recruitment.jobs import identity
from recruitment.server import SCHEMA
from recruitment.worker import scan_board
from recruitment.telegram import TELEGRAM_SCHEMA
from recruitment.telemetry import Pulse, record


class AdminTest(unittest.TestCase):
    def test_static_files_and_database_failure(self):
        with TestClient(create_app("unused")) as client:
            page = client.get("/")
            self.assertIn("Giám sát hệ thống", page.text)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            for name in ("admin.css", "admin.js"):
                contents = (ASSETS / name).read_bytes()
                url = f"/{name}?v={sha256(contents).hexdigest()[:16]}"
                self.assertIn(url, page.text)
                self.assertEqual(client.get(url).content, contents)
            self.assertEqual(client.post("/api/overview").status_code, 405)
            self.assertEqual(client.get("/api/sessions/nonexistent").status_code, 404)
            with patch("recruitment.admin.psycopg.connect", side_effect=psycopg.OperationalError):
                failed = client.get("/api/overview")
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(failed.headers["Cache-Control"], "no-store")

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires disposable PostgreSQL")
    def test_telegram_overview_counts_historic_jobs_and_deduplicates_recipients(self):
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            db.execute("""INSERT INTO recruitment_jobs (id, dedupe_key, job, group_id, notify_state)
                          VALUES ('legacy','legacy','{}','backend','sent'),
                                 ('complete','complete','{}','backend','sent'),
                                 ('in-progress','in-progress','{}','qa','queued'),
                                 ('filtered','filtered','{}','other','filtered')""")
            db.execute("""INSERT INTO telegram_deliveries (job_id, chat_id, state)
                          VALUES ('complete','1','sent'), ('complete','2','sent'),
                                 ('in-progress','1','sent'), ('in-progress','2','pending'),
                                 ('in-progress','3','rejected')""")
            totals = overview(db)["totals"]
            self.assertEqual(totals["jobs"], 4)
            self.assertEqual(totals["telegram_jobs_sent"], 3)
            self.assertEqual(totals["telegram_sent"], 3)
            self.assertEqual(totals["telegram_failed"], 1)
            db.rollback()

    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "requires disposable PostgreSQL")
    def test_uptime_counts_observed_intervals_and_ignores_downtime(self):
        with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
            db.execute(SCHEMA)
            db.execute(TELEGRAM_SCHEMA)
            pulse = Pulse("worker-2", "collector")
            first = pulse.sample(stage="scanning", scanning=["Bosch"], sent=3)
            record(db, first | {"uptime": 10})
            db.execute("UPDATE recruitment_runtime SET last_seen=now()-interval '15 seconds'")
            record(db, first | {"uptime": 25})
            # A duplicate or older sample cannot inflate totals or move the session clock back.
            record(db, first | {"uptime": 25})
            record(db, first | {"uptime": 21})
            db.execute("UPDATE recruitment_runtime SET last_seen=now()-interval '1 minute'")
            current = overview(db)["nodes"]
            self.assertFalse(current[1]["services"]["collector"]["online"])
            self.assertIsNone(current[2]["services"]["collector"])
            record(db, first | {"uptime": 90})
            collector = overview(db)["nodes"][1]["services"]["collector"]
            self.assertTrue(collector["online"])
            self.assertEqual(collector["uptime"], 90)
            self.assertEqual(collector["observed_session_seconds"], 15)
            self.assertEqual(collector["total_uptime"], 15)
            record(db, Pulse("worker-2", "collector").sample(stage="ready"))
            record(db, Pulse("worker-2", "ai").sample(stage="degraded", mode="api", error="HTTP 429"))
            data = overview(db)
            worker = data["nodes"][1]
            self.assertTrue(worker["services"]["collector"]["online"])
            self.assertEqual(worker["services"]["collector"]["uptime"], 0)
            self.assertEqual(worker["services"]["collector"]["observed_session_seconds"], 0)
            self.assertEqual(worker["services"]["collector"]["total_uptime"], 15)
            report = sessions(db, "worker-2", 0)
            self.assertEqual(report["total_seconds"], 15)
            self.assertEqual(sorted(row["seconds"] for row in report["sessions"]), [0, 15])
            self.assertEqual(sum(row["active"] for row in report["sessions"]), 1)
            self.assertFalse(report["has_next"])
            self.assertEqual(sessions(db, "worker-3", 0)["total_seconds"], None)
            self.assertEqual(worker["services"]["ai"]["mode"], "api")
            self.assertEqual(data["errors"][0]["message"], "HTTP 429")
            start = time.time() - 12
            counts = dict(found=16, duplicate=3, filtered=8, saved=4, unreadable=1)
            pulse.completed(start, "Bosch", jobs=4, ended=start + 5, scan_counts=counts)
            batch = pulse.sample(stage="ready", events=list(pulse.events))
            record(db, batch)
            record(db, batch)
            report = activity(db, "worker-2", 7)
            self.assertEqual(len(report["events"]), 1)
            self.assertEqual(report["events"][0]["label"], "Bosch")
            self.assertEqual(report["events"][0]["scan_counts"], counts)
            self.assertEqual(report["daily"][0]["seconds"], 5)
            self.assertEqual(report["daily"][0]["tasks"], 1)
            self.assertEqual(activity(db, "worker-3", 1)["events"], [])
            db.execute("UPDATE recruitment_activity SET started=started-interval '14 days', ended=ended-interval '14 days'")
            self.assertEqual(activity(db, "worker-2", 7)["events"], [])
            self.assertEqual(activity(db, "worker-2", 0)["daily"][0]["seconds"], 5)
            db.execute(
                """INSERT INTO recruitment_jobs (id, dedupe_key, job, received_at, ai_worker)
                   VALUES ('test-id','test-key','{"title":"Tin cũ","source":"lever:test"}',
                           now()-interval '30 days','worker-3')"""
            )
            jobs = stored_jobs(db, 0)
            self.assertEqual(jobs["total"], 1)
            self.assertEqual(jobs["jobs"][0]["title"], "Tin cũ")
            self.assertEqual(jobs["jobs"][0]["ai_worker"], "worker-3")
            self.assertEqual(jobs["daily"][0]["jobs"], 1)
            self.assertFalse(jobs["has_next"])
            db.rollback()


class ScanCountsTest(unittest.TestCase):
    def scan(self, requests, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "outbox.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE outbox (id TEXT PRIMARY KEY, payload TEXT, sent INTEGER DEFAULT 0)")
                db.execute("INSERT INTO outbox(id) VALUES (?)", (identity(*source[:2], "old"),))
            with httpx.Client(transport=httpx.MockTransport(requests)) as client:
                _, error, _, _, counts = scan_board(client, path, source, ["Vietnam"], 60)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone(), (2,))
            return error, counts

    def test_lever_counts_saved_duplicate_filtered_and_invalid(self):
        base = {"text": "Java Intern", "categories": {"location": "Vietnam"},
                "hostedUrl": "https://example.invalid/jobs/1"}
        items = [base | {"id": "new"}, base | {"id": "old"}, base | {"id": "new"},
                 base | {"id": "senior", "text": "Senior Developer"}, {"id": "broken"}]
        error, counts = self.scan(lambda _: httpx.Response(200, json=items), ("lever", "example", "Example"))
        self.assertIsNone(error)
        self.assertEqual(counts, dict(found=5, duplicate=2, filtered=1, saved=1, unreadable=1))

    def test_smartrecruiters_counts_exclusions_without_loading_details(self):
        base = {"name": "Java Intern", "location": {"country": "vn"}}
        detail = base | {"id": "new", "postingUrl": "https://example.invalid/jobs/new"}
        requests = []

        def request(req):
            requests.append(req.url.path.rsplit("/", 1)[-1])
            if requests[-1] == "postings":
                items = [base | {"id": "new"}, base | {"id": "old"}, base | {"id": "expired"},
                         base | {"id": "senior", "name": "Senior Developer"}, {"id": "broken"}]
                return httpx.Response(200, json={"content": items, "totalFound": len(items)})
            if requests[-1] == "expired":
                return httpx.Response(410)
            self.assertEqual(requests[-1], "new")
            return httpx.Response(200, json=detail)

        error, counts = self.scan(request, ("smartrecruiters", "example", "Example"))
        self.assertIsNone(error)
        self.assertEqual(counts, dict(found=5, duplicate=1, filtered=1, saved=1, unreadable=2))
        self.assertEqual(requests, ["postings", "new", "expired"])
