"""Contacts and calendars. The samples are written the way phones and mail programs write them."""

from __future__ import annotations

import base64
import csv
import io
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from core.detect import detect
from core.errors import ValidationFailed
from plugins.contacts import events, lines, people
from tests.test_pdf_ops import run

PHOTO = base64.b64encode(bytes(range(256)) * 2).decode()
IPHONE = (
    "BEGIN:VCARD\r\nVERSION:3.0\r\nPRODID:-//Apple Inc.//iPhone OS 17.0//EN\r\n"
    "N:Nguyễn;Ấn;Văn;;\r\nFN:Nguyễn Văn Ấn\r\nORG:Công ty TNHH Đại Phát\\, chi nhánh 2;Kế toán\r\n"
    "TITLE:Kế toán trưởng\r\nitem1.EMAIL;type=INTERNET;type=pref:an@example.com\r\n"
    "item1.X-ABLabel:Email riêng\r\nTEL;type=CELL;type=VOICE;type=pref:0901 234 567\r\n"
    "TEL;type=WORK;type=FAX:+84 28 3822 0000\r\n"
    "item2.ADR;type=HOME:;;12 Lê Lợi\\nPhường Bến Nghé;Quận 1;TP. Hồ Chí Minh;700000;Việt Nam\r\n"
    "item2.X-ABADR:vn\r\nitem3.URL:https://example.com/a?b=1\\,2\r\nitem3.X-ABLabel:_$!<HomePage>!$_\r\n"
    "BDAY:1990-01-15\r\nNOTE:Dòng một\\nDòng hai\\; hết\r\nCATEGORIES:Gia đình,Khách hàng\r\n"
    f"PHOTO;ENCODING=b;TYPE=JPEG:{PHOTO[:60]}\r\n {PHOTO[60:]}\r\nEND:VCARD\r\n"
)
# Version 2.1 from an old Android or Nokia phone: quoted-printable, cut in the middle of a letter.
OLD_PHONE = (
    "BEGIN:VCARD\r\nVERSION:2.1\r\n"
    "N;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=54=72=E1=BA=A7=6E;=42=C3=AC=6E=68;;;\r\n"
    "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=54=72=E1=BA=\r\n=A7=6E=20=42=C3=AC=6E=68\r\n"
    "TEL;CELL;PREF:0912345678\r\nTEL;HOME:02838220000\r\nEND:VCARD\r\n"
)
VERSION_4 = (
    "BEGIN:VCARD\nVERSION:4.0\nFN:Lê Thị Đào\nN:Lê;Đào;Thị;Bà;\n"
    'TEL;VALUE=uri;TYPE="cell,voice":tel:+84-90-111-2222\nBDAY:19851224\nEND:VCARD\n'
)


def _csv(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text("utf-8-sig"))))


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def test_contacts_of_three_phones_become_one_table(tmp_path: Path) -> None:
    files = []
    for name, text in (("iphone.vcf", IPHONE), ("nokia.vcf", OLD_PHONE), ("v4.vcf", VERSION_4)):
        (tmp_path / name).write_bytes(text.encode("utf-8"))
        files.append(tmp_path / name)
        assert detect(files[-1]).mime == "text/vcard"
    (out,), report = run("contacts.convert", files, {"target": "csv"}, tmp_path)
    an, binh, dao = _csv(out)
    assert an["Họ và tên"] == "Nguyễn Văn Ấn"
    assert (an["Họ"], an["Tên đệm"], an["Tên"]) == ("Nguyễn", "Văn", "Ấn")
    assert (an["Điện thoại 1"], an["Loại điện thoại 1"]) == ("0901 234 567", "Di động")
    assert (an["Điện thoại 2"], an["Loại điện thoại 2"]) == ("+84 28 3822 0000", "Fax cơ quan")
    assert (an["Email 1"], an["Loại email 1"]) == ("an@example.com", "Email riêng")
    assert an["Công ty"] == "Công ty TNHH Đại Phát, chi nhánh 2" and an["Phòng ban"] == "Kế toán"
    assert an["Địa chỉ 1"] == "12 Lê Lợi\nPhường Bến Nghé" and an["Quốc gia 1"] == "Việt Nam"
    assert an["Trang web 1"] == "https://example.com/a?b=1,2"
    assert an["Ghi chú"] == "Dòng một\nDòng hai; hết" and an["Nhóm"] == "Gia đình, Khách hàng"
    assert binh["Họ và tên"] == "Trần Bình" and binh["Điện thoại 2"] == "02838220000"
    assert dao["Điện thoại 1"] == "+84-90-111-2222" and dao["Ngày sinh"] == "1985-12-24"
    assert report.warnings == ["1 photos were left out."]
    assert report.details["contacts"] == 3


