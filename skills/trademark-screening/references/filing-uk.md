# Filing in the United Kingdom (UK IPO)

All figures and rules read on the linked gov.uk and legislation.gov.uk pages on **2026-12-28**; the fee pages show the fees in force since **1 April 2026**. Open the page again on the day. The agent prepares; the applicant files and pays.

## 1. What a UK mark covers

- The UK and the Isle of Man. Guernsey and Jersey have their own registers. (https://www.gov.uk/how-to-register-a-trade-mark)
- **Not the EU, and an EU trade mark does not cover the UK.** Since 1 January 2021 EU trade marks are no longer protected in the UK. For every EU mark registered before that date the IPO created a "comparable UK trade mark" at no charge: it keeps the EU mark's filing, priority and seniority dates, is independent of the EU mark, is numbered with the last eight digits of the EU number after the prefix `UK009`, and is renewed separately at the IPO. Use in the EU before 1 January 2021 counts as use of the comparable mark; EU use outside the UK after that date does not. (https://www.gov.uk/guidance/eu-trade-mark-protection-and-comparable-uk-trade-marks) So a business that needs both territories files twice, or uses the Madrid route to add the other; and a UK search must include the `UK009` marks.
- A registration has to be renewed to stay alive: the date is on the register record (https://www.gov.uk/renew-your-trade-mark).

## 2. What can be registered

Words, sounds, logos, colours, or a combination (https://www.gov.uk/how-to-register-a-trade-mark/what-you-can-register). Refusal grounds are in `assess.md` (Trade Marks Act 1994 s.3) and conflicts with earlier marks in `assess.md` (s.5). The source pages do not describe a "standard character" choice in US terms; a word filed as plain text and a logo filed as an image are separate applications. Which to file first: the word alone gives cover that does not depend on the artwork; a logo application protects that artwork. If the budget allows only one and the word is distinctive, file the word.

**Image requirements for a logo application were not on the pages read.** Read the upload step of the online form for format and size.

## 3. Classes and terms

Source: https://www.gov.uk/guidance/how-to-classify-trade-marks

- 45 Nice classes: goods 1-34, services 35-45. Choose at least one class and, within it, specific terms. Use the IPO's "search UK trade mark classes" service for accepted terms.
- Protection covers only the classes and terms chosen. **Nothing can be added after the application is sent**; a later expansion needs a new application and a second set of renewal fees.
- The fee grows with the number of classes, not of terms, and **the first class costs more than each further one** (section 4): never quote one price "per class".
- List only what the mark is used for now or will be soon. Unused goods invite challenge: a registration can be revoked for lack of genuine use (Trade Marks Act 1994 s.46, https://www.legislation.gov.uk/ukpga/1994/26/section/46: read the period there).
- A narrower, more specific list is less likely to be opposed.
- The class must fit the real use (the office's example: "class 1 covers alcohol used in chemicals", "class 33 covers alcoholic beverages (except beers)", https://www.gov.uk/guidance/how-to-classify-trade-marks, updated 1 April 2026, read 2026-12-28; so look each product up in the class search, beer included, never place it by analogy). Selling other people's goods in a shop is a class 35 retail service, not the goods class.

## 4. Fees (from 1 April 2026)

Sources: https://www.gov.uk/how-to-register-a-trade-mark/start-your-application ; https://www.gov.uk/government/publications/trade-mark-forms-and-fees/trade-mark-forms-and-fees

| Item | Fee |
|---|---|
| Standard application online (form TM3), one class | **£205** |
| Each additional class | £60 |
| Paper application, one class | £250, plus £60 for each additional class (start-your-application page, read 2027-01-01) |
| Right Start application: first payment | £125 + £30 per additional class |
| Right Start: second payment to continue (or to challenge or discuss the report) | the same again: £125 + £30 per additional class |
| Series application: marks 1 and 2 | included |
| Series: each mark from the third to the sixth | £60, not refunded if the series is refused |
| Renewal (TM11) | £245 + £60 per additional class |
| Restore a lapsed registration (TM13), by post, only within the time the renewal page allows | £125 restoration fee **plus the renewal fee**; the £125 is not refunded. The TM13 form (rev. April 2026) prints the renewal part as £200 + £50 per extra class while the web pages say £245 + £60: ask the IPO which applies before paying |
| Late renewal, within the time the renewal page allows after expiry | Renewal fee + £60 |
| Searching, class search, tracking a mark | free |
| Opposing someone else's application (TM7) | £125 on s.5(1)/5(2) grounds only; £250 on other grounds; fast track £125. A notice of threatened opposition (TM7A) and a defence (TM8) are free |
| Applying to invalidate, or to revoke for non-use (TM26) | £250 |

`scripts/fees.py --classes N` adds these up.

**Right Start** suits a first-time applicant: for the first payment the IPO examines the application and reports whether it meets the rules; the applicant then has a short fixed time, stated in the report, to continue, challenge or discuss. Across both payments it costs more than a standard application (for one class £250 against £205) but the second half is only paid if the applicant goes on.

## 5. Series marks

Source: https://www.gov.uk/guidance/trade-mark-series-applications

Up to **six** variations in one application, when they look the same, sound the same and mean the same, with only minor differences (for example the same logo in different colours). The IPO says about 40% of series applications do not meet the requirements. Do not use a series to bundle a word with a logo or two different drawings: file those separately. If unsure, the IPO's advice is to ask a trade mark attorney.

## 6. Steps and timing

Sources: https://www.gov.uk/how-to-register-a-trade-mark and its "after you apply" and "when registered" pages

1. Apply online (or on paper) with: the mark; the owner's personal or company details; classes and terms.
2. **Examination report.** If it raises objections, they must be resolved by the deadline in the report.
3. With no objections, or once they are resolved, the application is **published in the trade marks journal**, and for a limited time anyone may oppose. **That time can be lengthened** for a party who files form TM7A ("notice of threatened opposition", online, no fee). So "no opposition" is said only from the record, never by counting days. (https://www.gov.uk/government/publications/trade-marks-standard-opposition/guidance-standard-opposition-proceedings-before-the-trade-marks-tribunal, read 2026-12-28)
4. If opposed, the choices are to talk to the opponent, withdraw, or defend (with legal costs). The mark cannot be registered for the opposed classes or terms until it is settled.
5. Unopposed, the mark is registered after the opposition period and a certificate is issued. From application to grant "usually takes around 3 to 4 months" when there are no issues (https://www.gov.uk/how-to-register-a-trade-mark, read 2026-12-28; a duration, not a deadline).
6. After registration: report changes of name, address or ownership; renew when the register record says.

The UK office checks for similar earlier marks itself, but the search before filing is still the applicant's protection against an opposition.

No proof of use or specimen is asked for at filing on the pages read. Whether an applicant outside the UK needs a UK address or representative was **not** covered by those pages: check the form or ask the IPO.

## 7. ™ and ®

It is an offence to represent falsely that a mark is registered, or to misstate the goods it is registered for; using the word "registered" or a symbol implying registration counts, unless it refers to a registration elsewhere that really covers those goods. The offence needs a person who knows, or has reason to believe, that the claim is false (Trade Marks Act 1994 s.95(1), https://www.legislation.gov.uk/ukpga/1994/26/section/95). Use ™ until the UK certificate is issued, and ® only for the registered goods and services.

## 8. Scam letters

The fee list above is the full official cost. Requests for payment from other senders after publication are a known problem in every office (see `after-filing.md`); the IPO says: do not pay them, and send a copy to misleadinginvoices@ipo.gov.uk (https://www.gov.uk/guidance/avoiding-misleading-payment-requests, read 2027-01-01). If unsure whether a request is genuine, compare it with the IPO's "track a trade mark" service first.

## Pack checklist

Owner details exactly as they should appear on the register · the mark (word as text; logo image) · series or single · classes with IPO-accepted terms · standard or Right Start · fees from `scripts/fees.py` · the dates as printed on the office's notices (periods: `after-filing.md`) once the examination report and publication dates are known · whether EU cover is also needed · date every figure was re-checked.
