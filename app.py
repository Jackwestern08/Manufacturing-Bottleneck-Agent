"""The dashboard page. Start it from the project folder with:

    streamlit run app.py

Streamlit runs this whole file again after every click. It only draws: what to
show is decided in src/bottleneck_agent/dashboard.py.
"""

from html import escape
from pathlib import Path

import streamlit as st

from bottleneck_agent.agent import MAX_STEPS
from bottleneck_agent.answer_check import Claim, Review, visible_interpretation
from bottleneck_agent.comparisons import METRICS, show

from bottleneck_agent.dashboard import (
    BOTTLENECK_SERIES,
    EXAMPLES,
    OTHER_SERIES,
    Card,
    Coverage,
    Dashboard,
    build_dashboard,
    load_upload,
)
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.insights import ASSUMPTIONS
from bottleneck_agent.investigation import (
    LAUNCH_LIMIT_USD,
    RUN_LIMIT_USD,
    Investigator,
    Run,
    Usage,
    describe_step,
    fingerprint,
    shared_investigator,
)
from bottleneck_agent.sequence import SequenceError, load_sequence
from bottleneck_agent.validation import DataValidationError

PROJECT = Path(__file__).parent
SEQUENCE_FILE = PROJECT / "config" / "production_sequence.json"

SIMULATED, REAL = "Simulated AI (free)", "Real AI: Claude Haiku 5.5 (paid)"

ORANGE, GREY = "#C2410C", "#7C8E9D"  # orange is used only for bottlenecks

STYLE = """
<style>
.banner { background: #12304A; color: #FFFFFF; border-radius: 8px; padding: 12px 20px; display: flex;
          flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 4px 20px; }
.banner h1 { color: #FFFFFF; font-size: 1.35rem; font-weight: 650; margin: 0; padding: 0; }
.banner span { color: #D5DFE8; font-size: 0.88rem; overflow-wrap: anywhere; }
.heading { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px; margin-top: 8px; }
.heading h2 { font-size: 1.05rem; font-weight: 650; margin: 0; padding: 0; color: #12304A; }
.heading span { color: #56646F; font-size: 0.85rem; }
.cards { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.cards.narrow { grid-template-columns: repeat(auto-fit, minmax(100px, 1fr)); gap: 8px; }
.cards.narrow .card { padding: 9px 10px; }
.cards.wide { grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); }
.card { background: #FFFFFF; border: 1px solid #DCE2E8; border-left: 4px solid #8FA1B1;
        border-radius: 6px; padding: 9px 14px; overflow-wrap: anywhere; }
.card.highlight { border-left-color: #C2410C; background: #FFF7F2; }
.card .label { font-size: 0.8rem; font-weight: 600; color: #465561; }
.card .value { font-size: 1.4rem; font-weight: 700; line-height: 1.25; color: #12304A; }
.card.highlight .value { color: #B03A0A; }
.st-key-chart { background: #FFFFFF; }
.card .unit { display: inline-block; line-height: 1.3; font-size: 0.78rem; font-weight: 400; color: #56646F; }
.card .short { font-size: 0.8rem; color: #465561; line-height: 1.3; }
.tag { display: inline-block; background: #FFF3D6; color: #6B4700; border: 1px solid #E5C67A;
       border-radius: 4px; padding: 0 6px; font-size: 0.74rem; font-weight: 600; margin-top: 3px; }
.notice { border-radius: 6px; padding: 10px 16px; border-left: 5px solid #B7791F; background: #FFF9E8;
          color: #1B2733; font-size: 0.92rem; overflow-wrap: anywhere; }
.notice.stop { border-left-color: #B42318; background: #FEF3F2; }
.notice h2 { font-size: 1.05rem; margin: 0 0 2px; padding: 0; }
.notice h3 { font-size: 0.88rem; margin: 0 0 2px; padding: 0; }
.notice ul { margin: 0 0 0 16px; padding: 0; }
.columns { display: grid; gap: 8px 24px; margin-top: 8px;
           grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
.grid { width: 100%; border-collapse: collapse; background: #FFFFFF; font-size: 0.86rem; }
.grid th { text-align: left; background: #12304A; color: #FFFFFF; padding: 6px 12px; }
.grid td { border-bottom: 1px solid #DCE2E8; padding: 6px 12px; vertical-align: top;
           overflow-wrap: anywhere; }
.grid tr.strong td { background: #EAF0F5; font-weight: 600; }
.problems td:nth-child(2), .scenarios td:nth-child(3), .scenarios td:nth-child(6) { white-space: nowrap; }
.st-key-investigate { background: #FFFFFF; }
.stamp { display: inline-block; border-radius: 4px; padding: 1px 8px; font-size: 0.74rem; font-weight: 700;
         color: #FFFFFF; background: #1F4E79; }
.stamp.unverified { background: #FFFFFF; color: #6B4700; border: 1px dashed #B7791F; }
.words { background: #FFFFFF; border: 1px dashed #B7791F; border-radius: 6px; padding: 10px 16px;
         font-size: 0.88rem; overflow-wrap: anywhere; }
.words h3 { font-size: 0.88rem; margin: 8px 0 2px; padding: 0; }
.words ul { margin: 0 0 0 16px; padding: 0; }
.checks td:first-child { overflow-wrap: break-word; }
.steps { margin: 0; padding: 0 0 0 20px; font-size: 0.88rem; }
ul.steps { list-style: none; padding: 0; }
.jump { font-size: 0.9rem; color: #1F4E79; font-weight: 600; }
.about dt { font-weight: 600; font-size: 0.88rem; margin-top: 6px; }
.about dd { margin: 0; font-size: 0.86rem; color: #465561; }
</style>
"""


