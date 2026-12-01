"""valid_until for entries whose answer gives the dates of one term or notice (신청기간, 일정, 공지 날짜).

An answer is term-bound when it names a calendar day (2026. 11. 27 / 2026년 11월 2일 / 11월 9일 / 11.17.(화))
in the year before the build or later. A day without a year takes the last year written before it in the answer;
an answer that names no year at all states a standing rule ("매년 3월 2일") and is not term-bound. Ignored: days
more than a year before the build (history: an old route change) and a regulation's revision day ("2026.10.28.
개정"). A day the answer gives as a reference point ("2026.10.26.부터", "(2026-11-04 게시)", "2026-11-07 조회
기준", a notice's date in parentheses) dates the answer only to its semester.

valid_until is the latest schedule day (기간, 마감, 일정) the answer names, else the end of the semester of its
latest reference day (1학기: 8월 31일, 2학기: 다음 해 2월 말). knowledge.guide() marks an entry past it as stale.

    python term_dates.py            # set valid_until in faq.json and print the count
    python term_dates.py --check    # list the term-bound entries and their dates, change nothing
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date, timedelta

# 2026. 11. 27 / 2026.9.14 / 2026-11-02 / 2026년 11월 2일
FULL = re.compile(r"(20\d\d)\s*(?:[.\-]\s*|년\s*)(\d{1,2})\s*(?:[.\-]\s*|월\s*)(\d{1,2})(?!\d)")
# 11월 9일 / 9월 7일~8일 / 4월 28~30일 (the last day of a range) / 11.17.(화) / 11.2.~ (a day of the year last
# written before it)
DAY = re.compile(r"(?<![\d.])(\d{1,2})월\s*(\d{1,2})(?=\s*(?:일|~\s*\d{1,2}일))(?:일(?:\s*\([^)]*\))?)?"
                 r"(?:\s*~\s*(\d{1,2})일)?|(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.\s?(?=[(~\s])")
YEAR = re.compile(r"(20\d\d)(?=\s*(?:학년도|년|\.|-))")
_WEEKDAY_TIME = r"^\.?\s*(?:\([월화수목금토일]\))?\s*(?:\d{1,2}:\d{2})?\s*"
REVISION = re.compile(_WEEKDAY_TIME + r"(개정|시행|제정)")
REFERENCE_AFTER = re.compile(_WEEKDAY_TIME + r"(기준|부터|이후|게시|조회|공지|\)|에\s*')")
REFERENCE_RANGE = re.compile(r"^\.?\s*(?:\([월화수목금토일]\))?\s*~[^.)]{0,16}?(기준|조회|게시)")
REFERENCE_BEFORE = re.compile(r"(확인일|공지|게시)\s*\($")
HISTORY_DAYS = 365


def _day(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def term_days(text: str, built: date) -> tuple[list[date], list[date]]:
    """(schedule days, reference days) a text names, history and revision days left out."""
    found: list[tuple[date, int, int]] = []
    spans = []
    for m in FULL.finditer(text):
        spans.append(m.span())
        if day := _day(int(m[1]), int(m[2]), int(m[3])):
            found.append((day, *m.span()))
    years = [(m.start(), int(m[1])) for m in YEAR.finditer(text)]
    if years:
        for m in DAY.finditer(text):
            if any(a <= m.start() < b for a, b in spans):
                continue
            before = [y for pos, y in years if pos < m.start()]
            year = before[-1] if before else years[0][1]
            month, dd = (m[1], m[3] or m[2]) if m[1] else (m[4], m[5])
            if day := _day(year, int(month), int(dd)):
                found.append((day, *m.span()))
    floor = built - timedelta(days=HISTORY_DAYS)
    schedule, reference = [], []
    for day, start, end in found:
        after, before = text[end:end + 30], text[max(0, start - 6):start]
        if day < floor or REVISION.match(after):
            continue
        if REFERENCE_AFTER.match(after) or REFERENCE_RANGE.match(after) or REFERENCE_BEFORE.search(before):
            reference.append(day)
        else:
            schedule.append(day)
    return schedule, reference


def semester_end(day: date) -> date:
    """The last day of the semester a day falls in (1학기 3~8월, 2학기 9월~다음 해 2월)."""
    if 3 <= day.month <= 8:
        return date(day.year, 8, 31)
    return date(day.year + (day.month >= 9), 3, 1) - timedelta(days=1)


def valid_until(entry: dict, built: date) -> str | None:
    """YYYY-MM-DD until which the entry's answer is current, or None for a standing rule."""
    schedule, reference = term_days(entry.get("answer") or "", built)
    if schedule:
        return max(schedule).isoformat()
    return semester_end(max(reference)).isoformat() if reference else None


def apply(entries: list[dict], built: date) -> int:
    """Sets (or clears) valid_until on every entry; returns how many have one."""
    n = 0
    for e in entries:
        if until := valid_until(e, built):
            e["valid_until"] = until
            n += 1
        else:
            e.pop("valid_until", None)
    return n


def main() -> None:
    from kbcommon import KNOWLEDGE, dump_json

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    path = KNOWLEDGE / "faq.json"
    faq = json.loads(path.read_text(encoding="utf-8"))
    built = date.fromisoformat(faq["version"]["built_at"])
    if args.check:
        for e in faq["entries"]:
            if until := valid_until(e, built):
                print(e["id"], until)
        return
    n = apply(faq["entries"], built)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")  # atomic: readers never see half a file
    dump_json(tmp, faq)
    os.replace(tmp, path)
    print(n, "entries with valid_until")


if __name__ == "__main__":
    main()
