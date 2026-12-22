# Manufacturing Bottleneck Analysis Agent

A learning and portfolio project that analyzes **fictional** production data from a five-station line: Cutting, Welding, Painting, Assembly, Packaging.

**Status: Milestone 6 in progress.** The app runs from the command line. A dashboard in the browser shows the results, a capacity chart, a station comparison and improvement estimates; its AI investigation is still to come.

- **Validates** the data, and rejects a faulty file with every problem listed.
- **Ranks** the stations, explains the likely bottleneck and handles ties.
- **Withholds** the ranking if stations are missing or a capacity is unknown, and says what to do next.
- **Investigates** with an agent, using a free simulated AI by default or Claude if you choose.
- **Checks** Claude's numbers and comparisons in Python, and keeps them apart from Claude's own unverified wording.

**What live testing showed:** in early runs with Claude, every number was correct but some sentences were not. Claude misjudged comparisons between stations, and once suggested a likely bottleneck when there was too little data to name one. The comparison checks and the withheld-ranking rules were added because of this. A later live run on the tied example passed. A few successful runs do not prove that Claude is always right, so its own wording stays labelled as unverified.

## Setup (Windows PowerShell)

Run these from the project folder. The virtual environment is kept outside the project so that OneDrive does not sync it.

```powershell
py -3.12 -m venv "$HOME\venvs\bottleneck-agent"
& "$HOME\venvs\bottleneck-agent\Scripts\python.exe" -m pip install -r requirements.txt
```

## Run

```powershell
$py = "$HOME\venvs\bottleneck-agent\Scripts\python.exe"
& $py main.py                    # sample data
& $py main.py path\to\file.csv   # your own data, with the same columns
& $py main.py --investigate      # simulated AI investigation (free)
& $py main.py --investigate --real-ai   # Claude (costs money, needs a key)
& $py examples\step_limit_demo.py   # an agent being stopped at its limit
& $py -m pytest -v               # tests
```

### Dashboard

```powershell
& $py -m streamlit run app.py    # opens http://localhost:8501; press Ctrl+C to stop
```

Choose an example dataset or upload a CSV of up to 5 MB. Uploads follow the same validation rules as the command line. The page is available only on this computer, and Streamlit's usage statistics are turned off.

The page shows, from top to bottom:

- **Executive summary:** the likely bottleneck, or every tied one.
- **Capacity chart:** lowest first, bottlenecks in orange. Hover over a bar for details.
- **Actual output and estimated capacity:** both rates and their difference.
- **Production, downtime and bottleneck health:** the main numbers. Tied bottlenecks appear side by side.
- **Station comparison:** all metrics side by side.
- **Best-case improvement scenarios:** what the line could gain if a bottleneck had no downtime, ran at its ideal cycle time, or made no scrap. It also shows the gain from removing only the largest recorded downtime reason, so that is not confused with removing all downtime.

The scenarios are theoretical upper limits, not predictions. Each one changes one thing and assumes everything else stays the same. The line's estimate is the lowest capacity of any station after the change, so improving only one of two tied bottlenecks gains nothing. The shaded rows improve all tied stations together.

If the ranking is withheld, the chart keeps production order, nothing is highlighted, and no scenarios are shown. The page states the data coverage, such as 3 of 5 stations, and labels totals that are missing stations as partial.

| Shown | Meaning |
|---|---|
| **Actual production** | Counted from the records. Finished good units are the good units that left the last station in the production sequence |
| **Estimated effective capacity** | What a station could make if it never waited. Not what was produced |
| **Cumulative station downtime** | Every station's stopped minutes added together, so overlapping stops count more than once |
| **Production-line downtime** | Not recorded: the data says how long each station stopped, but not when |

### Example files

Fictional files to try:

| File | Shows |
|---|---|
| `data/sample_production.csv` | A normal, valid file |
| `data/example_zero_production_full_line.csv` | A full line with a shift that made nothing, which can still be ranked |
| `data/example_zero_production.csv` | Valid rows, but two stations are missing, so nothing is ranked |
| `data/example_insufficient.csv` | Missing stations, and a station with unknown capacity |
| `data/example_painting_bottleneck.csv` | A valid file with a different bottleneck |
| `data/example_tied_bottlenecks.csv` | Two stations tied for the lowest capacity, for different reasons |
| `data/example_invalid.csv` | A file that is rejected, with every problem listed |

## The agent

```
send the question, tool list and history to the model
  -> it asks for a tool: run it, display it, add the result to the history, repeat
  -> it gives an answer: stop
  -> 10 steps used: stop, with no conclusion
```

**The default AI is simulated.** `FakeModel` follows fixed rules and is not intelligent. It exists so that the loop and tools can be tested for free. It learns everything from tool results, so different data leads to a different investigation.

The model chooses what to look at; Python calculates every number. It can use only these five read-only tools:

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

## Using real AI

`--investigate --real-ai` sends the investigation to Claude Haiku 5.5. **It costs money.** Nothing else in this project contacts the API.

**Setup**

1. Create an API key in the [Claude Console](https://platform.claude.com), buy credits, and leave auto-reload off.
2. In Windows, search for "Edit environment variables for your account" and add a new user variable:
   - Name: `BOTTLENECK_ANTHROPIC_API_KEY`
   - Value: your key
3. Close and reopen VS Code so that it can see the variable.

Never put the key in a project file, a command or a chat. The project uses its own variable name because other tools, including Claude Code, may read and spend from the standard `ANTHROPIC_API_KEY`.

**Spending protection**

- If Python cannot rank the data, the AI is never contacted: no key is needed, and the cost is zero.
- Before each call, the app works out the most it could cost and stops if the investigation could pass **$0.05**.
- Automatic retries are off, so one failure means one attempt.
- Replies are limited to 4,000 tokens and investigations to 10 steps.
- Costs shown are estimates based on prices checked on 2026-12-22, set in `llm_client.py`. The Console shows the actual bill.

**Checking the AI's answer**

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

**Production sequence**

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

**Privacy:** station names, the production sequence, shift names, downtime reasons and calculated results are sent to Anthropic. Use fictional data only.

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

## Known limitations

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
| `requirements.txt` | Packages to install |
| `pyproject.toml` | Project settings |
| `.gitignore` | Files Git should ignore |
