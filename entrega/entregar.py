"""Busca no GitHub a versão liberada para cada ambiente e a instala neste computador, com o Terraform.

O computador pergunta ao GitHub se há novidade. O GitHub nunca entra no computador.
Uso: python3 entrega/entregar.py verificar | situacao | voltar | chaves AMBIENTE | testar IMAGEM
"""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IMAGEM = os.environ.get("LOJA_IMAGEM", "ghcr.io/fgsilva532/loja-aurora-ia")
# Fora do repositório, para o estado do Terraform e as chaves nunca irem para o GitHub.
PASTA = Path(os.environ.get("LOJA_PASTA", Path.home() / ".local/share/loja-aurora"))
TERRAFORM = Path(__file__).resolve().parent / "ambientes"
PORTAS = {"homologacao": 8001, "producao": 8002}
PERGUNTA = "Quanto tempo demora a entrega em Portugal?"


class Falha(RuntimeError):
    """A versão não passou. Falhas de internet ou do Docker usam outros erros, e a versão não é recusada."""


def digest_publicado(etiqueta: str) -> str | None:
    """Impressão digital da imagem que está com a etiqueta, ou None se nenhuma foi liberada ainda."""
    servidor, nome = IMAGEM.split("/", 1)
    protocolo = "http" if servidor.startswith("localhost:") else "https"
    cabecalhos = {"Accept": "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                            "application/vnd.docker.distribution.manifest.list.v2+json, "
                            "application/vnd.docker.distribution.manifest.v2+json"}
    if protocolo == "https":  # imagem pública: o passe de leitura não pede senha
        with urllib.request.urlopen(f"https://{servidor}/token?scope=repository:{nome}:pull", timeout=30) as r:
            cabecalhos["Authorization"] = f"Bearer {json.load(r)['token']}"
    pedido = urllib.request.Request(f"{protocolo}://{servidor}/v2/{nome}/manifests/{etiqueta}",
                                    headers=cabecalhos, method="HEAD")
    try:
        with urllib.request.urlopen(pedido, timeout=30) as r:
            digest = r.headers["Docker-Content-Digest"]
    except urllib.error.HTTPError as erro:
        if erro.code == 404:
            return None
        raise
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest or ""):
        raise ValueError("O GitHub devolveu uma impressão digital inválida.")
    return digest


def terraform(ambiente: str, *args: str, **opcoes) -> subprocess.CompletedProcess:
    amb = os.environ | {"TF_DATA_DIR": str(PASTA / "terraform"), "TF_IN_AUTOMATION": "1"}
    if ambiente:
        amb["TF_WORKSPACE"] = ambiente
    return subprocess.run(["terraform", f"-chdir={TERRAFORM}", *args], env=amb, check=True, text=True, **opcoes)


def preparar_terraform() -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    PASTA.chmod(0o700)  # só o dono lê: aqui ficam as chaves
    terraform("", "init", "-input=false", "-no-color", f"-backend-config=path={PASTA / 'inicial.tfstate'}",
              f"-backend-config=workspace_dir={PASTA / 'ambientes'}", stdout=subprocess.DEVNULL)


def aplicar(ambiente: str, imagem: str) -> None:
    opcoes = PASTA / "opcoes.tfvars"
    extras = [f"-var-file={opcoes}"] if opcoes.exists() else []
    try:
        terraform(ambiente, "apply", "-auto-approve", "-input=false", "-no-color", *extras, f"-var=imagem={imagem}")
    except subprocess.CalledProcessError as erro:
        raise Falha("O Terraform não conseguiu instalar a versão.") from erro


def conferir(ambiente: str) -> None:
    """Teste rápido: a API responde, e o chat cita a fonte."""
    base, evento = f"http://127.0.0.1:{PORTAS[ambiente]}", f"chat-{os.urandom(16).hex()}"
    try:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=10) as r:
                saude = json.load(r)
            rota, corpo, nomes = "message", {"event_id": evento, "message": PERGUNTA}, ("answered", "sources")
        except urllib.error.HTTPError as erro:
            if erro.code != 404:
                raise
            # Versões anteriores aos nomes em inglês. A volta automática pode instalar uma delas.
            with urllib.request.urlopen(f"{base}/saude", timeout=10) as r:
                saude = json.load(r)
            rota, corpo, nomes = "mensagem", {"evento_id": evento, "mensagem": PERGUNTA}, ("respondida", "fontes")
        assert saude == {"status": "ok"}
        pedido = urllib.request.Request(f"{base}/chat/{rota}", json.dumps(corpo).encode(),
                                        {"Content-Type": "application/json", "X-Chat": "1"})
        with urllib.request.urlopen(pedido, timeout=180) as r:
            resposta = json.load(r)
    except (OSError, ValueError, AssertionError) as erro:
        raise Falha(f"A API não respondeu como esperado: {type(erro).__name__}.") from erro
    if not all(resposta[nome] for nome in nomes):
        raise Falha("O chat respondeu sem citar a fonte.")


def ler_estado() -> dict:
    arquivo = PASTA / "versoes.json"
    vazio = {"testadas": [], "recusadas": {a: [] for a in PORTAS}, "atual": {}, "anterior": {}}
    return json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else vazio


def gravar_estado(estado: dict) -> None:
    provisorio = PASTA / "versoes.json.novo"
    provisorio.write_text(json.dumps(estado, indent=2), encoding="utf-8")
    provisorio.replace(PASTA / "versoes.json")  # troca de uma vez: uma queda de luz não deixa o arquivo pela metade


