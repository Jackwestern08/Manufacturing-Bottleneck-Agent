# Technical reference

Detailed rules, formulas and assumptions behind the [project](../README.md). All example data is fictional.

## Terms on the dashboard

| Shown | Meaning |
|---|---|
| **Actual production** | Counted from the records. Finished good units are the good units that left the last station in the production sequence |
| **Estimated effective capacity** | What a station could make if it never waited. Not what was produced |
| **Cumulative station downtime** | Every station's stopped minutes added together, so overlapping stops count more than once |
| **Production-line downtime** | Not recorded: the data says how long each station stopped, but not when |

## Dashboard behavior

- **Uploads:** CSV files up to 5 MB, checked by the same rules as the command line. The page is available only on this computer, and Streamlit's usage statistics are turned off.
- **Improvement scenarios:** theoretical upper limits, not predictions. Each changes only what it names. The line's estimate is the lowest capacity of any station after the change, so improving one of two tied bottlenecks gains nothing. The shaded rows improve all tied stations together.
- **Withheld ranking:** the chart keeps production order, nothing is highlighted, no scenarios are shown and no AI can be started. Totals that are missing stations are labelled as partial.

## Example files

All fictional:

| File | Shows |
|---|---|
| `data/sample_production.csv` | A normal, valid file |
| `data/example_zero_production_full_line.csv` | A full line with a shift that made nothing, which can still be ranked |
| `data/example_zero_production.csv` | Valid rows, but two stations are missing, so nothing is ranked |
| `data/example_insufficient.csv` | Missing stations, and a station with unknown capacity |
| `data/example_painting_bottleneck.csv` | A valid file with a different bottleneck |
| `data/example_tied_bottlenecks.csv` | Two stations tied for the lowest capacity, for different reasons |
| `data/example_invalid.csv` | A file that is rejected, with every problem listed |

## Agent tools

The model can use only these five read-only tools:

| Tool | Returns |
|---|---|
| `get_station_metrics` | All metrics for every station, and the order of stations for each metric |
| `find_bottleneck` | The ranking, including ties, or the reason it was withheld |
| `get_downtime(station)` | Minutes by recorded reason |
| `get_cycle_times(station)` | Ideal, actual and percentage over ideal, overall and by shift |
| `get_quality(station)` | Scrap and quality, overall and by shift |

- **Safety:** any other tool name, unknown station or wrong argument is refused with an error the model can read. Nothing is run.
- **Tied bottlenecks:** all tied stations are named. The simulated AI examines the first two in detail, to stay within the step limit, and lists any it skipped.
- **Recorded reasons are not root causes:** "Robot fault" is what someone logged for a shift. It does not say why the robot failed, and each shift has room for only one reason.

## Spending protection

These rules apply to real AI only. The simulated AI is free.

- If Python cannot rank the data, the AI is never contacted: no key is needed, and the cost is zero.
- Before each call, the app works out the most it could cost and stops if the investigation could pass **$0.05**.
- Automatic retries are off, so one failure means one attempt.
- Replies are limited to 4,000 tokens and investigations to 10 steps.
- **In the dashboard**, a paid run needs Real AI selected, a box ticked and the button clicked. The box clears after every run and whenever the dataset changes.
- All paid runs since the dashboard was started may cost **$0.25** together, counted across every browser tab. Before a run, its full $0.05 is set aside. Failed calls that may have been billed are counted too. Restarting the app starts a new total.
- One investigation runs at a time, in the background. Clicking elsewhere, refreshing or double-clicking cannot stop it or start another.
- A result is shown only for the exact data and production sequence it came from. Choosing that dataset again shows it at no cost, until the app is closed.
- Costs are estimates based on prices checked on 2026-12-22, set in `llm_client.py`. The Claude Console shows the actual bill.
- The project uses its own key variable, `BOTTLENECK_ANTHROPIC_API_KEY`, because other tools may read and spend from the standard `ANTHROPIC_API_KEY`.

## Checking the AI's answer

- **Python decides the bottleneck.** Its result is shown first. If the AI disagrees, the answer is marked and its suggestions are hidden.
- **No AI wording is shown if the ranking is withheld.** The AI is skipped in that case. If an answer ever arrived anyway, only numbers confirmed by Python would be shown.
- **Every number is tied to a station and metric.** The AI fills in a form, and Python looks up exactly that value. A real number given for the wrong station is marked `[WRONG]`.
- **Comparisons are checked the same way.** The AI picks a station, a metric and a relation such as "lower than" or "furthest from ideal". Python works out the truth and writes the sentence.
- **The AI's own sentences are never marked as verified.** They appear in a separate section, even when the number beside them is correct.