@pytest.mark.parametrize("target", ["xlsx", "csv"])
@pytest.mark.parametrize("headings", ["vi", "en"])
def test_contacts_survive_the_way_through_a_table(
    tmp_path: Path, target: str, headings: str
) -> None:
    src = tmp_path / "danh bạ.vcf"
    src.write_bytes((IPHONE.replace("PHOTO;", "X-NONE;") + VERSION_4).encode("utf-8"))
    params = {"target": target, "headings": headings}
    (table,), _ = run("contacts.convert", [src], params, tmp_path / "a")
    (back,), report = run("contacts.convert", [table], {"target": "vcf"}, tmp_path / "b")
    assert report.warnings == []
    first, second = (people.read_vcard(p.read_text("utf-8")).people for p in (src, back))
    assert first == second
    raw = back.read_bytes()
    assert all(len(row) <= 75 for row in raw.split(b"\r\n"))
    raw.decode("utf-8")
    assert "item1.X-ABLabel:Email riêng" in raw.decode("utf-8")


def test_excel_keeps_phone_numbers_as_text(tmp_path: Path) -> None:
    src = tmp_path / "a.vcf"
    src.write_bytes(OLD_PHONE.encode("utf-8"))
    (out,), _ = run("contacts.convert", [src], {"target": "xlsx"}, tmp_path)
    sheet = openpyxl.load_workbook(out).active
    cells = [[c.value for c in row] for row in sheet.iter_rows()]
    assert sheet.title == "Danh bạ" and cells[0][:2] == ["Họ và tên", "Điện thoại 1"]
    assert cells[1][:2] == ["Trần Bình", "0912345678"]


def test_a_list_from_excel_becomes_contacts(tmp_path: Path) -> None:
    """Headings as people write them, numbers that Excel has turned into numbers."""
    book = openpyxl.Workbook()
    for row in (
        ["STT", "HỌ TÊN", "SĐT", "Di động", "E-mail", "Đơn vị", "Ngày sinh", "Địa chỉ"],
        [1, "Phạm Thị Hoa", 912345678, None, "hoa@example.com", "Phòng A", "5/3/1992", "1 Lê Lợi"],
        [2, "Võ Minh", "028 3822 0000", 84901112222, None, None, None, None],
        [3, None, None, None, None, None, None, None],
    ):
        book.active.append(row)
    src = tmp_path / "danh sách.xlsx"
    book.save(src)
    (out,), report = run("contacts.convert", [src], {"target": "vcf"}, tmp_path)
    hoa, minh = people.read_vcard(out.read_text("utf-8")).people
    assert hoa.single["name"] == "Phạm Thị Hoa" and hoa.single["birthday"] == "1992-03-05"
    assert hoa.many["phones"] == [{"value": "0912345678"}]
    assert hoa.many["addresses"][0]["value"] == "1 Lê Lợi" and hoa.single["company"] == "Phòng A"
    assert [p["value"] for p in minh.many["phones"]] == ["028 3822 0000", "84901112222"]
    assert minh.many["phones"][1]["type"] == "mobile"
    assert report.warnings == [
        "Left out: STT (3).",
        "1 rows without a name or number were left out.",
        "1 phone numbers got back the 0 at the start.",
    ]
    params = {"target": "vcf", "leading_zero": False}
    (out,), _ = run("contacts.convert", [src], params, tmp_path / "2")
    assert "TEL:912345678" in out.read_text("utf-8")


