<#
.SYNOPSIS
  Ciclo de relevo entre PCs: -Inicio trae origin/main a la rama de la PC; -Cierre verifica, sube y abre PR.

.DESCRIPTION
  Implementa el ciclo de relevo entre PCs (politica de ramas del 29-dic-2026):
    -Inicio:
      1. Verifica que la rama actual sea una rama de PC (o sesion/<slug>); rechaza main,
         historicas (semana2, PER1, version-unificada) y HEAD desacoplado.
      2. Aborta si el arbol tiene cambios rastreados sin commit.
      3. Ejecuta `git fetch origin`.
      4. Trae `origin/main` a la rama actual con merge (fast-forward si se puede; nunca
       fuerza ni reset duro).
      5. Recuerda verificar en que PC corre el bot de Telegram (EcosistemaBuzonOrdenes).

    -Cierre:
      1. Verifica que la rama actual sea una rama de PC (o sesion/<slug>); rechaza main,
         historicas y HEAD desacoplado.
      2. Ejecuta verificaciones rapidas: audit_secrets, gen_indice_docs --check,
         memoria_check --check, candado_ssot --check, skillopt_gobierno --check,
         politica_ramas --check y ruff check .
      3. Sube la rama actual llamando a `scripts\push_rama_pc.ps1` (que corre pytest y hace
         `git push -u origin <rama>`).
      4. Si `gh` esta disponible y autenticado, informa el PR abierto existente o crea el PR
         de `<rama>` hacia `main`. Nunca hace merge.

.PARAMETER Inicio
  Trae origin/main a la rama actual de la PC al comenzar a trabajar.

.PARAMETER Cierre
  Ejecuta compuertas rapidas, sube la rama de la PC y gestiona el PR hacia main (sin merge).
#>
param(
    [switch]$Inicio,
    [switch]$Cierre
)

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Raiz = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$RamasHistoricas = @('semana2', 'PER1', 'version-unificada')
$PatronPC = '^[A-Z][A-Z0-9]{1,15}$'
$PatronSesion = '^sesion/[a-z0-9][a-z0-9._-]*$'

function Fallar([string]$mensaje) {
    Write-Host "ABORTADO: $mensaje"
    exit 1
}

function Validar-RamaActual {
    $rama = (& git branch --show-current 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Fallar 'no se pudo leer la rama actual (¿es un repositorio git?).' }
    if (-not $rama) { Fallar 'HEAD desacoplado: colocate en la rama de tu PC antes de sincronizar.' }
    if ($rama -ceq 'main') { Fallar "no se sincroniza directamente sobre 'main'; usa la rama de tu PC." }
    if ($RamasHistoricas -ccontains $rama) {
        Fallar "la rama '$rama' es historica; usa la rama de tu PC (YOSI, PER0, ...) o sesion/<slug>."
    }
    if (-not ($rama -cmatch $PatronPC -or $rama -cmatch $PatronSesion)) {
        Fallar "la rama '$rama' no sigue la politica de ramas: usa una rama de PC (^[A-Z][A-Z0-9]{1,15}$) o sesion/<slug>."
    }
    return $rama
}

function Ejecutar-Check([string]$nombre, [string]$py, [string[]]$argumentos) {
    Write-Host ">> $nombre ..."
    $salida = (& $py @argumentos 2>&1 | Out-String)
    $codigo = $LASTEXITCODE
    if ($codigo -ne 0) {
        Write-Host $salida
        Fallar "$nombre fallo (rc=$codigo)."
    }
    return $salida
}

if ($args.Count -gt 0) {
    Fallar 'no acepta argumentos posicionales (usa -Inicio o -Cierre).'
}
if (($Inicio -and $Cierre) -or (-not $Inicio -and -not $Cierre)) {
    Fallar 'debes indicar exactamente uno de: -Inicio o -Cierre.'
}

