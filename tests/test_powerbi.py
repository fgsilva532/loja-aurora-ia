"""The Power BI files must match the exported tables: Power BI only shows a mismatch when it refreshes."""

import json
import re

import pandas as pd
import pytest

from store_ai.config import ROOT
from store_ai.database import connect
from store_ai.export_powerbi import export

REPORT = ROOT / "powerbi"
MODEL = REPORT / "LojaAurora.SemanticModel" / "definition"
# One row each, with the columns that sales_forecast.py and churn_risk.py write.
FORECAST = {"target_date": "2026-12-01", "forecast": 1.0, "lower_bound": 0.5, "upper_bound": 1.5, "baseline": 1.0, "actual": None,
            "forecast_date": "2026-11-30", "kind": "future", "category": "Total", "model_version": "x"}
RISK = {"customer_id": 1, "probability": 0.5, "high_risk": 1, "calculated_on": "2026-11-30", "model_version": "x"}


def model() -> dict[str, dict[str, set[str]]]:
    tables = {}
    for file in (MODEL / "tables").glob("*.tmdl"):
        text = file.read_text(encoding="utf-8")
        tables[re.search(r"^table (\w+)", text)[1]] = {
            "columns": set(re.findall(r"^\tcolumn (\w+)", text, re.M)),
            "source": set(re.findall(r"^\t\tsourceColumn: (\w+)", text, re.M)),
            "typed": set(re.findall(r'\{"(\w+)", (?:type \w+|Int64\.Type)\}', text)),
            # Power BI Desktop drops the quotes of one-word names when it saves.
            "measures": {quoted or plain for quoted, plain in re.findall(r"^\tmeasure (?:'([^']+)'|(\w+))", text, re.M)},
        }
    return tables


@pytest.fixture(scope="module")
def exported(tables, tmp_path_factory):
    folder = tmp_path_factory.mktemp("csv")
    db = folder / "store.db"
    with connect(db) as con:
        for name, table in (("customers", tables[0]), ("orders", tables[1]),
                            ("sales_forecasts", pd.DataFrame([FORECAST])), ("churn_risk", pd.DataFrame([RISK]))):
            table.to_sql(name, con, index=False)
    export(db, folder)
    return {f.stem: set(f.read_text(encoding="utf-8").splitlines()[0].split(",")) for f in folder.glob("*.csv")}


def test_model_reads_the_exported_columns(exported):
    tables = model()
    assert tables.keys() == exported.keys()
    for name, columns in exported.items():
        # risk_band is calculated in Power Query.
        assert tables[name]["typed"] == columns, name
        assert tables[name]["source"] - {"risk_band"} == columns, name


def test_queries_for_the_manual_setup_match(exported):
    blocks = re.split(r"^// ===== (\w+) =====$", (REPORT / "queries.m").read_text(encoding="utf-8"), flags=re.M)[1:]
    queries = dict(zip(blocks[::2], blocks[1::2]))
    assert {n: set(re.findall(r'\{"(\w+)", ', q)) for n, q in queries.items()} == exported


def test_formulas_relationships_and_visuals_use_existing_fields():
    tables = model()
    formulas = "".join(f.read_text(encoding="utf-8") for f in (MODEL / "tables").glob("*.tmdl"))
    formulas += (REPORT / "measures.dax").read_text(encoding="utf-8")
    used = re.findall(r"\b([df]_\w+)\[(\w+)\]", formulas)
    used += re.findall(r"Column: (\w+)\.(\w+)", (MODEL / "relationships.tmdl").read_text(encoding="utf-8"))
    assert len(used) > 20
    for table, column in used:
        assert column in tables[table]["columns"], f"{table}[{column}]"

    fields = 0

    def check(node):
        nonlocal fields
        if isinstance(node, list):
            for item in node:
                check(item)
        elif isinstance(node, dict):
            for kind, group in (("Column", "columns"), ("Measure", "measures")):
                if "Property" in node.get(kind, {}):
                    entity = node[kind]["Expression"]["SourceRef"]["Entity"]
                    assert node[kind]["Property"] in tables[entity][group], node[kind]
                    fields += 1
            for item in node.values():
                check(item)

    for file in (REPORT / "LojaAurora.Report" / "definition" / "pages").rglob("visual.json"):
        visual = json.loads(file.read_text(encoding="utf-8"))
        assert visual["name"] == file.parent.name
        check(visual)
    assert fields > 15
