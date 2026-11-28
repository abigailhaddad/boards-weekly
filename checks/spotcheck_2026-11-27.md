# Spot check, 2026-11-27 (example edition, week ending 2026-11-27 14:00 UTC)

Each line of the example email compared field by field with the board's own copy of the decision, fetched
2026-11-28 01:30–03:00 UTC. Source text is quoted from the decision's first page (pdftotext).

## 1. MSPB: Seantoya Hinton v. Department of Agriculture, 2026 MSPB 11

Email line: `Seantoya Hinton v. Department of Agriculture, 2026 MSPB 11, DC-0752-20-0617-I-4, adverse action (ch. 75), Opinion and order (Nov 19)`

Source: https://www.mspb.gov/decisions/precedential/Hinton_Seantoya_B_DC-0752-20-0617-I-4_4215620.pdf

> MERIT SYSTEMS PROTECTION BOARD / 2026 MSPB 11 / Docket No. DC-0752-20-0617-I-4 / Seantoya B. Hinton, Appellant, v. Department of Agriculture, Agency. / November 19, 2026 ... OPINION AND ORDER ... which did not sustain the appellant's removal from Federal service

| field | email | source | match |
|---|---|---|---|
| name | Seantoya Hinton v. Department of Agriculture | Seantoya B. Hinton ... v. Department of Agriculture | yes (middle initial not in mirror) |
| citation | 2026 MSPB 11 | 2026 MSPB 11 | yes |
| docket | DC-0752-20-0617-I-4 | DC-0752-20-0617-I-4 | yes |
| case type | adverse action (ch. 75) | removal (docket code 0752) | yes |
| type | Opinion and order | OPINION AND ORDER | yes |
| date | Nov 19 | November 19, 2026 | yes |
| precedential | yes | listed in MSPB's PrecedentialDecisions_Manifest.json, DECISION_NUMBER "2026 MSPB 11" | yes |

Found: the mirror has two rows for this decision (files ..._4215591.pdf and ..._4215620.pdf). MSPB's live manifest
now lists only _4215620.pdf (under DOCNUMBER 4215591), and the _4215591.pdf address redirects (302 to
mspb.gov/updatelinks.htm). The digest lists the decision once, with the live file.

## 2. NLRB: Trader Joe's East, 375 NLRB No. 69

Email line: `Trader Joe's East, 375 NLRB No. 69, 13-CA-394913 (Nov 19)`, under "Board decisions (published)"

Source: https://apps.nlrb.gov/link/document.aspx/09031d45843fdfb0 and https://www.nlrb.gov/case/13-CA-394913

> 375 NLRB No. 69 ... Trader Joe's East Inc. and Trader Joe's United. Case 13–CA–394913 / November 19, 2026 / DECISION AND ORDER / BY CHAIRMAN MURPHY AND MEMBERS PROUTY AND MAYER

Case page docket: `11/19/2026 Board Decision NLRB - Board`, linking the same document id.

| field | email | source | match |
|---|---|---|---|
| name | Trader Joe's East | Trader Joe's East Inc. | yes (the mirror's listing name drops "Inc.") |
| citation | 375 NLRB No. 69 | 375 NLRB No. 69 | yes |
| case number | 13-CA-394913 | 13–CA–394913 | yes |
| date | Nov 19 | November 19, 2026 | yes |
| published Board decision | yes | NLRB No. citation; "Board Decision" on case page | yes |

## 3. DOL ARB: Waid v. Alaska Airlines, Inc. (first seen in the week of Nov 16; no ARB decision was new in the example week)

Line as the digest renders it: `Waid v. Alaska Airlines, Inc., ARB No. 2025-0082, AIR21 whistleblower, Decision and Order (Oct 26)`

Source: https://www.dol.gov/sites/dolgov/files/OALJ/PUBLIC/ARB/DECISIONS/ARB_DECISIONS/AIR/2025-0082-AIRP.pdf

> DAVID E. WAID, COMPLAINANT ... v. ALASKA AIRLINES, INC., RESPONDENT. / ARB CASE NO. 2025-0082 / ALJ CASE NO. 2025-AIR-00010 / DATE: October 26, 2026 / DECISION AND ORDER ... alleging retaliation in violation of the whistleblower protections of the Wendell H. Ford Aviation Investment and Reform Act for the 21st Century (AIR21)

| field | rendered | source | match |
|---|---|---|---|
| name | Waid v. Alaska Airlines, Inc. | David E. Waid v. Alaska Airlines, Inc. | yes |
| ARB number | 2025-0082 | ARB CASE NO. 2025-0082 | yes |
| program | AIR21 whistleblower | AIR21 whistleblower protections | yes |
| type | Decision and Order | DECISION AND ORDER | yes |
| date | Oct 26 | October 26, 2026 | yes |

## Not checked live

- HHS DAB (DAB No. 3242, CR7022, CR7033): hhs.gov answers 403 to non-browser clients (curl and WebFetch both),
  no browser was available in this session, and the Internet Archive has no copy. Not verified against the source.
- CBCA: no new decisions this week. cbca.gov's TLS certificate expired 2026-11-27 23:59:59 UTC, so the "none"
  could not be checked live afterwards. The mirror's refresh of 2026-11-27 20:07 UTC read the live listings and
  found the newest decision dated 2026-10-27.

## Links

All 24 links in the example email (23 decisions plus MSPB's nonprecedential list, leaving out the hub link) were
requested on 2026-11-28: 21 returned 200 (13 MSPB PDFs, 7 NLRB documents, the MSPB list); the 3 hhs.gov links
returned 403 to curl, as above.
