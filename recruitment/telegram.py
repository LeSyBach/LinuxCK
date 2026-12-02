"""Render Telegram job cards and handle actions in private chats."""

import base64
import logging
import os
import re
import time
from html import escape

import httpx
import psycopg

from .translation import vietnamese_excerpt


LOG = logging.getLogger(__name__)
PAGE_SIZE = 5
JOB_GROUP_LABELS = {
    "backend": "Backend",
    "frontend": "Frontend / Fullstack",
    "mobile": "Mobile",
    "data_ai": "Data / AI",
    "qa": "QA / Kiểm thử",
    "infra": "DevOps / Hạ tầng",
}
TELEGRAM_SCHEMA = """
ALTER TABLE recruitment_jobs ADD COLUMN IF NOT EXISTS telegram_description_vi TEXT;
CREATE TABLE IF NOT EXISTS telegram_saved_jobs (
    chat_id BIGINT NOT NULL,
    job_id TEXT NOT NULL REFERENCES recruitment_jobs(id) ON DELETE CASCADE,
    saved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, job_id)
);
CREATE TABLE IF NOT EXISTS telegram_subscribers (
    chat_id BIGINT PRIMARY KEY,
    enabled BOOLEAN NOT NULL,
    subscribed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS telegram_deliveries (
    job_id TEXT NOT NULL REFERENCES recruitment_jobs(id) ON DELETE CASCADE,
    chat_id TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    retry_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, chat_id)
);
CREATE INDEX IF NOT EXISTS telegram_recent_jobs ON recruitment_jobs (received_at DESC, id DESC)
    WHERE group_id IS NOT NULL AND group_id <> 'other';
CREATE INDEX IF NOT EXISTS telegram_pending_delivery
    ON telegram_deliveries (retry_at, job_id, chat_id) WHERE state = 'pending';
"""


DISPLAY_LOCATIONS = {
    "ho chi minh": "TP.HCM",
    "ho chi minh city": "TP.HCM",
    "hồ chí minh": "TP.HCM",
    "hanoi": "Hà Nội",
    "ha noi": "Hà Nội",
    "da nang": "Đà Nẵng",
    "danang": "Đà Nẵng",
    "vietnam": "Việt Nam",
    "viet nam": "Việt Nam",
}


def location_label(location):
    parts = re.split(r"\s*([,/])\s*", location.strip())
    return "".join(
        {",": ", ", "/": " / "}.get(part, DISPLAY_LOCATIONS.get(part.casefold(), part))
        for part in parts
    )


EMPLOYMENT_LABELS = {"full": "toàn thời gian", "part": "bán thời gian"}
EMPLOYMENT_TERM = re.compile(r"\b(full|part)[-‑– ]time\b", re.IGNORECASE)


def localize_employment(text, for_metadata=False):
    def label(match):
        value = EMPLOYMENT_LABELS[match[1].casefold()]
        return value.capitalize() if for_metadata or match[0][0].isupper() else value

    return EMPLOYMENT_TERM.sub(label, text)


def job_card(job, group, description_vi=None):
    title = escape(job["title"])
    company = escape(job["company"])
    location = escape(location_label(job["location"]))
    level = localize_employment(job.get("level") or "", for_metadata=True)
    metadata = " · ".join(escape(value) for value in (JOB_GROUP_LABELS[group], level) if value)
    text = f"<b>{title}</b>\n🏢 {company}\n📍 {location}\n🏷 {metadata}"
    description = vietnamese_excerpt(job.get("description", "")) if description_vi is None else description_vi
    if description:
        return f"{text}\n\n<b>Mô tả công việc</b>\n{escape(localize_employment(description))}"
    return f"{text}\n\n<i>Xem mô tả đầy đủ ở tin gốc.</i>"


def action_button(label, action, style=None):
    button = {"text": label, "callback_data": action}
    if style:
        button["style"] = style
    return button


def job_buttons(job, private_chat, saved=False):
    rows = [[{"text": "Xem tin gốc", "url": job["url"], "style": "primary"}]]
    if private_chat:
        job_code = base64.urlsafe_b64encode(bytes.fromhex(job["id"])).decode().rstrip("=")
        save_button = (action_button("Bỏ lưu", f"remove:{job_code}") if saved else
                       action_button("Lưu tin", f"save:{job_code}"))
        rows.append([save_button, action_button("Tin đã lưu", "saved")])
    return rows


def job_list(rows):
    return [
        f'<a href="{escape(job["url"])}">{escape(job["title"])}</a>\n'
        f"{escape(job['company'])} · {escape(location_label(job['location']))}"
        for (job,) in rows[:PAGE_SIZE]
    ]


def recent_ranges(active=None):
    return [action_button(f"{days} ngày", f"recent:{days}", "primary" if days == active else None)
            for days in (1, 2, 7)]


