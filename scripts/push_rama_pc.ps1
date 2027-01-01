<#
.SYNOPSIS
  Guarda dura del push de la rama de esta PC (YOSI, PER0, ...) con modo desacoplado.

.DESCRIPTION
  Sube la rama actual de la PC a `origin` con el mismo nombre (`git push -u origin <rama>`).
  Antes de subir comprueba, en este orden, y aborta con codigo 1 si algo falla:
    1. No sobran argumentos.
    2. La rama actual (git branch --show-current) es una rama de PC (`^[A-Z][A-Z0-9]{1,15}$`)
       o `sesion/<slug>`. Rechaza `main`, las historicas (`semana2`, `PER1`, `version-unificada`)
       y HEAD desacoplado.
    3. Existe el interprete del proyecto (.venv\Scripts\python.exe).
    4. `python -m src.systems.radar.audit_secrets` sale con codigo 0 y sin `POSIBLE SECRETO`.
    5. `python -m src.core.gen_indice_docs --check` sale con codigo 0.
    5b. `python -m src.core.gen_indice_bitacora --check` sale con codigo 0.
    6. `python -m src.core.memoria_check --check` sale con codigo 0.
    7. `python -m pytest -q` y `python -m ruff check .` salen con codigo 0.
    8. No hay cambios rastreados sin commit (git status --porcelain --untracked-files=no vacio).
  Si todo pasa: `git push -u origin <rama>` y devuelve su codigo.
  Nunca reescribe historia ni borra ramas o etiquetas; prohibido forzar el push.

  Cada fase deja su estado en `logs\push_rama_pc.estado.json` con `fase`, `rc`, `mensaje`, `ts`
  y `pid`; al terminar, `fase` = `fin` y `rc` = codigo final (si una compuerta falla, `fase` =
  `abortado`, `rc` = 1 y `mensaje` dice cual, y NO se sube nada).

.PARAMETER SoloVerificar
  Hace todas las comprobaciones y NO sube nada (codigo 0 si todo esta en orden).

.PARAMETER Desacoplado
  Se relanza a si mismo en segundo plano, devuelve al instante la ruta del archivo de estado y
  sigue trabajando aparte. El avance se consulta con -Estado.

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
. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')
$RamasHistoricas = @('semana2', 'PER1', 'version-unificada')
$PatronPC = '^[A-Z][A-Z0-9]{1,15}$'
$PatronSesion = '^sesion/[a-z0-9][a-z0-9._-]*$'
$RutaEstado = Join-Path $Raiz 'logs\push_rama_pc.estado.json'

function Escribir-Estado([string]$fase, $rc, [string]$mensaje) {
    $carpeta = Split-Path -Parent $RutaEstado
    if (-not (Test-Path $carpeta)) { New-Item -ItemType Directory -Force -Path $carpeta | Out-Null }
    $datos = [ordered]@{
        fase = $fase
        rc = $rc
        mensaje = $mensaje
        ts = Get-AhoraLimaIso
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

# 1. Sin argumentos sobrantes: la rama destino es siempre la rama actual de la PC.
if ($args.Count -gt 0) {
    Fallar 'no acepta argumentos; sube siempre la rama actual de la PC (parametros: -SoloVerificar, -Desacoplado, -Estado).'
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
    $salida = Join-Path $Raiz 'logs\push_rama_pc.salida.txt'
    $errores = Join-Path $Raiz 'logs\push_rama_pc.error.txt'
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
    if (-not $rama) { Fallar 'HEAD desacoplado: no se puede subir sin estar en una rama de PC o sesion/<slug>.' }
    if ($rama -ceq 'main') { Fallar "no se permite push directo a 'main'; trabaja en la rama de tu PC y abre PR." }
    if ($RamasHistoricas -ccontains $rama) {
        Fallar "la rama '$rama' es historica (no se trabaja ni se publica en ella); usa la rama de tu PC (YOSI, PER0, ...) o sesion/<slug>."
    }
    if (-not ($rama -cmatch $PatronPC -or $rama -cmatch $PatronSesion)) {
        Fallar "la rama '$rama' no sigue la politica de ramas: usa una rama de PC (^[A-Z][A-Z0-9]{1,15}$) o sesion/<slug>."
    }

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

    # 5. Indice de documentos: fichas e INDICE.md al dia.
    Escribir-Estado 'indice' $null 'indice de documentos'
    $indice = (& $py -m src.core.gen_indice_docs --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $indice; Fallar 'Indice de documentos desactualizado o fichas faltantes: corre gen_indice_docs.' }

    # 5b. Indice de bitacoras: docs/bitacora_cline/INDICE.md generado y fichas validas.
    Escribir-Estado 'indice_bitacoras' $null 'indice de bitacoras'
    $indiceBitacoras = (& $py -m src.core.gen_indice_bitacora --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $indiceBitacoras; Fallar 'Indice de bitacoras desactualizado o fichas invalidas: corre gen_indice_bitacora.' }

    # 6. Memoria persistente: estructura, tope de lineas y cero rutas/secretos prohibidos.
    Escribir-Estado 'memoria' $null 'verificando memoria persistente'
    $memoria = (& $py -m src.core.memoria_check --check 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $memoria; Fallar 'Memoria persistente invalida: corre memoria_check --check.' }

    # 7. Calidad: pytest y ruff con el interprete del proyecto.
    Escribir-Estado 'pytest' $null 'pytest en curso (puede tardar ~50 s)'
    $pruebas = (& $py -m pytest -q 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $pruebas; Fallar 'pytest fallo; no se sube nada.' }
    Escribir-Estado 'ruff' $null 'ruff en curso'
    $lint = (& $py -m ruff check . 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { Write-Host $lint; Fallar 'ruff fallo; no se sube nada.' }

    # 8. Arbol limpio de cambios rastreados (los no rastreados ajenos no bloquean).
    Escribir-Estado 'arbol' $null 'comprobando cambios sin commit'
    $pendiente = (& git status --porcelain --untracked-files=no | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'git status fallo.' }
    if ($pendiente) { Fallar "hay cambios rastreados sin commit:`n$pendiente" }

    if ($SoloVerificar) {
        Escribir-Estado 'fin' 0 "verificacion OK: rama $rama, auditoria limpia, indice al dia, pytest y ruff en verde y arbol limpio. No se subio nada."
        Write-Host "Verificacion OK: rama $rama, auditoria limpia, indice de documentos al dia, pytest y ruff en verde y arbol sin cambios pendientes. No se subio nada."
        exit 0
    }

    Escribir-Estado 'push' $null "subiendo origin $rama"
    Write-Host "Subiendo solo origin $rama ..."
    & git push -u origin $rama
    $codigoPush = $LASTEXITCODE
    if ($codigoPush -eq 0) {
        Escribir-Estado 'fin' 0 "push completado: origin $rama al dia"
    } else {
        Escribir-Estado 'fin' $codigoPush "git push -u origin $rama salio con codigo $codigoPush"
    }
    exit $codigoPush
}
finally {
    Pop-Location
}
