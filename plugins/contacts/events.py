"""Appointments: iCalendar files and tables with one event per row."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.errors import ValidationFailed
from plugins.contacts import lines
from plugins.contacts.lines import Line
from plugins.contacts.people import fingerprint

HEADINGS = {
    "title": ("Title", "Tiêu đề"),
    "start": ("Start", "Bắt đầu"),
    "end": ("End", "Kết thúc"),
    "all_day": ("All day", "Cả ngày"),
    "location": ("Location", "Địa điểm"),
    "description": ("Description", "Mô tả"),
    "organizer": ("Organizer", "Người tổ chức"),
    "guests": ("Guests", "Khách mời"),
    "repeats": ("Repeats", "Lặp lại"),
    "status": ("Status", "Trạng thái"),
    "groups": ("Categories", "Nhóm"),
    "link": ("Link", "Liên kết"),
}
_ALIASES = {
    "title": "subject|summary|event|name|ten su kien|su kien|noi dung|cong viec|ten",
    "start": "start date|begin|from|start date time|ngay bat dau|thoi gian bat dau|tu ngay|tu|ngay|date",
    "end": "end date|finish|to|end date time|ngay ket thuc|thoi gian ket thuc|den ngay|den",
    "start_time": "start time|gio bat dau|gio|time",
    "end_time": "end time|gio ket thuc",
    "all_day": "all day event|allday|ca ngay",
    "location": "place|where|phong hop|noi hop|dia chi",
    "description": "notes|details|body|ghi chu|chi tiet",
    "organizer": "host|chu tri|nguoi to chuc",
    "guests": "attendees|required attendees|nguoi tham du|thanh phan|thanh vien",
    "repeats": "recurrence|rrule", "status": "", "link": "url|web", "groups": "category|loai",
}  # fmt: skip
_YES = {"1", "true", "yes", "x", "co", "dung", "ca ngay"}


@dataclass
class Event:
    title: str = ""
    start: date | datetime | None = None  # a datetime has a zone, or is "wall clock" time
    end: date | datetime | None = None  # for whole days the last one, not the day after
    text: dict[str, str] = field(default_factory=dict)

    @property
    def all_day(self) -> bool:
        return self.start is not None and not isinstance(self.start, datetime)


@dataclass
class Calendar:
    events: list[Event] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)
    unknown_zones: set[str] = field(default_factory=set)


# --- iCalendar --------------------------------------------------------------------------------------
_QUIET = {"BEGIN", "END", "UID", "DTSTAMP", "CREATED", "LAST-MODIFIED", "SEQUENCE", "TRANSP",
          "CLASS", "PRIORITY", "DTSTART", "DTEND", "DURATION", "SUMMARY"}  # fmt: skip
_TEXT = {"LOCATION": "location", "DESCRIPTION": "description", "RRULE": "repeats",
         "STATUS": "status", "CATEGORIES": "groups", "URL": "link", "ORGANIZER": "organizer",
         "ATTENDEE": "guests"}  # fmt: skip


def read_ics(text: str) -> Calendar:
    found = Calendar()
    path: list[str] = []
    zones: dict[str, list[tuple[str, timedelta]]] = {}  # own definitions: (part, offset)
    zone = ""
    current: list[Line] = []
    events: list[list[Line]] = []
    for line in lines.parse(text):
        if line.name == "BEGIN":
            path.append(line.value.strip().upper())
            if path[-1] == "VEVENT":
                current = []
        elif line.name == "END":
            if path and path[-1] == "VEVENT":
                events.append(current)
            elif path and path[-1] in ("VTODO", "VJOURNAL", "VALARM"):
                found.left_out[path[-1]] += 1
            path = path[:-1]
        elif path[-1:] == ["VEVENT"]:
            current.append(line)
        elif path[-1:] == ["VTIMEZONE"] and line.name == "TZID":
            zone = line.value.strip()
        elif (
            line.name == "TZOFFSETTO"
            and "VTIMEZONE" in path
            and (offset := _offset(line.value)) is not None
        ):
            zones.setdefault(zone, []).append((path[-1], offset))
    for card in events:
        found.events.append(_event(card, zones, found))
    return found


def _event(
    card: list[Line], zones: dict[str, list[tuple[str, timedelta]]], book: Calendar
) -> Event:
    event = Event()
    length: timedelta | None = None
    for line in card:
        value = lines.plain(line.value).strip()
        if line.name == "SUMMARY":
            event.title = value
        elif line.name in ("DTSTART", "DTEND"):
            when = _moment(line, zones, book)
            if line.name == "DTSTART":
                event.start = when
            else:
                event.end = when
        elif line.name == "DURATION":
            length = _duration(line.value)
        elif line.name in _TEXT and value:
            key = _TEXT[line.name]
            if line.name in ("ORGANIZER", "ATTENDEE"):
                address = re.sub(r"^mailto:", "", value, flags=re.I)
                name = " ".join(line.params.get("CN", [])).replace(";", " ")
                value = f"{name} <{address}>" if name and name != address else address
            elif line.name == "CATEGORIES":
                value = ", ".join(lines.plain(p).strip() for p in lines.split(line.value, ","))
            event.text[key] = f"{event.text[key]}; {value}" if key in event.text else value
        elif value and line.name not in _QUIET and not line.name.startswith("X-"):
            book.left_out[line.name] += 1
    if event.end is None and event.start is not None and length is not None:
        event.end = event.start + length
    if event.all_day and event.end is not None and not isinstance(event.end, datetime):
        assert event.start is not None
        event.end = max(event.start, event.end - timedelta(days=1))
    return event


def _offset(text: str) -> timedelta | None:
    found = re.fullmatch(r"([+-])(\d\d)(\d\d)(\d\d)?", text.strip())
    if found is None:
        return None
    size = timedelta(hours=int(found[2]), minutes=int(found[3]), seconds=int(found[4] or 0))
    return -size if found[1] == "-" else size


def _duration(text: str) -> timedelta | None:
    found = re.fullmatch(
        r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
        text.strip().upper(),
    )
    if found is None:
        return None
    weeks, days, hours, minutes, seconds = (int(x or 0) for x in found.groups()[1:])
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


def _moment(
    line: Line, zones: dict[str, list[tuple[str, timedelta]]], book: Calendar
) -> date | datetime | None:
    found = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z?))?", line.value.strip())
    if found is None:
        return None
    try:
        day = date(int(found[1]), int(found[2]), int(found[3]))
        if found[4] is None:
            return day
        when = datetime(day.year, day.month, day.day, int(found[4]), int(found[5]),
                        min(59, int(found[6] or 0)))  # fmt: skip
    except ValueError:
        return None
    if found[7]:
        return when.replace(tzinfo=UTC)
    name = (line.params.get("TZID") or [""])[0]
    if not name:
        return when
    zone = _zone(name, zones)
    if zone is None:
        book.unknown_zones.add(name)
        return when
    return when.replace(tzinfo=zone)


def _zone(name: str, own: dict[str, list[tuple[str, timedelta]]]) -> tzinfo | None:
    try:
        return ZoneInfo(name.lstrip("/"))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        pass
    # Outlook uses its own names, such as "SE Asia Standard Time", and describes them in the file.
    offsets = {offset for _, offset in own.get(name, [])}
    return timezone(offsets.pop()) if len(offsets) == 1 else None


def write_ics(events: Iterable[Event], zone: ZoneInfo) -> str:
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//KUVKO//KONVERT//EN", "CALSCALE:GREGORIAN"]
    for number, event in enumerate(events):
        assert event.start is not None
        key = f"{number}|{event.title}|{event.start.isoformat()}"  # the same table, the same ids
        out += [
            "BEGIN:VEVENT",
            f"UID:{hashlib.sha256(key.encode()).hexdigest()[:32]}@konvert",
            "DTSTAMP:19700101T000000Z",
            _stamp("DTSTART", event.start, zone),
        ]
        if event.end is not None:
            last = event.end + timedelta(days=1) if event.all_day else event.end
            out.append(_stamp("DTEND", last, zone))
        out.append(f"SUMMARY:{lines.escaped(event.title)}")
        for name, key in _TEXT.items():
            value = event.text.get(key, "")
            if not value:
                continue
            if name == "RRULE":
                out.append(f"RRULE:{value}")
            elif name == "CATEGORIES":
                out.append(
                    "CATEGORIES:" + ",".join(lines.escaped(v.strip()) for v in value.split(","))
                )
            elif name in ("ORGANIZER", "ATTENDEE"):
                out += [_guest(name, g.strip()) for g in value.split(";") if "@" in g]
            else:
                out.append(f"{name}:{lines.escaped(value)}")
        out.append("END:VEVENT")
    return "".join(lines.fold(row) for row in [*out, "END:VCALENDAR"])


_ADDRESS = re.compile(
    r"(?P<name>[^;<>\n]*?)\s*<(?P<a>[^<>@\s]+@[^<>\s]+)>|(?P<b>[^\s;,<>]+@[^\s;,<>]+)"
)


def guests(text: str) -> tuple[str, str]:
    """(people with an e-mail address in one form, the rest of the text)."""
    found = []
    for m in _ADDRESS.finditer(text):
        name = (m["name"] or "").strip(" ,;")
        found.append(f"{name} <{m['a']}>" if name else m["a"] or m["b"])
    return "; ".join(found), _ADDRESS.sub("", text).strip(" ,;\n")


def _guest(name: str, text: str) -> str:
    found = re.fullmatch(r"(.*?)\s*<([^<>]+)>", text)
    if not found or not found[1]:
        return f"{name}:mailto:{text.strip('<> ')}"
    label = re.sub(r"[\"\x00-\x1f]", " ", found[1]).strip()
    return f'{name};CN="{label}":mailto:{found[2]}'


def _stamp(name: str, when: date | datetime, zone: ZoneInfo) -> str:
    if not isinstance(when, datetime):
        return f"{name};VALUE=DATE:{when:%Y%m%d}"
    aware = when if when.tzinfo else when.replace(tzinfo=zone)
    return f"{name}:{aware.astimezone(UTC):%Y%m%dT%H%M%SZ}"


# --- tables -----------------------------------------------------------------------------------------
def to_rows(
    events: list[Event], zone: ZoneInfo, language: int, real_dates: bool = False
) -> list[dict[str, Any]]:
    """`real_dates`: dates that Excel can sort and calculate with, instead of text."""
    rows: list[dict[str, Any]] = []
    for event in events:
        row = {
            "title": event.title,
            "start": _excel(event.start, zone) if real_dates else local(event.start, zone),
            "end": _excel(event.end, zone) if real_dates else local(event.end, zone),
            "all_day": ("yes", "có")[language] if event.all_day else "",
            **event.text,
        }
        rows.append(row)
    used = [k for k in HEADINGS if k in ("title", "start", "end") or any(r.get(k) for r in rows)]
    return [{HEADINGS[k][language]: row.get(k, "") for k in used} for row in rows]


def _excel(when: date | datetime | None, zone: ZoneInfo) -> Any:
    if not isinstance(when, datetime):
        return when
    here = when.astimezone(zone).replace(tzinfo=None) if when.tzinfo else when
    # Excel has no days without a time, so a time of 00:00 would be read as a whole day.
    return here if here.time() != time() else local(when, zone)


def local(when: date | datetime | None, zone: ZoneInfo) -> str:
    """2026-01-15 or 2026-01-15 09:30, which Excel and people read alike."""
    if when is None:
        return ""
    if not isinstance(when, datetime):
        return when.isoformat()
    when = when.astimezone(zone) if when.tzinfo else when
    return f"{when:%Y-%m-%d %H:%M:%S}" if when.second else f"{when:%Y-%m-%d %H:%M}"


def from_rows(rows: list[dict[str, Any]]) -> tuple[Calendar, list[int]]:
    """(events, numbers of the rows without a usable date)."""
    names = {fingerprint(a): key for key, words in _ALIASES.items() for a in words.split("|") if a}
    names |= {fingerprint(h): key for key, own in HEADINGS.items() for h in own}
    found, unusable = Calendar(), []
    for number, row in enumerate(rows, 2):  # as Excel counts, with the headings in row 1
        cells: dict[str, str] = {}
        for heading, value in row.items():
            text = "" if value is None else str(value).strip()
            key = names.get(fingerprint(re.sub(r" \(\d+\)$", "", heading)))
            if text and key:
                cells.setdefault(key, text)
            elif text:
                found.left_out[heading] += 1
        if not cells:
            continue
        event = Event(title=cells.pop("title", ""))
        event.start = _when(cells.pop("start", ""), cells.pop("start_time", ""))
        event.end = _when(cells.pop("end", ""), cells.pop("end_time", ""), event.start)
        whole = fingerprint(cells.pop("all_day", "")) in _YES
        if event.start is None:
            unusable.append(number)
            continue
        if whole or not isinstance(event.start, datetime):
            event.start = _day(event.start)
            event.end = _day(event.end) if event.end else None
        elif event.end is not None and not isinstance(event.end, datetime):
            event.end = datetime.combine(event.end, event.start.time())
        if event.end is not None and event.end < event.start:
            unusable.append(number)
            continue
        if "repeats" in cells and not re.match(
            r"(?i)FREQ=[A-Z]+(;[A-Z]+=[\w,+-]+)*$", cells["repeats"]
        ):
            found.left_out[HEADINGS["repeats"][0]] += 1
            del cells["repeats"]
        for key in ("organizer", "guests"):
            if key not in cells:
                continue
            cells[key], others = guests(cells[key])
            if others:  # a calendar only knows guests with an address, so names go into the text
                note = f"{HEADINGS[key][1]}: {others}"
                cells["description"] = "\n".join(filter(None, [cells.get("description"), note]))
        event.text = {k: v for k, v in cells.items() if v}
        found.events.append(event)
    return found, unusable


def _day(when: date | datetime) -> date:
    return when.date() if isinstance(when, datetime) else when


def _when(text: str, clock: str, other: date | datetime | None = None) -> date | datetime | None:
    """A date as Excel gives it (ISO) or as written in Viet Nam (15/01/2026 9:30, 15/01/2026 9h30)."""
    if not text and clock and other is not None:  # only the hour of the end is given
        text = _day(other).isoformat()
    whole = f"{text} {clock}".strip()
    found = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", whole)
    if found:
        year, month, day = int(found[1]), int(found[2]), int(found[3])
    elif found := re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", whole):
        year, month, day = int(found[3]), int(found[2]), int(found[1])
    else:
        return None
    rest = whole[found.end() :]
    times = re.findall(
        r"(\d{1,2})\s*(?::|h|g)\s*(\d{2})?(?::(\d{2}))?\s*(am|pm|sa|ch)?", rest, re.I
    )
    try:
        if not times:
            return date(year, month, day)
        hour, minute, second, half = times[-1]
        hours = int(hour) % 12 + (12 if half.lower() in ("pm", "ch") else 0) if half else int(hour)
        return datetime(year, month, day, hours, int(minute or 0), int(second or 0))
    except ValueError:
        return None


def zone_named(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationFailed(f"“{name}” is not a known time zone.") from exc
