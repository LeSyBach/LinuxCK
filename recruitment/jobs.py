"""Normalize public job board entries into the shared RabbitMQ payload."""

import hashlib
import html
import re
import time
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlsplit


GROUPS = {
    "backend": "Backend, Java, Spring Boot, Python, Django, PHP, Go, API, SQL",
    "frontend": "Frontend, full-stack web, React, Vue, Angular, JavaScript, TypeScript",
    "mobile": "Mobile, Android, iOS, Flutter, Kotlin, Swift, React Native",
    "data_ai": "Data analytics, data engineering, SQL, machine learning, AI, Python",
    "qa": "QA, software testing, quality assurance, Tester, Selenium",
    "infra": "DevOps, cloud, Linux, platform engineering, Kubernetes, security",
    "other": "Non-technical jobs, HR, recruiting, marketing, sales, accounting, office administration",
}
QUEUE = "linuxck.jobs.v1"
DEAD_QUEUE = QUEUE + ".dead"


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def clean(value, limit):
    parser = TextParser()
    parser.feed(html.unescape(value or ""))
    return " ".join(" ".join(parser.parts).split())[:limit]


def fold(value):
    value = unicodedata.normalize("NFKD", value.casefold()).replace("đ", "d")
    return "".join(char for char in value if not unicodedata.combining(char))


def identity(*values):
    normalized = [re.sub(r"[^\w]+", " ", fold(value)).strip() for value in values]
    return hashlib.sha256("\0".join(normalized).encode()).hexdigest()


def eligible(job, locations):
    location = fold(job["location"])
    title = fold(job["title"])
    if re.match(r"^(?:don['’]?t see the job|general application|talent (?:pool|network|community))\b", title):
        return False
    level = title + " " + fold(job["level"])
    return any(fold(place) in location for place in locations) and bool(re.search(
        r"\b(intern(?:ship)?s?|freshers?|thuc tap(?: sinh)?|new grad(?:uate)?|graduate trainee)\b", level,
    ))


def smart_summary(item):
    location = item["location"]
    country = location.get("country") or ""
    if country.casefold() == "vn":
        country = "Vietnam"
    parts = dict.fromkeys(value for value in (location.get("city"), location.get("region"), country) if value)
    level = " ".join(
        metadata.get("label") or ""
        for metadata in (item.get("experienceLevel") or {}, item.get("typeOfEmployment") or {})
    )
    return {"title": item["name"], "location": ", ".join(parts), "level": level}


def normalize(source, item):
    provider, board, company = source
    posting_id = item.get("id")
    if provider == "lever":
        categories = item.get("categories", {})
        # allLocations may contain additional work locations for the same posting.
        location = " / ".join(categories.get("allLocations") or [categories.get("location", "")])
        fields = item["text"], location, categories.get("commitment"), item.get("descriptionPlain"), item["hostedUrl"]
    elif provider == "smartrecruiters":
        summary = smart_summary(item)
        sections = item.get("jobAd", {}).get("sections", {})
        description = " ".join(
            sections.get(section, {}).get("text") or ""
            for section in ("jobDescription", "qualifications")
        )
        fields = summary["title"], summary["location"], summary["level"], description, item["postingUrl"]
    elif provider == "ashby":
        url = item["jobUrl"]
        posting_id = urlsplit(url).path.rstrip("/")
        primary_country = (item.get("address") or {}).get("postalAddress") or {}
        locations = [item.get("location"), primary_country.get("addressCountry")]
        for other in item.get("secondaryLocations") or []:
            locations.extend([other.get("location"), (other.get("address") or {}).get("addressCountry")])
        location = " / ".join(dict.fromkeys(
            "Vietnam" if part.casefold() == "vn" else part for part in locations if part
        ))
        fields = item["title"], location, item.get("employmentType"), item.get("descriptionPlain"), url
    else:
        fields = item["title"], item["location"]["name"], "", item.get("content"), item["absolute_url"]
    title, location, level, description = (clean(value, limit) for value, limit in zip(fields, (220, 240, 100, 6000)))
    url = fields[-1]
    parsed = urlsplit(url)
    if not posting_id or not title or not location or parsed.scheme != "https" or not parsed.hostname or len(url) > 1500:
        raise ValueError("Incomplete job posting")
    return {
        "id": identity(provider, board, str(posting_id)),
        "company": company, "title": title, "location": location, "level": level,
        "description": description, "url": url, "source": f"{provider}:{board}",
    }


def validate(job):
    limits = {"id": 64, "company": 180, "title": 220, "location": 240, "level": 100,
              "description": 6000, "url": 1500, "source": 140}
    if not isinstance(job, dict) or any(
        not isinstance(job.get(field), str) or len(job[field]) > limit or "\0" in job[field]
        for field, limit in limits.items()
    ):
        raise ValueError("Invalid job message")
    if not re.fullmatch(r"[0-9a-f]{64}", job["id"]) or any(
        not job[field].strip() for field in ("company", "title", "location", "source")
    ):
        raise ValueError("Invalid job identity")
    parsed = urlsplit(job["url"])
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Invalid job link")
    clean_job = {field: job[field] for field in limits}
    collected_at = job.get("collected_at")
    if type(collected_at) in (int, float) and 0 < collected_at <= time.time() + 60:
        clean_job["collected_at"] = collected_at
    return clean_job
