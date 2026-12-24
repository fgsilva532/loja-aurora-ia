"""Creates the Power BI tables, without name, document, email or phone.

Run: python -m store_ai.export_powerbi
"""

from pathlib import Path

import pandas as pd

from .database import connect
from .config import ROOT


def export(db: Path, folder: Path) -> dict[str, int]:
    with connect(db) as con:
        orders = pd.read_sql("SELECT order_id, customer_id, date, category, amount, delay_days, status FROM orders", con)
        forecasts = pd.read_sql("SELECT * FROM sales_forecasts", con)
        tables = {
            "d_customers": pd.read_sql("SELECT customer_id, country, registered_on FROM customers", con),
            "d_categories": pd.DataFrame({"category": sorted(orders["category"].unique())}),
            "f_orders": orders,
            # The total has its own model and is kept apart so it is not added to the categories.
            "f_category_forecasts": forecasts[forecasts["category"] != "Total"],
            "f_total_forecasts": forecasts[forecasts["category"] == "Total"].drop(columns="category"),
            "f_churn_risk": pd.read_sql("SELECT * FROM churn_risk", con),
        }
    days = pd.date_range(orders["date"].min(), forecasts["target_date"].max())
    tables["d_calendar"] = pd.DataFrame({
        "date": days.strftime("%Y-%m-%d"), "year": days.year, "month": days.month,
        "year_month": days.strftime("%Y-%m"), "weekday": days.day_of_week + 1})
    folder.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(folder / f"{name}.csv", index=False, encoding="utf-8")
    return {n: len(t) for n, t in tables.items()}


if __name__ == "__main__":
    for name, rows in export(ROOT / "dados" / "store.db", ROOT / "powerbi" / "dados").items():
        print(f"{name}.csv: {rows} rows")
