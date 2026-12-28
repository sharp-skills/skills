# Searching by image: clearing a logo or an icon

Facts checked 2026-12-27.

A word search never finds a look-alike picture. Clear the **shape** as its own job, and do it before the design is approved: a similar registered icon found afterwards means redrawing.

## 1. Query images

- The **icon alone**, without the name. A lockup makes image search match the lettering.
- Two versions: dark mark on a light background and light mark on a dark background. The same shape returns different neighbours on each; run both.
- Plain PNG, a few hundred pixels, no padding tricks.
- Write down in words what the shape will be read as: "ring with a notch at the top", and also what a stranger might call it ("power button"). Search for the stranger's reading too. A sharper or simplified form is often read as a different object from the one intended.

## 2. Registers

**TMview** accepts an image as the query and returns marks from EUIPO, EU national offices and partner offices; on the day it was checked the results included US records. Expect a long list and many records with no picture: note how many results came back, how many you looked at, and how many had no image to look at. Narrow by Nice class and by status after the first pass, not before, or a mark in a neighbouring class is missed.

**UK IPO** search offers "keyword, phrase or image" (https://www.gov.uk/search-for-trademark).

**USPTO**: an image search exists as a beta feature for users signed in to a USPTO.gov account ("Image search" in the drop-down, then upload; https://www.uspto.gov/trademarks/search/trademark-search-system-updates, updated 5 Oct 2026, read 2026-12-28). The agent does not sign in: if the person has an account, they run it and say what came back; otherwise report "USPTO image search: not run (needs the person's account)". The office calls it "a supplemental strategy" and says "it's best to use both methods", so search figurative US marks these two ways as well:

- **Design search codes.** Six digits in three pairs: category, division, section (the office's example: category "animals", division "birds and bats", section "eagles"). Look up the codes for each prominent element in the Design Search Code Manual (https://tmdesigncodes.uspto.gov), then query `DC:26.17.13` or `DC:261713` (tag from the office's field-tag handout), combined with `LD:true` and a coordinated class, for example `DC:261713 AND LD:true AND CC:009`. If there are too many results, the office suggests adding a second code for another element or limiting by coordinated class; you can also drop the section and search the division.
- **Text description.** `DE:` searches the written description of the mark (`DE:panda`). Try the intended reading and the stranger's reading.

The office assigns the codes itself, so pick codes for what an examiner would see, not for what the designer meant. It also notes that a picture and a word can be found similar (a bird design against the word "bird"): run the word for the pictured thing through `CM:` as well.

**Vienna Classification.** Outside the US, figurative elements are indexed with the Vienna Classification (WIPO; the 10th edition entered into force on 1 January 2026; https://www.wipo.int/en/web/classification-vienna , publication at nivilo.wipo.int). TMview and the WIPO Global Brand Database let you filter by Vienna code where an office has coded its marks. Look the codes up in the publication; do not recall them.

**WIPO Global Brand Database**: whether its image search is available to you was not verified for this skill; if the form offers it, use it and log it like the others.

## 3. Reverse image search on the web

This sends the artwork to a commercial service. **Ask first** if the logo is unreleased, and say which services you will use.

- Use a private or logged-out window, so results are not shaped by an account.
- Run the icon on light and on dark, as above.
- Open the pages behind the close matches, not only the thumbnails.
- If the service shows a robot check, stop, tell the person, and move on. Do not solve it and do not hammer the service with parallel tabs, which is what triggers it.

## 4. Verify before reacting

An image result is a lead, not a finding. The picture may come from an archive, a template shop, or a logo the company replaced. For each close match: open the company's **live** site and see what it uses today; then look for it in the register and read the status. Only then rate it. Details in `assess.md`.

## 5. Counts

This skill has no program that compares pictures: compare by eye, side by side, and say in words what is shared (outline, orientation, inner shapes) and what differs. Never give a similarity number.

Say how many results came back, how many you looked at and how many had no picture, in one sentence.

Do not trace, copy or bundle other parties' logos. Keep downloaded comparison images in the working folder, cite where each came from, and leave them out of anything delivered.

## Without image viewing or a browser

Do not describe, compare or rate pictures you cannot see. Give the person: the design codes and `DE:` words to try, the TMview and UK IPO image-search links, the two query images, and a table to fill in. Report "visual clearance: not done".
