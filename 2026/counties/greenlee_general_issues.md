# Greenlee County 2026 general: source issues and repairs

Output: `20261103__az__general__greenlee__precinct.csv` (476 rows, 6 precincts), produced by `parsers/greenlee_general_parser.py`.
Source: `Greenlee 2026 General Election Canvass.pdf`, an OCR'd print of the Clarity "Summary Results Report" (countywide) and "Precinct Results Report" (per precinct). It has no clean text layer.

The CSV passes all four CI data tests. Per-contest candidate totals equal Total Votes Cast, and the registered-voter and ballot totals match the canvass's Election Summary table (RV 4,611, ballots 2,088).

## 1. Cells dropped by OCR and recovered arithmetically (105)

The OCR sometimes dropped a number from a row. The parser recovers a missing cell from the report's own identities, and fails with a validation error if it can't:

- row total = election_day + early_voting + provisional + late_early_voting
- each column's candidate rows (including Write-In Totals) sum to that contest's Total Votes Cast
- vote % x Total Votes Cast gives a missing row total

Every recovered value came out as 1. (The corrected totals in section 2 are a separate repair.) Each listed cell was blank in the OCR text and is fixed by one of the identities above.

| Precinct | Contest | Row: cell(s) recovered |
|---|---|---|
| 001 Eagle | Governor | DEM Hobbs/Giles: election_day=1 |
| | Clerk of the Superior Court | Write-In Totals: total=1, late_early_voting=1 |
| | Constable Pct 1 | Write-In Totals: total=1 |
| | Judicial Retention, Lopez IV | NO: election_day=1 |
| | Judicial Retention, Eppich | NO: election_day=1 |
| | Judge of the Superior Court | Write-In Totals: late_early_voting=1 |
| | Prop 141 | NO: election_day=1, late_early_voting=1 |
| | Prop 144 | NO: election_day=1 |
| | Prop 316 | NO: late_early_voting=1 |
| | Prop 317 | NO: election_day=1, early_voting=1 |
| | Prop 318 | NO: total=1 |
| | Prop 320 | NO: election_day=1 |
| 002 Blue | State Representative 19 | REP Diaz: provisional=1; REP Gowan: election_day=1; DEM Anderson: election_day=1; DEM Swallow: late_early_voting=1 |
| | Secretary of State | DEM Fontes: election_day=1, late_early_voting=1 |
| | State Treasurer | DEM Mansour: late_early_voting=1 |
| | Superintendent of Public Instruction | DEM Ruiz: election_day=1 |
| | Constable Pct 1 | IND Nabor: provisional=1 |
| | Judicial Retention, Eppich | YES: provisional=1 |
| | Judicial Retention, Gard | Total Votes Cast: election_day=1, provisional=1 |
| | Judicial Retention, O'Neil | Total Votes Cast: provisional=1 |
| | Judge of the Superior Court | IND Ford: provisional=1; Total Votes Cast: provisional=1 |
| | Prop 141 | NO: election_day=1 |
| | Prop 144 | NO: late_early_voting=1 |
| | Prop 320 | NO: provisional=1 |
| 003 Clifton | U.S. House 6 | REP Ciscomani: provisional=1 |
| | Governor | REP Biggs/Kerr: provisional=1 |
| | State Representative 19 | REP Diaz, REP Gowan, DEM Anderson: provisional=1 each |
| | Secretary of State | REP Kolodin: provisional=1 |
| | Attorney General | REP Petersen: provisional=1; Write-In Totals: total=1, early_voting=1 |
| | State Treasurer | REP Norton: provisional=1; Write-In Totals: total=1, early_voting=1 |
| | Superintendent of Public Instruction | REP Yee: provisional=1 |
| | State Mine Inspector | REP Presmyk: provisional=1 |
| | Corporation Commissioner | REP Heap, REP Thompson, DEM Hill: provisional=1 each |
| | Clerk of the Superior Court | DEM Montoya: provisional=1; Write-In Totals: provisional=1 |
| | Justice of the Peace Pct 1 | IND Guerena: provisional=1 |
| | Judicial Retention (all four judges) | YES: provisional=1 each |
| | Board Member, GIFT-Morenci | Bryce: provisional=1; Write-In Totals: total=1, early_voting=1 |
| | Prop 144 | YES: provisional=1 |
| | Prop 403 | NO: provisional=1 |
| 004 Morenci | U.S. House 6 | GRN Swing: early_voting=1 |
| | State Senate 19 | Write-In Totals: total=1, early_voting=1 |
| | Justice of the Peace Pct 1 | IND Guerena: provisional=1; Write-In Totals: late_early_voting=1 |
| | Judicial Retention, Lopez IV and Eppich | NO: provisional=1 each |
| | Judge of the Superior Court | IND Ford: provisional=1; Write-In Totals: election_day=1, early_voting=1, late_early_voting=1 |
| | Board Member, GIFT-Morenci | Write-In Totals: total=1, late_early_voting=1 |
| | Prop 316 | NO: provisional=1 |
| 005 York/Sheldon | Governor | GRN Lombardo/Castillo: election_day=1, late_early_voting=1 |
| | State Senate 19 | Write-In Totals: total=1, early_voting=1 |
| | State Treasurer | Write-In Totals: total=1, early_voting=1 |
| | Superintendent of Public Instruction | Write-In Totals: early_voting=1 |
| | State Mine Inspector | Write-In Totals: total=1, election_day=1 |
| | Clerk of the Superior Court | Write-In Totals: late_early_voting=1 |
| | Constable Pct 1 | Write-In Totals: total=1, early_voting=1 |
| | Judge of the Superior Court | Write-In Totals: election_day=1, late_early_voting=1 |
| | Prop 404 | YES: provisional=1 |
| 006 Duncan | Governor | GRN Lombardo/Castillo: early_voting=1; NOL Hourihan/Harrolle: early_voting=1 |
| | State Senate 19 | Write-In Totals: election_day=1 |
| | Attorney General | Write-In Totals: total=1, election_day=1 |
| | State Treasurer | Write-In Totals: total=1, late_early_voting=1 |
| | Superintendent of Public Instruction | Write-In Totals: total=1, late_early_voting=1 |
| | Justice of the Peace Pct 2 | Write-In Totals: early_voting=1, late_early_voting=1 |
| | Constable Pct 2 | Write-In Totals: late_early_voting=1 |
| | Prop 318, Prop 319 | NO: provisional=1 each |