def test_exports_of_google_and_outlook_are_understood(tmp_path: Path) -> None:
    google = _write_csv(tmp_path / "google.csv", [
        ["First Name", "Middle Name", "Last Name", "Organization Name", "Labels", "E-mail 1 - Label",
         "E-mail 1 - Value", "Phone 1 - Label", "Phone 1 - Value", "Address 1 - Label",
         "Address 1 - Street", "Address 1 - City", "Address 1 - Country"],
        ["Ấn", "Văn", "Nguyễn", "Đại Phát", "* myContacts ::: Bạn bè", "Work", "a@example.com",
         "Mobile", "0901 ::: 0902", "Home", "12 Lê Lợi", "Huế", "VN"],
    ])  # fmt: skip
    outlook = _write_csv(tmp_path / "outlook.csv", [
        ["Title", "First Name", "Last Name", "Company", "Job Title", "Business Street",
         "Business City", "Home Phone", "Mobile Phone", "E-mail Address", "E-mail 2 Address"],
        ["", "Bình", "Trần", "Hãng B", "Giám đốc", "5 Hai Bà Trưng", "Hà Nội", "024", "0903",
         "b@example.com", "b2@example.com"],
    ])  # fmt: skip
    (out,), report = run("contacts.convert", [google, outlook], {"target": "vcf"}, tmp_path)
    an, binh = people.read_vcard(out.read_text("utf-8")).people
    assert report.warnings == []
    assert an.single["first"] == "Ấn" and an.single["groups"] == "Bạn bè"
    assert an.many["phones"] == [
        {"value": "0901", "type": "mobile"},
        {"value": "0902", "type": "mobile"},
    ]
    assert an.many["emails"] == [{"value": "a@example.com", "type": "work"}]
    assert an.many["addresses"] == [
        {"value": "12 Lê Lợi", "city": "Huế", "country": "VN", "type": "home"}
    ]
    assert binh.single["job"] == "Giám đốc"
    assert binh.many["phones"] == [
        {"value": "024", "type": "home"},
        {"value": "0903", "type": "mobile"},
    ]
    assert [e["value"] for e in binh.many["emails"]] == ["b@example.com", "b2@example.com"]
    assert binh.many["addresses"] == [{"value": "5 Hai Bà Trưng", "city": "Hà Nội", "type": "work"}]


def test_names_are_put_together_in_their_own_order() -> None:
    assert people.full_name({"first": "Ấn", "middle": "Văn", "last": "Nguyễn"}) == "Nguyễn Văn Ấn"
    assert people.full_name({"first": "John", "last": "Smith", "prefix": "Dr."}) == "Dr. John Smith"
    assert people.full_name({"first": "太郎", "last": "山田"}) == "山田 太郎"


def test_a_table_without_contacts_says_what_is_needed(tmp_path: Path) -> None:
    src = _write_csv(tmp_path / "a.csv", [["x", "y"], ["1", "2"]])
    with pytest.raises(ValidationFailed, match="Full name"):
        run("contacts.convert", [src], {"target": "vcf"}, tmp_path)


def test_long_lines_are_never_cut_inside_a_letter() -> None:
    text = "NOTE:" + "Đường Nguyễn Thị Minh Khai 🌸 " * 20
    folded = lines.fold(text)
    assert all(len(row.encode()) <= 75 for row in folded.split("\r\n"))
    assert next(lines.parse(folded)).value == text.removeprefix("NOTE:")
    assert lines.split(r"a\;b;c\\;d", ";") == [r"a\;b", r"c\\", "d"]
    assert lines.plain(lines.escaped("a\\n,;\nb")) == "a\\n,;\nb"