# --- Drawing ----------------------------------------------------------------
# Station names come from uploaded files. escape() turns them into plain text,
# so a file cannot add links, images or code to the page.


def draw_banner(dataset: str, coverage: Coverage | None = None) -> None:
    details = dataset if coverage is None else f"{dataset} | Data coverage: {coverage.text}"
    st.html(
        '<div class="banner"><h1>Manufacturing Bottleneck Dashboard</h1>'
        f"<span>{escape(details)}</span></div>"
    )


def draw_heading(title: str, subtitle: str = "") -> None:
    st.html(f'<div class="heading"><h2>{escape(title)}</h2><span>{escape(subtitle)}</span></div>')


def draw_cards(cards: list[Card], size: str = "") -> None:
    boxes = ""
    for card in cards:
        boxes += (
            f'<div class="card{" highlight" if card.highlight else ""}">'
            f'<div class="label">{escape(card.label)}</div>'
            f'<div class="value">{escape(card.value)} <span class="unit">{escape(card.unit)}</span></div>'
            f'<div class="short">{escape(card.short)}</div>'
        )
        if card.partial:
            boxes += f'<div class="tag">{escape(card.partial)}</div>'
        boxes += "</div>"
    st.html(f'<div class="cards {size}">{boxes}</div>')


def draw_grid(headings: list[str], rows: list[list[str]], strong: int | None = None, name="") -> None:
    """A small static table. Rows from number strong onward are emphasized."""
    head = "".join(f"<th>{escape(text)}</th>" for text in headings)
    body = ""
    for number, row in enumerate(rows):
        cells = "".join(f"<td>{escape(text)}</td>" for text in row)
        body += f"<tr{' class="strong"' if strong is not None and number >= strong else ''}>{cells}</tr>"
    st.html(f'<table class="grid {name}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>')


def draw_notice(text: str) -> None:
    st.html(f'<div class="notice">{escape(text)}</div>')


def draw_withheld(withheld: dict, coverage: Coverage) -> None:
    summary = f"No station is identified as the bottleneck. Data coverage: {coverage.text}."
    parts = ""
    for title, items in [
        ("Why", withheld["reason"].split("\n")),
        ("What the data does show", withheld["what_the_data_shows"]),
        ("Next steps", withheld["next_steps"]),
    ]:
        rows = "".join(f"<li>{escape(item)}</li>" for item in items)
        parts += f"<div><h3>{title}</h3><ul>{rows}</ul></div>"
    st.html(
        f'<div class="notice stop"><h2>Bottleneck ranking withheld</h2>{escape(summary)}'
        f'<div class="columns">{parts}</div></div>'
    )


