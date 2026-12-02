"""Persist collector history locally and replay it through a durable queue."""

import json
import time
from datetime import datetime, timezone

from distributed.broker import emit

from .jobs import DEAD_QUEUE
from .telemetry import NODES, record_activity, valid_session

QUEUE = "linuxck.jobs.history.v1"
BATCH_SIZE = 100
SQLITE_SCHEMA = """CREATE TABLE IF NOT EXISTS history_outbox (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL
)"""


def save(db, key, payload):
    with db:
        db.execute(
            """INSERT INTO history_outbox (id, payload) VALUES (?, ?)
               ON CONFLICT(id) DO UPDATE SET payload=excluded.payload""",
            (key, json.dumps(payload, ensure_ascii=False, allow_nan=False)),
        )


def declare(channel):
    channel.queue_declare(DEAD_QUEUE, durable=True)
    channel.queue_declare(QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD_QUEUE,
    })


def publish(db, channel, node, pending):
    if not pending:
        return
    declare(channel)
    emit(channel, QUEUE, {"node": node, "records": [json.loads(payload) for _, payload in pending]})
    with db:
        db.executemany("DELETE FROM history_outbox WHERE id=?", ((key,) for key, _ in pending))


def ingest(db, batch):
    if not isinstance(batch, dict):
        raise ValueError("Invalid collector history")
    node, records = batch.get("node"), batch.get("records")
    if node not in NODES[1:] or not isinstance(records, list) or not 1 <= len(records) <= BATCH_SIZE:
        raise ValueError("Invalid collector history")

    now = time.time()
    scans = []
    for entry in records:
        if not isinstance(entry, dict):
            raise ValueError("Invalid history record")
        if entry.get("kind") == "scan":
            scans.append(entry["event"])
            continue
        if entry.get("kind") != "session":
            raise ValueError("Unknown history record")
        session, started, ended, seconds = (entry[key] for key in ("session", "started", "ended", "seconds"))
        if not valid_session(session, seconds) or type(started) not in (int, float) or type(ended) not in (int, float):
            raise ValueError("Invalid session checkpoint")
        if not 0 < started <= ended <= now + 60:
            raise ValueError("Invalid session timestamps")
        db.execute(
            """INSERT INTO recruitment_sessions AS s
                   (node, session, started_at, last_seen, seconds, local_checkpoint)
               VALUES (%s, %s, %s, %s, %s, true)
               ON CONFLICT (node, session) DO UPDATE SET
                   last_seen=GREATEST(s.last_seen, excluded.last_seen),
                   seconds=GREATEST(s.seconds, excluded.seconds)
               WHERE s.local_checkpoint""",
            (node, session, datetime.fromtimestamp(started, timezone.utc),
             datetime.fromtimestamp(ended, timezone.utc), seconds),
        )
    record_activity(db, node, "collector", scans, allow_backfill=True)


def consume(db, channel):
    for _ in range(4):
        method, _, body = channel.basic_get(QUEUE)
        if method is None:
            break
        try:
            with db.transaction():
                ingest(db, json.loads(body))
        except (KeyError, TypeError, ValueError):
            channel.basic_reject(method.delivery_tag, requeue=False)
        else:
            channel.basic_ack(method.delivery_tag)
