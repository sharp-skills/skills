#!/usr/bin/env python3
"""Turn known trade mark dates into a deadline list and a calendar file (.ics).

Standard library only, no network. You give dated events you can prove from
an office record; the script adds the periods stated on the official pages
listed in RULES. US, UK and Madrid rules were re-read on 2026-12-28. The EU
pages refused automated access that day, so the EU rows stand as read on
2026-12-27 and say so. It never guesses a date you did not give, and every
entry tells the reader to confirm the date on the office record, because
offices set the binding date, not this script.

A US registration that came through the Madrid system (Section 66(a)) has its
own events: office_action_madrid and registered_madrid. Using the ordinary ones
for it gives wrong dates.

  deadlines.py --office uk --event examination_report=2027-01-25 --event published=2027-02-19
  deadlines.py --office us --event notice_of_allowance=2027-09-01 --ics us.ics
  deadlines.py --office us --event first_filing_abroad=2027-03-01
  deadlines.py --list            # offices and the event names each accepts
"""
import argparse
import datetime as dt
import os
import re
import sys
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safeio  # noqa: E402

READ = "2026-12-28"
EU_READ = "2026-12-27 (not re-read on 2026-12-28: the EUIPO pages refused automated access)"
US = "https://www.uspto.gov/trademarks/basics/trademark-process"
US_OA = "https://www.uspto.gov/trademarks/maintain/responding-office-actions"
US_KEEP = "https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive"
US_MADRID = "https://www.uspto.gov/ip-policy/international-protection/madrid-protocol/inbound-post-registration"
US_ITU = "https://www.uspto.gov/trademarks/apply/intent-use-itu-applications"
US_REVIVE = "https://www.uspto.gov/trademarks/apply/reviving-abandoned-application"
US_BASIS = "https://www.uspto.gov/trademarks/apply/basis"
UK_AFTER = "https://www.gov.uk/how-to-register-a-trade-mark/after-you-apply"
UK_START = "https://www.gov.uk/how-to-register-a-trade-mark/start-your-application"
UK_RENEW = "https://www.gov.uk/renew-your-trade-mark"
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
        "office_action": [(3, 0, "Response to office action due (one three-month extension can be requested for a fee). NOT for a Madrid-based application: use office_action_madrid", US_OA)],
        "office_action_madrid": [(6, 0, "Response to office action due, Madrid-based application (Section 66(a)): six months, no extension", US_OA)],
        "published": [(0, 30, "Opposition period ends (30 days from publication; others may ask to extend it)", US)],
        "notice_of_allowance": [
            (6, 0, "Statement of use OR first extension request due (intent-to-use applications)", US),
            (36, 0, "Latest possible date for the statement of use if all five extensions are requested and granted", US_ITU)],
        "notice_of_abandonment": [(2, 0, "Petition to revive due: two months after the issue date of the Notice of Abandonment", US_REVIVE)],
        "abandoned": [(6, 0, "Outer limit for a petition to revive when the Notice of Abandonment was never received: within two months of learning of the abandonment and no later than this date (six months after the abandonment date in TSDR). If the notice was received, the limit is two months from its issue date: use notice_of_abandonment", US_REVIVE)],
        "registered": [
            (60, 0, "Window OPENS: declaration of use (Section 8), between the fifth and sixth years. NOT for a Madrid-based registration: use registered_madrid", US_KEEP),
            (72, 0, "Window CLOSES: declaration of use (Section 8). Six-month grace period follows, with an extra fee", US_KEEP),
            (108, 0, "Window OPENS: declaration of use and renewal (Sections 8 and 9), between the ninth and tenth years", US_KEEP),
            (120, 0, "Window CLOSES: declaration of use and renewal (Sections 8 and 9). Six-month grace period follows, with an extra fee; then every 10 years", US_KEEP)],
        "registered_madrid": [
            (60, 0, "Window OPENS: Section 71 declaration (Madrid-based registration), between the fifth and sixth years after the US registration date", US_MADRID),
            (72, 0, "Window CLOSES: Section 71 declaration. Six-month grace period follows, with an extra fee", US_MADRID),
            (108, 0, "Window OPENS: Section 71 declaration, between the ninth and tenth years", US_MADRID),
            (120, 0, "Window CLOSES: Section 71 declaration. Six-month grace period follows; then every 10 years. There is NO Section 9 renewal at the USPTO: the international registration is renewed at WIPO, on its own date (run --office madrid --event international_registration=...)", US_MADRID)],
    },
    "uk": {
        "first_filing_abroad": [(6, 0, "Six-month priority period from a first filing ends (period as stated by the USPTO for foreign-priority filings; no UK page stating it was read: confirm with the UK IPO how to claim it)", US_BASIS)],
        "right_start_report": [(0, 28, "Right Start: decide whether to continue, challenge or discuss (28 days)", UK_START)],
        "examination_report": [(2, 0, "Objections in the examination report must be resolved (2 months)", UK_AFTER)],
        "published": [(2, 0, "Opposition period ends (2 months in the trade marks journal)", UK_AFTER)],
        "registered": [(60, 0, "Five years since registration: from here the mark can be revoked for non-use (Trade Marks Act 1994 s.46)", UK_S46)],
        "expires": [
            (-6, 0, "Renewal window OPENS (6 months before the expiry date on the register)", UK_RENEW),
            (0, 0, "Registration EXPIRES: renew by today without the late fee", UK_RENEW),
            (6, 0, "Late renewal ends (up to 6 months after expiry, with an extra fee). After this only restoration is left", UK_RENEW),
            (12, 0, "Restoration no longer offered (the page offers it for a mark that expired more than 6 months but less than a year ago; form TM13, restoration fee plus the renewal fee)", UK_RENEW)],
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
        "international_registration": [
            (120, 0, "International registration expires unless renewed at WIPO (valid 10 years)", MADRID),
            (126, 0, "Six-month grace period for the renewal ends (extra fee)", MADRID)],
    },
}
NOT_COMPUTED = {
    "uk": "The 10-year term: read the expiry date on the register record and pass it as expires=DATE (the pages read do not say which date the term runs from).",
    "eu": "Renewal: an EU mark is valid 10 years; read the renewal date on the register record. The EU rows above were last read on " + EU_READ + ": open the EUIPO pages yourself before relying on them.",
    "us": "Further ten-year windows after the first (years 19-20, 29-30 ...) and the six-month grace periods are not listed as dates; read them on the USPTO pages.",
    "madrid": "Dependency of the international registration on the basic mark was not verified from an official page: ask WIPO or a representative. A US designation has its own declarations: --office us --event registered_madrid=DATE.",
}


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return dt.date(y, m, min(d.day, last))


