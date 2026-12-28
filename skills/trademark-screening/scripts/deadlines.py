#!/usr/bin/env python3
"""Turn known trade mark dates into a deadline list and a calendar file (.ics).

Standard library only, no network. You give dated events you can prove from
an office record; the script adds the periods stated on the official pages
listed in RULES (all read 2026-12-27). It never guesses a date you did not
give, and every entry tells the reader to confirm the date on the office
record, because offices set the binding date, not this script.

  deadlines.py --office uk --event examination_report=2027-01-25 --event published=2027-02-19
  deadlines.py --office us --event notice_of_allowance=2027-09-01 --ics us.ics
  deadlines.py --list            # offices and the event names each accepts
"""
import argparse
import datetime as dt
import os
import re
import sys
import uuid

sys.dont_write_bytecode = True

US = "https://www.uspto.gov/trademarks/basics/trademark-process"
US_KEEP = "https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive"
US_ITU = "https://www.uspto.gov/trademarks/apply/intent-use-itu-applications"
US_BASIS = "https://www.uspto.gov/trademarks/apply/basis"
UK_AFTER = "https://www.gov.uk/how-to-register-a-trade-mark/after-you-apply"
UK_START = "https://www.gov.uk/how-to-register-a-trade-mark/start-your-application"
UK_S46 = "https://www.legislation.gov.uk/ukpga/1994/26/section/46"
EU_FEES = "https://www.euipo.europa.eu/en/trade-marks/before-applying/fees-payments"
EU_OPP = "https://www.euipo.europa.eu/en/trade-marks/after-applying/opposition"
EU_AVAIL = "https://www.euipo.europa.eu/en/trade-marks/before-applying/availability"
EU_REG = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32017R1001"
MADRID = "https://www.wipo.int/en/web/madrid-system/faq"

# office -> event -> list of (months, days, label, source)
RULES = {
    "us": {
        "first_filing_abroad": [(6, 0, "Last day to file in the US claiming priority from the first foreign filing (Section 44(d))", US_BASIS)],
        "office_action": [(3, 0, "Response to office action due (a three-month extension can be requested for a fee; Madrid-based applications have six months and no extension)", US)],
        "published": [(0, 30, "Opposition period ends (30 days from publication; others may ask to extend it)", US)],
        "notice_of_allowance": [
            (6, 0, "Statement of use OR first extension request due (intent-to-use applications)", US),
            (36, 0, "Latest possible date for the statement of use if every extension is requested and granted", US_ITU)],
        "abandoned": [(2, 0, "Petition to revive due", US)],
        "registered": [
            (60, 0, "Window OPENS: declaration of use (Section 8), years 5-6", US_KEEP),
            (72, 0, "Window CLOSES: declaration of use (Section 8). Six-month grace period follows, with an extra fee", US_KEEP),
            (108, 0, "Window OPENS: declaration of use and renewal (Sections 8 and 9), years 9-10", US_KEEP),
            (120, 0, "Window CLOSES: declaration of use and renewal (Sections 8 and 9). Six-month grace period follows, with an extra fee; then every 10 years", US_KEEP)],
    },
    "uk": {
        "first_filing_abroad": [(6, 0, "Six-month priority period from a first filing ends (period as stated by USPTO and EUIPO for Paris Convention filings; confirm with the UK IPO how to claim it)", EU_AVAIL)],
        "right_start_report": [(0, 28, "Right Start: decide whether to continue, challenge or discuss (28 days)", UK_START)],
        "examination_report": [(2, 0, "Objections in the examination report must be resolved (2 months)", UK_AFTER)],
        "published": [(2, 0, "Opposition period ends (2 months in the trade marks journal)", UK_AFTER)],
        "registered": [(60, 0, "Five years since registration: from here the mark can be revoked for non-use (Trade Marks Act 1994 s.46)", UK_S46)],
    },
    "eu": {
        "first_filing_abroad": [(6, 0, "Six-month priority period from a first filing ends", EU_AVAIL)],
        "filed": [(1, 0, "Application fee due (within 1 month of filing; examination starts only after payment)", EU_FEES)],
        "published": [(3, 0, "Opposition period ends (3 months from publication)", EU_OPP)],
        "registered": [(60, 0, "Five years since registration: genuine use in the Union is required from here (Regulation (EU) 2017/1001 Art. 18)", EU_REG)],
    },
    "madrid": {
        "designation_notified": [
            (12, 0, "Designated office's usual time limit to refuse protection ends (12 months)", MADRID),
            (18, 0, "Longer refusal time limit used by some offices ends (18 months, sometimes longer)", MADRID)],
        "international_registration": [(120, 0, "International registration expires unless renewed (valid 10 years; six-month grace period with extra fees)", MADRID)],
    },
}
NOT_COMPUTED = {
    "uk": "Renewal: a UK mark lasts 10 years; read the renewal date on the register record (the source page does not say which date the term runs from).",
    "eu": "Renewal: an EU mark is valid 10 years; read the renewal date on the register record.",
    "us": "The number and timing of statement-of-use extensions, and maintenance for Madrid-based registrations (Section 71), are on the USPTO pages; only the main dates are listed here.",
    "madrid": "Dependency of the international registration on the basic mark was not verified from an official page: ask WIPO or a representative.",
}


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return dt.date(y, m, min(d.day, last))


