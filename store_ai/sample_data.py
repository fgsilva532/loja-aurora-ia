"""Generates the fictitious Aurora AI Store data. Run: python -m store_ai.sample_data

No data belongs to a real person: CPF and NIF numbers have a wrong check digit on purpose,
emails use example.com and phone numbers use a range of zeros.
"""

import numpy as np
import pandas as pd

from .database import connect, prepare
from .config import ROOT

START, END = "2023-12-01", "2026-11-30"
CATEGORIES = {"Footwear": 260.0, "Clothing": 140.0, "Accessories": 75.0}
FIRST_NAMES = "Ana Bruno Carla Daniel Elisa Fábio Gabriela Hugo Inês João Karina Lucas Marta Nuno Olívia Paulo Rita Sérgio Teresa Vítor".split()
LAST_NAMES = "Almeida Barbosa Cardoso Dias Esteves Ferreira Gomes Lopes Martins Nogueira Oliveira Pereira Ramos Santos Teixeira".split()


def _check_digit(total: int) -> int:
    rest = total % 11
    return 0 if rest < 2 else 11 - rest


def fake_cpf(rng: np.random.Generator) -> str:
    n = [int(x) for x in rng.integers(0, 10, 9)]
    d1 = _check_digit(sum(a * b for a, b in zip(n, range(10, 1, -1))))
    d2 = _check_digit(sum(a * b for a, b in zip(n + [d1], range(11, 1, -1))))
    s = "".join(map(str, n))
    return f"{s[:3]}.{s[3:6]}.{s[6:]}-{d1}{(d2 + 1) % 10}"


def fake_nif(rng: np.random.Generator) -> str:
    n = [2] + [int(x) for x in rng.integers(0, 10, 7)]
    d = _check_digit(sum(a * b for a, b in zip(n, range(9, 1, -1))))
    return "".join(map(str, n)) + str((d + 1) % 10)


def generate(seed: int = 42, n_customers: int = 3000) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    days = pd.date_range(START, END)

    # Half of the base already existed; the rest joins over the period.
    start_day = np.where(rng.random(n_customers) < 0.5, 0, rng.integers(0, len(days), n_customers))
    pace = rng.gamma(2.0, 0.009, n_customers)
    country = rng.choice(["BR", "PT"], n_customers, p=[0.7, 0.3])
    preference = rng.dirichlet([1.2, 1.6, 1.0], n_customers)
    customers = pd.DataFrame({
        "customer_id": np.arange(1, n_customers + 1),
        "name": [f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}" for _ in range(n_customers)],
        "country": country,
        "document": [fake_cpf(rng) if p == "BR" else fake_nif(rng) for p in country],
        "email": [f"cliente{i}@example.com" for i in range(1, n_customers + 1)],
        "phone": [f"(11) 90000-{i:04d}" if p == "BR" else f"+351 910 00{i // 1000} {i % 1000:03d}"
                     for i, p in enumerate(country, 1)],
        "registered_on": days[start_day].strftime("%Y-%m-%d"),
    })

    week = np.array([0.90, 0.88, 0.92, 1.00, 1.20, 1.25, 0.85])[days.day_of_week]
    year = 1 + 0.18 * np.sin(2 * np.pi * (days.day_of_year.to_numpy() - 260) / 365.25)
    event = np.ones(len(days))
    for a in (2023, 2024, 2025, 2026):
        christmas = (days >= f"{a}-12-05") & (days <= f"{a}-12-23")
        black_friday = pd.Timestamp(a, 11, 1) + pd.offsets.WeekOfMonth(week=3, weekday=4)
        promo = (days >= black_friday - pd.Timedelta(days=1)) & (days <= black_friday + pd.Timedelta(days=3))
        event[christmas] = 1.5
        event[promo] = 2.2
    intensity = week * year * event * rng.lognormal(0, 0.10, len(days))

    active = np.ones(n_customers, dtype=bool)
    annoyance = np.zeros(n_customers)
    category_names = np.array(list(CATEGORIES))
    rows = []
    for t in range(len(days)):
        present = active & (start_day <= t)
        buyers = np.flatnonzero(present & (rng.random(n_customers) < pace * intensity[t]))
        for i in buyers:
            k = rng.choice(3, p=preference[i])
            delay = int(rng.integers(2, 15)) if rng.random() < 0.14 else 0
            complained = rng.random() < (0.45 if delay else 0.05)
            annoyance[i] += 0.8 * bool(delay) + 1.0 * complained
            amount = CATEGORIES[category_names[k]] * rng.lognormal(0, 0.35)
            rows.append((i + 1, t, category_names[k], round(float(amount), 2), delay, int(complained)))
        # Churn is more likely after delays and complaints.
        active &= ~((start_day <= t) & (rng.random(n_customers) < 0.0006 * np.exp(np.minimum(annoyance, 4))))
        annoyance *= 0.992

    orders = pd.DataFrame(rows, columns=["customer_id", "t", "category", "amount", "delay_days", "complained"])
    orders.insert(0, "order_id", np.arange(100001, 100001 + len(orders)))
    order_date = days[orders.pop("t")]
    due = order_date + pd.Timedelta(days=7)
    delivery = due + pd.to_timedelta(orders["delay_days"], unit="D")
    orders["date"] = order_date.strftime("%Y-%m-%d")
    orders["expected_delivery"] = due.strftime("%Y-%m-%d")
    orders["status"] = np.where(delivery <= pd.Timestamp(END), "delivered", "in_transit")
    orders.loc[order_date == pd.Timestamp(END), "status"] = "awaiting_shipment"
    return customers, orders


def main() -> None:
    path = ROOT / "data" / "store.db"
    customers, orders = generate()
    prepare(path)
    with connect(path) as con:
        customers.to_sql("customers", con, if_exists="replace", index=False)
        orders.to_sql("orders", con, if_exists="replace", index=False)
        con.execute("CREATE UNIQUE INDEX idx_pedido ON orders (order_id)")
    print(f"{len(customers)} customers and {len(orders)} orders saved to {path}")


if __name__ == "__main__":
    main()
