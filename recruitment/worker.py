"""Read permitted job boards and publish new postings from a SQLite outbox."""

import json
import logging
import os
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import httpx
import pika

from distributed.broker import connect, emit

from . import history
from .jobs import DEAD_QUEUE, QUEUE, eligible, identity, normalize, smart_summary
from .telemetry import INTERVAL, NODES, SCAN_OUTCOMES, Pulse, activity_event


LOG = logging.getLogger(__name__)


def sources():
    boards = []
    for entry in os.environ["JOB_SOURCES"].split(","):
        provider, board, company = (field.strip() for field in entry.split(":", 2))
        if provider not in ("lever", "greenhouse", "smartrecruiters", "ashby") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", board) or not company or len(company) > 180:
            raise ValueError("JOB_SOURCES requires provider:board:company entries")
        boards.append((provider, board, company))
    return boards


def collect(client, source, locations, already_seen):
    provider, board, _ = source
    if provider == "lever":
        url = f"https://api.lever.co/v0/postings/{board}"
        offset = 0
        while True:
            reply = client.get(url, params={"mode": "json", "skip": offset, "limit": 100})
            reply.raise_for_status()
            rows = reply.json()
            yield from ((None, item) for item in rows)
            if len(rows) < 100:
                return
            offset += len(rows)
    elif provider == "smartrecruiters":
        yield from collect_smartrecruiters(client, board, locations, already_seen)
    elif provider == "ashby":
        reply = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        reply.raise_for_status()
        for item in reply.json()["jobs"]:
            if not isinstance(item, dict):
                yield "unreadable", None
            elif item.get("isListed") is True:
                yield None, item
    else:
        reply = client.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", params={"content": "true"})
        reply.raise_for_status()
        yield from ((None, item) for item in reply.json()["jobs"])


def collect_smartrecruiters(client, board, locations, already_seen):
    url = f"https://api.smartrecruiters.com/v1/companies/{board}/postings"
    offset = 0
    while True:
        reply = client.get(url, params={"country": "vn", "destination": "PUBLIC", "limit": 100, "offset": offset})
        reply.raise_for_status()
        listing = reply.json()
        rows = listing["content"]
        for item in rows:
            try:
                posting_id = item["id"]
                summary = smart_summary(item)
                matches = eligible(summary, locations)
            except (KeyError, TypeError, AttributeError):
                yield "unreadable", None
                continue
            if not posting_id or not re.fullmatch(r"[A-Za-z0-9-]+", str(posting_id)):
                yield "unreadable", None
                continue
            job_id = identity("smartrecruiters", board, str(posting_id))
            if not matches:
                yield "filtered", None
                continue
            if already_seen(job_id):
                yield "duplicate", None
                continue
            try:
                detail = client.get(f"{url}/{posting_id}")
                if detail.status_code in (404, 410):
                    yield "unreadable", None
                    continue
                detail.raise_for_status()
                data = detail.json()
            except (httpx.HTTPError, ValueError):
                yield "unreadable", None
                raise
            yield None, data
        offset += len(rows)
        if not rows or offset >= listing["totalFound"]:
            return


def setup_queue(channel):
    channel.queue_declare(DEAD_QUEUE, durable=True)
    channel.queue_declare(QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD_QUEUE,
    })


def flush(db, url, node):
    pending = db.execute("SELECT id, payload FROM outbox WHERE sent = 0 LIMIT 200").fetchall()
    queued_history = db.execute(
        "SELECT id, payload FROM history_outbox ORDER BY rowid LIMIT ?", (history.BATCH_SIZE,)
    ).fetchall() if node in NODES[1:] else []
    if not pending and not queued_history:
        return 0
    connection = connect(url)
    try:
        channel = connection.channel()
        setup_queue(channel)
        channel.confirm_delivery()
        for id_, payload in pending:
            emit(channel, QUEUE, json.loads(payload))
            with db:
                db.execute("UPDATE outbox SET sent = 1, payload = NULL WHERE id = ?", (id_,))
        history.publish(db, channel, node, queued_history)
        return len(pending)
    finally:
        if connection.is_open:
            connection.close()


def classify_posting(db, source, item, locations):
    try:
        job = normalize(source, item)
    except (KeyError, TypeError, ValueError, AttributeError):
        return "unreadable"
    if not eligible(job, locations):
        return "filtered"
    job["collected_at"] = time.time()
    with db:
        saved = db.execute(
            "INSERT OR IGNORE INTO outbox (id, payload) VALUES (?, ?)",
            (job["id"], json.dumps(job, ensure_ascii=False)),
        ).rowcount
    return "saved" if saved else "duplicate"