def draw_rejected(error: DataValidationError) -> None:
    count = len(error.problems)
    st.html(
        '<div class="notice stop"><h2>This file was rejected</h2>'
        f"{count} problem{'' if count == 1 else 's'} found. Nothing was calculated, because one "
        "wrong row could point to the wrong bottleneck. Fix the rows below and try again. Row "
        "numbers match Excel: the header is row 1.</div>"
    )
    rows = [
        ["Whole file" if item.row is None else str(item.row), item.column, item.message]
        for item in error.problems
    ]
    draw_grid(["Row", "Column", "Problem"], rows, name="problems")


def draw_chart(dashboard: Dashboard) -> None:
    ranked = dashboard.withheld is None
    if ranked:
        order = "Lowest first."
    elif dashboard.coverage.expected is None:
        order = "Not ranked. Shown in file order."
    else:
        order = "Not ranked. Shown in production order."
    draw_heading(
        "Estimated capacity by station",
        f"{order} Good units per planned hour if the station never had to wait.",
    )
    details = ["Capacity", "Cycle time", "Downtime", "Availability", "Quality", "OEE"]
    series = [
        {
            "type": "bar",
            "name": name,
            "stack": "capacity",  # one bar per station; each station uses only one series
            "barMaxWidth": 22,
            "itemStyle": {"color": color},
            "encode": {"x": name, "y": "Station", "tooltip": details},
            "label": {"show": True, "position": "right", "formatter": "%.1f"},
        }
        for name, color in [(BOTTLENECK_SERIES, ORANGE), (OTHER_SERIES, GREY)]
        if dashboard.chart[name].notna().any()
    ]
    if dashboard.status == "withheld":
        takeaway = "Estimated capacity by station in production order, not ranked"
    else:
        takeaway = "Estimated capacity by station, lowest first"
    with st.container(border=True, key="chart"):
        st.echarts_chart(
            {
                "animation": False,  # show the final values at once
                "dataset": {"source": dashboard.chart},
                "tooltip": {"trigger": "item"},
                "legend": {"show": len(series) > 1, "top": 0, "right": 0},
                "grid": {"left": 8, "right": 48, "top": 26, "bottom": 4, "containLabel": True},
                "xAxis": {"type": "value", "min": 0},
                "yAxis": {"type": "category", "inverse": True, "axisTick": {"show": False}},
                "series": series,
            },
            height=62 + 32 * len(dashboard.chart),
            alt=takeaway,
            key="capacity_chart",
        )


def draw_table(dashboard: Dashboard) -> None:
    number = st.column_config.NumberColumn
    if "Role" in dashboard.table:
        subtitle = "Bottlenecks are shaded. Click a heading to sort."
    else:
        subtitle = "Not ranked. Click a heading to sort."
    if dashboard.coverage.missing:
        subtitle += f" Partial: {dashboard.coverage.text}."
    draw_heading("Station comparison", subtitle)

    def shade(row):
        is_bottleneck = str(row.get("Role", "")).startswith("Bottleneck")
        return ["background-color: #FFE9DC" if is_bottleneck else ""] * len(row)

    table = dashboard.table.copy()
    ratios = ["Availability", "Performance", "Quality", "OEE"]
    table[ratios] *= 100  # shown as percentages with one decimal, like the cards
    st.dataframe(
        table.style.apply(shade, axis=1),
        hide_index=True,
        placeholder="n/a",
        alt="Metrics for every station",
        column_config={
            "Station": st.column_config.TextColumn(pinned=True),
            "Rank": number(help="1 is the lowest capacity. Tied stations share a rank."),
            "Capacity": number("Capacity (good/hr)", format="%.1f", help="Estimated, not actual."),
            "Cycle time": number("Cycle time (s)", format="%.1f"),
            "Ideal cycle": number("Ideal cycle (s)", format="%.1f"),
            "Downtime": number("Downtime (min)", format="%,.0f"),
            "Availability": number(format="%.1f%%", help="Share of planned time it could run."),
            "Performance": number(
                format="%.1f%%", help="Pace compared with the ideal. Waiting lowers it."
            ),
            "Quality": number(format="%.1f%%", help="Share of its units that were good."),
            "OEE": number(format="%.1f%%", help="Availability x performance x quality."),
            "Scrap": number("Scrap (units)", format="%,.0f"),
        },
    )


