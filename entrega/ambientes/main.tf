# Um ambiente completo: rede, banco, chaves e a API. O mesmo arquivo cria a homologação e a produção.
# Quem escolhe o ambiente é o "workspace" do Terraform, que também separa o que ele guarda de cada um.

terraform {
  required_version = ">= 1.10"

  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 4.7"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # O arquivo de estado tem as chaves. O entregar.py escolhe uma pasta fora do repositório.
  backend "local" {}
}

provider "docker" {}

locals {
  # O que muda de um ambiente para o outro. Um nome fora desta lista dá erro, e nada é criado.
  ambientes = {
    homologacao = { porta = 8001, rede = "172.31.81.0/24" }
    producao    = { porta = 8002, rede = "172.31.82.0/24" }
  }
  ambiente = local.ambientes[terraform.workspace]
  nome     = "loja-aurora-${terraform.workspace}"
  ponte    = cidrhost(local.ambiente.rede, 1) # endereço do computador dentro da rede do ambiente

  modelo = var.ollama ? {
    LLM_MODE            = "ollama"
    LLM_MODEL           = "gemma4:e2b"
    LLM_BASE_URL        = "http://${local.ponte}:11434"
    LLM_TIMEOUT         = "120"
    EMBEDDINGS_MODE     = "ollama"
    EMBEDDINGS_MODEL    = "qwen3-embedding:0.6b"
    EMBEDDINGS_BASE_URL = "http://${local.ponte}:11434"
    } : {
    LLM_MODE        = "simulated"
    EMBEDDINGS_MODE = "local"
  }

  # Até a produção receber a versão com os nomes em inglês, cada ambiente leva os dois. Um programa ignora os do outro.
  nomes_antigos = merge({
    EQUIPE_API_KEY     = random_password.chave["TEAM_API_KEY"].result
    RELATORIOS_API_KEY = random_password.chave["REPORTS_API_KEY"].result
    CHAVE_INTERNA      = random_password.chave["INTERNAL_KEY"].result
    LLM_MODO           = var.ollama ? "ollama" : "simulado"
    EMBEDDINGS_MODO    = var.ollama ? "ollama" : "local"
    ONTOLOGIA          = "ligada"
    PROMPT_VERSAO      = "v2"
  }, var.ollama ? { LLM_TEMPO_LIMITE = "120" } : {})
}

# Chaves sorteadas, diferentes em cada ambiente.
resource "random_password" "chave" {
  for_each = toset(["SERVICE_API_KEY", "TEAM_API_KEY", "REPORTS_API_KEY", "ADMIN_API_KEY", "INTERNAL_KEY"])
  length   = 43
  special  = false
}

# As chaves mudaram de nome, mas continuam com os mesmos valores.
moved {
  from = random_password.chave["EQUIPE_API_KEY"]
  to   = random_password.chave["TEAM_API_KEY"]
}
moved {
  from = random_password.chave["RELATORIOS_API_KEY"]
  to   = random_password.chave["REPORTS_API_KEY"]
}
moved {
  from = random_password.chave["CHAVE_INTERNA"]
  to   = random_password.chave["INTERNAL_KEY"]
}

# Rede própria: um ambiente não enxerga o outro.
resource "docker_network" "rede" {
  name = local.nome
  ipam_config {
    subnet  = local.ambiente.rede
    gateway = local.ponte
  }
}

# Banco próprio. Continua existindo quando a versão da API muda.
resource "docker_volume" "dados" {
  name = "${local.nome}-dados"

  lifecycle {
    prevent_destroy = true
  }
}

resource "docker_container" "api" {
  name    = "${local.nome}-api"
  image   = var.imagem
  restart = "unless-stopped"
  env = [for nome, valor in merge(
    { for nome, chave in random_password.chave : nome => chave.result },
    local.modelo,
    { ONTOLOGY = "on", PROMPT_VERSION = "v2" },
    local.nomes_antigos
  ) : "${nome}=${valor}"]

  ports {
    internal = 8000
    external = local.ambiente.porta
    ip       = "127.0.0.1" # só este computador acessa
  }
  networks_advanced {
    name = docker_network.rede.name
  }
  volumes {
    volume_name    = docker_volume.dados.name
    container_path = "/app/dados"
  }

  # O programa só grava no banco e em /tmp, e não pode ganhar poderes de administrador.
  read_only     = true
  tmpfs         = { "/tmp" = "size=64m" }
  security_opts = ["no-new-privileges"]
  capabilities {
    drop = ["ALL"]
  }

  # O Terraform só termina quando a API responde que está bem.
  wait         = true
  wait_timeout = 240

  depends_on = [docker_container.ollama]
}

# O Ollama só atende dentro do computador. Esta ponte leva os pedidos da API até ele, e só desta rede.
resource "docker_container" "ollama" {
  count        = var.ollama ? 1 : 0
  name         = "${local.nome}-ollama"
  image        = var.imagem_ponte
  restart      = "unless-stopped"
  network_mode = "host"
  user         = "65534"
  read_only    = true
  depends_on   = [docker_network.rede]
  command = [
    "TCP-LISTEN:11434,bind=${local.ponte},fork,reuseaddr",
    "TCP:127.0.0.1:11434",
  ]
  security_opts = ["no-new-privileges"]
  capabilities {
    drop = ["ALL"]
  }
}
