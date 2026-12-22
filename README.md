# Manufacturing Bottleneck Analysis Agent

Finds the station that limits a production line, estimates what fixing it could be worth, and uses an AI agent to investigate, with **every number and structured comparison from the AI checked by Python**.

> **All production data in this project is fictional.** Improvement figures are theoretical upper limits, not results achieved in a factory.

![Dashboard showing Welding as the likely bottleneck, with a capacity chart for five stations](docs/images/executive-summary.png)

[Interview demo and technical walkthrough](DEMO.md) | [Formulas, rules and assumptions](docs/REFERENCE.md)

## The problem

A production line can go no faster than its slowest station, so improving any other station adds no output. Finding that station is harder than it looks:

- **OEE (overall equipment effectiveness) can mislead.** In the sample data, Packaging has the *lowest* OEE (38.7%) but the *highest* capacity. It is mostly waiting for slower stations.
- **Shift data is messy.** Missing stations or impossible values can point to the wrong answer.
- **AI can sound right and be wrong.** A confident but incorrect recommendation costs money on a shop floor.

This project ranks stations by **effective capacity**: the good units each could make per planned hour if it never had to wait.

## Key features

- **Bottleneck ranking** with supporting evidence, including ties
- **Improvement scenarios** that show the effect on the whole line, not just one station
- **AI investigation** using a free simulation or Claude Haiku 5.5
- **Refusal to guess:** the ranking is withheld, with reasons and next steps, if the data is incomplete
- **CSV upload** with strict validation that lists every problem by row and column
- **Dashboard and command line** built on the same calculations

**Technologies:** Python 3.12, pandas, Streamlit with ECharts, the Anthropic API (tool calling and structured outputs) and pytest.

## Example results

From the fictional sample week. Capacities are estimates in good units per planned hour.

| Question | Result |
|---|---|
| Likely bottleneck | Welding, at 59.8 |
| Next constraint | Painting, at 76.8 |
| Actual output | 55.7, which is 6.9% below the line's estimated capacity |
| Theoretical gain if Welding had no downtime at all | +8.4 |
| Theoretical gain without the largest recorded reason, "Wire feed jam" | +3.0 |

![Station comparison table and theoretical improvement scenarios](docs/images/station-comparison.png)

**Potential business value:** the analysis points effort at the one station that limits output, separates a realistic target (one downtime reason) from an ideal one (all downtime), and shows when a fix would not help the line. These benefits have not been measured in a real factory.

### When the answer is less simple

**Tied bottlenecks.** Welding and Painting limit the line equally, so improving only one gains nothing.

![Two tied bottlenecks highlighted in the capacity chart](docs/images/tied-bottlenecks.png)

<details>
<summary>Improvement scenarios for the tied stations</summary>

![Scenarios showing no line gain unless both tied stations improve](docs/images/tied-scenarios.png)

</details>

**Insufficient data.** Two stations are missing and one made nothing. The app names no bottleneck and does not contact the AI.

![Ranking withheld, with reasons, known facts and next steps](docs/images/insufficient-data.png)

## How the AI agent works

```mermaid
flowchart LR
    A[CSV] --> B[Validate]
    B --> C[Python metrics<br>and ranking]
    C -->|Data incomplete| D[Withhold ranking<br>No AI call]
    C -->|Data complete| E[AI agent]
    E <-->|Requests and results| F[Five read-only<br>Python tools]
    E --> G[Structured answer]
    G --> H[Python checks<br>each claim]
    H --> I[Results, with AI wording<br>marked unverified]
```

The agent works in a loop. The model asks for a tool, Python runs it and returns the result, and the model decides what to look at next. It stops when it has an answer or after 10 steps. It chooses *what to investigate*, but never does the calculations.

The default **simulated AI** follows fixed rules. It is not intelligent; it demonstrates and tests the full workflow for free.

![Simulated AI investigation with Python verification and unverified interpretation shown separately](docs/images/ai-investigation.png)

*This screenshot shows the simulated AI, not Claude.*

## Verification and safeguards

| Risk | Safeguard |
|---|---|
| Wrong numbers | The AI ties each number to a station and metric. Python recalculates it and marks it correct or wrong |
| Wrong comparisons | The AI picks from fixed relations, such as "lower than". Python checks them and writes the sentences |
| Wrong bottleneck | Python's result always comes first. If the AI disagrees, its suggestions are hidden |
| Persuasive wording | The AI's own sentences appear separately and are labelled "not verified" |
| Unsupported causes | Recorded downtime reasons are treated as log entries, never as confirmed root causes |
| Unexpected actions | Only five read-only tools exist. Any other request is refused |
| Overspending | Estimated limits of $0.05 per investigation and, in the dashboard, $0.25 per launch across all tabs |
| Paying twice | One run at a time, a new confirmation for each paid run, and no automatic retries |
| Leaked API key | Read only from an environment variable, and never displayed or saved |

**What live testing taught me:** in early command-line runs, Claude's numbers were correct, but it misjudged comparisons between stations. It also once suggested a likely bottleneck from too little data. The comparison checks and withheld rankings were added in response, and those mistakes became regression tests. A later live run passed, but a few successful runs do not prove that the AI is always right.

The project has **451 automated tests**. They hide API keys and block internet access, so running them cannot spend money.

## Installation

You need Windows and Python 3.12. In PowerShell, from the project folder:

```powershell
py -3.12 -m venv "$HOME\venvs\bottleneck-agent"
$py = "$HOME\venvs\bottleneck-agent\Scripts\python.exe"
& $py -m pip install -r requirements.txt
```

## Usage

```powershell
& $py -m streamlit run app.py    # dashboard at http://localhost:8501; Ctrl+C to stop
& $py main.py                    # command-line report on the sample data
& $py main.py path\to\file.csv   # your own data, with the same columns
& $py main.py --investigate      # simulated AI investigation (free)
& $py -m pytest                  # tests
```

In a new terminal, set `$py` again first. The dashboard includes seven example datasets, covering ties, missing stations and a rejected file. For a different line, edit `config/production_sequence.json`.

### Using real AI

This is optional and **costs money**. Station names, the production sequence, shift names, downtime reasons and calculated results are sent to Anthropic, so use fictional data only.

1. Create an API key in the [Claude Console](https://platform.claude.com), buy credits and leave auto-reload off.
2. In Windows, open "Edit environment variables for your account". Add a variable named `BOTTLENECK_ANTHROPIC_API_KEY` with your key as its value.
3. Reopen your terminal or VS Code. Then choose **Real AI** in the dashboard, or run:

```powershell
& $py main.py --investigate --real-ai
```

Never put the key in a project file, a command or a chat. Displayed costs are estimates based on prices checked on 2026-12-22. The Claude Console shows the actual bill.

## Limitations

- **Simple line model:** one product, one unit at a time per station, stations in series, and no rework or buffers.
- **Averages:** a bottleneck that moves between shifts can be hidden.
- **No confirmed causes:** the data shows where the line is limited, not why.
- **Theoretical gains:** each scenario removes one loss completely and holds everything else constant.
- **Unverified AI wording:** Python checks structured claims, not free text.
- **Local use:** there is no login, database or live machine connection. Investigation history lasts until the app is closed.

## Future improvements

- Detect bottlenecks that shift over time
- Model buffers, parallel machines and several products
- Read data from a manufacturing execution system (MES) or machine sensors
- Compare estimates with measured results after a real improvement
- Score the AI across many scenarios with known answers
