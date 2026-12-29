#!/usr/bin/env python3
"""Official application fees for UK, US and EU, added up for N classes.

Standard library only, no network. UK and US figures were re-read on the
official pages on 2026-12-28. The EUIPO page refused automated access that
day, so the EU figures stand as read on 2026-12-27 and the output says so
(URLs printed with every result). Fees change: the output
is an estimate to plan with, and the office's fee page decides. Lawyer or
attorney fees are NOT included anywhere.

  fees.py --classes 1
  fees.py --classes 2 --us-intent-to-use --us-freeform
  fees.py --classes 3 --uk-right-start --uk-series 4
"""
import argparse
import sys

sys.dont_write_bytecode = True

CHECKED = "2026-12-28"
EU_CHECKED = "2026-12-27; NOT re-read on 2026-12-28, the page refused automated access: open it yourself"
MAX_EXTENSIONS = 5      # https://www.uspto.gov/trademarks/apply/intent-use-itu-applications
UK_URL = "https://www.gov.uk/how-to-register-a-trade-mark/start-your-application"
UK_FEES_URL = "https://www.gov.uk/government/publications/trade-mark-forms-and-fees/trade-mark-forms-and-fees"
US_URL = "https://www.uspto.gov/trademarks/trademark-fee-information"
US_EXTRA_URL = "https://www.uspto.gov/trademarks/additional-fees-trademark-applications"
EU_URL = "https://www.euipo.europa.eu/en/trade-marks/before-applying/fees-payments"

UK = {"online_first": 205, "extra_class": 60, "paper_first": 250, "series_extra_mark": 60,
      "right_start_half": 125, "right_start_half_extra": 30, "renewal": 245, "renewal_extra": 60,
      "opposition_5_1_5_2": 125, "opposition_other": 250}
US = {"base": 350, "insufficient": 100, "freeform": 200, "extra_1000": 200, "sou": 150,
      "sou_extension": 125, "revive": 250, "sec8": 325, "sec8_15": 575, "sec8_9": 650, "grace": 100, "grace_8_9": 200,
      "sec15": 250}
EU = {"first": 850, "second": 50, "third_plus": 150, "paper_first": 1000, "opposition": 320}


def uk(n, right_start=False, series=0, paper=False):
    lines = []
    if right_start:
        half = UK["right_start_half"] + UK["right_start_half_extra"] * (n - 1)
        lines.append(("Right Start, first payment (check report)", half))
        lines.append(("Right Start, second payment to continue", half))
    else:
        first = UK["paper_first"] if paper else UK["online_first"]
        lines.append(("Application, %s, first class" % ("paper" if paper else "online"), first))
        if n > 1:
            lines.append(("%d extra class(es) x GBP %d" % (n - 1, UK["extra_class"]), UK["extra_class"] * (n - 1)))
    if series > 2:
        lines.append(("Series: %d marks beyond the two included x GBP %d" % (series - 2, UK["series_extra_mark"]),
                      UK["series_extra_mark"] * (series - 2)))
    return lines


def us(n, itu=False, freeform=False, insufficient=False, extra_1000=0, extensions=0):
    """Surcharges follow the USPTO's rule that they are charged on EVERY class of the application
    (additional-fees page and Examination Guide 1-25, read 2026-12-28), so they are yes/no here."""
    lines = [("Base application, %d class(es) x USD %d" % (n, US["base"]), US["base"] * n)]
    if insufficient:
        lines.append(("Surcharge: insufficient information, all %d class(es) x USD %d" % (n, US["insufficient"]),
                      US["insufficient"] * n))
    if freeform:
        lines.append(("Surcharge: free-form goods text, all %d class(es) x USD %d" % (n, US["freeform"]),
                      US["freeform"] * n))
    if extra_1000:
        lines.append(("Surcharge: %d extra group(s) of 1,000 characters x USD %d" % (extra_1000, US["extra_1000"]),
                      US["extra_1000"] * extra_1000))
    if itu:
        lines.append(("Later: statement of use, %d class(es) x USD %d" % (n, US["sou"]), US["sou"] * n))
        if extensions:
            lines.append(("Later: %d extension request(s) x %d class(es) x USD %d" % (extensions, n, US["sou_extension"]),
                          US["sou_extension"] * n * extensions))
    return lines


def eu(n, paper=False):
    lines = [("Application, %s, first class" % ("paper" if paper else "online"),
              EU["paper_first"] if paper else EU["first"])]
    if n >= 2:
        lines.append(("Second class", EU["second"]))
    if n >= 3:
        lines.append(("%d class(es) from the third x EUR %d" % (n - 2, EU["third_plus"]), EU["third_plus"] * (n - 2)))
    return lines


