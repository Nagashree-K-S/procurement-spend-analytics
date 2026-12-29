"""Power BI files are plain text, so a renamed column would only fail inside Power BI Desktop.
These tests find that earlier."""

import json
import re

from procurement.config import ROOT, SQL_DIR
from procurement.load import DATA_NOTE

POWERBI = ROOT / "powerbi"
MODEL = POWERBI / "Procurement.SemanticModel" / "definition"
PAGES = POWERBI / "Procurement.Report" / "definition" / "pages"


def _model():
    """Return {table: columns}, {measure: DAX} and {table: (SQL table, SQL columns)}."""
    columns, measures, sources = {}, {}, {}
    for file in (MODEL / "tables").glob("*.tmdl"):
        text, table = file.read_text(encoding="utf-8"), file.stem
        columns[table] = {
            name.strip("'") for name in re.findall(r"^\tcolumn (.+)$", text, re.MULTILINE)
        }
        for name, dax in re.findall(
            r"^\tmeasure ('[^']+'|\w+) =(.*?)(?=^\t\t(?:formatString|displayFolder):)",
            text, re.MULTILINE | re.DOTALL,
        ):  # fmt: skip
            measures[name.strip("'")] = dax
        if match := re.search(r'Item = "(\w+)"', text):
            sources[table] = (match[1], re.findall(r"sourceColumn: (\w+)", text))
    return columns, measures, sources


COLUMNS, MEASURES, SOURCES = _model()


def _unknown_references(dax: str) -> list[str]:
    unknown = []
    for quoted, plain, name in re.findall(r"(?:'([^']+)'|(\b\w+))?\[([^\]]+)\]", dax):
        table = quoted or plain
        known = name in COLUMNS.get(table, ()) if table else name in MEASURES
        if not known:
            unknown.append(f"{table}[{name}]")
    return unknown


def test_the_model_was_read():
    assert len(MEASURES) == 35
    assert len(SOURCES) == 9


def test_measures_use_columns_and_measures_that_exist():
    broken = {name: bad for name, dax in MEASURES.items() if (bad := _unknown_references(dax))}
    assert broken == {}


def test_measures_have_balanced_brackets():
    for name, dax in MEASURES.items():
        assert all(dax.count(a) == dax.count(b) for a, b in ("()", "[]", "{}")), name


def test_model_columns_exist_in_the_star_schema():
    ddl = (SQL_DIR / "01_schemas.sql").read_text(encoding="utf-8")
    for table, (sql_table, sql_columns) in SOURCES.items():
        body = re.search(rf"CREATE TABLE mart\.{sql_table} \((.*?)\n\);", ddl, re.DOTALL)[1]
        in_database = set(re.findall(r"^    (\w+) ", body, re.MULTILINE))
        assert set(sql_columns) <= in_database, table


def test_relationships_join_columns_that_exist():
    text = (MODEL / "relationships.tmdl").read_text(encoding="utf-8")
    ends = re.findall(r"(?:from|to)Column: (?:'([^']+)'|(\w+))\.(?:'([^']+)'|(\w+))", text)
    assert len(ends) == 30
    for quoted_table, table, quoted_column, column in ends:
        assert (quoted_column or column) in COLUMNS[quoted_table or table]


def test_control_query_covers_every_sql_control_total():
    dax = (POWERBI / "control_totals.dax").read_text(encoding="utf-8")
    dax = re.sub(r"^//.*$", "", dax, flags=re.MULTILINE)
    assert _unknown_references(dax) == []
    view = (SQL_DIR / "03_reporting_views.sql").read_text(encoding="utf-8").split("control_totals")
    in_sql = set(re.findall(r"^        \('([^']+)', ", view[1], re.MULTILINE))
    in_dax = set(re.findall(r'"([^"]+)", FORMAT', dax))
    assert in_sql == in_dax
    assert len(in_sql) == 12


def test_each_page_shows_its_question_and_the_generated_data_notice():
    questions = (ROOT / "docs" / "business_questions.md").read_text(encoding="utf-8")
    pages = json.loads((PAGES / "pages.json").read_text(encoding="utf-8"))["pageOrder"]
    assert len(pages) == 4
    for page in pages:
        title = json.loads((PAGES / page / "visuals/title/visual.json").read_text("utf-8"))
        paragraphs = title["visual"]["objects"]["general"][0]["properties"]["paragraphs"]
        question = paragraphs[0]["textRuns"][0]["value"]
        assert f"| {question} |" in questions
        assert DATA_NOTE in (PAGES / page / "visuals/data_note/visual.json").read_text("utf-8")
