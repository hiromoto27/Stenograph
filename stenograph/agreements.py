"""Conservative postprocessing of quoted commitments. No network or model calls."""
from datetime import date, datetime, timedelta
import re

PRIORITIES = ("Обычный", "Высокий", "Срочно")
OBJECT = re.compile(r"\b(?:объект(?:а|е|у|ом)?|тт|магазин(?:а|е|у)?|точк[аеуи])\s*(?:№|#)?\s*(\d{2,8})\b", re.I)
ORG = re.compile(r'\b(?:ООО|АО|ПАО|ЗАО|ОАО)\s+(?:«[^»\n]{1,90}»|"[^"\n]{1,90}"|[А-ЯЁA-Z][\w-]*)')
DAYS = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресень")
WHEN = re.compile(r"\b(?:сегодня|завтра|послезавтра|понедельник[ау]?|вторник[ау]?|сред[ауы]|четверг[ау]?|"
                  r"пятниц[ауы]|суббот[ауы]|воскресень[еяю]|\d{1,2}\.\d{1,2}(?:\.\d{4})?)\b", re.I)
TIME = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def normalized(s):
    return " ".join(re.findall(r"\w+", s.casefold().replace("ё", "е")))


def deadline(text, day):
    """Only unambiguous date + clock becomes a draft due time."""
    dates = WHEN.findall(text.lower())
    times = TIME.findall(text)
    if len(dates) != 1 or len(times) > 1 or re.search(r"следующ|прошл|через|или|после\s", text, re.I):
        return "", ""
    token = dates[0]
    try:
        if "." in token:
            d, m, *y = map(int, token.split("."))
            target = date(y[0] if y else day.year, m, d)
            if not y and target < day:
                return "", ""
        elif token in ("сегодня", "завтра", "послезавтра"):
            target = day + timedelta(days=("сегодня", "завтра", "послезавтра").index(token))
        else:
            weekday = next(i for i, prefix in enumerate(DAYS) if token.startswith(prefix))
            if weekday == day.weekday():
                return "", ""
            target = day + timedelta(days=(weekday-day.weekday()) % 7)
        if not times:
            return target.isoformat(), ""
        hour, minute = map(int, times[0])
        value = datetime(target.year, target.month, target.day, hour, minute).astimezone()
        return target.isoformat(), value.isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return "", ""


def enrich(body, segments, meeting_date):
    body["analysis_version"] = 6
    sources = {s["id"]: s["text"] for s in segments}
    for key, pattern in [("objects", OBJECT), ("organizations", ORG)]:
        found = {}
        for entry in body.get(key, []):
            value = entry["text"].strip()
            if value and value.casefold() in entry["quote"].casefold():
                if key == "objects":
                    numbers = re.findall(r"\b\d{2,8}\b", value)
                    if len(numbers) != 1:
                        continue
                    value = numbers[0]
                found.setdefault(normalized(value), {**entry, "text": value})
        for sid, text in sources.items():
            for match in pattern.finditer(text):
                value = match.group(1) if key == "objects" else match.group()
                found.setdefault(normalized(value), dict(text=value, source_id=sid, quote=match.group()))
        body[key] = list(found.values())

    unique = {}
    for task in body["tasks"]:
        quote = task["quote"]
        for field in ("owner", "deadline_text"):
            value = task[field].strip()
            if not value or not re.search(r"(?<!\w)"+re.escape(value)+r"(?!\w)", quote, re.I):
                task[field] = ""
        if task["owner"].strip().casefold() in {"мы", "я", "он", "она", "они", "вы", "ты"}:
            task["owner"] = ""
        if not task["deadline_text"] and len(WHEN.findall(quote)) == 1 and len(TIME.findall(quote)) <= 1:
            match = WHEN.search(quote)
            clock = TIME.search(quote)
            if clock and 0 <= clock.start()-match.end() <= 8:
                task["deadline_text"] = quote[match.start():clock.end()]
            else:
                task["deadline_text"] = match.group()
        due_day, due = deadline(task["deadline_text"], meeting_date)
        if re.search(r"следующ|прошл|через|после\s", quote, re.I) or len(WHEN.findall(quote)) > 1:
            due_day, due = "", ""
        task.update(due_day=due_day, due=due)
        urgency = re.sub(r"\bне\s+срочн\w*", "", quote.casefold())
        task["priority"] = (2 if re.search(r"\b(?:срочно|немедленно|безотлагательно|критично)\b", urgency)
                            else 1 if re.search(r"\b(?:важно|приоритетно|первоочередн\w*)\b", urgency) else 0)
        ids = sorted(set(OBJECT.findall(quote)))
        if not ids and len(body["objects"]) == 1:
            ids = [body["objects"][0]["text"]]
        task["objects"] = ids
        key = (normalized(task["title"]), normalized(task["owner"]), tuple(ids),
               due or due_day or normalized(task["deadline_text"]), "" if ids else normalized(quote))
        if key not in unique or task["priority"] > unique[key]["priority"]:
            unique[key] = task
    body["tasks"] = list(unique.values())
    return body


def compare(db, mid, body):
    """Flag changes, never change an earlier task. Compare latest non-stale reports only."""
    from .db import fingerprint
    body["changes"] = []
    objects = {o["text"] for o in body["objects"]}
    if not objects:
        return
    previous = db.rows("""SELECT m.id,m.title FROM meetings m WHERE m.id<?
        AND EXISTS(SELECT 1 FROM reports WHERE meeting_id=m.id) ORDER BY m.id DESC LIMIT 100""", (mid,))
    for meeting in previous:
        old = db.latest_report(meeting["id"])
        prior = old["body"]
        if not objects.intersection(o["text"] for o in prior.get("objects", [])):
            continue
        if old["fingerprint"] != fingerprint(db.segments(meeting["id"])):
            continue
        for task in body["tasks"]:
            for before in prior["tasks"]:
                shared = set(task["objects"]).intersection(before.get("objects", []))
                if not shared or normalized(task["title"]) != normalized(before["title"]):
                    continue
                fields = []
                for key, label in [("owner", "исполнитель"), ("due_day", "дата"), ("due", "время")]:
                    a, b = before.get(key), task.get(key)
                    if key == "due" and "дата" in fields:
                        continue
                    if a and b and a.casefold() != b.casefold():
                        fields.append(label)
                if fields:
                    body["changes"].append(dict(text=f"Объект {', '.join(sorted(shared))} · {task['title']}: "
                        + ", ".join(fields), previous=meeting["title"], previous_id=meeting["id"],
                        previous_quote=before["quote"], previous_source=before["source_id"],
                        quote=task["quote"], source_id=task["source_id"]))
                    if len(body["changes"]) >= 30:
                        return

