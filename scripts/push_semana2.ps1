<#
.SYNOPSIS
  Guarda dura del push de la rama semana2 (S2.8) con modo desacoplado (S2.24).

.DESCRIPTION
  Sube SIEMPRE `origin semana2`: no acepta nombre de rama ni banderas libres.
  Antes de subir comprueba, en este orden, y aborta con codigo 1 si algo falla:
    1. No sobran argumentos.
    2. La rama actual (git branch --show-current) es exactamente `semana2`.
    3. Existe el interprete del proyecto (.venv\Scripts\python.exe).
    4. `python -m src.systems.radar.audit_secrets` sale con codigo 0 y su salida no contiene `POSIBLE SECRETO`.
    5. `python -m src.core.gen_indice_docs --check` sale con codigo 0 (fichas e INDICE.md al dia).
    5b. `python -m src.core.gen_indice_bitacora --check` sale con codigo 0 (indice de bitacoras al dia
       y fichas de bitacora validas).
    6. `python -m src.core.memoria_check --check` sale con codigo 0 (memoria persistente integra y acotada).
    7. `python -m pytest -q` y `python -m ruff check .` salen con codigo 0 (calidad antes de publicar).
    8. No hay cambios rastreados sin commit (git status --porcelain --untracked-files=no vacio).
  Si todo pasa: `git push origin semana2` y devuelve su codigo.
  Nunca reescribe la historia ni borra ramas o etiquetas: el destino es fijo y no hay banderas libres.

  Cada fase deja su estado en `logs\push_semana2.estado.json` con `fase`, `rc`, `mensaje`, `ts`
  y `pid`; al terminar, `fase` = `fin` y `rc` = codigo final (si una compuerta falla, `fase` =
  `abortado`, `rc` = 1 y `mensaje` dice cual, y NO se sube nada).

.PARAMETER SoloVerificar
  Hace todas las comprobaciones y NO sube nada (codigo 0 si todo esta en orden).

.PARAMETER Desacoplado
  Se relanza a si mismo en segundo plano (mismo script, mismas compuertas en el mismo orden),
  devuelve al instante la ruta del archivo de estado y sigue trabajando aparte: el push corre
  pytest (~50 s) y el shell de Cline corta la llamada a los 30 s. El avance se consulta con -Estado.

.PARAMETER Estado
  Solo imprime el archivo de estado del ultimo push desacoplado y sale con 0.

.PARAMETER Trabajador
  Uso interno de -Desacoplado (el proceso de segundo plano): corre las compuertas y el push.
#>
param(
    [switch]$SoloVerificar,
    [switch]$Desacoplado,
    [switch]$Estado,
    [switch]$Trabajador
)

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Raiz = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$RamaEsperada = 'semana2'
$RutaEstado = Join-Path $Raiz 'logs\push_semana2.estado.json'

function Escribir-Estado([string]$fase, $rc, [string]$mensaje) {
    $carpeta = Split-Path -Parent $RutaEstado
    if (-not (Test-Path $carpeta)) { New-Item -ItemType Directory -Force -Path $carpeta | Out-Null }
    $datos = [ordered]@{
        fase = $fase
        rc = $rc
        mensaje = $mensaje
        ts = (Get-Date).ToString('o')
        pid = $PID
    }
    # Sin BOM: el archivo lo leen PowerShell (-Estado) y las pruebas (JSON estricto).
    $texto = ($datos | ConvertTo-Json -Compress)
    [System.IO.File]::WriteAllText($RutaEstado, $texto, (New-Object System.Text.UTF8Encoding($false)))
}

function Fallar([string]$mensaje) {
    Escribir-Estado 'abortado' 1 $mensaje
    Write-Host "ABORTADO: $mensaje"
    exit 1
}

# 1. Sin argumentos sobrantes: la rama destino no se elige por parametro.
if ($args.Count -gt 0) {
    Fallar 'no acepta argumentos; sube siempre origin semana2 (parametros: -SoloVerificar, -Desacoplado, -Estado).'
}

# -Estado: solo imprime el estado del ultimo push desacoplado.
if ($Estado) {
    if (-not (Test-Path $RutaEstado)) {
        Write-Host "No hay estado de push todavia: $RutaEstado"
        exit 0
    }
    Get-Content -LiteralPath $RutaEstado -Raw
    exit 0
}