All of the dropped cells turned out to be 1s. The OCR evidently loses isolated "1" glyphs.

## 2. Stray "100" in the Total Votes Cast column (3)

The report prints "100.00%" in the vote-% column of Total Votes Cast rows, and the OCR split it so a stray "100" landed in the TOTAL column. The parser detects a total that doesn't equal the sum of its methods and replaces it with the sum:

| Precinct | Contest | Parsed total | Corrected total |
|---|---|---|---|
| 001 Eagle | Proposition 317 | 100 | 20 |
| 002 Blue | Attorney General | 100 | 24 |
| 004 Morenci | Clerk of the Superior Court | 100 | 305 |

## 3. Registered voters: Morenci

The Morenci precinct page's registered-voter count was read as **77**. The canvass's Election Summary table says **1,177**, and the six precincts sum to the countywide 4,611 only with 1,177. The CSV uses 1,177. Ballots (386) match the same table.

## 4. Other OCR repairs (no data uncertainty)

- Contest titles carry typos ("PROPOSmON 317", "akSupCrt", "GovernAndLtGovern"). They are matched to a fixed contest list by fuzzy comparison. Proposition numbers must match exactly, so 141 can't be confused with 142.
- Candidate names sometimes have the comma of "LAST, FIRST" read as a period. The parser restores the comma.
- Numbers sit on slightly different baselines from their labels, and the statistics table's columns are offset from the contest columns. Each number is assigned to its nearest label line and nearest column header.
- Stray running-header text ("General Election", "County of Greenlee ...") sometimes sits in a title line and is stripped.

## 5. Candidate rows that cannot be checked against the countywide summary

The parser compares each candidate's summed precinct total against the Summary Results Report. Five rows have no readable total in the summary because the OCR dropped it:

- U.S. House 6: Write-in
- Governor: Write-in
- State Representative 19: DEM Jackie Anderson
- State Representative 19: DEM Aiden Swallow
- State Mine Inspector: Write-in

The precinct-level values for these rows are still checked, because each contest's candidates sum to Total Votes Cast in every precinct and column. Only the countywide cross-check is missing. For the two State Representative rows, the other candidates' summary totals match, so the contest as a whole ties.

## 6. Not in the source

- `Ballots Cast - Blank` is 0 in every precinct and method. Blank-ballot counts are in the report's statistics table, and they read 0 throughout.
- Precincts are labeled by number and name (e.g. `004 Morenci`), as printed in the report.

## Reproducing

```sh
python3 parsers/greenlee_general_parser.py
```

It prints a note for each repair in section 3 and section 5, and ends with `0 validation errors`.
