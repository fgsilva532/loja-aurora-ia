"""Regras da entrega: o que vai para cada ambiente e o que acontece quando uma versão falha."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ARQUIVO = Path(__file__).parent.parent / "entrega" / "entregar.py"
A, B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


@pytest.fixture
def entrega(tmp_path, monkeypatch):
    """O programa de entrega, com o GitHub, o Docker e o Terraform trocados por versões falsas."""
    pytest.importorskip("fcntl", reason="a entrega roda no Linux ou no WSL")
    spec = importlib.util.spec_from_file_location("entregar", ARQUIVO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.liberadas, modulo.aplicadas, modulo.defeituosas = {}, [], set()

    def aplicar(ambiente, imagem):
        modulo.aplicadas.append((ambiente, imagem.split("@")[1]))

    def conferir(ambiente):
        if modulo.aplicadas[-1][1] in modulo.defeituosas:
            raise modulo.Falha("com defeito")

    monkeypatch.setattr(modulo, "PASTA", tmp_path)
    monkeypatch.setattr(modulo, "digest_publicado", modulo.liberadas.get)
    monkeypatch.setattr(modulo, "preparar_terraform", lambda: None)
    monkeypatch.setattr(modulo, "aplicar", aplicar)
    monkeypatch.setattr(modulo, "conferir", conferir)
    monkeypatch.setattr(modulo.subprocess, "run", lambda *a, **k: None)
    return modulo


def test_sem_versao_liberada_nada_acontece(entrega):
    assert entrega.verificar() and entrega.aplicadas == []


def test_producao_so_recebe_o_que_passou_na_homologacao(entrega):
    entrega.liberadas["producao"] = A
    assert not entrega.verificar() and entrega.aplicadas == []
    entrega.liberadas["homologacao"] = A
    assert entrega.verificar() and entrega.aplicadas == [("homologacao", A), ("producao", A)]


def test_versao_instalada_nao_e_instalada_de_novo(entrega):
    entrega.liberadas["homologacao"] = A
    assert entrega.verificar() and entrega.verificar() and len(entrega.aplicadas) == 1


def test_versao_com_defeito_volta_para_a_anterior(entrega):
    entrega.liberadas["homologacao"] = A
    entrega.verificar()
    entrega.liberadas["homologacao"] = entrega.liberadas["producao"] = B
    entrega.defeituosas.add(B)
    assert not entrega.verificar()
    assert entrega.aplicadas == [("homologacao", A), ("homologacao", B), ("homologacao", A)]
    entrega.verificar()  # a recusada não é tentada de novo sozinha
    assert len(entrega.aplicadas) == 3 and entrega.ler_estado()["atual"] == {"homologacao": A}
    entrega.defeituosas.clear()
    assert entrega.verificar(repetir=True) and entrega.ler_estado()["atual"] == {"homologacao": B, "producao": B}


def test_falha_de_internet_nao_recusa_a_versao(entrega, monkeypatch):
    def sem_internet(*a, **k):
        raise subprocess.CalledProcessError(1, "docker pull")

    entrega.liberadas["homologacao"] = A
    monkeypatch.setattr(entrega.subprocess, "run", sem_internet)
    with pytest.raises(subprocess.CalledProcessError):
        entrega.verificar()
    assert entrega.aplicadas == [] and entrega.ler_estado()["recusadas"]["homologacao"] == []


def test_voltar_a_producao_nao_reinstala_a_versao_retirada(entrega):
    assert not entrega.voltar()  # ainda não há versão anterior
    for versao in (A, B):
        entrega.liberadas |= {"homologacao": versao, "producao": versao}
        entrega.verificar()
    assert entrega.voltar() and entrega.aplicadas[-1] == ("producao", A)
    quantas = len(entrega.aplicadas)
    assert entrega.verificar() and len(entrega.aplicadas) == quantas