| Label | Meaning |
|---|---|
| `[ok]` | Python calculated the same result |
| `[WRONG]` | Python calculated something else, which is shown |
| `[CANNOT VERIFY]` | There is not enough information, such as an unknown production sequence |
| `[unchecked comparison]` | A sentence that seems to compare things |
| `[unchecked cause]` | A sentence that seems to explain why something happened |

The two `unchecked` labels come from a list of words. They can miss a claim or flag a harmless sentence, so treat the whole section as unverified. Causes always stay unverified, because this data cannot prove them. Digits inside sentences are also flagged.

## Production sequence

"Downstream" depends on the physical order of the line, which the app never guesses from the order of CSV rows. It is set in `config/production_sequence.json`:

```json
{"sequence": ["Cutting", "Welding", "Painting", "Assembly", "Packaging"]}
```

Edit this file for a different line. Station names must match the CSV exactly, including capital letters.

| Data compared with the sequence | Result |
|---|---|
| A configured station has no data | Warning, and the ranking is withheld |
| A station is not in the sequence | Warning. Downstream claims cannot be verified |
| No station name matches the sequence | Warning, and the ranking is withheld: the data may be from a different line, or use different names. Each station's own metrics are still shown |
| There is no sequence file | Warning. Missing stations cannot be detected, and downstream claims cannot be verified |

## Validation rules

One problem rejects the whole file, and every problem found is listed with its row and column. Row numbers match Excel, with the header as row 1. The app never corrects or skips data.

| Check | Rejected when |
|---|---|
| Structure | a required column is missing or repeated, a row has too many or too few values, or there is no data |
| Missing values | a cell is blank (see the two exceptions below) |
| Numbers | text, NaN, infinity, a negative number, or a fraction of a unit |
| Planned time | 0 minutes |
| Downtime | longer than planned time, or equal to it while units were produced |
| Cycle times | 0 seconds |
| Production | more units than run time and actual cycle time allow, beyond the tolerance below |
| Scrap | more than units produced |
| Duplicates | the same date, shift and station appear twice |

Two blanks are allowed: `actual_cycle_time_sec` when no units were produced, and `downtime_reason` when downtime is 0.

**Impossible production** uses this limit:

```
maximum units = (planned min - downtime min) x 60 / actual cycle time in seconds
rejected if units produced > maximum units x 1.05 + 1
```

The 5% allows for rounded measurements, and the extra unit for a part already in progress when the shift began. The 5% is a judgement call, set by `OUTPUT_TOLERANCE` in `validation.py`. For cycle times under about 10 seconds, record decimals: rounding to a whole second can shift the result by more than 5%.

This check assumes one unit is processed at a time. If a station runs several machines in parallel, enter the average time between finished units as its cycle time.

**Zero-production shifts** are valid when scrap is also 0. Their planned time and downtime still count. A metric that cannot be calculated is shown as `n/a`, never as an invented number.

**Ranking is withheld** if a station in the production sequence has no data, or if any station's capacity cannot be calculated. That station could be the real bottleneck. Python then writes the conclusion and next steps itself.

**Downtime is not the same as unknown capacity.** A station that was down all shift lost production time, but that does not show how much it can make while running:

| Station | Downtime | Capacity |
|---|---|---|
| Down all the time | Known | Unknown |
| Had time to run, but made nothing | Known | Unknown, and the data does not say why it made nothing |
| Down part of the time, but made some units | Known | Can be calculated |
| No rows | Unknown | Unknown |

## Formulas and units

Shift times are in **minutes** and cycle times in **seconds per unit**. Minutes are multiplied by 60 before being combined with a cycle time.

| Metric | Formula | Result |
|---|---|---|
| Run time | planned min - downtime min | minutes |
| Availability | run min / planned min | ratio |
| Performance | (ideal s/unit x units) / (run min x 60) | ratio |
| Quality | (units - scrapped) / units | ratio |
| OEE | availability x performance x quality | ratio |
| Cycle time over ideal | (actual s/unit / ideal s/unit - 1) x 100 | percent |
| Effective capacity | (run min x 60 / actual s/unit) x quality / (planned min / 60) | good units per planned hour |

To combine shifts, the app totals the raw minutes and units first, then calculates the ratios. Average cycle times are weighted by units produced.

## Assumptions

**Effective capacity** estimates what a station could make if it never waited for another station. It assumes:

- Actual cycle time covers processing only. If your data includes waiting time, capacity will be understated.
- Downtime is the station's own stoppages (faults, changeovers, missing supplies), not waiting for a neighbouring station.
- Downtime, speed and scrap rates would stay the same if the station ran without waiting.

**Bottlenecks:** the station with the lowest effective capacity is the *likely* bottleneck. This assumes:

