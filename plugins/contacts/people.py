"""Contacts: vCard files (2.1, 3.0, 4.0) and tables with one person per row."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from plugins.contacts import lines
from plugins.contacts.lines import Line

# Fields that a person has once, with the headings of our own tables.
SINGLE = {
    "name": ("Full name", "Họ và tên"),
    "prefix": ("Title before the name", "Danh xưng"),
    "last": ("Last name", "Họ"),
    "middle": ("Middle name", "Tên đệm"),
    "first": ("First name", "Tên"),
    "suffix": ("Name suffix", "Hậu tố tên"),
    "nickname": ("Nickname", "Biệt danh"),
    "company": ("Company", "Công ty"),
    "department": ("Department", "Phòng ban"),
    "job": ("Job title", "Chức vụ"),
    "birthday": ("Birthday", "Ngày sinh"),
    "groups": ("Groups", "Nhóm"),
    "note": ("Note", "Ghi chú"),
}  # fmt: skip
# Fields that can come several times: heading of the value, headings of its other parts.
MANY = {
    "phones": (("Phone {}", "Điện thoại {}"), {"type": ("Phone {} type", "Loại điện thoại {}")}),
    "emails": (("Email {}", "Email {}"), {"type": ("Email {} type", "Loại email {}")}),
    "addresses": (
        ("Address {}", "Địa chỉ {}"),
        {
            "city": ("City {}", "Quận/huyện, thành phố {}"),
            "region": ("Province {}", "Tỉnh {}"),
            "code": ("Postal code {}", "Mã bưu chính {}"),
            "country": ("Country {}", "Quốc gia {}"),
            "type": ("Address {} type", "Loại địa chỉ {}"),
        },
    ),
    "links": (("Website {}", "Trang web {}"), {}),
}  # fmt: skip
TYPES = {
    "mobile": ("Mobile", "Di động"), "home": ("Home", "Nhà riêng"), "work": ("Work", "Cơ quan"),
    "fax": ("Fax", "Fax"), "home fax": ("Home fax", "Fax nhà riêng"),
    "work fax": ("Work fax", "Fax cơ quan"), "pager": ("Pager", "Máy nhắn tin"),
    "other": ("Other", "Khác"),
}  # fmt: skip


@dataclass
class Person:
    single: dict[str, str] = field(default_factory=dict)
    many: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.single or self.many)

    def add(self, kind: str, value: str, **more: str) -> None:
        parts = {k: v.strip() for k, v in more.items() if v.strip()}
        if value.strip() or parts.keys() - {"type"}:
            self.many.setdefault(kind, []).append({"value": value.strip(), **parts})


@dataclass
class Book:
    people: list[Person] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)


# --- vCard ------------------------------------------------------------------------------------------
_IGNORED = {"BEGIN", "END", "VERSION", "PRODID", "REV", "UID", "SOURCE", "KIND", "CLASS", "MAILER",
            "SORT-STRING", "X-ABLABEL", "X-ABADR", "CLIENTPIDMAP", "TZ", "GEO"}  # fmt: skip


def read_vcard(text: str) -> Book:
    book = Book()
    card: list[Line] = []
    depth = 0
    for line in lines.parse(text):
        mark = (line.name, line.value.strip().upper())
        if mark == ("BEGIN", "VCARD"):
            depth += 1
            card = [] if depth == 1 else card
        elif mark == ("END", "VCARD") and depth:
            depth -= 1
            if depth == 0 and (person := _person(card, book.left_out)):
                book.people.append(person)
        elif depth == 1:  # a card inside a card (AGENT) is somebody's assistant
            card.append(line)
    return book


def _person(card: list[Line], left_out: Counter[str]) -> Person:
    person = Person()
    one = person.single
    labels = {x.group: lines.plain(x.value) for x in card if x.name == "X-ABLABEL" and x.group}
    for line in card:
        value = lines.plain(line.value).strip()
        if not value or line.name in _IGNORED:
            continue
        kind = _type(line, labels.get(line.group, ""))
        if line.name == "FN":
            one.setdefault("name", value)
        elif line.name == "N":
            names = [lines.plain(p).strip() for p in lines.split(line.value, ";")]
            for key, name in zip(("last", "first", "middle", "prefix", "suffix"), names):  # noqa: B905
                if name:
                    one[key] = name
        elif line.name == "ORG":
            company, *rest = [lines.plain(p).strip() for p in lines.split(line.value, ";")]
            one.setdefault("company", company)
            if any(rest):
                one.setdefault("department", ", ".join(r for r in rest if r))
        elif line.name in ("TITLE", "ROLE"):
            one.setdefault("job", value)
        elif line.name == "BDAY":
            one["birthday"] = _date(value)
        elif line.name in ("NICKNAME", "CATEGORIES", "NOTE"):
            key = {"NICKNAME": "nickname", "CATEGORIES": "groups", "NOTE": "note"}[line.name]
            if line.name != "NOTE":
                value = ", ".join(lines.plain(p).strip() for p in lines.split(line.value, ","))
            one[key] = f"{one[key]}\n{value}" if one.get(key) else value
        elif line.name == "TEL":
            person.add("phones", re.sub(r"^tel:", "", value, flags=re.I), type=kind)
        elif line.name == "EMAIL":
            person.add("emails", value, type=kind)
        elif line.name == "URL":
            person.add("links", value)
        elif line.name == "ADR":
            box, extra, street, city, region, code, country = (
                [lines.plain(p).strip() for p in lines.split(line.value, ";")] + [""] * 7
            )[:7]
            where = ", ".join(p for p in (box, extra, street) if p)
            person.add("addresses", where, city=city, region=region, code=code, country=country,
                       type=kind)  # fmt: skip
        else:
            left_out["PHOTO" if line.name == "PHOTO" else line.name] += 1
    if not one.get("name"):
        whole = full_name(one) or one.get("company", "")
        if whole:
            one["name"] = whole
    return person


# Family names that nearly all Vietnamese have, without accents.
_FAMILIES = re.compile(
    r"("
    r"nguyen|tran|le|pham|hoang|huynh|phan|vu|vo|dang|bui|do|ho|ngo|duong|ly|dao|doan|vuong|"
    r"trinh|truong|dinh|lam|mai|to|ha|cao|luong|luu|ta|thai|chau|quach|phung|kieu|la|khuc|"
    r"tong|nghiem|bach|lu|kim|trieu|giang|ton|lai|van|dam|dong|nong|mac|thach"
    r")\b"
)


def full_name(one: dict[str, str]) -> str:
    """The parts of a name in their order: Nguyễn Văn Ấn, but John Smith."""
    order = ["prefix", "first", "middle", "last", "suffix"]
    last = one.get("last", "")
    east_asian = re.search(r"[\u3040-\u9fff\uac00-\ud7a3]", last)
    if east_asian or _FAMILIES.match(fingerprint(last)):
        order = ["prefix", "last", "middle", "first", "suffix"]
    return " ".join(one[k] for k in order if one.get(k))


def _type(line: Line, label: str) -> str:
    """One of TYPES, or the label the person gave it."""
    if label:
        apple = re.fullmatch(r"_\$!<(.+)>!\$_", label)
        return _known_type(apple[1] if apple else label)
    types = line.types()
    fax = "fax" in types
    for name, words in (("mobile", {"cell", "iphone", "mobile"}), ("pager", {"pager"}),
                        ("work", {"work"}), ("home", {"home"})):  # fmt: skip
        if types & words:
            return f"{name} fax" if fax and name in ("work", "home") else name
    return "fax" if fax else ""


def _known_type(text: str) -> str:
    wanted = fingerprint(text)
    for key, headings in TYPES.items():
        if wanted in {fingerprint(key), *map(fingerprint, headings)}:
            return key
    return {"cell": "mobile", "iphone": "mobile", "main": "", "homepage": ""}.get(wanted, text)


def _date(value: str) -> str:
    """19900115 and 1990-01-15T00:00:00Z as 1990-01-15; other forms stay as they are."""
    found = re.match(r"(\d{4})-?(\d\d)-?(\d\d)(?:T.*)?$", value)
    if found:
        return "-".join(found.groups())
    if found := re.match(r"--(\d\d)-?(\d\d)$", value):  # no year
        return f"--{found[1]}-{found[2]}"
    return value


def write_vcard(people: Iterable[Person]) -> str:
    """Version 3.0, which iPhone, Android, Outlook and Google all read."""
    out: list[str] = []
    for person in people:
        one = person.single
        names = [one.get(k, "") for k in ("last", "first", "middle", "prefix", "suffix")]
        full = one.get("name") or full_name(one) or fallback(person)
        if not any(names):
            names[1] = full  # nothing says which part is the family name, so it is not guessed
        rows = [
            "BEGIN:VCARD", "VERSION:3.0",
            "N:" + ";".join(lines.escaped(n) for n in names),
            "FN:" + lines.escaped(full),
        ]  # fmt: skip
        if one.get("company") or one.get("department"):
            parts = [one.get("company", ""), one.get("department", "")]
            rows.append("ORG:" + ";".join(lines.escaped(p) for p in parts if p or p is parts[0]))
        for key, name in (("nickname", "NICKNAME"), ("job", "TITLE"), ("note", "NOTE")):
            if one.get(key):
                rows.append(f"{name}:{lines.escaped(one[key])}")
        if one.get("birthday"):
            rows.append(f"BDAY:{lines.escaped(one['birthday'])}")
        if one.get("groups"):
            groups = [g.strip() for g in one["groups"].split(",") if g.strip()]
            rows.append("CATEGORIES:" + ",".join(lines.escaped(g) for g in groups))
        number = 0
        for kind, name in (("phones", "TEL"), ("emails", "EMAIL"), ("addresses", "ADR"),
                           ("links", "URL")):  # fmt: skip
            for item in person.many.get(kind, []):
                value = lines.escaped(item["value"])
                if kind == "addresses":
                    rest = [item.get(k, "") for k in ("city", "region", "code", "country")]
                    value = ";".join(["", "", value, *(lines.escaped(r) for r in rest)])
                use = item.get("type", "")
                if use in TYPES or not use:
                    rows.append(f"{name}{_TYPE_PARAMS.get(use, '')}:{value}")
                else:  # an own label, the way iPhones write it
                    number += 1
                    rows += [f"item{number}.{name}:{value}",
                             f"item{number}.X-ABLabel:{lines.escaped(use)}"]  # fmt: skip
        out += [*rows, "END:VCARD"]
    return "".join(lines.fold(row) for row in out)


_TYPE_PARAMS = {
    "mobile": ";TYPE=CELL", "home": ";TYPE=HOME", "work": ";TYPE=WORK", "fax": ";TYPE=FAX",
    "home fax": ";TYPE=HOME,FAX", "work fax": ";TYPE=WORK,FAX", "pager": ";TYPE=PAGER",
}  # fmt: skip


def fallback(person: Person) -> str:
    for kind in ("phones", "emails"):
        if person.many.get(kind):
            return person.many[kind][0]["value"]
    return person.single.get("company") or person.single.get("nickname") or "?"


# --- tables -----------------------------------------------------------------------------------------
def to_rows(people: list[Person], language: int) -> list[dict[str, str]]:
    """One row per person; only columns that somebody needs. `language`: 0 English, 1 Vietnamese."""
    used: list[tuple[str, str, int]] = [
        (key, "", 0) for key in SINGLE if any(p.single.get(key) for p in people)
    ]
    for kind, (_, parts) in MANY.items():
        for i in range(max((len(p.many.get(kind, [])) for p in people), default=0)):
            for part in ("value", *parts):
                if any(_part(p, kind, i, part) for p in people):
                    used.append((kind, part, i))
    order = ["name", "phones", "emails", *SINGLE, *MANY]
    used.sort(key=lambda u: order.index(u[0]))  # what people look for first
    heads = {u: _heading(u, language) for u in used}
    return [{heads[u]: _value(p, u, language) for u in used} for p in people]


def _heading(use: tuple[str, str, int], language: int) -> str:
    key, part, number = use
    if not part:
        return SINGLE[key][language]
    own, parts = MANY[key]
    return (own if part == "value" else parts[part])[language].format(number + 1)


def _part(person: Person, kind: str, number: int, part: str) -> str:
    items = person.many.get(kind, [])
    return items[number].get(part, "") if number < len(items) else ""


def _value(person: Person, use: tuple[str, str, int], language: int) -> str:
    key, part, number = use
    if not part:
        return person.single.get(key, "")
    value = _part(person, key, number, part)
    return TYPES[value][language] if part == "type" and value in TYPES else value


def fingerprint(text: str) -> str:
    """Headings compare without accents, capitals and punctuation."""
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return re.sub(r"[^a-z0-9]+", " ", text.encode("ascii", "ignore").decode()).strip()


# Other names for the columns: Google Contacts, Outlook, and what people write by hand.
_ALIASES = {
    "name": "name|ho ten|ten day du|ten lien he|lien he|contact|contact name|display name|file as",
    "first": "given name", "last": "family name|surname",
    "middle": "additional name|ho dem|chu lot",
    "prefix": "name prefix|title before name", "company": "organization|organization name|"
    "organization 1 name|org|cong ty co quan|don vi|co quan|to chuc|business",
    "department": "organization department|organization 1 department|phong|bo phan",
    "job": "title|organization title|organization 1 title|chuc danh|position|vi tri|job",
    "birthday": "birth date|date of birth|dob|sinh nhat|ngay thang nam sinh",
    "groups": "labels|group membership|categories|group|nhom lien he",
    "note": "notes|remarks|comment|luu y|mo ta", "nickname": "nick name|ten goi khac",
    "suffix": "suffix",
}  # fmt: skip
_PHONE = "phone|phone number|tel|telephone|so dien thoai|dien thoai|sdt|dt|so dt|so|number|hotline"
_OUTLOOK = {
    "mobile phone": "mobile", "mobile": "mobile", "cell phone": "mobile", "di dong": "mobile",
    "dtdd": "mobile", "dien thoai di dong": "mobile", "so di dong": "mobile", "zalo": "Zalo",
    "home phone": "home", "home phone 2": "home", "dien thoai nha": "home",
    "dien thoai nha rieng": "home", "business phone": "work", "business phone 2": "work",
    "work phone": "work", "company main phone": "work", "dien thoai co quan": "work",
    "dien thoai ban": "work", "business fax": "work fax", "home fax": "home fax",
    "other phone": "other", "primary phone": "", "pager": "pager", "fax": "fax", "so fax": "fax",
}  # fmt: skip
_ADDRESS = {"street": "value", "value": "value", "city": "city", "state": "region",
            "region": "region", "province": "region", "postal code": "code", "zip": "code",
            "country": "country", "country region": "country", "formatted": "", "po box": "",
            "extended address": ""}  # fmt: skip


def _column(heading: str) -> tuple[str, str, str, str] | None:
    """(field, part, number, type) that a heading stands for."""
    name = fingerprint(re.sub(r" \(\d+\)$", "", heading))
    for key, own in SINGLE.items():
        if name in {*map(fingerprint, own), *_ALIASES.get(key, "").split("|")} - {""}:
            return key, "", "", ""
    if name in _OUTLOOK:
        return "phones", "value", name, _OUTLOOK[name]
    number = (re.findall(r"\d+", name) or ["1"])[0]
    bare = " ".join(re.sub(r"\d+", " ", name).split())
    for kind, (own, parts) in MANY.items():
        for part, headings in {"value": own, **parts}.items():
            if bare in {fingerprint(h.format("")) for h in headings}:
                return kind, part, number, ""
    if bare in _PHONE.split("|") or bare == "phone value":
        return "phones", "value", number, ""
    if bare in ("e mail", "mail", "e mail address", "email address", "e mail value", "dia chi email",
                "thu dien tu", "hop thu"):  # fmt: skip
        return "emails", "value", number, ""
    if bare in ("website", "web page", "website value", "url", "web", "link", "facebook"):
        return "links", "value", number, ""
    if bare in ("phone label", "phone type"):
        return "phones", "type", number, ""
    if bare in ("e mail label", "e mail type"):
        return "emails", "type", number, ""
    if bare in ("address label", "address type"):
        return "addresses", "type", f"address{number}", ""
    if bare in ("website label", "website type"):
        return "links", "", number, ""  # known, but without a place
    if found := re.fullmatch(r"(address|business|home|other) (.+)", bare):
        part = _ADDRESS.get(found[2], "?")
        if part != "?":
            use = {"business": "work", "home": "home", "other": "other"}.get(found[1], "")
            return "addresses", part, f"{found[1]}{number}", use
    if bare in ("dia chi nha", "dia chi lien he", "noi o", "street", "duong"):
        return "addresses", "value", number, ""
    return None


def from_rows(rows: list[dict[str, Any]]) -> tuple[Book, int]:
    """(contacts, number of rows without a name, number or address of any kind)."""
    book = Book()
    names = list(dict.fromkeys(n for row in rows for n in row))
    known = {n: c for n in names if (c := _column(n))}
    empty = 0
    for row in rows:
        person = Person()
        items: dict[tuple[str, str], dict[str, str]] = {}
        for name, value in row.items():
            text = "" if value is None else str(value).strip()
            if not text:
                continue
            if name not in known:
                book.left_out[name] += 1
                continue
            key, part, number, use = known[name]
            if key in SINGLE:
                text = _birthday(text) if key == "birthday" else text
                if key == "groups":  # Google: "* myContacts ::: Family"
                    parts = [g.strip(" *") for g in re.split(r":::|[;\n]", text)]
                    text = ", ".join(g for g in parts if g and g != "myContacts")
                person.single.setdefault(key, text) if text else None
            elif part:
                item = items.setdefault((key, number), {"value": ""})
                item[part] = _known_type(text) if part == "type" else text
                if use:
                    item.setdefault("type", use)
        for (kind, _), item in items.items():
            more = {k: v for k, v in item.items() if k != "value"}
            values = item["value"].split(" ::: ") if kind != "addresses" else [item["value"]]
            for value in values:  # Google puts several numbers of one kind into one cell
                person.add(kind, value, **more)
        if person:
            book.people.append(person)
        else:
            empty += 1
    return book, empty


def _birthday(text: str) -> str:
    """Days written the Vietnamese way (15/01/1990) as 1990-01-15."""
    if found := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):
        day, month = int(found[1]), int(found[2])
        if 1 <= day <= 31 and 1 <= month <= 12:
            return f"{found[3]}-{month:02}-{day:02}"
    return _date(text)
