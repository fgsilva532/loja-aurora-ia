import numpy as np
import pandas as pd

from loja_ia import clientes, dados, vendas
from loja_ia.exportar_powerbi import exportar
from loja_ia.banco import conectar
from loja_ia.monitoramento import psi


def preparar(tabelas):
    c, p = (t.copy() for t in tabelas)
    c["cadastro"] = pd.to_datetime(c["cadastro"])
    for col in ("data", "entrega_prevista"):
        p[col] = pd.to_datetime(p[col])
    return c, p


def test_dados_sao_reproduziveis_e_ficticios(tabelas):
    outra = dados.gerar(n_clientes=600)
    pd.testing.assert_frame_equal(tabelas[1], outra[1])
    for doc in tabelas[0].query("pais == 'BR'")["documento"].head(50):
        n = [int(x) for x in doc if x.isdigit()]
        assert dados._digito(sum(a * b for a, b in zip(n[:10], range(11, 1, -1)))) != n[10]


def test_atributos_nao_usam_o_futuro(tabelas):
    c, p = preparar(tabelas)
    corte = pd.Timestamp("2026-03-01")
    completo = clientes.atributos(c, p, corte)
    so_passado = clientes.atributos(c, p[p["data"] < corte], corte)
    pd.testing.assert_frame_equal(completo, so_passado)
    # Mudar um atraso ainda desconhecido no corte não pode mudar os atributos.
    q = p.copy()
    q.loc[q["entrega_prevista"] >= corte, ["atraso_dias", "reclamou"]] = [9, 1]
    pd.testing.assert_frame_equal(completo, clientes.atributos(c, q, corte))


def test_previsao_e_baseline(tabelas):
    serie = vendas.series_diarias(preparar(tabelas)[1])["Total"]
    p = vendas.prever(serie, 14, 0.05, "additive")
    assert p["ds"].min() == serie["ds"].max() + pd.Timedelta(days=1)
    assert (p["yhat_lower"] <= p["yhat_upper"]).all() and (p["yhat"] >= 0).all()
    mesmo_dia = serie[serie["ds"].dt.day_of_week == p["ds"].iloc[0].day_of_week]["y"].tail(4)
    assert np.isclose(p["baseline"].iloc[0], mesmo_dia.mean())


def test_psi_detecta_mudanca():
    rng = np.random.default_rng(0)
    a = pd.Series(rng.normal(size=5000))
    assert psi(a, pd.Series(rng.normal(size=5000))) < 0.05 < 0.2 < psi(a, pd.Series(rng.normal(1, 1, 5000)))


def test_exportacao_sem_dados_pessoais(tabelas, tmp_path):
    banco = tmp_path / "x.db"
    with conectar(banco) as con:
        tabelas[0].to_sql("clientes", con, index=False)
        tabelas[1].to_sql("pedidos", con, index=False)
        pd.DataFrame({"data_prevista": ["2026-12-01"] * 2, "categoria": ["Total", "Roupas"]}).to_sql("previsoes_vendas", con)
        pd.DataFrame({"cliente_id": [1]}).to_sql("risco_clientes", con)
    exportar(banco, tmp_path / "csv")
    texto = "".join(f.read_text("utf-8") for f in (tmp_path / "csv").glob("*.csv"))
    assert not any(v in texto for v in (*tabelas[0]["documento"], *tabelas[0]["email"], *tabelas[0]["telefone"]))


def test_mesmo_silencio_pesa_mais_para_quem_compra_sempre():
    corte = pd.Timestamp("2026-06-01")
    datas = {1: pd.date_range(end="2026-05-01", periods=20, freq="10D"), 2: pd.to_datetime(["2025-10-01", "2026-05-01"])}
    pedidos = pd.concat([pd.DataFrame({"cliente_id": c, "data": d}) for c, d in datas.items()], ignore_index=True)
    pedidos = pedidos.assign(entrega_prevista=pedidos["data"] + pd.Timedelta(days=7), atraso_dias=0, reclamou=0)
    x = clientes.atributos(pd.DataFrame({"cliente_id": [1, 2]}), pedidos, corte)
    assert x.loc[1, "recencia"] == x.loc[2, "recencia"]
    assert x.loc[1, "atraso_relativo"] > 3 * x.loc[2, "atraso_relativo"]
