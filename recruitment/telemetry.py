"""Periodic runtime snapshots transported separately from recruitment jobs."""
import json
from collections import deque
import logging
import re
import time
from datetime import datetime, timezone
from uuid import uuid4

import pika
from psycopg.types.json import Jsonb

from distributed.broker import connect, emit

QUEUE = "linuxck.jobs.monitor.v1"
INTERVAL = 15
STALE = 45
LOG = logging.getLogger(__name__)
NODES = ("server-1", "worker-2", "worker-3", "worker-4")
STAGES = ("ready", "scanning", "classifying", "degraded")
SCAN_OUTCOMES = ("duplicate", "filtered", "saved", "unreadable")
SCHEMA = """
CREATE TABLE IF NOT EXISTS recruitment_runtime (
    node TEXT NOT NULL,
    service TEXT NOT NULL,
    session TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    last_seen TIMESTAMPTZ NOT NULL,
    uptime DOUBLE PRECISION NOT NULL DEFAULT 0,
    total_uptime DOUBLE PRECISION NOT NULL DEFAULT 0,
    details JSONB NOT NULL,
    last_error TEXT,
    error_at TIMESTAMPTZ,
    PRIMARY KEY (node, service)
);
CREATE TABLE IF NOT EXISTS recruitment_sessions (
    node TEXT NOT NULL,
    session TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    last_seen TIMESTAMPTZ NOT NULL,
    seconds DOUBLE PRECISION NOT NULL DEFAULT 0,
    partial BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (node, session)
);
ALTER TABLE recruitment_sessions ADD COLUMN IF NOT EXISTS local_checkpoint BOOLEAN NOT NULL DEFAULT false;

CREATE OR REPLACE VIEW recruitment_recorded_runtime AS
    SELECT r.*, r.total_uptime + coalesce(h.seconds, 0) AS recorded_total
    FROM recruitment_runtime r
    LEFT JOIN (
        SELECT node, sum(seconds) AS seconds
        FROM recruitment_sessions WHERE local_checkpoint GROUP BY node
    ) h ON h.node=r.node AND r.service=CASE WHEN r.node='server-1' THEN 'server' ELSE 'collector' END;

CREATE INDEX IF NOT EXISTS recruitment_sessions_by_node
    ON recruitment_sessions (node, started_at DESC, session DESC);

INSERT INTO recruitment_sessions (node, session, started_at, last_seen, partial)
    SELECT node, session, started_at, last_seen, true FROM recruitment_runtime
    WHERE service = CASE WHEN node='server-1' THEN 'server' ELSE 'collector' END
      AND NOT (details @> '{"local_history": true}')
    ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION recruitment_save_session() RETURNS trigger AS $body$
DECLARE
    elapsed DOUBLE PRECISION := 0;
BEGIN
    IF NEW.service <> (CASE WHEN NEW.node='server-1' THEN 'server' ELSE 'collector' END)
        OR NEW.details @> '{"local_history": true}' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.session = NEW.session THEN
        elapsed := GREATEST(0, NEW.total_uptime - OLD.total_uptime);
    END IF;
    INSERT INTO recruitment_sessions AS sessions (node, session, started_at, last_seen, seconds)
        VALUES (NEW.node, NEW.session, NEW.started_at, NEW.last_seen, elapsed)
        ON CONFLICT (node, session) DO UPDATE SET
            last_seen = GREATEST(sessions.last_seen, excluded.last_seen),
            seconds = sessions.seconds + excluded.seconds;
    RETURN NEW;
END;
$body$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER recruitment_runtime_session
    AFTER INSERT OR UPDATE ON recruitment_runtime
    FOR EACH ROW EXECUTE FUNCTION recruitment_save_session();

CREATE TABLE IF NOT EXISTS recruitment_activity (
    node TEXT NOT NULL, service TEXT NOT NULL, id TEXT NOT NULL,
    started TIMESTAMPTZ NOT NULL, ended TIMESTAMPTZ NOT NULL,
    label TEXT NOT NULL, jobs INTEGER, error TEXT,
    PRIMARY KEY (node, service, id)
);
ALTER TABLE recruitment_activity ADD COLUMN IF NOT EXISTS scan_counts JSONB;
CREATE INDEX IF NOT EXISTS recruitment_activity_by_time ON recruitment_activity (node, ended DESC);
CREATE INDEX IF NOT EXISTS recruitment_activity_retention ON recruitment_activity (ended);
"""


def declare(channel):
    channel.queue_declare(QUEUE, durable=False, arguments={
        "x-message-ttl": STALE * 1000, "x-max-length": 128,
    })


def activity_event(started, ended, label, jobs=None, error=None):
    return dict(id=uuid4().hex, started=started, ended=ended, label=label, jobs=jobs, error=error)


class Pulse:
    def __init__(self, node, service):
        self.node = node
        self.service = service
        self.session = uuid4().hex
        self.started = time.monotonic()
        self.due = 0
        self.events = deque(maxlen=256)

    def completed(self, started, label, jobs=None, error=None, ended=None, scan_counts=None):
        event = activity_event(started, ended or time.time(), label, jobs, error)
        if scan_counts is not None:
            event["scan_counts"] = scan_counts
        self.events.append(event)

    def sample(self, **details):
        return dict(node=self.node, service=self.service, session=self.session,
                    uptime=max(0, int(time.monotonic() - self.started)), **details)

    def publish(self, address, **details):
        now = time.monotonic()
        if self.node not in NODES or now < self.due:
            return
        self.due = now + INTERVAL
        try:
            with connect(address) as broker:
                channel = broker.channel()
                declare(channel)
                channel.confirm_delivery()
                batch = list(self.events)
                emit(channel, QUEUE, self.sample(**details, events=batch), durable=False)
                self.events.clear()
        except (pika.exceptions.AMQPError, OSError):
            LOG.debug("Runtime heartbeat unavailable")


