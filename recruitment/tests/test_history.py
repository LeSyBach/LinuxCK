"""Exercise offline SQLite recovery and RabbitMQ replay into PostgreSQL."""

import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
import pika
import psycopg

from distributed.broker import connect, emit
from recruitment import history
from recruitment.admin import activity, overview, sessions, stored_jobs
from recruitment.jobs import QUEUE, validate
from recruitment.server import SCHEMA, store_job
from recruitment.telemetry import activity_event, record
from recruitment.telegram import TELEGRAM_SCHEMA
from recruitment.worker import flush, scan_board


class HistoryTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN") and os.getenv("TEST_RABBITMQ_URL"),
                         "requires isolated PostgreSQL and RabbitMQ")
    def test_offline_scans_jobs_and_runtime_replay_after_worker_restart(self):
        node = "worker-3"
        session = "1" * 32
        old_session = "2" * 32
        newer = "3" * 32
        found_at = int(time.time()) - 9 * 86400
        checkpoint = dict(kind="session", session=session, started=found_at - 50,
                          ended=found_at + 70, seconds=120)
        scan = activity_event(found_at, found_at + 1, "Example", jobs=0)
        address = os.environ["TEST_RABBITMQ_URL"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.sqlite3"
            with closing(sqlite3.connect(path)) as local:
                with local:
                    local.execute("CREATE TABLE outbox (id TEXT PRIMARY KEY, payload TEXT, sent INTEGER DEFAULT 0)")
                    local.execute(history.SQLITE_SCHEMA)
                posting = {"id": "one", "text": "Java Intern", "categories": {"location": "Vietnam"},
                           "hostedUrl": "https://example.invalid/jobs/one"}
                transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[posting]))
                with patch("recruitment.worker.time.time", return_value=found_at):
                    with httpx.Client(transport=transport) as client:
                        scan_board(client, path, ("lever", "example", "Example"), ["Vietnam"], 60, track_history=True)
                history.save(local, session, checkpoint | {"ended": found_at - 50, "seconds": 0})
                history.save(local, session, checkpoint)
                for index in range(260):
                    event = activity_event(found_at + index, found_at + index + 1, "Example", jobs=0)
                    history.save(local, event["id"], {"kind": "scan", "event": event})
                with self.assertRaises(pika.exceptions.AMQPConnectionError):
                    flush(local, "amqp://guest:guest@127.0.0.1:1/%2F", node)
                self.assertEqual(local.execute("SELECT count(*) FROM history_outbox").fetchone()[0], 262)
                self.assertEqual(local.execute("SELECT sent FROM outbox").fetchone()[0], 0)

            with closing(sqlite3.connect(path)) as local, connect(address) as broker:
                self.assertEqual(flush(local, address, node), 1)
                self.assertEqual(flush(local, address, node), 0)
                self.assertEqual(flush(local, address, node), 0)
                self.assertEqual(local.execute("SELECT count(*) FROM history_outbox").fetchone()[0], 0)
                self.assertEqual(local.execute("SELECT sent FROM outbox").fetchone()[0], 1)
                channel = broker.channel()
                channel.confirm_delivery()
                replay = {"node": node, "records": [checkpoint, checkpoint | {"seconds": 60},
                                                    {"kind": "scan", "event": scan}]}
                emit(channel, history.QUEUE, replay)
                emit(channel, history.QUEUE, replay)
                with psycopg.connect(os.environ["TEST_POSTGRES_DSN"]) as db:
                    db.execute(SCHEMA)
                    db.execute(TELEGRAM_SCHEMA)
                    legacy = dict(node=node, service="collector", session=old_session, uptime=0)
                    record(db, legacy)
                    db.execute("UPDATE recruitment_runtime SET last_seen=now()-interval '15 seconds'")
                    record(db, legacy | {"uptime": 15})
                    heartbeat = dict(node=node, service="collector", session=newer, uptime=100,
                                     local_history=True)
                    record(db, heartbeat)
                    db.execute("UPDATE recruitment_runtime SET last_seen=now()-interval '15 seconds'")
                    record(db, heartbeat | {"uptime": 115})
                    history.consume(db, channel)
                    history.consume(db, channel)
                    new_checkpoint = dict(kind="session", session=newer, seconds=115,
                                          started=found_at + 100, ended=found_at + 215)
                    history.ingest(db, {"node": node, "records": [new_checkpoint]})
                    report = sessions(db, node, 0)
                    self.assertEqual(report["total_seconds"], 250)
                    self.assertEqual(sorted(s["seconds"] for s in report["sessions"]), [15, 115, 120])
                    current = overview(db)["nodes"][2]["services"]["collector"]
                    self.assertEqual((current["observed_session_seconds"], current["total_uptime"]), (115, 250))
                    journal = activity(db, node, 0)
                    self.assertEqual(sum(row["tasks"] for row in journal["daily"]), 262)
                    scanned_posting = db.execute(
                        "SELECT started, scan_counts FROM recruitment_activity WHERE jobs=1"
                    ).fetchone()
                    self.assertEqual(scanned_posting[0].timestamp(), found_at)
                    self.assertEqual(scanned_posting[1]["saved"], 1)

                    method, _, payload = channel.basic_get(QUEUE)
                    job = validate(json.loads(payload))
                    self.assertEqual(job["collected_at"], found_at)
                    store_job(db, job)
                    channel.basic_ack(method.delivery_tag)
                    store_job(db, job | {"id": "b" * 64, "collected_at": found_at + 10})
                    store_job(db, job | {"id": "c" * 64, "collected_at": found_at - 10})
                    stored = stored_jobs(db, 0)
                    self.assertEqual(stored["total"], 1)
                    posting = stored["jobs"][0]
                    self.assertEqual(posting["collected_at"], datetime.fromtimestamp(found_at - 10, timezone.utc))
                    self.assertGreater(posting["received_at"], posting["collected_at"])
                    expected_day = db.execute(
                        "SELECT (to_timestamp(%s) AT TIME ZONE 'Asia/Ho_Chi_Minh')::date", (found_at - 10,),
                    ).fetchone()[0]
                    self.assertEqual(stored["daily"][0]["day"], expected_day)
                    db.rollback()
