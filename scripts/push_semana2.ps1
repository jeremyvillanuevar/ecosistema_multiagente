<#
.SYNOPSIS
  Guarda dura del push de la rama semana2 (S2.8).

.DESCRIPTION
  Sube SIEMPRE `origin semana2`: no acepta nombre de rama ni banderas libres.
  Antes de subir comprueba, en este orden, y aborta con codigo 1 si algo falla:
    1. No sobran argumentos.
    2. La rama actual (git branch --show-current) es exactamente `semana2`.
    3. Existe el interprete del proyecto (.venv\Scripts\python.exe).
    4. `python -m src.systems.radar.audit_secrets` sale con codigo 0 y su salida no contiene `POSIBLE SECRETO`.
    5. `python -m src.core.gen_indice_docs --check` sale con codigo 0 (fichas e INDICE.md al dia).
    6. `python -m pytest -q` y `python -m ruff check .` salen con codigo 0 (calidad antes de publicar).
    7. No hay cambios rastreados sin commit (git status --porcelain --untracked-files=no vacio).
  Si todo pasa: `git push origin semana2` y devuelve su codigo.
  Nunca reescribe la historia ni borra ramas o etiquetas: el destino es fijo y no hay banderas libres.

.PARAMETER SoloVerificar
  Hace todas las comprobaciones y NO sube nada (codigo 0 si todo esta en orden).
#>
param(
    [switch]$SoloVerificar
)

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Raiz = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$RamaEsperada = 'semana2'

function Fallar([string]$mensaje) {
    Write-Host "ABORTADO: $mensaje"
    exit 1
}

# 1. Sin argumentos sobrantes: la rama destino no se elige por parametro.
if ($args.Count -gt 0) {
    Fallar 'no acepta argumentos; sube siempre origin semana2 (unico parametro: -SoloVerificar).'
}

Push-Location $Raiz
try {
    # 2. Rama actual.
    $rama = (& git branch --show-current 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'no se pudo leer la rama actual (¿es un repositorio git?).' }
    if ($rama -ne $RamaEsperada) { Fallar "la rama actual es '$rama'; solo se sube '$RamaEsperada'." }

    # 3. Interprete del proyecto.
    $py = Join-Path $Raiz '.venv\Scripts\python.exe'
    if (-not (Test-Path $py)) { Fallar "no existe el interprete del proyecto: $py" }

    # 4. Auditoria de secretos (codigo distinto de 0 o hallazgo => no se sube nada).
    $auditoria = (& $py -m src.systems.radar.audit_secrets 2>&1 | Out-String)
    $codigoAuditoria = $LASTEXITCODE
    if ($codigoAuditoria -ne 0) { Fallar "la auditoria de secretos salio con codigo $codigoAuditoria." }
    if ($auditoria -match 'POSIBLE SECRETO') { Fallar 'la auditoria de secretos encontro un POSIBLE SECRETO; no se sube nada.' }

    # 5. Indice de documentos: fichas e INDICE.md al dia (si no, no se sube nada).
    $indice = (& $py -m src.core.gen_indice_docs --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $indice; Fallar 'Indice de documentos desactualizado o fichas faltantes: corre gen_indice_docs.' }

    # 6. Calidad: pytest y ruff con el interprete del proyecto (si algo falla, no se sube nada).
    $pruebas = (& $py -m pytest -q 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $pruebas; Fallar 'pytest fallo; no se sube nada.' }
    $lint = (& $py -m ruff check . 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $lint; Fallar 'ruff fallo; no se sube nada.' }

    # 7. Arbol limpio de cambios rastreados (los no rastreados ajenos no bloquean).
    $pendiente = (& git status --porcelain --untracked-files=no | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'git status fallo.' }
    if ($pendiente) { Fallar "hay cambios rastreados sin commit:`n$pendiente" }

    if ($SoloVerificar) {
        Write-Host 'Verificacion OK: rama semana2, auditoria limpia, indice de documentos al dia, pytest y ruff en verde y arbol sin cambios pendientes. No se subio nada.'
        exit 0
    }

    Write-Host "Subiendo solo origin $RamaEsperada ..."
    & git push origin semana2
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
