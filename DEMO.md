# Demo guide

For presenting the [Manufacturing Bottleneck Analysis Agent](README.md). All data is fictional, and all improvement gains are theoretical upper limits.

**Before you start:** open the dashboard, select "Typical week" and leave **Simulated AI** selected. It is free and contacts no AI service. Say clearly that it is simulated.

```powershell
$py = "$HOME\venvs\bottleneck-agent\Scripts\python.exe"
& $py -m streamlit run app.py
```

## 90-second demonstration

| Time | Show | Say |
|---|---|---|
| 0:00 | Executive summary | "A production line is only as fast as its slowest station. This tool finds that station from shift data. The data here is fictional. Welding is the likely bottleneck, at about 60 good units per planned hour." |
| 0:20 | Improvement scenarios | "Removing all of Welding's downtime could add 8.4 units an hour in theory. The largest recorded reason, wire feed jams, accounts for only 3 of those. That is a more realistic first target." |
| 0:40 | Press **Investigate** | "An AI agent can investigate too. This is a free simulation of the same workflow I built for Claude. The agent chooses what to check, but Python does all the math." |
| 0:55 | Python verification, then AI interpretation | "Every number and structured comparison is checked. The AI's own wording is kept apart and labelled as unverified." |
| 1:10 | Select "Not enough data" | "With stations missing, it refuses to name a bottleneck and doesn't call the AI. On a shop floor, a confident wrong answer is worse than 'I need more data.'" |

## Five-minute technical walkthrough

**0:00 - Problem and metric.** Show the station comparison for "Typical week".
- Packaging has the lowest OEE (38.7%) but the highest capacity (130.1). It is waiting, not limiting the line.
- That is why stations are ranked by effective capacity: run time divided by actual cycle time, times quality, per planned hour.

**1:00 - Data quality.** Select "File with errors", then "Not enough data".
- One impossible value rejects the whole file, and every problem is listed by row.
- Unknown is never treated as zero. A station that was down all shift lost time, but its capacity is unknown.

**1:50 - Line-level thinking.** Select "Two tied bottlenecks".
- Welding and Painting tie at 63.8, for different reasons.
- Improving one gains nothing. Making the largest single improvement at both reaches 70.9 in theory.

**2:40 - The agent.** Return to "Typical week" and press **Investigate**.
- The loop: the model requests a tool, Python runs it, and the result goes back to the model, for up to 10 steps.
- There are five read-only tools. The same loop runs the simulation or Claude, so it can be tested for free.

**3:30 - Verification.** Show the findings.
- The model fills in a structured form instead of writing an essay. Each number names its station and metric, so Python can recalculate exactly that value.
- In early live runs, Claude's numbers were right but some comparisons were wrong. I made comparisons structured and checkable, and turned the mistakes into regression tests.

**4:20 - Cost and reliability.**
- Before each call, the app estimates the worst-case cost and stops if it could pass $0.05. The dashboard also shares a $0.25 limit across tabs.
- Streamlit reruns its script on every click, so investigations run in a background thread. A refresh cannot interrupt or repeat a paid run.

**4:50 - Close.** "Next, I'd test it against real line data and compare its estimates with measured results."

## Questions and answers

**Why not use OEE to find the bottleneck?**
OEE includes performance, which falls when a station waits for others. A healthy station beside a slow one can have a low OEE. Effective capacity removes that effect, provided the recorded cycle time excludes waiting.

**Why use AI if Python finds the bottleneck?**
Python answers the fixed question: which station limits the line. The agent decides what to look at next and suggests what to check. It is optional, and the core result never depends on it.

**What makes it an agent rather than a chatbot?**
It chooses which tool to call, reads the result and decides its next step. It works in a loop with a goal, limited tools and a stopping rule.

**How do you handle hallucinations?**
I reduce what has to be trusted. Numbers and comparisons are structured, so Python can check them. Free text cannot be checked reliably, so it is labelled as unverified. If the AI names the wrong bottleneck, its suggestions are hidden.

**How do you know the calculations are right?**
Tests compare the formulas with hand-worked answers, and the example files contain known bottlenecks. The method is still a simplified model, so I would validate it against observations on a real line.

**How would you deploy this at a customer site?**
I would start on the shop floor: learn how downtime and cycle times are really recorded, confirm the production sequence, and run it beside the team's current method. Then I would connect their data source, add logins and agree on what data may be sent to an AI provider.

**What would break first with real data?**
Probably the assumptions: buffers between stations, parallel machines, several products, and cycle times that include waiting. Inconsistent downtime reasons would be next.

**Is the $0.25 limit a guarantee?**
No. It is an estimated limit based on published prices, and restarting the app resets it. Limits set in the provider account are the final protection.

**Did you use AI to build it?**
Yes. I used Claude Code to write much of the code. I set the requirements, approved each milestone and reviewed the results. Testing the live AI output myself revealed its wrong comparisons and its unsupported conclusion from incomplete data, which led to the main safeguards.

**What would you do differently?**
I would define how to evaluate the AI earlier, using many scenarios with known answers instead of a few manual live runs.

## Key decisions and trade-offs

| Decision | Benefit | Cost |
|---|---|---|
| Python calculates; the AI investigates | Repeatable, testable numbers | The AI is limited to questions the tools can answer |
| Rank by effective capacity, not OEE | A waiting station is not blamed | Relies on accurate cycle times |
| Withhold the ranking if data is missing | No false confidence | Users sometimes get no answer |
| Reject the whole file for one bad row | Errors cannot quietly change the result | Less convenient with messy data |
| Structured answers from the AI | Claims can be checked one by one | Less natural, and unusual insights may not fit |
| Simulated AI by default | Free, repeatable demos and tests | Does not show how a real model behaves |
| Set aside the full $0.05 before a paid run | Two tabs cannot overspend together | Can refuse a run that would have cost less |
| Streamlit on one computer | Fast to build and easy to demonstrate | Not ready for many users without more work |
