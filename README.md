# Manufacturing Bottleneck Analysis Agent

A learning and portfolio project that analyzes **fictional** production data from a five-station line: Cutting, Welding, Painting, Assembly, Packaging.

**Status: Milestone 5, in progress.** The app validates the data, calculates metrics for each station, ranks them and explains the likely bottleneck. It also has a working agent loop, driven by a free **simulated** AI by default. An option to use Claude has completed two real investigations. Every number in them was correct, but three comparisons written in sentences were wrong. Python now checks comparisons too; that improvement has been tested with simulated replies, **not yet with the real AI**.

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

Fictional example files to try:

| File | Shows |
|---|---|
| `data/sample_production.csv` | A normal, valid file |
| `data/example_zero_production.csv` | A valid file with a shift that made nothing |
| `data/example_insufficient.csv` | A valid file with too little data to rank |
| `data/example_painting_bottleneck.csv` | A valid file with a different bottleneck |
| `data/example_invalid.csv` | A file that is rejected, with every problem listed |

## The agent

```
send the question, tool list and history to the model
  -> it asks for a tool: run it, display it, add the result to the history, repeat
  -> it gives an answer: stop
  -> 10 steps used: stop, with no conclusion
```

**The AI is simulated.** `FakeModel` follows fixed rules and is not intelligent. It exists so that the loop and tools can be tested for free. It learns everything from tool results, so different data leads to a different investigation.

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

- Before each call, the app works out the most it could cost and stops if the investigation could pass **$0.05**.
- Automatic retries are off, so one failure means one attempt.
- Replies are limited to 4,000 tokens and investigations to 10 steps.
- Costs shown are estimates based on prices checked on 2026-12-22, set in `llm_client.py`. The Console shows the actual bill.

**Checking the AI's answer**

- **Python decides the bottleneck.** Its result is shown first. If the AI disagrees, the answer is marked and its suggestions are hidden.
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

Edit this file for a different line. If it is missing, or does not include every station in the data, downstream comparisons are marked `[CANNOT VERIFY]`.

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

**Ranking is withheld** if any station's capacity cannot be calculated, because that station could be the real bottleneck.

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

**Ties:** stations share a rank when their unrounded capacities match to within one part in a billion, which allows for tiny decimal storage errors.

**Root causes:** the app reports where the line is limited and which capacity inputs stand out. It does not claim why.

## Known limitations

Validation finds impossible data, not data that is merely wrong or suspicious. The app does not detect:

- A misspelled station name, which is treated as a separate station.
- Invalid dates, or the same date written in two formats.
- Shifts missing from the file, or a station with very few shifts compared with the others.
- Production slightly above the possible maximum, within the tolerance.

## Files

| File | Purpose |
|---|---|
| `main.py` | The command you run; prints the report |
| `data/sample_production.csv` | Fictional data: 5 stations, 5 days, 2 shifts |
| `data/example_*.csv` | Small fictional files that show validation |
| `config/production_sequence.json` | The physical order of the stations |
| `src/bottleneck_agent/data_loader.py` | Opens the CSV, applies the validation rules and returns a table |
| `src/bottleneck_agent/validation.py` | The rules, and the explanations users see |
| `src/bottleneck_agent/metrics.py` | The formulas |
| `src/bottleneck_agent/bottleneck.py` | Ranks stations and explains the likely bottleneck |
| `src/bottleneck_agent/comparisons.py` | Ranks stations on every metric and checks comparisons |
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
