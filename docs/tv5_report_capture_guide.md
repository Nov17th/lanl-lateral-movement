# TV5 report figure capture guide

Capture these figures only after the team has finalized the GUI and data exports. The matching `% fig:` comments in `.tex/visualization.tex` mark their intended locations. This guide defines the evidence to preserve; it does not prescribe a final crop or claim that the provisional local data are complete.

## Before capturing

1. Run the final dashboard with one consistent `LANL_OUT` build containing clean authentication days, the curated remote-edge table, and the alert/spread outputs used in the report. Confirm the selected days are present and that the V3 alert entity resolves in V4. Use real project data, not the synthetic integration rehearsal.
2. Pause the simulation at a recorded **relative day and hour**. LANL time is relative to the dataset start, not a calendar date. Record the start day, selected entity, SOC mode, and any alert's flagged and raised times. Do not advance the clock between two panels claimed to show the same moment.
3. Use one browser width and one appearance mode for a related figure sequence. Check that axes, legends, status text, and coverage warnings remain readable at the report's printed size. Keep warnings in frame whenever they qualify the displayed result.
4. Verify each caption and any reported count against the final export before placing the image in `Figure/`. A present Parquet partition alone does not establish complete capture or deduplication. Do not treat a heatmap maximum or first-visit marker as proof of compromise.

## Required material

| Planned file in `Figure/` | Capture | Point the caption should make |
| --- | --- | --- |
| `tv5_dashboard_shell.png` | One full dashboard state with the title, horizontal navigation, simulated day/hour, Play/Pause, time-settings control, SOC mode, and a real active view. A paused clock makes the state reproducible. | The clock and SOC mode are shared controls above the investigation views. |
| `tv5_v2_activity.png` | V2 at day 4 09:00 with Start day 3 and accounts U1723/U748, if the final clean build supports the example. Show both aligned history/current panels, common count scale and outlined newly active hours. Capture the two count columns in Hourly evidence as a second panel if needed; keep the gray/zero explanation. | U1723's recent 12–17h activity has no observed historical counterpart, while its 08h activity increases from a historical count of 4 to 79 in the proposed example. U748 has no new hours in that example; verify every count against the final build. |
| `tv5_v4_profile.png` | At day 4 09:00 in On duty mode, capture C17693 and C148 as labelled host panels if final days 1–4 are complete. Include the two remote-direction cards, distinct peer counts, outbound account tables and familiar-source column. Use a small timeline/hover inset to show direction and `auth_type=NTLM`; retain any coverage warning. | C17693 is reported as outbound-only while C148 has incoming logons from C17693. Account source-machine context supports triage; NTLM is contextual and not a score. Verify the proposed counts against the final clean build. |
| `tv5_alert_to_profile.png` | Two labeled panels: selected V3 alert with entity and flagged/raised hour, then V4 opened through that alert. Use the same clock moment or explicitly state a later one. Include the V4 alert-context caption. | The handoff preserves the entity and does not expose the alert before its hour closes. |
| `tv5_c17693_replay.png` | Three labeled panels from **one verified C17693 replay**: V3 alert, V4 profile reached from that alert, then V5 spread evidence used to prioritize containment. Preserve the time and identity in each panel, along with any data-coverage warning. | A chronological analyst path from alert to evidence to a containment choice. TV1/TV3 must verify the scenario narrative and numbers against the final build. |

For V2, a separate small inset is useful only if the final paper discusses missing partitions: select a day range with a known missing clean-auth partition and show the warning plus gray/unknown cells. Keep it separate from the fully covered example so readers do not mistake an incomplete matrix for ordinary zero activity.

For the C17693 replay, first find a final-build V3 alert whose entity links to C17693 and whose clean-auth and curated-edge history cover the chosen time. Record the precise alert identifier and time before navigating. Use V3's `Open profile` for V4, then return to the same V3 alert and use `Trace spread` for V5; avoid manually selecting a different account or host for a later panel. If the final exports do not support a consistent chain, tell TV1 and TV3 and leave the scenario figure pending rather than constructing a composite from unrelated states.

Crop only after the GUI is stable. Remove browser chrome and unused blank space, but retain the visible control context, labels, legends, and limiting warnings. Name files as above, add `\includegraphics` and captions at the marked report locations, and state the selected day/hour and data build in each caption. The report text should explain the decision that the screenshot supports rather than repeat every label on screen.