- The line is in series, so every unit visits every station once.
- Each station is one machine working on one unit at a time, making one product type.
- Scrapped units are discarded, not reworked.
- Scrap at later stations is small. Capacity counts good units leaving *that station*, not finished products.
- Averages are representative. A bottleneck can move between shifts, and averages hide that.

**Why not use the lowest OEE?** Performance falls when a station waits, so a fast station beside a slow one can have a low OEE without being the constraint.

**Ties:** stations share a rank when their unrounded capacities match to within one part in a billion, which allows for tiny decimal storage errors. The evidence marks a tied station as "longest" or "lowest" only if that is true compared with every other station, including the one it is tied with.

**Root causes:** the app reports where the line is limited and which capacity inputs stand out. It does not claim why.

## What validation does not detect

Validation finds impossible data, not data that is merely wrong or suspicious. The app does not detect:

- A misspelled station name, if no production sequence is configured.
- Invalid dates, or the same date written in two formats.
- Individual shifts missing from the file, or a station with very few shifts compared with the others.
- Production slightly above the possible maximum, within the tolerance.

## Files

| File | Purpose |
|---|---|
| `main.py` | The command you run; prints the report |
| `app.py` | The dashboard page: layout and colors only |
| `.streamlit/config.toml` | Dashboard theme and privacy settings |
| `data/sample_production.csv` | Fictional data: 5 stations, 5 days, 2 shifts |
| `data/example_*.csv` | Small fictional files that show validation |
| `config/production_sequence.json` | The physical order of the stations |
| `src/bottleneck_agent/dashboard.py` | Decides what the dashboard shows |
| `src/bottleneck_agent/investigation.py` | Runs the dashboard's AI investigations once, within the spending limits |
| `src/bottleneck_agent/insights.py` | Compares output with capacity, and estimates best-case improvements |
| `src/bottleneck_agent/data_loader.py` | Opens the CSV, applies the validation rules and returns a table |
| `src/bottleneck_agent/validation.py` | The rules, and the explanations users see |
| `src/bottleneck_agent/metrics.py` | The formulas |
| `src/bottleneck_agent/bottleneck.py` | Ranks stations and explains the likely bottleneck |
| `src/bottleneck_agent/comparisons.py` | Ranks stations on every metric and checks comparisons |
| `src/bottleneck_agent/completeness.py` | Decides whether to withhold the ranking, and writes the conclusion and next steps |
| `src/bottleneck_agent/sequence.py` | Reads the production sequence |
| `src/bottleneck_agent/tools.py` | The five tools, and the check that only they can run |
| `src/bottleneck_agent/agent.py` | The agent loop, step limit and step display |
| `src/bottleneck_agent/fake_model.py` | The simulated AI |
| `src/bottleneck_agent/llm_client.py` | Talks to Claude, and enforces the cost limit |
| `src/bottleneck_agent/answer_check.py` | Checks the real AI's answer against Python |
| `examples/step_limit_demo.py` | Shows a stuck agent being stopped |
| `tests/conftest.py` | Hides API keys from all tests and blocks internet access |
| `tests/test_llm_client.py` | Tests the Claude connection using simulated replies |
| `tests/test_answer_check.py` | Checks that wrong AI answers are caught |
| `tests/test_insufficient_data.py` | Checks incomplete data, and that it leads to no AI calls |
| `tests/test_dashboard.py` | Checks the dashboard's numbers, wording, uploads and page |
| `tests/test_investigation.py` | Checks that nobody pays by accident, and how findings are shown |
| `tests/test_insights.py` | Checks the chart, table, improvement estimates and data coverage |
| `tests/test_evidence_labels.py` | Checks that "longest" and "lowest" appear only where they are true |
| `tests/test_tied_bottlenecks.py` | Checks a realistic tie in every report, including the AI's answer form |
| `tests/test_comparisons.py` | Recreates the real AI's three mistakes, and checks comparisons |
| `tests/test_tools.py` | Checks the tools and refused requests |
| `tests/test_agent.py` | Checks the loop, simulated AI and `--investigate` |
| `tests/test_bottleneck.py` | Checks the ranking, ties and explanation |
| `tests/test_data_loader.py` | Checks each validation rule |
| `tests/test_zero_production.py` | Checks undefined metrics and withheld rankings |
| `tests/test_main.py` | Runs the whole app on the example files |
| `tests/test_metrics.py` | Checks the formulas against hand-worked answers |
| `DEMO.md` | Interview demonstration and technical walkthrough |
| `docs/images/` | Dashboard screenshots |
| `requirements.txt` | Packages to install |
| `pyproject.toml` | Project settings |
| `.gitignore` | Files Git should ignore |
