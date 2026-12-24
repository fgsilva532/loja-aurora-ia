import re

import pytest

from loja_ia.busca import Trecho, carregar_trechos
from loja_ia.ontologia import Graph, LOJA, ARQUIVO, obter_ontologia


def test_ontologia_acompanha_os_documentos():
    """Falha se um documento mudar e a ontologia não acompanhar."""
    trechos = {t.id: t for t in carregar_trechos()}
    assert set(obter_ontologia().regras) == set(trechos)
    g = Graph().parse(ARQUIVO)
    conferidos = 0
    for regra, trecho in g.subject_objects(LOJA.temFonte):
        texto = trechos[str(g.value(trecho, LOJA.idDoTrecho))].texto
        for p in ("prazoMinimo", "prazoMaximo", "valorAcimaDe", "parcelasMaximas", "parcelaMinima", "percentual"):
            if (valor := g.value(regra, LOJA[p])) is not None:
                conferidos += 1
                assert str(int(float(valor))) in re.findall(r"\d+", texto), (regra, p)
    assert conferidos > 15


@pytest.mark.parametrize(("mensagem", "cadastro", "paises"), [
    ("Quando chega?", "PT", {"Portugal"}), ("Quando chega?", None, set()),
    ("Quando chega em Lisboa?", "BR", {"Portugal"}), ("E para Porto Alegre?", "PT", {"Brasil"}),
    ("No Brasil e em Portugal?", "BR", {"Brasil", "Portugal"}), ("Vai chegar ao porto?", "BR", {"Brasil"})])
def test_pais_da_pergunta(mensagem, cadastro, paises):
    assert obter_ontologia().paises_da_pergunta(mensagem, cadastro) == paises


def test_regra_de_outro_pais_e_status():
    o = obter_ontologia()
    entrega = Trecho("entregas#prazo-de-entrega-no-brasil", "t", "x")
    assert not o.vale(entrega, {"Portugal"}) and o.vale(entrega, {"Brasil"}) and o.vale(entrega, set())
    frete = o.completar(Trecho("entregas#frete-gratis", "t", "x"), {"Portugal"}, None).texto
    assert "60" in frete and "299" not in frete
    cancelar = Trecho("produtos-e-fidelidade#cancelar-pedido", "t", "x")
    assert "não é possível cancelar o pedido" in o.completar(cancelar, set(), "em transporte").texto
    assert "momento, é possível cancelar o pedido" in o.completar(cancelar, set(), "aguardando envio").texto
    assert o.completar(cancelar, {"Brasil"}, None) == cancelar


def test_assistente_usa_pais_e_status(cliente, monkeypatch):
    from loja_ia import assistente
    from loja_ia.banco import conectar
    from loja_ia.config import obter_config

    cfg, recebidos = obter_config(), []
    with conectar(cfg.banco) as con:
        portugues = con.execute("SELECT cliente_id FROM clientes WHERE pais = 'PT' LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO pedidos (pedido_id, cliente_id, data, categoria, valor, status, entrega_prevista)"
                    " VALUES (999999, ?, '2026-11-20', 'Roupas', 10, 'em transporte', '2026-11-27')", (portugues,))
    monkeypatch.setattr(assistente, "consultar", lambda m, e: (recebidos.append(m[-1].content), (None, None))[1])
    for estado in ("desligada", "ligada"):
        monkeypatch.setattr(cfg, "ontologia", estado)
        assistente.responder("Qual é o prazo de entrega?", portugues)
        assistente.responder("Quero cancelar o pedido 999999.", portugues)
    assert "3 a 7" in recebidos[0] and "3 a 7" not in recebidos[2] and "2 a 5" in recebidos[2]
    assert "não é possível cancelar" not in recebidos[1] and "não é possível cancelar o pedido" in recebidos[3]


def test_pedido_entregue_orienta_e_nao_fala_de_rastreio(cliente, monkeypatch):
    from loja_ia import assistente
    from loja_ia.banco import conectar
    from loja_ia.config import obter_config

    cfg, recebidos = obter_config(), []
    with conectar(cfg.banco) as con:
        con.executemany("INSERT INTO pedidos (pedido_id, cliente_id, data, categoria, valor, status, entrega_prevista)"
                        " VALUES (?, 1, '2026-11-20', 'Roupas', 10, ?, '2026-11-27')",
                        [(999998, "entregue"), (999999, "em transporte")])
    monkeypatch.setattr(assistente, "consultar", lambda m, e: (recebidos.append(m[-1].content), (None, None))[1])
    for estado in ("desligada", "ligada"):
        monkeypatch.setattr(cfg, "ontologia", estado)
        for pedido in (999998, 999999):
            recebidos.clear()
            assistente.responder(f"Como acompanho a entrega do pedido {pedido}?", 1)
            entregue = pedido == 999998
            assert ("já foi entregue. Se você não o recebeu" in recebidos[0]) is entregue
            assert ("entregas#rastreamento" in recebidos[0]) is not entregue
            assert ("Entrega prevista" in recebidos[0]) is not entregue
<<<<<<< HEAD
            assert "de 20/11/2026" in recebidos[0] and "2026-11" not in recebidos[0]
            assert recebidos[0].count("<trecho id") == 1 or not entregue  # nada de nota fiscal ou cancelamento junto


def test_data_do_pedido():
    from loja_ia.assistente import _data

    assert _data("2026-12-02") == "02/12/2026" and _data("2026-12-02 00:00:00") == "02/12/2026"
    assert _data(False) == "não informada"
=======
            assert recebidos[0].count("<trecho id") == 1 or not entregue  # nada de nota fiscal ou cancelamento junto
>>>>>>> origin/main
