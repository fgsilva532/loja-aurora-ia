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
