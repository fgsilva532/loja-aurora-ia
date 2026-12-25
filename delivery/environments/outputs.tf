output "address" {
  value = "http://127.0.0.1:${local.environment.port}"
}

# "sensitive" hides the keys on the screen. To see them: python3 delivery/deliver.py keys staging
output "keys" {
  value     = { for name, key in random_password.key : name => key.result if name != "INTERNAL_KEY" }
  sensitive = true
}
