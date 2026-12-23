output "endereco" {
  value = "http://127.0.0.1:${local.ambiente.porta}"
}

# "sensitive" esconde as chaves na tela. Para ver: python3 entrega/entregar.py chaves homologacao
output "chaves" {
  value     = { for nome, chave in random_password.chave : nome => chave.result if nome != "CHAVE_INTERNA" }
  sensitive = true
}
