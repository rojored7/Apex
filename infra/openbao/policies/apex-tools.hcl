# Política de tools (CLI del operador, S5-D11): lo del api más rotar la llave, leerla (`key_info`,
# S5-D185) y fijar la versión mínima de descifrado. `rewrap` no está (S5-D55a: la re-envoltura es
# unwrap + wrap; S5-D191). La ruta `config` solo admite `min_decryption_version`. Sin delete, sin
# trim, sin sys/.
# v0.3 (S6-D6, D41, M-2c): firma, verifica y lee apex-sign-audit; no la rota ni la configura.
# S10-G1 (S10-D55): lo mismo con apex-sign-backup (ML-DSA-65); el api no la nombra (L-11).
path "transit/encrypt/apex-kek" {
  capabilities = ["update"]
}

path "transit/decrypt/apex-kek" {
  capabilities = ["update"]
}

path "transit/keys/apex-kek" {
  capabilities = ["read"]
}

path "transit/keys/apex-kek/rotate" {
  capabilities = ["update"]
}

path "transit/keys/apex-kek/config" {
  capabilities = ["update"]
  allowed_parameters = {
    "min_decryption_version" = []
  }
}

path "transit/keys/apex-sign-audit" {
  capabilities = ["read"]
}

path "transit/sign/apex-sign-audit" {
  capabilities = ["update"]
}

path "transit/verify/apex-sign-audit" {
  capabilities = ["update"]
}

path "transit/keys/apex-sign-backup" {
  capabilities = ["read"]
}

path "transit/sign/apex-sign-backup" {
  capabilities = ["update"]
}

path "transit/verify/apex-sign-backup" {
  capabilities = ["update"]
}

path "auth/token/renew-self" {
  capabilities = ["update"]
}
