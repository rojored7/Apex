# Política del worker (S5-D11): descifrar y renovar su token. No cifra.
# v0.3 (S6-D6, D41): firma y verifica con apex-sign-audit (solo el worker firma la auditoría).
# S10-G1 (S10-D55): firma y verifica con apex-sign-backup (ML-DSA-65, manifiestos de respaldo).
# Sin rotate, config, delete, trim ni export (M-2c).
path "transit/decrypt/apex-kek" {
  capabilities = ["update"]
}

path "transit/sign/apex-sign-audit" {
  capabilities = ["update"]
}

path "transit/verify/apex-sign-audit" {
  capabilities = ["update"]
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
