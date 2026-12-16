"""Derived map branches. Never write into user notes, links or tasks."""
from collections import defaultdict
from datetime import datetime
import re

from .agreements import OBJECT, normalized

# Only compare explicit assertions with the same subject.
STATUS = re.compile(r"^(.+?) (не )?(согласован[аоы]?|утвержден[аоы]?|подтвержден[аоы]?|выполнен[аоы]?|оплачен[аоы]?)$")


def assertions(body):
    for task in body.get("tasks", []):
        ids = set(OBJECT.findall(task["quote"]))
        if len(ids) != 1:
            continue
        obj = next(iter(ids))
        title = normalized(OBJECT.sub("", task["title"]))
        if not title:
            continue
        fields = {"Исполнитель": task.get("owner", ""), "Дата": task.get("due_day", "")}
        if fields["Дата"]:
            fields["Дата"] = ".".join(reversed(fields["Дата"].split("-")))
        if task.get("due"):
            fields["Время"] = task["due"][11:16]
        yield obj, "task:" + title, task["title"], fields, task

    for item in body.get("decisions", []):
        quote = item["quote"]
        ids = set(OBJECT.findall(quote))
        if len(ids) != 1:
            continue
        obj = next(iter(ids))
        match = STATUS.fullmatch(normalized(OBJECT.sub("", quote)))
        if match and "?" not in quote:
            subject, negative, verb = match.groups()
            yield obj, "status:" + subject + ":" + verb, subject.capitalize(), {
                "Статус": ("не " if negative else "") + verb}, item
        else:
            yield obj, "decisions", "Решения", {}, item


class History:
    def __init__(self):
        self.items = defaultdict(list)

    def add(self, meeting, body):
        for obj, key, title, fields, source in assertions(body):
            self.items[obj, key].append((meeting, title, fields, source))

    def branches(self, conflicts_only=False):
        result = {}
        for (obj, key), records in self.items.items():
            facts, previous, keep = [], {}, set()
            records.sort(key=lambda r: (datetime.fromisoformat(r[0]["created"]).timestamp(),
                                        r[0]["id"], r[3]["source_id"]))
            for meeting, title, fields, source in records:
                changes = []
                index = len(facts)
                for label, value in fields.items():
                    if not value:
                        continue
                    if label in previous:
                        pos, old = previous[label]
                        if facts[pos]["meeting_id"] != meeting["id"] and normalized(old) != normalized(value):
                            changes.append(f"{label}: {old} → {value}")
                            keep.update((pos, index))
                    previous[label] = index, value
                date = datetime.fromisoformat(meeting["created"]).astimezone().strftime("%d.%m.%Y")
                caption = f"{date} · {meeting['title']}"
                if changes:
                    caption += " · Сверить: " + "; ".join(changes)
                facts.append(dict(text=caption + " · «" + source["quote"] + "»",
                                  changes=changes, quote=source["quote"], meeting_id=meeting["id"],
                                  meeting_title=meeting["title"], source_id=source["source_id"],
                                  stale=False))
            if conflicts_only:
                facts = [fact for i, fact in enumerate(facts) if i in keep]
            if facts:
                group = result.setdefault("@object:" + obj, dict(name="Объект " + obj, topics={}, auto=True))
                group["topics"][key] = dict(name=records[0][1], facts=facts)
        return result
