# Manufacturing Bottleneck Analysis Agent

A learning and portfolio project that analyzes **fictional** production data from a five-station line: Cutting, Welding, Painting, Assembly, Packaging.

**Status: Milestone 2.** The app calculates metrics for each station, ranks them and explains the likely bottleneck. The AI agent is not built yet.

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
& $py -m pytest -v               # tests
```

## Formulas and units

Shift times are in **minutes** and cycle times in **seconds per unit**. Minutes are multiplied by 60 before being combined with a cycle time.

| Metric | Formula | Result |
|---|---|---|
| Run time | planned min - downtime min | minutes |
| Availability | run min / planned min | ratio |
| Performance | (ideal s/unit x units) / (run min x 60) | ratio |
| Quality | (units - scrapped) / units | ratio |
| OEE | availability x performance x quality | ratio |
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

## Known limitation

The loader checks that the columns exist, but not the values in them. Negative numbers can give wrong results, and a station with zero units in total stops the ranking with an error. Milestone 3 covers this.

## Files

| File | Purpose |
|---|---|
| `main.py` | The command you run; prints the report |
| `data/sample_production.csv` | Fictional data: 5 stations, 5 days, 2 shifts |
| `src/bottleneck_agent/data_loader.py` | Opens the CSV and checks its columns |
| `src/bottleneck_agent/metrics.py` | The formulas |
| `src/bottleneck_agent/bottleneck.py` | Ranks stations and explains the likely bottleneck |
| `tests/test_bottleneck.py` | Checks the ranking, ties and explanation |
| `tests/test_metrics.py` | Checks the formulas against hand-worked answers |
| `requirements.txt` | Packages to install |
| `pyproject.toml` | Project settings |
| `.gitignore` | Files Git should ignore |
