# A complete environment: network, database, keys and the API. The same file creates staging and production.
# The Terraform "workspace" chooses the environment, and also keeps separately what it stores about each one.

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

  # The state file has the keys. deliver.py chooses a folder outside the repository.
  backend "local" {}
}

provider "docker" {}

locals {
  # What changes from one environment to the other. A name outside this list is an error, and nothing is created.
  environments = {
    staging    = { port = 8001, subnet = "172.31.81.0/24" }
    production = { port = 8002, subnet = "172.31.82.0/24" }
  }
  environment = local.environments[terraform.workspace]
  name        = "loja-aurora-${terraform.workspace}"
  bridge      = cidrhost(local.environment.subnet, 1) # the computer's address inside the environment's network

  model = var.ollama ? {
    LLM_MODE            = "ollama"
    LLM_MODEL           = "gemma4:e2b"
    LLM_BASE_URL        = "http://${local.bridge}:11434"
    LLM_TIMEOUT         = "120"
    EMBEDDINGS_MODE     = "ollama"
    EMBEDDINGS_MODEL    = "qwen3-embedding:0.6b"
    EMBEDDINGS_BASE_URL = "http://${local.bridge}:11434"
    } : {
    LLM_MODE        = "simulated"
    EMBEDDINGS_MODE = "local"
  }
}

# Random keys, different in each environment.
resource "random_password" "key" {
  for_each = toset(["SERVICE_API_KEY", "TEAM_API_KEY", "REPORTS_API_KEY", "ADMIN_API_KEY", "INTERNAL_KEY"])
  length   = 43
  special  = false
}

# Its own network: one environment cannot see the other.
resource "docker_network" "network" {
  name = local.name
  ipam_config {
    subnet  = local.environment.subnet
    gateway = local.bridge
  }
}

# Its own database. It is kept when the API version changes.
resource "docker_volume" "data" {
  name = "${local.name}-data"

  lifecycle {
    prevent_destroy = true
  }
}

resource "docker_container" "api" {
  name    = "${local.name}-api"
  image   = var.image
  restart = "unless-stopped"
  env = [for name, value in merge(
    { for name, key in random_password.key : name => key.result },
    local.model,
    { ONTOLOGY = "on", PROMPT_VERSION = "v2" }
  ) : "${name}=${value}"]

  ports {
    internal = 8000
    external = local.environment.port
    ip       = "127.0.0.1" # only this computer has access
  }
  networks_advanced {
    name = docker_network.network.name
  }
  volumes {
    volume_name    = docker_volume.data.name
    container_path = "/app/data"
  }
  # The folder of earlier versions, so that going back to one of them still finds the database.
  volumes {
    volume_name    = docker_volume.data.name
    container_path = "/app/dados"
  }

  # The program only writes to the database and to /tmp, and cannot gain administrator powers.
  read_only     = true
  tmpfs         = { "/tmp" = "size=64m" }
  security_opts = ["no-new-privileges"]
  capabilities {
    drop = ["ALL"]
  }

  # Terraform only finishes when the API says that it is well.
  wait         = true
  wait_timeout = 240

  depends_on = [docker_container.ollama]
}

# Ollama only listens inside the computer. This bridge takes the API's requests to it, and only from this network.
resource "docker_container" "ollama" {
  count        = var.ollama ? 1 : 0
  name         = "${local.name}-ollama"
  image        = var.bridge_image
  restart      = "unless-stopped"
  network_mode = "host"
  user         = "65534"
  read_only    = true
  depends_on   = [docker_network.network]
  command = [
    "TCP-LISTEN:11434,bind=${local.bridge},fork,reuseaddr",
    "TCP:127.0.0.1:11434",
  ]
  security_opts = ["no-new-privileges"]
  capabilities {
    drop = ["ALL"]
  }
}
