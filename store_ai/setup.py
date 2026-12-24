"""Sets everything up at once: .env, data, models, evaluation and Power BI tables.

Run: python -m store_ai.setup
"""

from . import keys
from .config import ROOT


def main() -> None:
    keys.main()

    from . import evaluate, churn_risk, sample_data, export_powerbi, sales_forecast

    for name, step in (("data", sample_data.main), ("churn risk", churn_risk.main),
                        ("sales forecast", sales_forecast.main), ("evaluation", evaluate.main)):
        print(f"\n== {name} ==")
        step()
    print("\n== Power BI ==")
    print(export_powerbi.export(ROOT / "dados" / "store.db", ROOT / "powerbi" / "dados"))


if __name__ == "__main__":
    main()