def draw_scenarios(dashboard: Dashboard) -> None:
    draw_heading(
        "Best-case improvement scenarios",
        "Theoretical estimates in good units per planned hour. These are upper limits: "
        "everything not named in a row stays the same.",
    )
    rows = [
        [
            " + ".join(item.stations),
            item.change,
            f"{item.removed_min:,.0f} of {item.downtime_min:,.0f} min" if item.removed_min else "-",
            "-" if item.station_capacity is None else f"{item.station_capacity:.1f}",
            f"{item.line_capacity:.1f}",
            item.gain_text,
            " and ".join(item.limited_by),
        ]
        for item in dashboard.all_scenarios
    ]
    tied = dashboard.status == "tied"
    draw_grid(
        [
            "Station",
            "If it had...",
            "Downtime eliminated",
            "Station capacity",
            "Line capacity",
            "Line gain",
            "Then limited by",
        ],
        rows,
        strong=sum(len(item.stations) == 1 for item in dashboard.all_scenarios) if tied else None,
        name="scenarios",
    )
    if tied:
        draw_notice(
            "These stations are tied, so improving only one does not raise the line's capacity. "
            "The shaded rows improve all of them together."
        )
    items = "".join(f"<li>{escape(text)}</li>" for text in dashboard.first_checks)
    st.html(
        '<div class="notice"><h3>Where to look first (recorded reasons are not confirmed root causes)</h3>'
        f"<ul>{items}</ul></div>"
    )


# --- AI investigation --------------------------------------------------------
# The AI's words are escaped like the names in a file: they are only plain text.


def begin_investigation(investigator: Investigator, data, sequence, dataset, ticket, box) -> None:
    """Runs only when the button is clicked, with the data shown beside that button."""
    real = st.session_state.get("ai") == REAL
    if real and not st.session_state.get(box):
        refused = "Tick the box to confirm the cost first. Nothing was started."
    else:
        refused = investigator.start(data, sequence, dataset, real, ticket)
    st.session_state["refused"] = refused


def draw_investigation(dashboard: Dashboard, data, sequence, dataset: str) -> None:
    investigator = shared_investigator()
    code = fingerprint(data, sequence)
    st.html('<div id="ai-investigation"></div>')
    draw_heading("AI investigation", "The AI chooses what to look at. Python calculates and checks.")

    if dashboard.withheld:
        draw_notice(
            "AI investigation is not available for this data. Python cannot rank the stations, so "
            "an AI could only guess. No AI is contacted. Cost: $0."
        )
        draw_history(investigator, code)
        return

    draw_controls(investigator, data, sequence, dataset, code)
    if investigator.current:
        draw_progress(investigator.current)

    results = investigator.finished_for(code)
    if results:
        run = results[0]
        if len(results) > 1:
            run = st.selectbox(
                "Investigations of this data",
                results,
                format_func=lambda item: f"{run_name(item)}, {item.started:%H:%M:%S}",
                key=f"shown_{code}_{len(results)}",  # a new result is shown first
            )
        draw_run(run, dashboard, investigator)
    draw_history(investigator, code)


def draw_controls(investigator: Investigator, data, sequence, dataset: str, code: str) -> None:
    ticket = len(investigator.runs)
    # A new name gives a new, empty box after every run and for every dataset.
    box = f"confirm_{code}_{ticket}"
    ready = investigator.current is None

    with st.container(border=True, key="investigate", gap="small"):
        choice = st.radio(
            "Which AI should investigate?",
            [SIMULATED, REAL],
            captions=[
                "Follows fixed rules on this computer. It is not a real AI.",
                f"Costs at most about ${RUN_LIMIT_USD:.2f} each time, usually much less.",
            ],
            horizontal=True,
            key="ai",
        )
        if choice == REAL:
            ready = draw_payment(investigator, code, box) and ready
        st.button(
            "Investigate",
            type="primary",
            icon=":material/search:",
            width=260,
            disabled=not ready,
            on_click=begin_investigation,
            args=(investigator, data, sequence, dataset, ticket, box),
        )
        if refused := st.session_state.pop("refused", None):
            draw_notice(refused)