def show(title, cur, lines, url, note="", read=None):
    print("\n%s" % title)
    for label, amount in lines:
        print("  %-70s %s %6d" % (label, cur, amount))
    print("  %-70s %s %6d" % ("TOTAL official fees", cur, sum(x for _, x in lines)))
    print("  attorney/representative cost: not included")
    if note:
        print("  " + note)
    print("  source (read %s): %s" % (read or CHECKED, url))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--classes", type=int, required=True, help="number of classes, 1-45")
    ap.add_argument("--uk-right-start", action="store_true")
    ap.add_argument("--uk-series", type=int, default=0, help="number of marks in a UK series (max 6)")
    ap.add_argument("--uk-paper", action="store_true")
    ap.add_argument("--us-intent-to-use", action="store_true")
    ap.add_argument("--us-extensions", type=int, default=0, help="statement-of-use extension requests (0-5)")
    ap.add_argument("--us-freeform", action="store_true",
                    help="any goods typed as free text: USD 200 on every class of the application")
    ap.add_argument("--us-insufficient", action="store_true",
                    help="required information missing: USD 100 on every class of the application")
    ap.add_argument("--us-extra-1000", type=int, default=0,
                    help="extra groups of 1,000 characters, summed over the classes (needs --us-freeform)")
    ap.add_argument("--eu-paper", action="store_true")
    a = ap.parse_args()
    n = a.classes
    if not 1 <= n <= 45:
        ap.error("--classes must be 1-45")
    if not 0 <= a.uk_series <= 6:
        ap.error("a UK series holds at most 6 marks")
    if a.us_extra_1000 < 0 or a.us_extensions < 0:
        ap.error("--us-extra-1000 and --us-extensions cannot be negative")
    if a.us_extra_1000 and not a.us_freeform:
        ap.error("--us-extra-1000 needs --us-freeform: the character fee exists only where free text was typed, "
                 "and comes on top of the free-form fee")
    if a.us_extra_1000 > 1000:
        ap.error("--us-extra-1000 is a count of 1,000-character blocks (0-1000)")
    if a.us_extensions > MAX_EXTENSIONS:
        ap.error("the USPTO allows at most %d extension requests for a statement of use" % MAX_EXTENSIONS)
    if a.us_extensions and not a.us_intent_to_use:
        ap.error("--us-extensions only applies with --us-intent-to-use")
    if a.uk_right_start and a.uk_paper:
        ap.error("choose one of --uk-right-start and --uk-paper")
    print("Official fees for %d class(es). Estimate only; confirm on the office's fee page before paying." % n)
    print("For the person: the fee lines, the TOTAL and the source link of the offices they asked about. "
          "The notes under each total are for you: pass on only what applies to them.")
    show("UK (UK IPO)", "GBP", uk(n, a.uk_right_start, a.uk_series, a.uk_paper), UK_URL + " and " + UK_FEES_URL,
         "The first class costs more than each further one: never quote one price per class. "
         "Renewal: GBP %d + GBP %d per extra class; GBP 60 more if renewed late. Restoring a lapsed mark "
         "(form TM13): GBP 125 on top of the renewal fee. When each is due: https://www.gov.uk/renew-your-trade-mark"
         % (UK["renewal"], UK["renewal_extra"])
         + (" Paper: the fees page gives no separate extra-class figure; the general GBP 60 is used, confirm on form TM3."
            if a.uk_paper and n > 1 else ""))
    show("US (USPTO, Section 1 or 44 application)", "USD",
         us(n, a.us_intent_to_use, a.us_freeform, a.us_insufficient, a.us_extra_1000, a.us_extensions),
         US_URL + " and " + US_EXTRA_URL,
         "POSSIBLE EXTRAS, decided by the office and in the total above only if you passed the flag: USD 100 x every "
         "class if required information is missing (--us-insufficient); USD 200 x every class once any goods are "
         "typed as free text or an ID Manual fill-in field is misused (--us-freeform); USD 200 for each further "
         "1,000 characters in a class that has free text, counting ALL characters of that class, ID Manual "
         "entries, punctuation and spaces included (--us-extra-1000 N). Show them to the person as possible "
         "extras with the second link. Upkeep per class: USD %d first declaration of use (USD %d with incontestability), USD %d "
         "declaration + renewal, repeated. Filed late, in the grace period: USD %d more per class "
         "for the declaration alone, USD %d more per class for declaration + renewal together. A Madrid-based "
         "registration files a Section 71 declaration instead (USD %d, grace USD %d) and renews at WIPO, not "
         "the USPTO. An applicant domiciled outside the US must be represented by a US-licensed attorney (Madrid route: from the first refusal). "
         "This script gives no dates: when each fee falls due is on the office's page and on its notices."
         % (US["sec8"], US["sec8_15"], US["sec8_9"], US["grace"], US["grace_8_9"], US["sec8"], US["grace"]))
    show("EU (EUIPO, individual mark)", "EUR", eu(n, a.eu_paper), EU_URL,
         "Opposition by a third party costs them EUR %d." % EU["opposition"],
         read=EU_CHECKED)


if __name__ == "__main__":
    main()
