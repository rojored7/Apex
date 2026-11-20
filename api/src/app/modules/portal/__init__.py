"""Portal del socio (S10-B1; EP-25, S10-D29).

Módulo de lectura y composición: sin `models.py` y sin SQL propio. Cada ruta `/me/*` entrega el
`member_id` de `OwnerDep` a UN service dueño y proyecta su salida, campo a campo, en un esquema
propio de `schemas.py` (nunca hereda ni reexporta los de otro módulo). `summary.py` es privado y
puro.
"""