def draw_payment(investigator: Investigator, code: str, box: str) -> bool:
    """Explain the cost and ask for confirmation. Return True if a paid run may start."""
    from bottleneck_agent import llm_client  # loaded only if someone chooses real AI

    spending = investigator.spending
    try:
        llm_client.read_api_key()
    except llm_client.SetupError as error:
        draw_notice(f"{str(error).splitlines()[0]} The README explains how. Nothing was sent.")
        return False
    if not spending.can_start():
        draw_notice(
            f"The ${LAUNCH_LIMIT_USD:.2f} limit for this launch leaves no room for another "
            "investigation. Restart the app only if you want to allow more spending."
        )
        return False

    st.caption(
        f"API key found. Station names and calculated results are sent to Anthropic, so use "
        f"fictional data only. Used since the app started: \\${spending.spent_usd:.4f} of "
        f"\\${LAUNCH_LIMIT_USD:.2f}, shared by all tabs."
    )
    if any(run.real for run in investigator.finished_for(code)):
        draw_notice("Real AI already investigated this data. The result is below. A new run costs more.")
    return st.checkbox("I understand that this investigation costs money", key=box)


@st.fragment(run_every=0.5)
def draw_progress(run: Run) -> None:
    """Redraws only itself, twice a second. It looks at the investigation, never starts one."""
    if run.finished:
        st.rerun()  # draw the whole page once more, now with the result
    steps = list(run.steps)
    with st.status(f"Investigating {run.dataset}", expanded=True):
        st.progress(
            min(len(steps) / MAX_STEPS, 1.0),
            text=f"{len(steps)} steps done, at most {MAX_STEPS}. You can keep using the page.",
        )
        done = "".join(f"<li>\u2713 {escape(describe_step(step))}</li>" for step in steps)
        st.html(f'<ul class="steps">{done}<li>... Waiting for the AI\'s next step</li></ul>')


def run_name(run: Run) -> str:
    return f"{run.number}. {'Real AI' if run.real else 'Simulated AI'}"


def draw_run(run: Run, dashboard: Dashboard, investigator: Investigator) -> None:
    kind = "Claude Haiku 5.5" if run.real else "SIMULATED: fixed rules, not a real AI"
    draw_heading("Findings", f"{kind}. Investigation {run.number}, started at {run.started:%H:%M:%S}.")
    if run.review:
        draw_cards(finding_cards(run.review, dashboard), "wide")
        if not run.review.agrees:
            draw_notice("The AI disagrees with Python. Use Python's result, not the AI's.")
    else:
        draw_notice(run.problem)

    draw_usage(run, investigator)
    if run.review:
        draw_evidence(run.review)
    if dashboard.recommendations:
        draw_heading("Recommended checks", "Written by Python from its own numbers. Gains are theoretical.")
        draw_grid(
            ["Station", "What to do", "Why", "Line gain (good units/hr)"],
            [[item.station, item.action, item.basis, item.gain] for item in dashboard.recommendations],
            name="checks",
        )
    if run.review:
        draw_interpretation(run.review)
    with st.expander(f"Investigation steps ({len(run.steps)})"):
        items = "".join(f"<li>{escape(describe_step(step))}</li>" for step in run.steps)
        st.html(f'<ol class="steps">{items}</ol>')


def finding_cards(review: Review, dashboard: Dashboard) -> list[Card]:
    correct = sum(claim.problem is None for claim in review.claims)
    true = sum(finding.status == "ok" for finding in review.comparisons)
    named = " and ".join(review.ai_stations) or "None named"
    return [
        dashboard.summary[0],  # Python's own result always comes first
        Card(
            "The AI's answer",
            named,
            "",
            short="Agrees with Python" if review.agrees else "DISAGREES with Python: do not use",
        ),
        Card(
            "Checked by Python",
            f"{correct + true} of {len(review.claims) + len(review.comparisons)}",
            "",
            unit="claims correct",
            short=f"Numbers: {len(review.claims)}. Comparisons: {len(review.comparisons)}",
        ),
    ]


def cost_text(usage: Usage) -> str:
    extra = f" + up to ${usage.unconfirmed_usd:.4f}" if usage.unconfirmed_usd else ""
    return f"${usage.cost_usd:.4f}{extra}"