# -Desacoplado: relanza ESTE script en segundo plano y devuelve al instante la ruta del estado.
if ($Desacoplado) {
    Escribir-Estado 'lanzado' $null "push desacoplado lanzado; el avance queda en $RutaEstado"
    $shell = (Get-Process -Id $PID).Path
    $salida = Join-Path $Raiz 'logs\push_semana2.salida.txt'
    $errores = Join-Path $Raiz 'logs\push_semana2.error.txt'
    $argTexto = '-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Trabajador'
    if ($SoloVerificar) { $argTexto = "$argTexto -SoloVerificar" }
    Start-Process -FilePath $shell -ArgumentList $argTexto -WindowStyle Hidden `
        -RedirectStandardOutput $salida -RedirectStandardError $errores | Out-Null
    Write-Host "Push desacoplado en segundo plano. Estado: $RutaEstado"
    Write-Host "Salida del trabajador: $salida"
    exit 0
}

Push-Location $Raiz
try {
    # 2. Rama actual.
    Escribir-Estado 'rama' $null 'comprobando la rama actual'
    $rama = (& git branch --show-current 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'no se pudo leer la rama actual (¿es un repositorio git?).' }
    if ($rama -ne $RamaEsperada) { Fallar "la rama actual es '$rama'; solo se sube '$RamaEsperada'." }

    # 3. Interprete del proyecto.
    Escribir-Estado 'interprete' $null 'comprobando el interprete del proyecto'
    $py = Join-Path $Raiz '.venv\Scripts\python.exe'
    if (-not (Test-Path $py)) { Fallar "no existe el interprete del proyecto: $py" }

    # 4. Auditoria de secretos (codigo distinto de 0 o hallazgo => no se sube nada).
    Escribir-Estado 'auditoria_secretos' $null 'auditoria de secretos'
    $auditoria = (& $py -m src.systems.radar.audit_secrets 2>&1 | Out-String)
    $codigoAuditoria = $LASTEXITCODE
    if ($codigoAuditoria -ne 0) { Fallar "la auditoria de secretos salio con codigo $codigoAuditoria." }
    if ($auditoria -match 'POSIBLE SECRETO') { Fallar 'la auditoria de secretos encontro un POSIBLE SECRETO; no se sube nada.' }

    # 5. Indice de documentos: fichas e INDICE.md al dia (si no, no se sube nada).
    Escribir-Estado 'indice' $null 'indice de documentos'
    $indice = (& $py -m src.core.gen_indice_docs --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $indice; Fallar 'Indice de documentos desactualizado o fichas faltantes: corre gen_indice_docs.' }

    # 5b. Indice de bitacoras: docs/bitacora_cline/INDICE.md generado y fichas de bitacora validas.
    Escribir-Estado 'indice_bitacoras' $null 'indice de bitacoras'
    $indiceBitacoras = (& $py -m src.core.gen_indice_bitacora --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $indiceBitacoras; Fallar 'Indice de bitacoras desactualizado o fichas invalidas: corre gen_indice_bitacora.' }

    # 6. Memoria persistente: estructura, tope de lineas y cero rutas/secretos prohibidos.
    Escribir-Estado 'memoria' $null 'verificando memoria persistente'
    $memoria = (& $py -m src.core.memoria_check --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $memoria; Fallar 'Memoria persistente invalida: corre memoria_check --check.' }

    # 7. Calidad: pytest y ruff con el interprete del proyecto (si algo falla, no se sube nada).
    Escribir-Estado 'pytest' $null 'pytest en curso (puede tardar ~50 s)'
    $pruebas = (& $py -m pytest -q 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $pruebas; Fallar 'pytest fallo; no se sube nada.' }
    Escribir-Estado 'ruff' $null 'ruff en curso'
    $lint = (& $py -m ruff check . 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $lint; Fallar 'ruff fallo; no se sube nada.' }

    # 7. Arbol limpio de cambios rastreados (los no rastreados ajenos no bloquean).
    Escribir-Estado 'arbol' $null 'comprobando cambios sin commit'
    $pendiente = (& git status --porcelain --untracked-files=no | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'git status fallo.' }
    if ($pendiente) { Fallar "hay cambios rastreados sin commit:`n$pendiente" }

    if ($SoloVerificar) {
        Escribir-Estado 'fin' 0 'verificacion OK: rama semana2, auditoria limpia, indice al dia, pytest y ruff en verde y arbol limpio. No se subio nada.'
        Write-Host 'Verificacion OK: rama semana2, auditoria limpia, indice de documentos al dia, pytest y ruff en verde y arbol sin cambios pendientes. No se subio nada.'
        exit 0
    }

    Escribir-Estado 'push' $null 'subiendo origin semana2'
    Write-Host "Subiendo solo origin $RamaEsperada ..."
    & git push origin semana2
    $codigoPush = $LASTEXITCODE
    if ($codigoPush -eq 0) {
        Escribir-Estado 'fin' 0 'push completado: origin semana2 al dia'
    } else {
        Escribir-Estado 'fin' $codigoPush "git push origin semana2 salio con codigo $codigoPush"
    }
    exit $codigoPush
}
finally {
    Pop-Location
}