def registrar(texto: str) -> None:
    print(f"[{time.strftime('%d/%m/%Y %H:%M:%S')}] {texto}", flush=True)


def instalar(ambiente: str, digest: str, estado: dict) -> bool:
    """Instala e testa. Se a versão falhar, volta para a que estava no ar."""
    atual = estado["atual"].get(ambiente)
    registrar(f"{ambiente}: instalando {digest[:19]}")
    subprocess.run(["docker", "pull", "-q", f"{IMAGEM}@{digest}"], check=True, stdout=subprocess.DEVNULL)
    try:
        aplicar(ambiente, f"{IMAGEM}@{digest}")
        conferir(ambiente)
    except Falha as erro:
        registrar(f"{ambiente}: versão recusada. {erro}")
        estado["recusadas"][ambiente].append(digest)
        gravar_estado(estado)
        if atual:
            aplicar(ambiente, f"{IMAGEM}@{atual}")
            conferir(ambiente)
            registrar(f"{ambiente}: de volta à versão {atual[:19]}")
        return False
    estado["anterior"][ambiente], estado["atual"][ambiente] = atual, digest
    if ambiente == "homologacao":
        estado["testadas"].append(digest)
    gravar_estado(estado)
    registrar(f"{ambiente}: no ar e testada")
    return True


def verificar(repetir: bool = False) -> bool:
    """Procura versões novas nos dois ambientes. Devolve False se alguma foi recusada."""
    estado, certo, pronto = ler_estado(), True, False
    for ambiente in PORTAS:
        digest = digest_publicado(ambiente)
        if repetir and digest in estado["recusadas"][ambiente]:
            estado["recusadas"][ambiente].remove(digest)
        if digest is None or digest == estado["atual"].get(ambiente) or digest in estado["recusadas"][ambiente]:
            continue
        if ambiente == "producao" and digest not in estado["testadas"]:
            registrar("producao: a versão foi aprovada no GitHub, mas não passou pela homologação deste computador")
            certo = False
            continue
        if not pronto:
            preparar_terraform()
            pronto = True
        certo = instalar(ambiente, digest, estado) and certo
    return certo


def voltar() -> bool:
    """Volta a produção para a versão anterior. A que saiu não é instalada de novo sozinha."""
    estado = ler_estado()
    atual, anterior = estado["atual"].get("producao"), estado["anterior"].get("producao")
    if not anterior:
        registrar("producao: não há versão anterior guardada")
        return False
    preparar_terraform()
    if not instalar("producao", anterior, estado):
        return False
    estado["anterior"]["producao"] = None
    estado["recusadas"]["producao"].append(atual)
    gravar_estado(estado)
    return True


def situacao() -> None:
    estado = ler_estado()
    for ambiente, porta in PORTAS.items():
        atual, liberada = estado["atual"].get(ambiente), digest_publicado(ambiente)
        if liberada is None:
            nota = "nenhuma versão liberada no GitHub"
        elif liberada == atual:
            nota = "em dia"
        elif liberada in estado["recusadas"][ambiente]:
            nota = f"a versão {liberada[:19]} foi recusada ou retirada aqui"
        else:
            nota = f"há uma versão nova: {liberada[:19]}"
        print(f"{ambiente:12} http://127.0.0.1:{porta}/chat  versão {atual[:19] if atual else 'nenhuma'}  ({nota})")


def chaves(ambiente: str) -> None:
    preparar_terraform()
    saida = terraform(ambiente, "output", "-json", "chaves", stdout=subprocess.PIPE).stdout
    for nome, valor in json.loads(saida).items():
        print(f"{nome}={valor}")


def testar(imagem: str) -> None:
    """Usado no GitHub: cria a homologação em uma máquina descartável e confere a imagem antes de publicar."""
    preparar_terraform()
    aplicar("homologacao", imagem)
    conferir("homologacao")
    registrar("imagem aprovada no teste rápido")


def main() -> int:
    leitor = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    acoes = leitor.add_subparsers(dest="acao", required=True)
    acoes.add_parser("verificar", help="instala as versões novas").add_argument(
        "--repetir", action="store_true", help="tenta de novo uma versão recusada")
    acoes.add_parser("situacao", help="mostra a versão de cada ambiente")
    acoes.add_parser("voltar", help="volta a produção para a versão anterior")
    acoes.add_parser("chaves", help="mostra as chaves de um ambiente").add_argument("ambiente", choices=PORTAS)
    acoes.add_parser("testar", help="testa uma imagem que está neste computador").add_argument("imagem")
    args = leitor.parse_args()

    if args.acao == "situacao":
        situacao()
        return 0
    PASTA.mkdir(parents=True, exist_ok=True)
    with open(PASTA / "trava", "w") as trava:  # uma entrega por vez
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Já há uma entrega em andamento.")
            return 0
        try:
            if args.acao == "verificar":
                return 0 if verificar(args.repetir) else 1
            if args.acao == "voltar":
                return 0 if voltar() else 1
            chaves(args.ambiente) if args.acao == "chaves" else testar(args.imagem)
        except Falha as erro:  # nem a versão anterior funcionou, ou a imagem não passou no teste
            registrar(f"ATENÇÃO: {erro} Veja: docker ps -a")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
