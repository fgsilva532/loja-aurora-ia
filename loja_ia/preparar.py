"""Prepara tudo de uma vez: .env, dados, modelos, avaliação e tabelas do Power BI.

Execute: python -m loja_ia.preparar
"""

import secrets

from .config import RAIZ


def main() -> None:
    env = RAIZ / ".env"
    if not env.exists():
        texto = (RAIZ / ".env.example").read_text(encoding="utf-8")
        chave = secrets.token_urlsafe(32)
        env.write_text(texto.replace("SERVICE_API_KEY=", f"SERVICE_API_KEY={chave}", 1), encoding="utf-8")
        print("Arquivo .env criado com uma chave nova.")

    from . import avaliar, clientes, dados, exportar_powerbi, vendas

    for nome, etapa in (("dados", dados.main), ("risco de clientes", clientes.main),
                        ("previsão de vendas", vendas.main), ("avaliação", avaliar.main)):
        print(f"\n== {nome} ==")
        etapa()
    print("\n== Power BI ==")
    print(exportar_powerbi.exportar(RAIZ / "dados" / "loja.db", RAIZ / "powerbi" / "dados"))


if __name__ == "__main__":
    main()
