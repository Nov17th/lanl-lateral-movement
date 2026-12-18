# TV6 views against the visualization lectures: V6 and the V4 process tab (16/12)

The leader asked (16/12) that everyone review the charts written with the AI against the lecture slides: what each
view already applies, what still breaks a rule, and whether a reader gets the point at once. That reader is the
analyst who uses the dashboard to answer the plan's questions, and the teacher or audience who sees the view on a
slide. This file is that review for TV6's two investigation views, and lists what was changed.

Lectures used (folder `pdf/` of the course): 6 Introduction, 7 Visual model & encoding, 8 Graphical perception,
10 Table data, 11 Principles of figure design, 14 Graphs, 17 Storytelling with data.

Questions from the plan:

| View | Question | Decision |
|---|---|---|
| V6 (adjacency matrix, lectures 10 and 14) | Which machine groups has the taken-over account touched? (Q4) | Isolate the whole group, not only the hosts seen |
| V4 process tab | After the takeover, what did the attacker run on the hosts it reached? (adds to Q4) | A rare process right after the logon is grounds to isolate the host and check the account |

Screenshots, before and after, with the same alert and clock (`{v6,process_tab}_{before,after}.png`), and slide crops
(the finding plus the chart, `{v6,process_tab}_slide.png`) are kept with the slides, outside the repo: they show host
and account IDs, and the team's `reports/` hold counts only.

## V6 · Machine groups reached

| Principle (lecture) | Before | Now |
|---|---|---|
| A title says the message, not the topic (17 "good title", 11 titles) | "Which machine groups did these accounts reach?" | The finding as known at the clock: "By end of day 2, the spread from C17693 had reached 19 hosts: 8 in 2 machine groups, 10 shared servers, 1 ungrouped host". The subtitle says what to do: "Isolate first G030 (5 of 148 hosts reached), then G059 …" |
| Answer first, then detail (17 visual hierarchy, eliminate clutter) | Toggle, time choice, a long caption on the tree rules and 4 number tiles came before the chart. One tile read "0 of 0 known" | Alert note and time choice share one row, then the finding, the matrix and the table. The tree rules, group map and unknowns moved to "How this view is built" |
| Effective encoding (7 Mackinlay; 14 adjacency matrix) | Stretched to the page, the cells were about 170×19 px, so the matrix read as a bar chart (length suggests an amount that is not there) | Fixed 84×34 px cells, so it reads as a matrix |
| Labels that read at a glance (11 larger axis labels) | Column labels rotated −45°; the rotated y-axis title was cut off over the account names; Plotly's subtitle overlapped the title | Horizontal column labels on top, with each group's size under its name; an "Account" header over the names; no rotated text |
| Colour by job; grey the rest (7 value = ordered; 11 colour pitfalls; 17 use colour to highlight) | One blue ramp for groups and for shared servers and ungrouped hosts alike; a continuous colourbar for 4 bins | Blue ordinal ramp only for the groups one can isolate; gray for shared servers and ungrouped hosts, set apart by a gap (Gestalt similarity and proximity, 8); the 4 bins written out under the chart. Both ramps pass the dataviz validator's ordinal checks (light end ≥ 2:1 on white); cell numbers ≥ 4.6:1 |
| Redundant coding (11; 8 redundancy gain) | Shade only; exact counts on hover | The count in each cell and the shade (a heatmap table, as in 17) |
| Pre-attentive pop-out (8) | A new process was only in the hover text | An amber dot on each cell where a new process started right after the logon; amber means the same in the process tab |
| Proportional ink (11) | "Share reached" as a bare percentage | A 0–100% bar in the table, so 5 of 148 looks as small as it is |
| Table rules (11) and tables in talks (17) | "None" in empty cells; 10 columns, 2 of them all zeros | "–" where a value does not apply; numbers right-aligned; the two process columns merged into "k of n" or "not known". The table stays on the page, not on the slide |
| Too much at once (7 avoid over-encoding) | Up to 20 group columns: labels collided at about 44 px a column | The 11 groups with the most reached hosts (columns ≥ 60 px); the rest are in the table, and a note says how many |
| Data–ink (11 Tufte) | Colourbar, gridlines, Plotly toolbar | None of them |
| Honest about what is known (17 data foundation; review rule 2) | The red team evidence sat in the live view | In its own expander, marked as an evaluation over the whole period |
| One style across views (17 consistent style) | Own layout | Title and subtitle in V5's style; the same Live / When raised choice as V5 |

