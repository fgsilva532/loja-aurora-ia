"""Prepara tudo de uma vez: .env, dados, modelos, avaliação e tabelas do Power BI.

Execute: python -m loja_ia.preparar
"""

from . import chaves
from .config import RAIZ


def main() -> None:
    chaves.main()

    from . import avaliar, clientes, dados, exportar_powerbi, vendas

    for nome, etapa in (("dados", dados.main), ("risco de clientes", clientes.main),
                        ("previsão de vendas", vendas.main), ("avaliação", avaliar.main)):
        print(f"\n== {nome} ==")
        etapa()
    print("\n== Power BI ==")
    print(exportar_powerbi.exportar(RAIZ / "dados" / "loja.db", RAIZ / "powerbi" / "dados"))


if __name__ == "__main__":
    main()