def consume_snapshots(db, channel):
    for _ in range(32):
        method, _, body = channel.basic_get(QUEUE)
        if method is None:
            break
        try:
            sample = json.loads(body)
            if not isinstance(sample, dict):
                raise ValueError("Invalid snapshot")
            with db.transaction():
                record(db, sample)
        except (ValueError, KeyError, TypeError):
            channel.basic_reject(method.delivery_tag, requeue=False)
        else:
            channel.basic_ack(method.delivery_tag)


def validated_scan_counts(values, saved):
    keys = ("found", *SCAN_OUTCOMES)
    if not isinstance(values, dict) or not all(
        type(values.get(key)) is int and 0 <= values[key] < 10**9 for key in keys
    ):
        return None
    if values["saved"] != saved or values["found"] != sum(values[key] for key in SCAN_OUTCOMES):
        return None
    return Jsonb({key: values[key] for key in keys})


def record_activity(db, node, service, events, *, allow_backfill=False):
    if service not in ("collector", "ai", "server") or not isinstance(events, list):
        return
    rows = []
    now = time.time()
    oldest = 0 if allow_backfill else now - 7 * 86400
    for event in events[:256]:
        if not isinstance(event, dict):
            continue
        key, start, end, label = (event.get(field) for field in ("id", "started", "ended", "label"))
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            continue
        if type(start) not in (int, float) or type(end) not in (int, float):
            continue
        if not oldest <= start <= end <= now + 60:
            continue
        if not isinstance(label, str) or not 1 <= len(label) <= 180 or not label.isprintable():
            continue
        if service in ("ai", "server") and not re.fullmatch(r"[0-9a-f]{12}", label):
            continue
        jobs = event.get("jobs")
        error = event.get("error")
        if type(jobs) is not int or not 0 <= jobs < 10**9:
            jobs = None
        if not isinstance(error, str) or not re.fullmatch(r"[a-zA-Z0-9 :_.-]{1,160}", error):
            error = None
        counts = validated_scan_counts(event.get("scan_counts"), jobs) if service == "collector" else None
        rows.append((node, service, key, datetime.fromtimestamp(start, timezone.utc),
                     datetime.fromtimestamp(end, timezone.utc), label, jobs, error, counts))
    if rows:
        with db.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO recruitment_activity (node, service, id, started, ended, label, jobs, error, scan_counts)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", rows,
            )


def valid_session(session, uptime):
    return (isinstance(session, str) and re.fullmatch(r"[0-9a-f]{32}", session)
            and type(uptime) is int and 0 <= uptime < 10**9)


def record(db, raw):
    node, service, session, uptime = (raw[key] for key in ("node", "service", "session", "uptime"))
    if node not in NODES or service not in (("server", "ai") if node == "server-1" else ("collector", "ai")):
        raise ValueError("Unknown monitor service")
    if not valid_session(session, uptime):
        raise ValueError("Invalid monitor session")
    details = {}
    if service == "collector" and raw.get("local_history") is True:
        details["local_history"] = True
    for key, permitted in (("stage", STAGES), ("mode", ("local", "api"))):
        if raw.get(key) in permitted:
            details[key] = raw[key]
    for key in ("sent", "pending", "source_count"):
        value = raw.get(key)
        if type(value) is int and 0 <= value < 10**12:
            details[key] = value
    boards = raw.get("scanning")
    if isinstance(boards, list) and len(boards) <= 4 and all(
        isinstance(board, str) and 0 < len(board) <= 180 for board in boards
    ):
        details["scanning"] = boards
    error = raw.get("error")
    if not isinstance(error, str) or not re.fullmatch(r"[a-zA-Z0-9 :_.-]{1,160}", error):
        error = None
    db.execute(
        """INSERT INTO recruitment_runtime AS r
               (node, service, session, started_at, last_seen, uptime, details, last_error, error_at)
           VALUES (%s, %s, %s, now() - (%s * interval '1 second'), now(), %s, %s,
                   %s, CASE WHEN %s THEN now() END)
           ON CONFLICT (node, service) DO UPDATE SET
               session=excluded.session, started_at=excluded.started_at,
               last_seen=excluded.last_seen, uptime=excluded.uptime, details=excluded.details,
               total_uptime=r.total_uptime + CASE WHEN r.session=excluded.session
                     AND NOT (excluded.details @> '{"local_history": true}')
                     AND excluded.last_seen - r.last_seen <= interval '45 seconds'
                   THEN GREATEST(0, LEAST(excluded.uptime - r.uptime,
                        extract(epoch FROM excluded.last_seen - r.last_seen))) ELSE 0 END,
               last_error=coalesce(excluded.last_error, r.last_error),
               error_at=coalesce(excluded.error_at, r.error_at)
           WHERE r.session <> excluded.session OR r.uptime <= excluded.uptime""",
        (node, service, session, uptime, uptime, Jsonb(details), error, error is not None),
    )
    record_activity(db, node, service, raw.get("events"))
