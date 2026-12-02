"""Read-only local web console for recruitment operations."""
from pathlib import Path

import psycopg
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from psycopg.rows import dict_row

from .telemetry import NODES, STALE

ASSETS = Path(__file__).with_name("admin")


def overview(db):
    with db.cursor(row_factory=dict_row) as cursor:
        stamp = cursor.execute("SELECT now() AS time").fetchone()["time"]
        totals = cursor.execute(
            """SELECT count(*) AS jobs, count(*) FILTER (WHERE group_id IS NULL) AS waiting
               FROM recruitment_jobs"""
        ).fetchone()
        totals.update(cursor.execute(
            """SELECT count(*) FILTER (WHERE state='sent') AS telegram_sent,
                      count(*) FILTER (WHERE state IN ('rejected','delivery_unknown')) AS telegram_failed
               FROM telegram_deliveries"""
        ).fetchone())
        counts = dict(db.execute(
            "SELECT ai_worker, count(*) FROM recruitment_jobs WHERE ai_worker IS NOT NULL GROUP BY ai_worker"
        ).fetchall())
        rows = cursor.execute(
            "SELECT * FROM recruitment_runtime ORDER BY node, service"
        ).fetchall()
    entries = {(row["node"], row["service"]): row for row in rows}
    nodes = []
    for node in NODES:
        primary = "server" if node == "server-1" else "collector"
        services = {}
        for service in (primary, "ai"):
            row = entries.get((node, service))
            if row:
                age = max(0, int((stamp - row["last_seen"]).total_seconds()))
                services[service] = dict(
                    **row["details"], last_seen=row["last_seen"], online=age <= STALE,
                    uptime=int(row["uptime"]), total_uptime=int(row["total_uptime"]),
                )
            else:
                services[service] = None
        nodes.append(dict(id=node, services=services, classified=counts.get(node, 0)))
    errors = sorted(
        (dict(node=row["node"], service=row["service"], message=row["last_error"], at=row["error_at"])
         for row in rows if row["error_at"]),
        key=lambda error: error["at"], reverse=True,
    )
    return dict(updated_at=stamp, nodes=nodes, totals=totals, errors=errors)


def activity(db, node, days):
    period_filter = " AND ended >= now() - %s * interval '1 day'" if days else ""
    parameters = (node, days) if days else (node,)
    with db.cursor(row_factory=dict_row) as cursor:
        daily = cursor.execute(
            """SELECT (ended AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day, service,
                      count(*) AS tasks, count(error) AS errors,
                      sum(extract(epoch FROM ended-started))::float AS seconds
               FROM recruitment_activity WHERE node=%s""" + period_filter +
            " GROUP BY day, service ORDER BY day, service", parameters,
        ).fetchall()
        events = cursor.execute(
            """SELECT service, started, ended, label, jobs, error, scan_counts FROM recruitment_activity
               WHERE node=%s""" + period_filter +
            " ORDER BY ended DESC, id DESC LIMIT 50", parameters,
        ).fetchall()
    return dict(daily=daily, events=events)


SESSION_PAGE_SIZE = 20


def sessions(db, node, page):
    service = "server" if node == "server-1" else "collector"
    with db.cursor(row_factory=dict_row) as cursor:
        total = cursor.execute(
            "SELECT total_uptime FROM recruitment_runtime WHERE node=%s AND service=%s",
            (node, service),
        ).fetchone()
        rows = cursor.execute(
            """SELECT s.started_at, s.last_seen, floor(s.seconds)::bigint AS seconds, s.partial,
                      (s.session=r.session AND r.last_seen >= now() - %s * interval '1 second') AS active
               FROM recruitment_sessions s
               JOIN recruitment_runtime r ON r.node=s.node AND r.service=%s
               WHERE s.node=%s ORDER BY s.started_at DESC, s.session DESC LIMIT %s OFFSET %s""",
            (STALE, service, node, SESSION_PAGE_SIZE + 1, page * SESSION_PAGE_SIZE),
        ).fetchall()
    return dict(total_seconds=int(total["total_uptime"]) if total else None,
                page=page, has_next=len(rows) > SESSION_PAGE_SIZE, sessions=rows[:SESSION_PAGE_SIZE])


def stored_jobs(db, page):
    with db.cursor(row_factory=dict_row) as cursor:
        total = cursor.execute("SELECT count(*) AS total FROM recruitment_jobs").fetchone()["total"]
        rows = cursor.execute(
            """SELECT received_at, job->>'title' AS title, job->>'company' AS company,
                      job->>'source' AS source, job->>'url' AS url, ai_worker
               FROM recruitment_jobs ORDER BY received_at DESC, id DESC LIMIT %s OFFSET %s""",
            (SESSION_PAGE_SIZE, page * SESSION_PAGE_SIZE),
        ).fetchall()
        daily = cursor.execute(
            """SELECT (received_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day, count(*) AS jobs
               FROM recruitment_jobs GROUP BY day ORDER BY day"""
        ).fetchall()
    return dict(total=total, page=page, has_next=(page + 1) * SESSION_PAGE_SIZE < total,
                jobs=rows, daily=daily)


def create_app(dsn):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(ASSETS / "index.html")

    @app.get("/admin.css", include_in_schema=False)
    def styles():
        return FileResponse(ASSETS / "admin.css")

    @app.get("/admin.js", include_in_schema=False)
    def script():
        return FileResponse(ASSETS / "admin.js")

    @app.get("/api/overview")
    def status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                return overview(db)
        except psycopg.Error:
            response.status_code = 503
            return {"error": "PostgreSQL unavailable"}

    @app.get("/api/activity/{node}")
    def history(node: str, response: Response, days: int = Query(0, ge=0, le=7)):
        if node not in NODES:
            raise HTTPException(404)
        response.headers["Cache-Control"] = "no-store"
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                return activity(db, node, days)
        except psycopg.Error:
            response.status_code = 503
            return {"error": "PostgreSQL unavailable"}

    @app.get("/api/sessions/{node}")
    def session_history(node: str, response: Response, page: int = Query(0, ge=0, le=5000)):
        if node not in NODES:
            raise HTTPException(404)
        response.headers["Cache-Control"] = "no-store"
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                return sessions(db, node, page)
        except psycopg.Error:
            response.status_code = 503
            return {"error": "PostgreSQL unavailable"}

    @app.get("/api/stored-jobs")
    def job_history(response: Response, page: int = Query(0, ge=0, le=5000)):
        response.headers["Cache-Control"] = "no-store"
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                return stored_jobs(db, page)
        except psycopg.Error:
            response.status_code = 503
            return {"error": "PostgreSQL unavailable"}

    return app


def serve(dsn):
    uvicorn.run(create_app(dsn), host="0.0.0.0", port=8080, access_log=False)