def scan_board(client, path, source, locations, interval, *, track_history=False):
    started = time.time()
    counts = dict.fromkeys(SCAN_OUTCOMES, 0)
    delay = interval
    error_note = None
    with closing(sqlite3.connect(path)) as db:
        try:
            def already_seen(job_id):
                return db.execute("SELECT 1 FROM outbox WHERE id = ?", (job_id,)).fetchone() is not None

            for outcome, item in collect(client, source, locations, already_seen):
                try:
                    bucket = outcome or classify_posting(db, source, item, locations)
                except sqlite3.Error:
                    counts["unreadable"] += 1
                    raise
                counts[bucket] += 1
        except httpx.HTTPStatusError as error:
            retry = error.response.headers.get("Retry-After", "")
            if error.response.status_code == 429 and retry.isdigit():
                delay = max(interval, int(retry))
            error_note = f"{source[0]}:{source[1]} HTTP {error.response.status_code}"
            LOG.warning("%s:%s HTTP %s; retry in %ss", *source[:2], error.response.status_code, delay)
        except (httpx.HTTPError, sqlite3.Error, ValueError, TypeError, KeyError) as error:
            error_note = f"{source[0]}:{source[1]} {type(error).__name__}"
            LOG.warning("%s:%s polling failed (%s)", *source[:2], type(error).__name__)
        ended = time.time()
        counts["found"] = sum(counts.values())
        if track_history:
            event = activity_event(started, ended, source[2], jobs=counts["saved"], error=error_note)
            event["scan_counts"] = counts
            history.save(db, event["id"], {"kind": "scan", "event": event})
    LOG.info("%(provider)s:%(board)s: found=%(found)d duplicate=%(duplicate)d filtered=%(filtered)d saved=%(saved)d unreadable=%(unreadable)d",
             dict(counts, provider=source[0], board=source[1]))
    return delay, error_note, started, ended, counts


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pika").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    path = Path(os.getenv("JOB_OUTBOX", "/data/jobs.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    boards = list(dict.fromkeys(sources()))
    url = os.environ["MASTER_ADDRESS"]
    pulse = Pulse(os.getenv("JOB_WORKER_ID", ""), "collector")
    tracked = pulse.node in NODES[1:]
    started_at = time.time()
    checkpoint_due = 0.0
    locations = [s.strip() for s in os.getenv("JOB_LOCATIONS", "Vietnam,Việt Nam,Ho Chi Minh,Hanoi,Hà Nội,Da Nang,Đà Nẵng,HCMC").split(",") if s.strip()]
    interval = max(60, int(os.getenv("JOB_POLL_SECONDS", "60")))
    next_poll = dict.fromkeys(boards, 0.0)
    active = {}
    flush_at = 0.0
    source_error = None
    with closing(sqlite3.connect(path)) as db, httpx.Client(timeout=20) as client:
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, payload TEXT, sent INTEGER DEFAULT 0)")
            db.execute(history.SQLITE_SCHEMA)
        with ThreadPoolExecutor(max_workers=min(4, len(boards))) as executor:
            while True:
                now = time.monotonic()
                for source, work in list(active.items()):
                    if work.done():
                        delay, failure, *_ = work.result()
                        if failure:
                            source_error = failure
                        next_poll[source] = now + delay
                        del active[source]
                for source, due in next_poll.items():
                    if source not in active and now >= due:
                        active[source] = executor.submit(
                            scan_board, client, path, source, locations, interval, track_history=tracked,
                        )
                if tracked and now >= checkpoint_due:
                    checkpoint_due = now + INTERVAL
                    history.save(db, pulse.session, dict(
                        kind="session", session=pulse.session, started=started_at,
                        ended=max(started_at, time.time()), seconds=max(0, int(now - pulse.started)),
                    ))
                if now >= flush_at:
                    flush_at = now + 1
                    try:
                        count = flush(db, url, pulse.node)
                        if count:
                            LOG.info("RabbitMQ confirmed %d jobs", count)
                    except (pika.exceptions.AMQPError, OSError) as error:
                        LOG.warning("RabbitMQ unavailable (%s); SQLite outbox retained", type(error).__name__)
                        flush_at = time.monotonic() + 3
                if tracked and now >= pulse.due:
                    pending, sent = db.execute(
                        "SELECT count(*) FILTER (WHERE sent=0), count(*) FILTER (WHERE sent=1) FROM outbox"
                    ).fetchone()
                    scanning = [source[2] for source, work in active.items() if work.running()]
                    pulse.publish(url, stage="scanning" if scanning else "ready", pending=pending, sent=sent,
                                  source_count=len(boards), scanning=scanning, error=source_error, local_history=True)
                    source_error = None
                time.sleep(0.25)


if __name__ == "__main__":
    main()