def esc(text):
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", " ", text)      # no control characters in a calendar line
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
        if not 1900 <= start.year <= 2200:
            ap.error("event %r: the year must be between 1900 and 2200" % item)
        for months, days, label, src in RULES[a.office][name]:
            rows.append((add_months(start, months) + dt.timedelta(days=days), label, src, name, start))
    rows.sort()
    read = EU_READ if a.office == "eu" else READ
    a.mark = re.sub(r"[\x00-\x1f\x7f]", " ", a.mark)[:80]
    print("Deadlines for %s at office '%s' (rules read %s; confirm each date on the office record)" % (a.mark, a.office, read))
    for due, label, src, name, start in rows:
        print("%s  %s\n            from %s=%s  source: %s" % (due.isoformat(), label, name, start.isoformat(), src))
    print("Not computed: " + NOT_COMPUTED[a.office])
    print("If a date falls on a weekend or holiday the office's own rule applies; do not rely on the last day.")
    if a.ics:
        path = os.path.abspath(a.ics)
        if not path.endswith(".ics"):
            sys.stderr.write("error: --ics must be a .ics path in an existing folder\n")
            sys.exit(2)
        try:
            safeio.check_target(path, force=a.force)
        except safeio.WriteRefused as exc:
            sys.stderr.write("error: %s\n" % exc)
            sys.exit(2)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//trademark-screening//deadlines//EN"]
        for due, label, src, name, start in rows:
            out += ["BEGIN:VEVENT", "UID:%s@trademark-screening" % uuid.uuid4(), "DTSTAMP:" + stamp,
                    "DTSTART;VALUE=DATE:" + due.strftime("%Y%m%d"),
                    "DTEND;VALUE=DATE:" + (due + dt.timedelta(days=1)).strftime("%Y%m%d"),
                    "SUMMARY:" + esc("[%s] %s: %s" % (a.office.upper(), a.mark, label))[:240],
                    "DESCRIPTION:" + esc("Computed from %s=%s. Rule read %s at %s . Confirm the date on the "
                                         "office record before relying on it." % (name, start.isoformat(), read, src)),
                    "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Trade mark deadline in 30 days",
                    "TRIGGER:-P30D", "END:VALARM", "END:VEVENT"]
        out.append("END:VCALENDAR")
        try:
            safeio.write_bytes(path, ("\r\n".join(out) + "\r\n").encode("utf-8"), force=a.force)
        except (safeio.WriteRefused, OSError) as exc:
            sys.stderr.write("error: %s\n" % exc)
            sys.exit(2)
        print("wrote %s (%d entries)" % (path, len(rows)))


if __name__ == "__main__":
    main()