OUTLOOK_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VTIMEZONE
TZID:SE Asia Standard Time
BEGIN:STANDARD
DTSTART:16010101T000000
TZOFFSETFROM:+0700
TZOFFSETTO:+0700
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
UID:1
SUMMARY:Họp giao ban\\, tuần 3
DTSTART;TZID=SE Asia Standard Time:20260115T093000
DTEND;TZID=SE Asia Standard Time:20260115T104500
LOCATION:Phòng 2\\; tầng 5
DESCRIPTION:Mang theo:\\n- báo cáo
ORGANIZER;CN=Nguyễn Văn Ấn:mailto:an@example.com
ATTENDEE;CN="Trần, Bình";ROLE=REQ-PARTICIPANT:mailto:binh@example.com
ATTENDEE:mailto:dao@example.com
RRULE:FREQ=WEEKLY;BYDAY=TH;COUNT=10
BEGIN:VALARM
TRIGGER:-PT15M
DESCRIPTION:Reminder
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:2
SUMMARY:Nghỉ Tết
DTSTART;VALUE=DATE:20260216
DTEND;VALUE=DATE:20260221
END:VEVENT
BEGIN:VEVENT
UID:3
SUMMARY:Gọi Paris
DTSTART;TZID=Europe/Paris:20260701T090000
DURATION:PT1H30M
END:VEVENT
BEGIN:VEVENT
UID:4
SUMMARY:UTC
DTSTART:20260101T200000Z
END:VEVENT
BEGIN:VTODO
SUMMARY:x
END:VTODO
END:VCALENDAR
"""


def test_a_calendar_becomes_a_table_in_vietnamese_time(tmp_path: Path) -> None:
    src = tmp_path / "lịch.ics"
    src.write_text(OUTLOOK_ICS, encoding="utf-8")
    assert detect(src).mime == "text/calendar"
    (out,), report = run("contacts.calendar", [src], {"target": "csv"}, tmp_path)
    meeting, tet, paris, utc = _csv(out)
    assert meeting["Tiêu đề"] == "Họp giao ban, tuần 3"
    assert (meeting["Bắt đầu"], meeting["Kết thúc"]) == ("2026-01-15 09:30", "2026-01-15 10:45")
    assert meeting["Địa điểm"] == "Phòng 2; tầng 5"
    assert meeting["Mô tả"] == "Mang theo:\n- báo cáo"  # not the text of the reminder
    assert meeting["Khách mời"] == "Trần, Bình <binh@example.com>; dao@example.com"
    assert meeting["Lặp lại"] == "FREQ=WEEKLY;BYDAY=TH;COUNT=10"
    assert (tet["Bắt đầu"], tet["Kết thúc"], tet["Cả ngày"]) == ("2026-02-16", "2026-02-20", "có")
    assert (paris["Bắt đầu"], paris["Kết thúc"]) == ("2026-07-01 14:00", "2026-07-01 15:30")
    assert utc["Bắt đầu"] == "2026-01-02 03:00" and utc["Kết thúc"] == ""
    assert report.warnings == ["1 reminders were left out.", "Left out: VTODO (1)."]
    (out,), _ = run(
        "contacts.calendar", [src], {"target": "csv", "zone": "Europe/Paris"}, tmp_path / "p"
    )
    assert _csv(out)[0]["Bắt đầu"] == "2026-01-15 03:30"


def test_a_calendar_survives_the_way_through_excel(tmp_path: Path) -> None:
    src = tmp_path / "a.ics"
    src.write_text(OUTLOOK_ICS, encoding="utf-8")
    (table,), _ = run("contacts.calendar", [src], {"target": "xlsx"}, tmp_path / "a")
    (back,), report = run("contacts.calendar", [table], {"target": "ics"}, tmp_path / "b")
    assert report.warnings == []
    sheet = openpyxl.load_workbook(table).active
    assert sheet["B2"].value == datetime(2026, 1, 15, 9, 30) and sheet["B2"].is_date
    text = back.read_bytes().decode("utf-8")
    assert "DTSTART:20260115T023000Z\r\nDTEND:20260115T034500Z" in text
    assert "DTSTART;VALUE=DATE:20260216\r\nDTEND;VALUE=DATE:20260221" in text  # the day after
    assert 'ATTENDEE;CN="Trần, Bình":mailto:binh@example.com' in text
    assert "RRULE:FREQ=WEEKLY;BYDAY=TH;COUNT=10" in text
    assert [e.title for e in events.read_ics(text).events] == [
        "Họp giao ban, tuần 3", "Nghỉ Tết", "Gọi Paris", "UTC",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("start", "clock", "want"),
    [
        ("15/01/2026 9:30", "", "2026-01-15 09:30"), ("15/01/2026", "14h", "2026-01-15 14:00"),
        ("5-3-2026", "9h05", "2026-03-05 09:05"), ("2026-01-15T09:30:00", "", "2026-01-15 09:30"),
        ("15/01/2026", "2:15 PM", "2026-01-15 14:15"), ("15/01/2026", "12:00 am", "2026-01-15 00:00"),
        ("15/01/2026", "", "2026-01-15"), ("31/02/2026", "", ""), ("hôm nay", "", ""),
        ("2026-01-15", "09:30:00", "2026-01-15 09:30"),
    ],
)  # fmt: skip
def test_dates_as_people_write_them(start: str, clock: str, want: str) -> None:
    zone = events.zone_named("Asia/Ho_Chi_Minh")
    assert events.local(events._when(start, clock), zone) == want


def test_a_table_of_appointments_becomes_a_calendar(tmp_path: Path) -> None:
    src = _write_csv(tmp_path / "lịch.csv", [
        ["Sự kiện", "Ngày", "Giờ bắt đầu", "Giờ kết thúc", "Địa điểm", "Phụ trách", "Thành phần"],
        ["Họp", "15/01/2026", "9h30", "11h", "Phòng 1", "Ấn", "Bình, Đào <dao@example.com>"],
        ["Nghỉ", "16/01/2026", "", "", "", "", "Trần Bình; phòng kế toán"],
        ["Sai", "không rõ", "", "", "", "", ""],
        ["Ngược", "15/01/2026", "11h", "9h", "", "", ""],
    ])  # fmt: skip
    (out,), report = run("contacts.calendar", [src], {"target": "ics"}, tmp_path)
    text = out.read_text("utf-8")
    assert "DTSTART:20260115T023000Z\nDTEND:20260115T040000Z\nSUMMARY:Họp" in text
    assert "DTSTART;VALUE=DATE:20260116\nSUMMARY:Nghỉ" in text
    assert 'ATTENDEE;CN="Bình, Đào":mailto:dao@example.com' in text
    assert "DESCRIPTION:Khách mời: Trần Bình\\; phòng kế toán" in text
    assert report.warnings == [
        "Rows without a usable date were left out: 4, 5.",
        "Left out: Phụ trách (1).",
    ]
    again = run("contacts.calendar", [src], {"target": "ics"}, tmp_path / "2")[0][0]
    assert again.read_text("utf-8") == text  # importing the same table twice makes no copies


@pytest.mark.parametrize(
    ("params", "message"),
    [({"zone": "Asia/Saigon2"}, "time zone"), ({"target": "ics"}, "No events")],
)
def test_wrong_calendars_are_refused(tmp_path: Path, params: dict[str, Any], message: str) -> None:
    src = tmp_path / "a.ics"
    src.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    with pytest.raises(ValidationFailed, match=message):
        run("contacts.calendar", [src], params, tmp_path)
