"""Persist incoming jobs, classify, and send each new result to Telegram."""

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

import httpx
import pika
import psycopg
from psycopg.types.json import Jsonb

from distributed.broker import connect

from .admin import serve
from .ai import classifier
from .ai_queue import classify_jobs, exchange
from .jobs import QUEUE, identity, validate
from .telegram import TELEGRAM_SCHEMA, Telegram
from .telemetry import INTERVAL, SCHEMA as RUNTIME_SCHEMA, Pulse, activity_event, record, record_activity
from .translation import VietnameseDescription
from .worker import setup_queue


LOG = logging.getLogger(__name__)
SCHEMA = """
CREATE TABLE IF NOT EXISTS recruitment_jobs (
    id TEXT PRIMARY KEY,
    dedupe_key TEXT UNIQUE NOT NULL,
    job JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    group_id TEXT,
    ai_mode TEXT,
    model TEXT,
    notify_state TEXT NOT NULL DEFAULT 'pending',
    retry_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS ai_dispatched_at TIMESTAMPTZ;
ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS ai_worker TEXT;
ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS collected_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS recruitment_jobs_history ON recruitment_jobs ((coalesce(collected_at, received_at)) DESC, id DESC);
""" + RUNTIME_SCHEMA


def store_job(db, job):
    fingerprint = identity(job["company"], job["title"], job["location"])
    stamp = job.get("collected_at")
    collected_at = datetime.fromtimestamp(stamp, timezone.utc) if stamp is not None else None
    inserted = db.execute(
        """INSERT INTO recruitment_jobs (id, dedupe_key, job, collected_at)
           VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (job["id"], fingerprint, Jsonb(job), collected_at),
    ).rowcount
    if not inserted and collected_at is not None:
        db.execute(
            """UPDATE recruitment_jobs SET collected_at=%s
               WHERE id=(SELECT id FROM recruitment_jobs WHERE id=%s OR dedupe_key=%s
                         ORDER BY (id=%s) DESC LIMIT 1)
                 AND %s < coalesce(collected_at, received_at)""",
            (collected_at, job["id"], fingerprint, job["id"], collected_at),
        )


def consume(dsn, address):
    while True:
        try:
            with psycopg.connect(dsn) as db, connect(address) as broker:
                channel = broker.channel()
                setup_queue(channel)
                for method, _, body in channel.consume(QUEUE, inactivity_timeout=1):
                    if method is None:
                        continue
                    try:
                        job = validate(json.loads(body))
                    except (ValueError, TypeError):
                        channel.basic_reject(method.delivery_tag, requeue=False)
                        continue
                    with db.transaction():
                        store_job(db, job)
                    channel.basic_ack(method.delivery_tag)
        except (psycopg.Error, pika.exceptions.AMQPError, OSError) as error:
            LOG.warning("Ingest temporarily unavailable (%s)", type(error).__name__)
            time.sleep(3)


def process(db, telegram):
    # Session-level lock keeps one delivery processor active per database.
    with db.transaction():
        row = db.execute(
            """SELECT id, job, group_id, received_at FROM recruitment_jobs
               WHERE notify_state = 'pending' AND retry_at <= now() AND group_id IS NOT NULL
               ORDER BY received_at, id LIMIT 1""",
        ).fetchone()
        if row is None:
            return False
        id_, job, group, received_at = row
        if group == "other":
            state = "filtered"
        elif not telegram.enabled:
            state = telegram.send(job, group)
        else:
            count = db.execute(
                """INSERT INTO telegram_deliveries (job_id, chat_id)
                   SELECT %s, chat_id::text FROM telegram_subscribers
                   WHERE enabled AND (subscribed_at <= %s OR chat_id::text = %s)
                   UNION
                   SELECT %s, %s WHERE NOT EXISTS (
                       SELECT 1 FROM telegram_subscribers WHERE chat_id::text = %s AND NOT enabled
                   )
                   ON CONFLICT DO NOTHING""",
                (id_, received_at, telegram.chat_id, id_, telegram.chat_id, telegram.chat_id),
            ).rowcount
            state = "queued" if count else "skipped"
        db.execute("UPDATE recruitment_jobs SET notify_state=%s WHERE id=%s", (state, id_))
    LOG.info("Job %s group=%s notification=%s", id_[:12], group, state)
    return True


def finish_delivery(db, job_id):
    row = db.execute(
        """SELECT bool_or(state IN ('pending','sending')), bool_or(state='sent'),
                  bool_or(state='delivery_unknown'), bool_or(state='rejected')
           FROM telegram_deliveries WHERE job_id=%s""",
        (job_id,),
    ).fetchone()
    pending, sent, unknown, rejected = row
    if not pending:
        state = "sent" if sent else "delivery_unknown" if unknown else "rejected" if rejected else "skipped"
        db.execute("UPDATE recruitment_jobs SET notify_state=%s WHERE id=%s AND notify_state='queued'",
                   (state, job_id))


def deliver(db, telegram, translate=None):
    row = db.execute(
        """SELECT d.job_id, d.chat_id, j.job, j.group_id, j.telegram_description_vi,
                  coalesce(s.enabled AND (d.chat_id=%s OR s.subscribed_at <= j.received_at), true)
           FROM telegram_deliveries d
           JOIN recruitment_jobs j ON j.id=d.job_id
           LEFT JOIN telegram_subscribers s ON s.chat_id::text=d.chat_id
           WHERE d.state='pending' AND d.retry_at <= now()
           ORDER BY d.retry_at, d.job_id, d.chat_id LIMIT 1""",
        (telegram.chat_id,),
    ).fetchone()
    if row is None:
        return False
    job_id, chat_id, job, group, description, subscribed = row
    if subscribed and description is None and translate is not None:
        description = translate(job)
        db.execute("UPDATE recruitment_jobs SET telegram_description_vi=%s WHERE id=%s", (description, job_id))
    # Recheck subscription after translation and commit the reservation before calling Telegram.
    reserved = subscribed and db.execute(
        """UPDATE telegram_deliveries d SET state='sending'
           FROM recruitment_jobs j
           WHERE d.job_id=%s AND d.chat_id=%s AND d.state='pending' AND j.id=d.job_id
             AND NOT EXISTS (SELECT 1 FROM telegram_subscribers s WHERE s.chat_id::text=d.chat_id
                             AND (NOT s.enabled OR (d.chat_id<>%s AND s.subscribed_at>j.received_at)))""",
        (job_id, chat_id, telegram.chat_id),
    ).rowcount
    started = time.time()
    state = telegram.send(job, group, chat_id, description_vi=description) if reserved else "skipped"
    ended = time.time()
    with db.transaction():
        if reserved:
            event = activity_event(started, ended, job_id[:12], jobs=int(state == "sent"),
                                   error=None if state == "sent" else state)
            record_activity(db, "server-1", "server", [event])
        if state == "retry":
            db.execute(
                """UPDATE telegram_deliveries SET state='pending', retry_at=now()+interval '2 minutes'
                   WHERE job_id=%s AND chat_id=%s""", (job_id, chat_id),
            )
        else:
            db.execute("UPDATE telegram_deliveries SET state=%s WHERE job_id=%s AND chat_id=%s",
                       (state, job_id, chat_id))
            finish_delivery(db, job_id)
    LOG.info("Job %s group=%s notification=%s", job_id[:12], group, state)
    return True


def recover_deliveries(db):
    with db.transaction():
        db.execute("UPDATE recruitment_jobs SET notify_state='delivery_unknown' WHERE notify_state='sending'")
        affected = db.execute(
            "UPDATE telegram_deliveries SET state='delivery_unknown' WHERE state='sending' RETURNING job_id"
        ).fetchall()
        for job_id in {row[0] for row in affected}:
            finish_delivery(db, job_id)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pika").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    dsn = os.environ["POSTGRES_DSN"]
    mode = os.getenv("AI_MODE", "local")
    with httpx.Client(timeout=75, follow_redirects=False) as client:
        if mode not in ("local", "api"):
            raise ValueError("AI_MODE must be local or api")
        try:
            model = classifier(client, mode)
        except (KeyError, ValueError):
            LOG.error("AI on server-1 needs valid %s configuration; remote workers can still classify", mode)
            model = None
        telegram = Telegram(client)
        translate = VietnameseDescription(client) if telegram.enabled else None
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute(SCHEMA)
            if not db.execute("SELECT pg_try_advisory_lock(59061208)").fetchone()[0]:
                raise SystemExit("Another job server is already processing notifications")
            db.execute(TELEGRAM_SCHEMA)
            recover_deliveries(db)
            broker_address = os.environ["MASTER_ADDRESS"]
            threading.Thread(target=consume, args=(dsn, broker_address), daemon=True).start()
            threading.Thread(target=exchange, args=(dsn, broker_address), daemon=True).start()
            if model is not None:
                threading.Thread(
                    target=classify_jobs, args=(broker_address, model, "server-1", mode), daemon=True,
                ).start()
            if telegram.enabled:
                threading.Thread(target=telegram.poll, args=(dsn,), daemon=True).start()
            threading.Thread(target=serve, args=(dsn,), daemon=True).start()
            pulse = Pulse("server-1", "server")
            next_pulse = 0
            LOG.info("Recruitment server ready, AI=%s Telegram=%s", mode, telegram.enabled)
            while True:
                now = time.monotonic()
                if now >= next_pulse:
                    record(db, pulse.sample(stage="ready"))
                    next_pulse = now + INTERVAL
                queued = process(db, telegram)
                sent = telegram.enabled and deliver(db, telegram, translate)
                if not queued and not sent:
                    time.sleep(1)


if __name__ == "__main__":
    main()