Already right before: the purpose line (who, question, decision), the hover with each cell's hosts, a table view of
every value.

## V4 process tab

| Principle (lecture) | Before | Now |
|---|---|---|
| A title says the message (17, 11) | "Processes started for the first time on C9945, day 8 10:00 to day 9 12:00, with the last remote logon …" (a description) | "8 processes never run on C9945 before started within 3 min after U8946@DOM1 logged on from C17693 (day 9 10:11)". When there is no such burst, the title says so ("…, none within 10 min after a remote logon") |
| Balance data and context; see the signal (11; 8 signal detection) | The x axis ran over 26 h, so a 6-minute burst sat in one column at the right edge, every dot on top of the next | Zoomed to the new processes by default ("Around the new processes"), with a note naming the whole period; "Whole period" is one click away |
| Figures without a separate legend (11 direct labelling) | A Plotly legend over the toolbar, colliding with the "Selected alert" label | The keys are written into the subtitle with the same symbols: ● new here and rare, ○ widespread or warm-up, ▼ last logon before |
| Enclosure (8 Gestalt) | One line at the start of the flagged hour | The flagged hour as a shaded band behind the dots; when the band would cover the whole chart, a one-line note instead |
| Redundant coding (11) | Filled amber versus hollow gray: colour and shape | Kept |
| Labels and data–ink (11) | "Day 9" repeated on every tick | The day in the axis title, the ticks show only the time |
| Answer first (17) | Time choice and period caption came before the question; 4 number tiles; the table took the middle of the page | Question first, then the two choices on one row, the finding, the chart; the table and the definitions in tabs. Tabs, not expanders, because V4 shows the tab inside an expander |
| Simple text for one or two numbers (17) | Tiles: 900 starts, 8, 2, 3 logons | The numbers that matter are in the title and subtitle ("3 of the 5 remote logons … were followed by a new process") |

## Still open

- Dark mode is not designed: the dashboard uses the team's light theme only.
- Process names are anonymised (P + number), so a chart can only say "new here" and "rare", never what a process does.
- The V4 page around the tab, and its own charts, are TV5's.

## For the slides

- One finding per slide. The slide title is the view's title sentence, so the audience has the point before the
  speaker explains it (17: good title, hook then analysis).
- Show the slide crops (title, chart and key), not the whole page: no controls and no tables on a slide (17: a
  table in a live talk takes the audience's eyes off the speaker).
- One story across both views, macro to micro (17: lead from the macro to the micro), left to right:
  1. V6, day 9 12:00 (`v6_slide.png`): the spread from C17693 had reached 21 hosts in 9 machine groups, and on 14
     of them a process never seen there started within 10 minutes. U8946@DOM1's row reaches G049, where both hosts
     carry the amber dot.
  2. The process tab on C9945, one of those G049 hosts (`process_tab_slide.png`): 3 minutes after U8946@DOM1 logged
     on from C17693, 8 processes never run on C9945 before started.
- Keep amber for "new process" on both slides and add at most one annotation per slide (for example a ring around
  U8946's G049 cell, then around the burst). Colour used sparingly is what makes it pop out (8, 17).
- Speaker lines, one or two sentences each:
  - V6: "By noon on day 9 the attacker had touched 9 groups of machines; on 14 of the 21 hosts a never-seen
    process started right after the logon. Isolate G049 and G054 first."
  - Process tab: "This is one of those hosts. Three minutes after U8946 logged on from C17693, eight processes this
    machine had never run started."
- Scale each crop to the slide's full width so the chart text stays readable from the back of the room
  (11: larger axis labels).
