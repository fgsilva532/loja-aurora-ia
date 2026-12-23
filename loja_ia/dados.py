"""Gera os dados fictícios da Loja Aurora. Execute: python -m loja_ia.dados

Nenhum dado é de pessoa real: CPF e NIF têm dígito verificador errado de propósito,
os e-mails usam example.com e os telefones usam uma faixa de zeros.
"""

import numpy as np
import pandas as pd

from .banco import conectar, preparar
from .config import RAIZ

INICIO, FIM = "2023-12-01", "2026-11-30"
CATEGORIAS = {"Calçados": 260.0, "Roupas": 140.0, "Acessórios": 75.0}
NOMES = "Ana Bruno Carla Daniel Elisa Fábio Gabriela Hugo Inês João Karina Lucas Marta Nuno Olívia Paulo Rita Sérgio Teresa Vítor".split()
SOBRENOMES = "Almeida Barbosa Cardoso Dias Esteves Ferreira Gomes Lopes Martins Nogueira Oliveira Pereira Ramos Santos Teixeira".split()


def _digito(soma: int) -> int:
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def cpf_ficticio(rng: np.random.Generator) -> str:
    n = [int(x) for x in rng.integers(0, 10, 9)]
    d1 = _digito(sum(a * b for a, b in zip(n, range(10, 1, -1))))
    d2 = _digito(sum(a * b for a, b in zip(n + [d1], range(11, 1, -1))))
    s = "".join(map(str, n))
    return f"{s[:3]}.{s[3:6]}.{s[6:]}-{d1}{(d2 + 1) % 10}"


def nif_ficticio(rng: np.random.Generator) -> str:
    n = [2] + [int(x) for x in rng.integers(0, 10, 7)]
    d = _digito(sum(a * b for a, b in zip(n, range(9, 1, -1))))
    return "".join(map(str, n)) + str((d + 1) % 10)


def gerar(semente: int = 42, n_clientes: int = 3000) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(semente)
    dias = pd.date_range(INICIO, FIM)

    # Metade da base já existia; o restante entra ao longo do período.
    entrada = np.where(rng.random(n_clientes) < 0.5, 0, rng.integers(0, len(dias), n_clientes))
    ritmo = rng.gamma(2.0, 0.009, n_clientes)
    pais = rng.choice(["BR", "PT"], n_clientes, p=[0.7, 0.3])
    preferencia = rng.dirichlet([1.2, 1.6, 1.0], n_clientes)
    clientes = pd.DataFrame({
        "cliente_id": np.arange(1, n_clientes + 1),
        "nome": [f"{rng.choice(NOMES)} {rng.choice(SOBRENOMES)}" for _ in range(n_clientes)],
        "pais": pais,
        "documento": [cpf_ficticio(rng) if p == "BR" else nif_ficticio(rng) for p in pais],
        "email": [f"cliente{i}@example.com" for i in range(1, n_clientes + 1)],
        "telefone": [f"(11) 90000-{i:04d}" if p == "BR" else f"+351 910 00{i // 1000} {i % 1000:03d}"
                     for i, p in enumerate(pais, 1)],
        "cadastro": dias[entrada].strftime("%Y-%m-%d"),
    })

    semana = np.array([0.90, 0.88, 0.92, 1.00, 1.20, 1.25, 0.85])[dias.day_of_week]
    ano = 1 + 0.18 * np.sin(2 * np.pi * (dias.day_of_year.to_numpy() - 260) / 365.25)
    evento = np.ones(len(dias))
    for a in (2023, 2024, 2025, 2026):
        natal = (dias >= f"{a}-12-05") & (dias <= f"{a}-12-23")
        sexta = pd.Timestamp(a, 11, 1) + pd.offsets.WeekOfMonth(week=3, weekday=4)
        promo = (dias >= sexta - pd.Timedelta(days=1)) & (dias <= sexta + pd.Timedelta(days=3))
        evento[natal] = 1.5
        evento[promo] = 2.2
    intensidade = semana * ano * evento * rng.lognormal(0, 0.10, len(dias))

    ativo = np.ones(n_clientes, dtype=bool)
    irritacao = np.zeros(n_clientes)
    nomes_cat = np.array(list(CATEGORIAS))
    linhas = []
    for t in range(len(dias)):
        presentes = ativo & (entrada <= t)
        compra = np.flatnonzero(presentes & (rng.random(n_clientes) < ritmo * intensidade[t]))
        for i in compra:
            k = rng.choice(3, p=preferencia[i])
            atraso = int(rng.integers(2, 15)) if rng.random() < 0.14 else 0
            reclamou = rng.random() < (0.45 if atraso else 0.05)
            irritacao[i] += 0.8 * bool(atraso) + 1.0 * reclamou
            valor = CATEGORIAS[nomes_cat[k]] * rng.lognormal(0, 0.35)
            linhas.append((i + 1, t, nomes_cat[k], round(float(valor), 2), atraso, int(reclamou)))
        # O abandono é mais provável depois de atrasos e reclamações.
        ativo &= ~((entrada <= t) & (rng.random(n_clientes) < 0.0006 * np.exp(np.minimum(irritacao, 4))))
        irritacao *= 0.992

    pedidos = pd.DataFrame(linhas, columns=["cliente_id", "t", "categoria", "valor", "atraso_dias", "reclamou"])
    pedidos.insert(0, "pedido_id", np.arange(100001, 100001 + len(pedidos)))
    data = dias[pedidos.pop("t")]
    prevista = data + pd.Timedelta(days=7)
    entrega = prevista + pd.to_timedelta(pedidos["atraso_dias"], unit="D")
    pedidos["data"] = data.strftime("%Y-%m-%d")
    pedidos["entrega_prevista"] = prevista.strftime("%Y-%m-%d")
    pedidos["status"] = np.where(entrega <= pd.Timestamp(FIM), "entregue", "em transporte")
    pedidos.loc[data == pd.Timestamp(FIM), "status"] = "aguardando envio"
    return clientes, pedidos


def main() -> None:
    caminho = RAIZ / "dados" / "loja.db"
    clientes, pedidos = gerar()
    preparar(caminho)
    with conectar(caminho) as con:
        clientes.to_sql("clientes", con, if_exists="replace", index=False)
        pedidos.to_sql("pedidos", con, if_exists="replace", index=False)
        con.execute("CREATE UNIQUE INDEX idx_pedido ON pedidos (pedido_id)")
    print(f"{len(clientes)} clientes e {len(pedidos)} pedidos gravados em {caminho}")


if __name__ == "__main__":
    main()
