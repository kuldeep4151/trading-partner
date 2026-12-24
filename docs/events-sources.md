# Event dates: sources and gaps

## RBI policy decisions (`config/events/rbi.csv`)

**Source: Reserve Bank of India, rbi.org.in.** RBI's copyright policy allows its
material to be "reproduced accurately and without modification, subject to
appropriate acknowledgement of the RBI as the source"
([Disclaimer](https://www.rbi.org.in/Scripts/Disclaimer.aspx)). Only dates,
titles and links are kept; no RBI text is stored.

Collected on 2026-12-24 from RBI's
[Monetary Policy Statements](https://www.rbi.org.in/Scripts/Annualpolicy.aspx)
page, financial years 2011-12 to 2022-23 (12 page requests, 3 seconds apart),
then each decision's own press release (72 requests, 3 seconds apart). Every
row's `source` is that press release, and each one's own date matched the
listed date.

| Period | Scheduled decisions | Unscheduled |
| --- | ---: | ---: |
| 2016–2022 | 40 | 3 |
| 2012–2015 | 28 | 0 |

The file also holds 2011-12-16 and 2023-01/02 decisions so the first and last
days of the development period are covered.

**How scheduled and unscheduled were told apart.** No RBI document read calls a
meeting "off-cycle" or "unscheduled", so RBI's own labels on the statements page
were used:

- Scheduled: filed under the regular series — numbered or "Bi-monthly" policy
  statements, quarter reviews, mid-quarter reviews and annual policy statements.
- Unscheduled (listed, never used as a block):
  - 2020-03-27, "Seventh Bi-monthly Monetary Policy Statement, 2019-20" — a
    seventh in a year of six, held in place of the April 2020 meeting.
  - 2020-05-22, "Monetary Policy Statement, 2020-21" — no "Bi-monthly" label.
  - 2022-05-04, "Monetary Policy Statement, 2022-23" — no "Bi-monthly" label;
    its resolution refers to "the MPC's meeting in April 2022".

**Meetings that were moved (your ruling, 2026-12-24).** 27 Mar 2020 and 22 May
2020 stay unscheduled. The decisions they replaced are kept as `superseded`
rows and block only signals made before the move became known, so the backtest
never sees the change early:

| Originally scheduled decision | Evidence on rbi.org.in | Blocks signal days before |
| --- | --- | --- |
| 2020-04-03 | 6 Feb 2020 resolution: "The next meeting of the MPC is scheduled during March 31, April 1 and 3, 2020." ([prid 49342](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=49342)) | 2020-03-27 |
| 2020-06-05 | Minutes of the May 20–22, 2020 meeting: "the scheduled second bi-monthly meeting of the MPC was advanced from June 3 to 5, 2020 to May 20 to 22, 2020." ([prid 49909](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=49909)) | 2020-05-22 |

The same minutes call 27 Mar 2020 "the last off-cycle MPC meeting". RBI's press
release lists for March and May 2020 show no earlier notice of either move: each
first appears with the advanced decision itself. So the cutoff is that decision's
date. If a move was announced earlier elsewhere, this blocks a few extra days,
which errs on the safe side.

**Gaps**

- RBI's yearly published meeting schedules were not found, so the
  classification above rests on the page's labels, not on the schedules.
- Between 2020-02-06 and 2020-08-06 there is no scheduled decision (182 days):
  the two unscheduled meetings took the place of the usual April and June ones.
- The statements page lists policy statements only. A rate change announced in
  an ordinary press release, outside that page, would be missing. None was
  looked for, and none was added from memory.

## Results announcements

Not collected. You chose not to supply historical dates, and NSE and BSE are not
scraped. In the backtest the results check is **not tested** and every result
is provisional. Live, a buy is blocked when a share has no confirmed upcoming
results date in `config/events/results.csv` (`symbol,date`).
