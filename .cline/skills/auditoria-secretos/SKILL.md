---
name: auditoria-secretos
description: Cómo ejecutar y mantener la auditoría de secretos hardcodeados (src/systems/radar/audit_secrets.py) en este repo. Úsalo antes de escanear el árbol en busca de claves o tokens, o al añadir patrones de detección.
---

# SKILL: Auditoría de Seguridad (Security Audit)

## Descripción
Este skill proporciona un agente auditor capaz de escanear el ecosistema en busca de secretos expuestos (API keys, tokens, passwords) hardcodeados en el código fuente.

> Vivía en `src/systems/radar/SKILL.md`, pero **no es** el skill del radar: es la auditoría de secretos (H-15 de `docs/auditorias/2026-12-14_auditoria_integral.md`).

## Uso
Ejecutar el script directamente desde la raíz del proyecto para realizar un escaneo recursivo:

```bash
python src/systems/radar/audit_secrets.py
```

## Reglas de Ejecución
- Se excluyen automáticamente los directorios configurados en `IGNORE_DIRS` (incluyendo `.venv`, base de datos y logs).
- Si se encuentra un secreto, el script reporta la ubicación (archivo y línea) sin imprimir el valor del secreto en los logs.
- Todo hallazgo debe ser mitigado inmediatamente moviendo el valor a `.env` y eliminando la referencia hardcodeada.

## Mantenimiento
- Para añadir nuevos patrones de detección, modificar la lista `SECRET_PATTERNS` en `src/systems/radar/audit_secrets.py`.