def draw_usage(run: Run, investigator: Investigator) -> None:
    usage, spending = run.usage, investigator.spending
    note = "The Claude Console shows the actual bill" if run.real else "The simulation is free"
    if usage.unconfirmed_usd:
        note = "A failed call may also be billed"
    draw_cards(
        [
            Card("API calls", str(usage.calls), "", short="Messages sent to Anthropic"),
            Card("Tokens sent", f"{usage.input_tokens:,}", "", short="Text the AI read"),
            Card("Tokens received", f"{usage.output_tokens:,}", "", short="Text and thinking"),
            Card("Estimated cost", cost_text(usage), "", short=note),
            Card(
                "Used since launch",
                f"${spending.spent_usd:.4f}",
                "",
                short=f"Limit ${LAUNCH_LIMIT_USD:.2f}, shared by all tabs",
            ),
        ]
    )


def evidence_name(claim: Claim) -> str:
    name = METRICS[claim.metric][0] if claim.metric in METRICS else "recorded downtime"
    return f"{name} ({claim.detail})" if claim.detail else name


def draw_evidence(review: Review) -> None:
    st.html('<span class="stamp">PYTHON VERIFICATION</span>')
    rows = []
    for claim in review.claims:
        name = evidence_name(claim)
        if claim.problem:
            rows.append(["WRONG", claim.station, name, f"{claim.value:.10g}", claim.problem])
        else:
            unit = claim.metric if claim.metric in METRICS else "downtime_min"
            rows.append(["Correct", claim.station, name, show(unit, claim.value), "Same"])
    if rows:
        draw_grid(["Check", "Station", "Evidence", "The AI's number", "Python's result"], rows)
    else:
        draw_notice("The AI gave no numbers, so nothing supports its answer.")

    labels = {"ok": "Correct", "wrong": "WRONG"}
    rows = [
        [
            labels.get(finding.status, "Cannot verify"),
            finding.fact if finding.status == "ok" else f"The AI claimed: {finding.claim}. Python's result: {finding.fact}",
        ]
        for finding in review.comparisons
    ]
    if rows:
        draw_grid(["Check", "Comparison (sentence written by Python)"], rows)


def draw_interpretation(review: Review) -> None:
    shown = visible_interpretation(review)
    if shown is None:
        return
    st.html('<span class="stamp unverified">AI INTERPRETATION: NOT VERIFIED</span>')

    def bullets(title: str, items: list[str]) -> str:
        rows = "".join(f"<li>{escape(text)}</li>" for text in items or ["None."])
        return f"<h3>{escape(title)}</h3><ul>{rows}</ul>"

    text = "The AI's own words. They may be wrong even if the numbers above are correct."
    if shown.suggestions is None:
        text += "<h3>Suggestions are hidden, because the AI named the wrong bottleneck.</h3>"
    else:
        text += bullets("Suggestions (ideas to check, not confirmed fixes)", shown.suggestions)
    comments = [f"{claim.station}, {evidence_name(claim)}: {words}" for claim, words in shown.comments]
    text += bullets("Comments on the numbers", comments)
    if shown.limitations:
        text += bullets("Limitations noted by the AI", [shown.limitations])
    if review.loose_numbers:
        numbers = ", ".join(review.loose_numbers)
        text += bullets("Numbers in sentences, which Python cannot check", [numbers])
    st.html(f'<div class="words">{text}</div>')


def draw_history(investigator: Investigator, code: str) -> None:
    """List every run, but show findings only for the data that is on the page."""
    runs = list(investigator.runs)
    if not runs:
        return
    rows = []
    for run in reversed(runs):
        status = "Running" if not run.finished else "Finished" if run.review else "Incomplete"
        tokens = f"{run.usage.input_tokens:,} / {run.usage.output_tokens:,}"
        current = "Yes" if run.fingerprint == code else "No"
        rows.append(
            [run_name(run), f"{run.started:%H:%M:%S}", run.dataset, current, status]
            + [str(run.usage.calls), tokens, cost_text(run.usage)]
        )
    with st.expander(f"Investigation history ({len(runs)})"):
        draw_grid(
            ["Run", "Started", "Dataset", "Data shown now", "Status", "API calls"]
            + ["Tokens in / out", "Estimated cost"],
            rows,
        )
        st.caption("Kept until the app is closed. Choose a dataset again to see its findings.")


