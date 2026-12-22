"""The dashboard page. Start it from the project folder with:

    streamlit run app.py

Streamlit runs this whole file again after every click. It only draws: what to
show is decided in src/bottleneck_agent/dashboard.py.
"""

from html import escape
from pathlib import Path

import streamlit as st

from bottleneck_agent.dashboard import EXAMPLES, Card, build_dashboard, load_upload
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.sequence import SequenceError, load_sequence
from bottleneck_agent.validation import DataValidationError

PROJECT = Path(__file__).parent
SEQUENCE_FILE = PROJECT / "config" / "production_sequence.json"

STYLE = """
<style>
.block-container { max-width: 1240px; padding-top: 2rem; }
.banner { background: #12304A; color: #FFFFFF; border-radius: 10px; padding: 22px 28px; }
.banner h1 { color: #FFFFFF; font-size: 1.7rem; font-weight: 650; margin: 0; padding: 0; }
.banner p { color: #C9D6E2; margin: 4px 0 0; font-size: 0.95rem; }
.section h2 { font-size: 1.15rem; font-weight: 650; margin: 14px 0 0; padding: 0; color: #12304A; }
.section > p { color: #56646F; margin: 2px 0 12px; font-size: 0.92rem; }
.cards { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); }
.card { background: #FFFFFF; border: 1px solid #DCE2E8; border-top: 4px solid #8FA1B1;
        border-radius: 8px; padding: 16px 18px; overflow-wrap: anywhere; }
.card.highlight { border-top-color: #C2410C; background: #FFF7F2; }
.card .label { font-size: 0.85rem; font-weight: 600; color: #465561; }
.card .value { font-size: 1.75rem; font-weight: 700; line-height: 1.2; margin-top: 6px; color: #12304A; }
.card.highlight .value { color: #B03A0A; }
.card .unit { font-size: 0.85rem; color: #56646F; }
.card .about { font-size: 0.86rem; color: #465561; margin-top: 10px; line-height: 1.4; }
.notice { border-radius: 8px; padding: 14px 18px; border-left: 5px solid #B7791F; background: #FFF9E8;
          color: #1B2733; overflow-wrap: anywhere; }
.notice.stop { border-left-color: #B42318; background: #FEF3F2; }
.notice h2 { font-size: 1.15rem; margin: 0 0 4px; padding: 0; }
.notice h3 { font-size: 0.95rem; margin: 12px 0 2px; padding: 0; }
.notice ul { margin: 0 0 0 18px; padding: 0; }
.problems { width: 100%; border-collapse: collapse; background: #FFFFFF; font-size: 0.92rem; }
.problems th { text-align: left; background: #12304A; color: #FFFFFF; padding: 9px 14px; }
.problems td { border-bottom: 1px solid #DCE2E8; padding: 9px 14px; vertical-align: top;
               overflow-wrap: anywhere; }
.problems td:nth-child(2) { white-space: nowrap; }
</style>
"""


# --- Drawing ----------------------------------------------------------------
# Station names come from uploaded files. escape() turns them into plain text,
# so a file cannot add links, images or code to the page.


def draw_banner(dataset: str) -> None:
    st.html(
        '<div class="banner"><h1>Manufacturing Bottleneck Dashboard</h1>'
        f"<p>{escape(dataset)}</p></div>"
    )


def draw_section(title: str, subtitle: str, cards: list[Card]) -> None:
    boxes = "".join(
        f'<div class="card{" highlight" if card.highlight else ""}">'
        f'<div class="label">{escape(card.label)}</div>'
        f'<div class="value">{escape(card.value)}</div>'
        f'<div class="unit">{escape(card.unit)}</div>'
        f'<div class="about">{escape(card.description)}</div></div>'
        for card in cards
    )
    st.html(
        f'<div class="section"><h2>{escape(title)}</h2><p>{escape(subtitle)}</p>'
        f'<div class="cards">{boxes}</div></div>'
    )


def draw_notice(text: str) -> None:
    st.html(f'<div class="notice">{escape(text)}</div>')


def draw_withheld(withheld: dict) -> None:
    parts = ["<h2>Bottleneck ranking withheld</h2>No station is identified as the bottleneck."]
    for title, items in [
        ("Why", withheld["reason"].split("\n")),
        ("What the data does show", withheld["what_the_data_shows"]),
        ("Next steps", withheld["next_steps"]),
    ]:
        rows = "".join(f"<li>{escape(item)}</li>" for item in items)
        parts.append(f"<h3>{title}</h3><ul>{rows}</ul>")
    st.html(f'<div class="notice stop">{"".join(parts)}</div>')


def draw_rejected(error: DataValidationError) -> None:
    count = len(error.problems)
    st.html(
        '<div class="notice stop"><h2>This file was rejected</h2>'
        f"{count} problem{'' if count == 1 else 's'} found. Nothing was calculated, because one "
        "wrong row could point to the wrong bottleneck. Fix the rows below and try again. Row "
        "numbers match Excel: the header is row 1.</div>"
    )
    rows = "".join(
        f"<tr><td>{'Whole file' if item.row is None else item.row}</td>"
        f"<td>{escape(item.column)}</td><td>{escape(item.message)}</td></tr>"
        for item in error.problems
    )
    st.html(
        '<table class="problems"><thead><tr><th>Row</th><th>Column</th><th>Problem</th></tr></thead>'
        f"<tbody>{rows}</tbody></table>"
    )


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


def draw_sidebar_help(sequence: list[str] | None) -> None:
    st.sidebar.header("Production sequence")
    st.sidebar.text(" \u2192 ".join(sequence) if sequence else "Not configured")
    st.sidebar.caption("The order parts move through the line, from config/production_sequence.json.")
    with st.sidebar.expander("What do these terms mean?"):
        st.markdown(
            "**Bottleneck:** the station that limits how much the whole line can make.\n\n"
            "**Actual production:** what was really made, counted from the records.\n\n"
            "**Effective capacity:** an *estimate* of what a station could make if it never had to "
            "wait, after allowing for its stops, speed and scrap.\n\n"
            "**Planned hour:** an hour the station was scheduled to work, including any time it "
            "was stopped."
        )


def main() -> None:
    st.set_page_config(page_title="Bottleneck Dashboard", page_icon="\U0001f3ed", layout="wide")
    st.html(STYLE)

    dataset, load = choose_dataset()
    draw_banner(dataset)
    try:
        sequence = load_sequence(SEQUENCE_FILE)
    except SequenceError as error:
        draw_notice(f"The production sequence file cannot be used. {error}")
        return
    draw_sidebar_help(sequence)

    if load is None:
        draw_notice("Choose a CSV file in the sidebar to begin, or switch to the example data.")
        return
    try:
        data = load()
    except DataValidationError as error:
        draw_rejected(error)
        return
    except OSError:
        draw_notice("The file could not be opened. Close it in other programs and try again.")
        return

    dashboard = build_dashboard(data, sequence)
    for warning in dashboard.warnings:
        draw_notice(warning)
    if dashboard.withheld:
        draw_withheld(dashboard.withheld)
    else:
        draw_section(
            "Executive summary",
            "Calculated by Python from the production records. The cause is not confirmed.",
            dashboard.summary,
        )
    for section in dashboard.sections:
        draw_section(section.title, section.subtitle, section.cards)


main()