Push-Location $Raiz
try {
    $rama = Validar-RamaActual

    if ($Inicio) {
        $pendiente = (& git status --porcelain --untracked-files=no | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Fallar 'git status fallo.' }
        if ($pendiente) {
            Fallar "hay cambios rastreados sin commit; commitea o guarda antes de sincronizar:`n$pendiente"
        }

        Write-Host ">> git fetch origin ..."
        & git fetch origin
        if ($LASTEXITCODE -ne 0) { Fallar 'git fetch origin fallo.' }

        Write-Host ">> trayendo origin/main a '$rama' (fast-forward si se puede, o merge) ..."
        & git merge --no-edit origin/main
        if ($LASTEXITCODE -ne 0) {
            Fallar "el merge de origin/main en '$rama' fallo; resuelve los conflictos manualmente (nunca uses reset duro ni fuerza)."
        }

        Write-Host ""
        Write-Host "OK: rama '$rama' sincronizada con origin/main."
        Write-Host "RECORDATORIO: verifica en que PC corre el bot de Telegram (tarea programada EcosistemaBuzonOrdenes)."
        Write-Host "Debe correr en UNA sola PC a la vez para evitar 409 Conflict."
        exit 0
    }

    if ($Cierre) {
        $py = Join-Path $Raiz '.venv\Scripts\python.exe'
        if (-not (Test-Path $py)) { Fallar "no existe el interprete del proyecto: $py" }

        $auditoria = Ejecutar-Check 'audit_secrets' $py @('-m', 'src.systems.radar.audit_secrets')
        if ($auditoria -match 'POSIBLE SECRETO') {
            Fallar 'la auditoria de secretos encontro un POSIBLE SECRETO; no se sube nada.'
        }
        Ejecutar-Check 'gen_indice_docs --check' $py @('-m', 'src.core.gen_indice_docs', '--check') | Out-Null
        Ejecutar-Check 'memoria_check --check' $py @('-m', 'src.core.memoria_check', '--check') | Out-Null
        Ejecutar-Check 'candado_ssot --check' $py @('-m', 'src.core.candado_ssot', '--check') | Out-Null
        Ejecutar-Check 'skillopt_gobierno --check' $py @('-m', 'src.core.skillopt_gobierno', '--check') | Out-Null
        Ejecutar-Check 'politica_ramas --check' $py @('-m', 'src.core.politica_ramas', '--check') | Out-Null
        Ejecutar-Check 'ruff check .' $py @('-m', 'ruff', 'check', '.') | Out-Null

        $pushScript = Join-Path $PSScriptRoot 'push_rama_pc.ps1'
        if (-not (Test-Path $pushScript)) { Fallar "falta $pushScript" }
        Write-Host ">> Ejecutando scripts\push_rama_pc.ps1 (incluye pytest y push -u origin $rama) ..."
        & $pushScript
        $codigoPush = $LASTEXITCODE
        if ($codigoPush -ne 0) { exit $codigoPush }

        $gh = Get-Command gh -ErrorAction SilentlyContinue
        if (-not $gh) {
            Write-Host "Aviso: gh CLI no esta disponible; crea el PR de '$rama' a 'main' manualmente en GitHub."
            exit 0
        }
        & gh auth status 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Aviso: gh CLI no esta autenticado; ejecuta 'gh auth login' o abre el PR manualmente."
            exit 0
        }

        $prsRaw = (& gh pr list --head $rama --base main --state open --json number,url 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $prsRaw -and $prsRaw -ne '[]') {
            $prs = $prsRaw | ConvertFrom-Json
            foreach ($pr in $prs) {
                Write-Host "PR abierto existente #$($pr.number): $($pr.url)"
            }
            Write-Host "No se hace merge automatico: cuando CI este en verde usa 'gh pr merge --merge' (sin borrar ramas)."
            exit 0
        }

        Write-Host ">> Creando PR de '$rama' hacia 'main' ..."
        & gh pr create --base main --head $rama --fill
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Aviso: no se pudo crear el PR automaticamente; revisa gh pr create --base main --head $rama."
            exit 0
        }
        Write-Host "No se hace merge automatico: cuando CI este en verde usa 'gh pr merge --merge' (sin borrar ramas)."
        exit 0
    }
}
finally {
    Pop-Location
}
