"""Address books and calendars from phones and mail programs, to and from tables."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from core.textfiles import read_text
from plugins.contacts import events, people
from plugins.data import formats

VCF, ICS = "text/vcard", "text/calendar"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TABLES = [XLSX, "text/csv", "text/tab-separated-values"]
_TABLES = ["xlsx", "csv", "tsv"]
_ONLY_TABLES: dict[str, Any] = {"show_if": {"target": ["xlsx", "csv"]}}


def _rows(path: Path, kind: str) -> list[dict[str, Any]]:
    tree = formats.READERS[kind](path, True)
    sheets = tree.values() if isinstance(tree, dict) else [tree]
    return [row for sheet in sheets for row in sheet if isinstance(row, dict)]


def _write_table(rows: list[dict[str, Any]], target: str, out: Path, name: str) -> None:
    if target == "xlsx":
        formats.write_xlsx({name: list(rows)}, out)
    else:
        formats.write_csv(list(rows), out)


def _names(left_out: Counter[str]) -> str:
    return ", ".join(f"{n} ({c})" for n, c in left_out.most_common(8))


class PeopleParams(BaseModel):
    target: Literal["xlsx", "csv", "vcf"] = Field(
        "xlsx",
        title="Convert to",
        description="vcf = one file for iPhone, Android, Outlook and Google Contacts.",
        json_schema_extra={"not_from": {kind: ["xlsx", "csv"] for kind in _TABLES}},
    )
    headings: Literal["vi", "en"] = Field(
        "vi", title="Language of the column names", json_schema_extra=_ONLY_TABLES
    )
    leading_zero: bool = Field(
        True,
        title="Put back the 0 that Excel removes from phone numbers",
        description="For Vietnamese numbers with 9 digits, such as 912345678.",
        json_schema_extra={"only_for": [*_TABLES]},
    )


_LOST_ZERO = re.compile(r"[2-9]\d{8}")


@register_operation
class ConvertContacts(BaseOperation):
    id: ClassVar[str] = "contacts.convert"
    title: ClassVar[str] = "Convert contacts (VCF ↔ Excel, CSV)"
    title_vi: ClassVar[str] = "Chuyển danh bạ (VCF ↔ Excel, CSV)"
    group: ClassVar[str] = "contacts"
    input_types: ClassVar[list[str]] = [VCF, *TABLES]
    output_types: ClassVar[list[str]] = [XLSX, "text/csv", VCF]
    params_schema: ClassVar[type[BaseModel]] = PeopleParams
    max_inputs: ClassVar[int | None] = None

    def _load(self, inputs: list[Path], p: PeopleParams) -> tuple[people.Book, int, int]:
        """(contacts of all files, rows without a contact, numbers that got their 0 back)."""
        whole, empty, zeros = people.Book(), 0, 0
        for path in inputs:
            kind = detect(path, path.name).extension
            if kind in _TABLES:
                book, more = people.from_rows(_rows(path, kind))
                empty += more
                for person in book.people if p.leading_zero else []:
                    for phone in person.many.get("phones", []):
                        if _LOST_ZERO.fullmatch(phone["value"]):
                            phone["value"] = "0" + phone["value"]
                            zeros += 1
            else:
                book = people.read_vcard(read_text(path)[0])
            if not book.people:
                raise ValidationFailed(
                    f"No contacts were found in “{path.name}”. A table needs column names such as "
                    "“Full name”, “Phone” and “Email” in its first row."
                    if kind in _TABLES
                    else f"No contacts were found in “{path.name}”."
                )
            whole.people += book.people
            whole.left_out += book.left_out
        return whole, empty, zeros

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = PeopleParams.model_validate(params)
        book, _, _ = self._load(inputs, p)
        stem = inputs[0].stem if len(inputs) == 1 else "contacts"
        out = ctx.output_dir / f"{stem or 'contacts'}.{p.target}"
        if p.target == "vcf":
            out.write_bytes(people.write_vcard(book.people).encode("utf-8"))
        else:
            rows = people.to_rows(book.people, int(p.headings == "vi"))
            _write_table(rows, p.target, out, ("Contacts", "Danh bạ")[p.headings == "vi"])
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        """Read the result again: every name, number and address must be there."""
        p = PeopleParams.model_validate(params)
        book, empty, zeros = self._load(inputs, p)
        again, _, _ = self._load(outputs, p.model_copy(update={"leading_zero": False}))
        report = FidelityReport(details={"contacts": len(book.people)})
        if [_content(x) for x in book.people] != [_content(x) for x in again.people]:
            report.warnings.append("Some values differ from the original.")
        if photos := book.left_out.pop("PHOTO", 0):
            report.warnings.append(f"{photos} photos were left out.")
        if book.left_out:
            report.warnings.append(f"Left out: {_names(book.left_out)}.")
        if empty:
            report.warnings.append(f"{empty} rows without a name or number were left out.")
        report.ok = not report.warnings
        if zeros:
            report.warnings.append(f"{zeros} phone numbers got back the 0 at the start.")
        return report


def _content(person: people.Person) -> tuple[Any, ...]:
    """What has to survive. A name in one piece may be split into its parts by the other format."""
    one = {k: " ".join(v.split()) for k, v in person.single.items()}
    full = one.get("name") or people.full_name(one) or people.fallback(person)
    names = {k: one.pop(k) for k in ("prefix", "last", "middle", "first", "suffix") if k in one}
    one.pop("name", None)
    if list(names.values()) == [full]:
        names = {}
    many = {
        kind: [{k: " ".join(v.split()) for k, v in item.items() if v} for item in items]
        for kind, items in person.many.items()
        if items
    }
    return full, names, one, many


class CalendarParams(BaseModel):
    target: Literal["xlsx", "csv", "ics"] = Field(
        "xlsx",
        title="Convert to",
        description="ics = one file for Google Calendar, Outlook and Apple Calendar.",
        json_schema_extra={
            "not_from": {"ics": ["ics"], **{kind: ["xlsx", "csv"] for kind in _TABLES}}
        },
    )
    zone: str = Field(
        "Asia/Ho_Chi_Minh",
        title="Time zone of the table",
        max_length=60,
        pattern=r"^[A-Za-z0-9_+/-]+$",
        description="For example Asia/Ho_Chi_Minh, Asia/Tokyo or Europe/Paris.",
    )
    headings: Literal["vi", "en"] = Field(
        "vi", title="Language of the column names", json_schema_extra=_ONLY_TABLES
    )


@register_operation
class ConvertCalendar(BaseOperation):
    id: ClassVar[str] = "contacts.calendar"
    title: ClassVar[str] = "Convert a calendar (ICS ↔ Excel, CSV)"
    title_vi: ClassVar[str] = "Chuyển lịch hẹn (ICS ↔ Excel, CSV)"
    group: ClassVar[str] = "contacts"
    input_types: ClassVar[list[str]] = [ICS, *TABLES]
    output_types: ClassVar[list[str]] = [XLSX, "text/csv", ICS]
    params_schema: ClassVar[type[BaseModel]] = CalendarParams
    per_file: ClassVar[bool] = True

    @staticmethod
    def _load(path: Path) -> tuple[events.Calendar, list[int]]:
        kind = detect(path, path.name).extension
        if kind in _TABLES:
            found, unusable = events.from_rows(_rows(path, kind))
        else:
            found, unusable = events.read_ics(read_text(path)[0]), []
        if not found.events:
            raise ValidationFailed(
                f"No events were found in “{path.name}”. A table needs the columns “Title” and "
                "“Start” in its first row, with dates such as 2026-01-15 09:30 or 15/01/2026 9:30."
                if kind in _TABLES
                else f"No events were found in “{path.name}”."
            )
        return found, unusable

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = CalendarParams.model_validate(params)
        zone = events.zone_named(p.zone)
        found, _ = self._load(inputs[0])
        out = ctx.output_dir / f"{inputs[0].stem or 'calendar'}.{p.target}"
        if p.target == "ics":
            out.write_bytes(events.write_ics(found.events, zone).encode("utf-8"))
        else:
            rows = events.to_rows(found.events, zone, int(p.headings == "vi"), p.target == "xlsx")
            _write_table(rows, p.target, out, ("Calendar", "Lịch")[p.headings == "vi"])
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = CalendarParams.model_validate(params)
        zone = events.zone_named(p.zone)
        found, unusable = self._load(inputs[0])
        again, _ = self._load(outputs[0])
        report = FidelityReport(details={"events": len(found.events)})

        def content(event: events.Event) -> tuple[Any, ...]:
            text = {k: " ".join(v.split()) for k, v in event.text.items()}
            return (" ".join(event.title.split()), events.local(event.start, zone),
                    events.local(event.end, zone), event.all_day, text)  # fmt: skip

        if [content(e) for e in found.events] != [content(e) for e in again.events]:
            report.warnings.append("Some values differ from the original.")
        if unusable:
            numbers = ", ".join(map(str, unusable[:10]))
            report.warnings.append(f"Rows without a usable date were left out: {numbers}.")
        if reminders := found.left_out.pop("VALARM", 0):
            report.warnings.append(f"{reminders} reminders were left out.")
        if found.left_out:
            report.warnings.append(f"Left out: {_names(found.left_out)}.")
        if found.unknown_zones:
            names = ", ".join(sorted(found.unknown_zones)[:5])
            report.warnings.append(f"Unknown time zones, the times were kept as written: {names}.")
        report.ok = not report.warnings
        return report
