variable "imagem" {
  description = "Imagem da API. Na entrega, vem com a impressão digital (@sha256:...), que identifica uma única versão."
  type        = string
}

variable "ollama" {
  description = "Liga o Ollama deste computador. Desligado, usa o modo simulado."
  type        = bool
  default     = false
}

variable "imagem_ponte" {
  description = "Programa que leva os pedidos da API até o Ollama."
  type        = string
  default     = "alpine/socat@sha256:9377a8c05fe81402d2f68885eb417d485c02c1456b9ca6b8b60ce09064252908"
}
