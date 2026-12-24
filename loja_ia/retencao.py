"""Apaga registros antigos. A API faz isso ao abrir e uma vez por dia.

Execute: python -m loja_ia.retencao           mostra o que seria apagado, sem apagar
         python -m loja_ia.retencao --apagar  apaga; não dá para desfazer
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .banco import conectar, preparar
from .config import obter_config


def limpar(banco: Path, dias: int, dias_metricas: int, apagar: bool) -> dict[str, int]:
    """Clientes, pedidos e chamados abertos nunca entram na limpeza."""
    agora = datetime.now(UTC)
    corte, corte_metricas, instante = (
        x.isoformat(timespec="seconds") for x in (agora - timedelta(days=dias), agora - timedelta(days=dias_metricas), agora))
    regras = {
        "atendimentos": ("criado_em < ?", corte),
        "avaliacoes_usuario": ("criado_em < ?", corte),
        "chamados": ("status <> 'aberto' AND coalesce(resolvido_em, criado_em) < ?", corte),
        "pedidos_acompanhados": ("coalesce(mudou_em, criado_em) < ?", corte),
        "acessos": ("criado_em < ?", corte),
        "recusas": ("minuto < ?", corte),
        "metricas": ("criado_em < ?", corte_metricas),
        # Os códigos ficam uma hora, para contar quantos foram pedidos.
        "login_codigos": ("criado_em < ?", (agora - timedelta(hours=1)).isoformat(timespec="seconds")),
        "login_passes": ("expira_em < ?", instante),
    }
    total = {}
    with conectar(banco) as con:
        con.execute("PRAGMA secure_delete = ON")  # apaga também o conteúdo dentro do arquivo do banco
        for tabela, (condicao, limite) in regras.items():
            if apagar:
                total[tabela] = con.execute(f"DELETE FROM {tabela} WHERE {condicao}", (limite,)).rowcount
            else:
                total[tabela] = con.execute(f"SELECT count(*) FROM {tabela} WHERE {condicao}", (limite,)).fetchone()[0]
        if apagar:  # o histórico acompanha o chamado
            con.execute("DELETE FROM chamado_mensagens WHERE chamado_id NOT IN (SELECT id FROM chamados)")
    return total


def limpar_pela_config(apagar: bool = True) -> dict[str, int]:
    cfg = obter_config()
    return limpar(cfg.banco, cfg.retencao_dias, cfg.retencao_metricas_dias, apagar)


def main() -> None:
    apagar = "--apagar" in sys.argv[1:]
    preparar(obter_config().banco)
    print("Apagados:" if apagar else "Seriam apagados (nada foi removido):")
    for tabela, n in limpar_pela_config(apagar).items():
        print(f"  {tabela}: {n}")


if __name__ == "__main__":
    main()
