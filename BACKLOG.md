# BACKLOG DEL ECOSISTEMA

## FASE 1: Profesionalización (Foundation)
- [x] Migración a GitHub.
- [x] CI/CD: GitHub Actions (ruff y pytest).
- [ ] Gestión de Secretos: GitHub Secrets (Cifrado).

## FASE 2: Arquitectura Event-Driven (Cerebro)
- [ ] Implementación de Event Bus (Redis/Cola memoria).
- [ ] Eventos: NUEVA_GENEALOGIA_DETECTADA.
- [ ] Configuración Dinámica con pydantic-settings (migración de JSON a ENV).

## FASE 3: Observabilidad (Telemetría)
- [ ] Logger Centralizado (local/logs/).
- [ ] Sistema de Health Checks (Autodiagnóstico previo a ejecución).