def draw_help(dashboard: Dashboard) -> None:
    """Full explanations of everything shown, for anyone who wants them."""
    cards = [*dashboard.summary, *dashboard.comparison]
    cards += [card for section in dashboard.sections for card in section.cards]
    about = {card.label: card.description for card in cards}  # each label once
    with st.expander("What do these numbers mean?"):
        entries = "".join(
            f"<dt>{escape(label)}</dt><dd>{escape(text)}</dd>" for label, text in about.items()
        )
        st.html(
            f'<dl class="about">{entries}<dt>Planned hour</dt><dd>An hour the station was scheduled '
            "to work, including any time it was stopped.</dd></dl>"
        )
    if dashboard.scenarios:
        with st.expander("Assumptions behind the estimates"):
            st.markdown("\n".join(f"- {text}" for text in ASSUMPTIONS))


# --- The page ---------------------------------------------------------------


def choose_dataset():
    """Draw the sidebar controls. Return a name and a function that loads the data."""
    st.sidebar.header("Data")
    source = st.sidebar.radio("Choose a source", ["Example data", "Upload my own CSV"])
    if source == "Example data":
        name = st.sidebar.selectbox("Example dataset", list(EXAMPLES))
        path = PROJECT / "data" / EXAMPLES[name]
        return f"Example: {name} ({path.name})", lambda: load_production_data(path)

    upload = st.sidebar.file_uploader(
        "Production data (CSV, up to 5 MB)",
        type="csv",
        help="Use the same columns as the example files. The file stays on this computer.",
    )
    if upload is None:
        return "No file chosen yet", None
    return f"Uploaded file: {upload.name}", lambda: load_upload(upload.getvalue())


def draw_sidebar_sequence(sequence: list[str] | None) -> None:
    st.sidebar.header("Production sequence")
    st.sidebar.text(" \u2192 ".join(sequence) if sequence else "Not configured")
    st.sidebar.caption("The order parts move through the line, from config/production_sequence.json.")


def draw_dashboard(dashboard: Dashboard, data, sequence, dataset: str) -> None:
    for warning in dashboard.warnings:
        draw_notice(warning)
    if dashboard.withheld:
        draw_withheld(dashboard.withheld, dashboard.coverage)
    else:
        draw_heading("Executive summary", "Calculated by Python. The cause is not confirmed.")
        draw_cards(dashboard.summary, "wide")

    draw_chart(dashboard)

    if dashboard.comparison:
        draw_heading("Actual output and estimated capacity", "What was made, and what was possible.")
        draw_cards(dashboard.comparison, "wide")

    # The first two sections are about the whole line, and the rest about bottlenecks.
    production, downtime, *health = dashboard.sections
    left, right = st.columns([2, 3] if dashboard.comparison else [1, 1])
    with left, st.container(gap="xsmall"):
        draw_heading(production.title)
        draw_cards([card for card in production.cards if card not in dashboard.comparison])
    with right, st.container(gap="xsmall"):
        draw_heading(downtime.title)
        draw_cards(downtime.cards)

    if health:
        for column, section in zip(st.columns(len(health)), health):
            with column, st.container(gap="xsmall"):
                draw_heading(section.title)
                draw_cards(section.cards, "narrow")

    draw_table(dashboard)
    if dashboard.scenarios:
        draw_scenarios(dashboard)
    draw_investigation(dashboard, data, sequence, dataset)
    draw_help(dashboard)


def main() -> None:
    st.set_page_config(page_title="Bottleneck Dashboard", page_icon="\U0001f3ed", layout="wide")
    st.html(STYLE)

    dataset, load = choose_dataset()
    try:
        sequence = load_sequence(SEQUENCE_FILE)
        draw_sidebar_sequence(sequence)
        data = load() if load else None
    except SequenceError as error:
        draw_banner(dataset)
        draw_notice(f"The production sequence file cannot be used. {error}")
        return
    except DataValidationError as error:
        draw_banner(dataset)
        draw_rejected(error)
        return
    except OSError:
        draw_banner(dataset)
        draw_notice("The file could not be opened. Close it in other programs and try again.")
        return
    if data is None:
        draw_banner(dataset)
        draw_notice("Choose a CSV file in the sidebar to begin, or switch to the example data.")
        return

    dashboard = build_dashboard(data, sequence)
    st.sidebar.html('<a class="jump" href="#ai-investigation" target="_self">Go to AI investigation</a>')
    draw_banner(dataset, dashboard.coverage)
    with st.container(gap="xsmall"):
        draw_dashboard(dashboard, data, sequence, dataset)


main()
