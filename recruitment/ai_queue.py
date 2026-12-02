"""Durable queues shared by classification processes on all machines."""

import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pika
import psycopg

from distributed.broker import connect, emit

from . import history
from .ai import LocalClassifier, classifier
from .jobs import DEAD_QUEUE, GROUPS, validate
from .telemetry import Pulse, consume_snapshots, declare as declare_monitor


TASKS = "linuxck.jobs.ai.v1"
RESULTS = TASKS + ".results"
LOG = logging.getLogger(__name__)


def declare(channel):
    channel.queue_declare(DEAD_QUEUE, durable=True)
    for queue in (TASKS, RESULTS):
        channel.queue_declare(queue, durable=True, arguments={
            "x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD_QUEUE,
        })
    channel.confirm_delivery()


def receive_result(db, result):
    id_, group, worker, model = (result[name] for name in ("id", "group", "worker", "model"))
    if not re.fullmatch(r"[0-9a-f]{64}", id_) or group not in GROUPS or not valid_worker(worker):
        raise ValueError("Invalid classification result")
    mode = result.get("mode", "local")
    if mode not in ("local", "api"):
        raise ValueError("Invalid AI mode")
    if not isinstance(model, str) or not model or len(model) > 120 or "\0" in model:
        raise ValueError("Invalid model")
    db.execute(
        """UPDATE recruitment_jobs SET group_id=%s, ai_mode=%s, model=%s, ai_worker=%s
           WHERE id=%s AND group_id IS NULL AND notify_state='pending'""",
        (group, mode, model, worker, id_),
    )


def valid_worker(worker):
    return bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", worker))


def dispatch(db, channel):
    rows = db.execute(
        """SELECT id, job FROM recruitment_jobs
           WHERE group_id IS NULL AND notify_state='pending' AND ai_dispatched_at IS NULL
           ORDER BY received_at, id LIMIT 25"""
    ).fetchall()
    for id_, job in rows:
        emit(channel, TASKS, job)
        db.execute("UPDATE recruitment_jobs SET ai_dispatched_at=now() WHERE id=%s", (id_,))


def exchange(dsn, address):
    while True:
        try:
            with psycopg.connect(dsn, autocommit=True) as db, connect(address) as broker:
                channel = broker.channel()
                declare(channel)
                declare_monitor(channel)
                history.declare(channel)
                while True:
                    consume_snapshots(db, channel)
                    history.consume(db, channel)
                    dispatch(db, channel)
                    for _ in range(25):
                        method, _, body = channel.basic_get(RESULTS)
                        if method is None:
                            break
                        try:
                            receive_result(db, json.loads(body))
                        except (ValueError, KeyError, TypeError):
                            channel.basic_reject(method.delivery_tag, requeue=False)
                        else:
                            channel.basic_ack(method.delivery_tag)
                    broker.process_data_events(time_limit=0.5)
        except (psycopg.Error, pika.exceptions.AMQPError, OSError) as error:
            LOG.warning("AI task queue unavailable (%s)", type(error).__name__)
            time.sleep(3)


def classify_jobs(address, model, worker, mode):
    pulse = Pulse(worker, "ai")
    with ThreadPoolExecutor(max_workers=1) as executor:
        while True:
            try:
                # Wait for Ollama and the model before reserving a shared task.
                if isinstance(model, LocalClassifier) and model.prototypes is None:
                    model.warmup()
                with connect(address) as broker:
                    channel = broker.channel()
                    declare(channel)
                    channel.basic_qos(prefetch_count=1)
                    LOG.info("AI consumer ready, node=%s mode=%s model=%s", worker, mode, model.model)
                    for method, _, body in channel.consume(TASKS, inactivity_timeout=1):
                        pulse.publish(address, stage="ready", mode=mode)
                        if method is None:
                            continue
                        try:
                            job = validate(json.loads(body))
                        except (ValueError, TypeError):
                            channel.basic_reject(method.delivery_tag, requeue=False)
                            continue
                        started = time.time()
                        future = executor.submit(model.classify, job)
                        while not future.done():
                            pulse.publish(address, stage="classifying", mode=mode)
                            broker.process_data_events(time_limit=0.25)
                        try:
                            group = future.result()
                        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError) as error:
                            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else type(error).__name__
                            pulse.completed(started, job["id"][:12], error=str(status))
                            LOG.warning("AI %s failed on %s (%s); task will return to queue", mode, worker, status)
                            raise
                        emit(channel, RESULTS, dict(id=job["id"], group=group, worker=worker, model=model.model, mode=mode))
                        channel.basic_ack(method.delivery_tag)
                        pulse.completed(started, job["id"][:12], jobs=1)
                        LOG.info("%s classified %s -> %s using %s", worker, job["id"][:12], group, mode)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError,
                    pika.exceptions.AMQPError, OSError) as error:
                LOG.warning("AI worker unavailable (%s); retry in 5s", type(error).__name__)
                pulse.publish(address, stage="degraded", mode=mode, error=type(error).__name__)
                time.sleep(5)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pika").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    worker = os.getenv("JOB_WORKER_ID", "")
    if not valid_worker(worker):
        raise SystemExit("Set JOB_WORKER_ID (for example: worker-2)")
    mode = os.getenv("AI_MODE", "local")
    with httpx.Client(timeout=75, follow_redirects=False) as client:
        classify_jobs(os.environ["MASTER_ADDRESS"], classifier(client, mode), worker, mode)


if __name__ == "__main__":
    main()