class Telegram:
    def __init__(self, client):
        self.client = client
        self.enabled = os.getenv("TELEGRAM_ENABLED", "false").lower() == "true"
        if self.enabled:
            self.token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
            self.chat_id = os.environ["TELEGRAM_CHAT_ID"].strip()
            if not self.token or not self.chat_id:
                raise ValueError("Telegram requires both bot token and chat ID")

    def request(self, method, payload, timeout=15):
        return self.client.post(f"https://api.telegram.org/bot{self.token}/{method}", json=payload, timeout=timeout)

    def message(self, text, buttons, chat_id=None):
        return {
            "chat_id": self.chat_id if chat_id is None else chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": buttons},
        }

    def send(self, job, group, chat_id=None, description_vi=None):
        text = job_card(job, group, description_vi)
        if not self.enabled:
            LOG.info("Telegram preview: %s | %s", text.replace("\n", " | "), job["url"])
            return "preview"
        try:
            recipient = self.chat_id if chat_id is None else str(chat_id)
            private_chat = bool(re.fullmatch(r"[1-9][0-9]*", recipient))
            result = self.request("sendMessage", self.message(text, job_buttons(job, private_chat), recipient))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return "retry"
        except httpx.TransportError:
            return "delivery_unknown"
        if result.status_code == 429:
            return "retry"
        if result.status_code >= 500:
            return "delivery_unknown"
        try:
            return "sent" if result.is_success and result.json().get("ok") else "rejected"
        except (ValueError, AttributeError):
            return "delivery_unknown"

    def interaction(self, method, payload):
        try:
            response = self.request(method, payload, timeout=5)
            if not response.is_success or not response.json().get("ok"):
                LOG.warning("Telegram %s not accepted (HTTP %s)", method, response.status_code)
        except (httpx.HTTPError, ValueError, AttributeError) as error:
            LOG.warning("Telegram %s unavailable (%s)", method, type(error).__name__)

    def poll(self, dsn):
        offset = 0
        while True:
            delay = 5
            try:
                response = self.request("getUpdates", {
                    "offset": offset,
                    "timeout": 20,
                    "allowed_updates": ["callback_query", "message"],
                }, timeout=25)
                data = response.json()
                if response.status_code == 429:
                    delay = max(delay, int(data.get("parameters", {}).get("retry_after", delay)))
                response.raise_for_status()
                if not data.get("ok") or not isinstance(data.get("result"), list):
                    raise ValueError("Invalid Telegram updates response")
                if data["result"]:
                    with psycopg.connect(dsn, autocommit=True) as db:
                        for update in data["result"]:
                            self.handle_update(db, update)
                            offset = update["update_id"] + 1
            except (httpx.HTTPError, psycopg.Error, ValueError, AttributeError, KeyError, TypeError) as error:
                LOG.warning("Telegram updates unavailable (%s)", type(error).__name__)
                time.sleep(delay)

    def subscription_enabled(self, db, chat_id):
        row = db.execute("SELECT enabled FROM telegram_subscribers WHERE chat_id=%s", (chat_id,)).fetchone()
        return row[0] if row is not None else str(chat_id) == self.chat_id

    def subscription_buttons(self, db, chat_id):
        toggle = (action_button("Tắt nhận tin", "unsubscribe") if self.subscription_enabled(db, chat_id)
                  else action_button("Bật nhận tin", "subscribe", "success"))
        return [[toggle], [action_button("Tin đã lưu", "saved"),
                           action_button("Xem tin gần đây", "recent", "primary")]]

    def handle_update(self, db, update):
        query = update.get("callback_query")
        message = query.get("message", {}) if query else update.get("message", {})
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        if chat.get("type") != "private" or type(chat_id) is not int or not 0 < chat_id < 2**63:
            return
        if not query:
            if re.fullmatch(r"/start(?: [A-Za-z0-9_-]{1,64})?", message.get("text", "")):
                self.interaction("sendMessage", self.message(
                    "<b>Việc làm CNTT</b>\n\nNhận thông báo khi có vị trí mới. "
                    "Bấm <b>Xem tin gần đây</b> để tìm các vị trí đã thu thập.",
                    self.subscription_buttons(db, chat_id), chat_id,
                ))
            return
        if query.get("from", {}).get("id") != chat_id:
            return

        data = query.get("data", "")
        answer = {"callback_query_id": query["id"]}
        if data in ("subscribe", "unsubscribe"):
            enabled = data == "subscribe"
            db.execute(
                """INSERT INTO telegram_subscribers (chat_id, enabled) VALUES (%s, %s)
                   ON CONFLICT (chat_id) DO UPDATE SET enabled=EXCLUDED.enabled, subscribed_at=now()
                   WHERE telegram_subscribers.enabled <> EXCLUDED.enabled""",
                (chat_id, enabled),
            )
            self.interaction("answerCallbackQuery", answer | {
                "text": "Đã bật nhận tin mới." if enabled else "Đã tắt nhận tin mới.",
            })
            self.interaction("editMessageReplyMarkup", {
                "chat_id": chat_id, "message_id": message["message_id"],
                "reply_markup": {"inline_keyboard": self.subscription_buttons(db, chat_id)},
            })
            return

        if data == "recent":
            self.interaction("answerCallbackQuery", answer)
            self.interaction("sendMessage", self.message(
                "<b>Xem tin gần đây</b>\n\nChọn khoảng thời gian thu thập tin.",
                [recent_ranges()], chat_id,
            ))
            return

        recent = re.fullmatch(r"recent:(1|2|7)(?::([0-9]{1,13}):([0-9]{1,8}))?", data)
        if recent:
            self.interaction("answerCallbackQuery", answer)
            days, anchor, page = recent.groups()
            now = time.time_ns() // 1_000_000
            self.show_recent(db, chat_id, message["message_id"], int(days),
                             min(int(anchor), now) if anchor else now, int(page or 0))
            return

        if data == "saved" or re.fullmatch(r"page:[0-9]{1,8}", data):
            self.interaction("answerCallbackQuery", answer)
            page = 0 if data == "saved" else int(data.split(":")[1])
            message_id = None if data == "saved" else message["message_id"]
            self.show_saved(db, chat_id, page, message_id)
            return

        match = re.fullmatch(r"(save|remove):([A-Za-z0-9_-]{43})", data)
        if not match:
            self.interaction("answerCallbackQuery", answer)
            return

        action, job_code = match.groups()
        job_id = base64.urlsafe_b64decode(job_code + "=").hex()
        row = db.execute("SELECT job FROM recruitment_jobs WHERE id = %s", (job_id,)).fetchone()
        if row is None:
            self.interaction("answerCallbackQuery", answer | {"text": "Tin này đã không còn."})
            return
        saved = action == "save"
        if saved:
            db.execute("INSERT INTO telegram_saved_jobs (chat_id, job_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (chat_id, job_id))
        else:
            db.execute("DELETE FROM telegram_saved_jobs WHERE chat_id = %s AND job_id = %s", (chat_id, job_id))
        self.interaction("answerCallbackQuery", answer | {"text": "Đã lưu tin." if saved else "Đã bỏ lưu tin."})
        self.interaction("editMessageReplyMarkup", {
            "chat_id": chat_id,
            "message_id": message["message_id"],
            "reply_markup": {"inline_keyboard": job_buttons(row[0], True, saved=saved)},
        })

    def show_saved(self, db, chat_id, page, message_id):
        rows = db.execute(
            """SELECT recruitment_jobs.job
               FROM telegram_saved_jobs JOIN recruitment_jobs ON recruitment_jobs.id = telegram_saved_jobs.job_id
               WHERE chat_id = %s ORDER BY saved_at DESC, job_id DESC LIMIT %s OFFSET %s""",
            (chat_id, PAGE_SIZE + 1, page * PAGE_SIZE),
        ).fetchall()
        items = job_list(rows)
        heading = "<b>Tin đã lưu</b>"
        if page or len(rows) > PAGE_SIZE:
            heading += f" · Trang {page + 1}"
        lines = items or ["Chưa có tin ở trang này." if page else "Bạn chưa lưu tin nào."]
        buttons = []
        if page:
            buttons.append(action_button("Trang trước", f"page:{page - 1}"))
        if len(rows) > PAGE_SIZE:
            buttons.append(action_button("Trang sau", f"page:{page + 1}"))
        payload = self.message("\n\n".join([heading, *lines]), [buttons] if buttons else [], chat_id)
        if message_id is None:
            self.interaction("sendMessage", payload)
        else:
            self.interaction("editMessageText", payload | {"message_id": message_id})

    def show_recent(self, db, chat_id, message_id, days, anchor, page):
        rows = db.execute(
            """SELECT job FROM recruitment_jobs
               WHERE group_id = ANY(%s) AND group_id IS NOT NULL AND group_id <> 'other'
                 AND received_at <= to_timestamp(%s)
                 AND received_at > to_timestamp(%s) - %s * interval '1 day'
               ORDER BY received_at DESC, id DESC LIMIT %s OFFSET %s""",
            (list(JOB_GROUP_LABELS), anchor / 1000, anchor / 1000, days, PAGE_SIZE + 1, page * PAGE_SIZE),
        ).fetchall()
        heading = f"<b>Tin mới thu thập trong {days} ngày qua</b>"
        if page or len(rows) > PAGE_SIZE:
            heading += f" · Trang {page + 1}"
        items = job_list(rows) or ["Chưa có tin phù hợp trong khoảng này." if not page else "Trang này hiện không có tin."]
        pages = []
        if page:
            pages.append(action_button("Trang trước", f"recent:{days}:{anchor}:{page - 1}"))
        if len(rows) > PAGE_SIZE:
            pages.append(action_button("Trang sau", f"recent:{days}:{anchor}:{page + 1}"))
        buttons = [recent_ranges(days)]
        if pages:
            buttons.append(pages)
        payload = self.message("\n\n".join([heading, *items]), buttons, chat_id)
        self.interaction("editMessageText", payload | {"message_id": message_id})