def esc(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--office", choices=sorted(RULES))
    ap.add_argument("--event", action="append", default=[], metavar="NAME=YYYY-MM-DD")
    ap.add_argument("--mark", default="the mark", help="label used in calendar entries")
    ap.add_argument("--ics", help="write a calendar file here (must not exist unless --force)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for office in sorted(RULES):
            print("%s: %s" % (office, ", ".join(sorted(RULES[office]))))
        return
    if not a.office or not a.event:
        ap.error("--office and at least one --event are required (see --list)")
    rows = []
    for item in a.event:
        m = re.fullmatch(r"([a-z_]+)=(\d{4})-(\d{2})-(\d{2})", item.strip())
        if not m:
            ap.error("event %r is not NAME=YYYY-MM-DD" % item)
        name = m.group(1)
        if name not in RULES[a.office]:
            ap.error("office %s has no event %r; it accepts: %s" % (a.office, name, ", ".join(sorted(RULES[a.office]))))
        try:
            start = dt.date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
        except ValueError:
            ap.error("event %r is not a real date" % item)
        for months, days, label, src in RULES[a.office][name]:
            rows.append((add_months(start, months) + dt.timedelta(days=days), label, src, name, start))
    rows.sort()
    print("Deadlines for %s at office '%s' (rules read 2026-12-27; confirm each date on the office record)" % (a.mark, a.office))
    for due, label, src, name, start in rows:
        print("%s  %s\n            from %s=%s  source: %s" % (due.isoformat(), label, name, start.isoformat(), src))
    print("Not computed: " + NOT_COMPUTED[a.office])
    print("If a date falls on a weekend or holiday the office's own rule applies; do not rely on the last day.")
    if a.ics:
        path = os.path.abspath(a.ics)
        if os.path.exists(path) and not a.force:
            sys.stderr.write("error: %s exists; pass --force to replace it\n" % path)
            sys.exit(2)
        if not path.endswith(".ics") or not os.path.isdir(os.path.dirname(path)):
            sys.stderr.write("error: --ics must be a .ics path in an existing folder\n")
            sys.exit(2)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//trademark-screening//deadlines//EN"]
        for due, label, src, name, start in rows:
            out += ["BEGIN:VEVENT", "UID:%s@trademark-screening" % uuid.uuid4(), "DTSTAMP:" + stamp,
                    "DTSTART;VALUE=DATE:" + due.strftime("%Y%m%d"),
                    "DTEND;VALUE=DATE:" + (due + dt.timedelta(days=1)).strftime("%Y%m%d"),
                    "SUMMARY:" + esc("[%s] %s: %s" % (a.office.upper(), a.mark, label))[:240],
                    "DESCRIPTION:" + esc("Computed from %s=%s. Rule read 2026-12-27 at %s . Confirm the date on the "
                                         "office record before relying on it." % (name, start.isoformat(), src)),
                    "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Trade mark deadline in 30 days",
                    "TRIGGER:-P30D", "END:VALARM", "END:VEVENT"]
        out.append("END:VCALENDAR")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("\r\n".join(out) + "\r\n")
        print("wrote %s (%d entries)" % (path, len(rows)))


if __name__ == "__main__":
    main()
