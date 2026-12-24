variable "image" {
  description = "API image. In a delivery, it comes with its fingerprint (@sha256:...), which identifies a single version."
  type        = string
}

variable "ollama" {
  description = "Uses the Ollama on this computer. When off, uses the simulated mode."
  type        = bool
  default     = false
}

variable "bridge_image" {
  description = "Program that takes the API's requests to Ollama."
  type        = string
  default     = "alpine/socat@sha256:9377a8c05fe81402d2f68885eb417d485c02c1456b9ca6b8b60ce09064252908"
}
