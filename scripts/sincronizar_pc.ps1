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
      5. Habilita e inicia la tarea programada EcosistemaBuzonOrdenes si existe en esta PC
         (si no existe, avisa y continua sin fallar el relevo).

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
      5. Al final (tras verificar y subir), detiene y deshabilita EcosistemaBuzonOrdenes si
         existe en esta PC; si el proceso sigue vivo, ejecuta `buzon_ordenes detener`.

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
$NombreTareaBot = 'EcosistemaBuzonOrdenes'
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

function Habilitar-E-Iniciar-Bot {
    $cmd = Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host "Aviso: cmdlets de ScheduledTask no disponibles; no se inicio '$NombreTareaBot'."
        return
    }
    try {
        $tarea = Get-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue
        if ($null -eq $tarea) {
            Write-Host "Aviso: tarea '$NombreTareaBot' no existe en esta PC; se continua."
            return
        }
        Write-Host ">> Habilitando e iniciando '$NombreTareaBot' ..."
        Enable-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue | Out-Null
        Start-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue
        Write-Host "OK: tarea '$NombreTareaBot' habilitada e iniciada."
    }
    catch {
        Write-Host "Aviso: no se pudo habilitar/iniciar '$NombreTareaBot' ($($_.Exception.Message)); se continua."
    }
}

function Detener-Y-Deshabilitar-Bot([string]$py) {
    $cmd = Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host "Aviso: cmdlets de ScheduledTask no disponibles; no se detuvo '$NombreTareaBot'."
        return
    }
    try {
        $tarea = Get-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue
        if ($null -eq $tarea) {
            Write-Host "Aviso: tarea '$NombreTareaBot' no existe en esta PC; se continua."
            return
        }
        Write-Host ">> Deteniendo y deshabilitando '$NombreTareaBot' ..."
        Stop-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue
        Disable-ScheduledTask -TaskName $NombreTareaBot -ErrorAction SilentlyContinue | Out-Null
        if ($py -and (Test-Path $py)) {
            $estadoRaw = (& $py -m src.core.buzon_ordenes estado 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $estadoRaw) {
                try {
                    $estadoBot = $estadoRaw | ConvertFrom-Json
                    if ($estadoBot.vivo) {
                        Write-Host ">> El proceso del bot sigue vivo; ejecutando buzon_ordenes detener ..."
                        & $py -m src.core.buzon_ordenes detener | Out-Null
                    }
                }
                catch {
                    Write-Host "Aviso: no se pudo interpretar el estado del bot; ejecutando buzon_ordenes detener ..."
                    & $py -m src.core.buzon_ordenes detener | Out-Null
                }
            }
        }
        Write-Host "OK: tarea '$NombreTareaBot' detenida y deshabilitada."
    }
    catch {
        Write-Host "Aviso: no se pudo detener/deshabilitar '$NombreTareaBot' ($($_.Exception.Message)); se continua."
    }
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
        Habilitar-E-Iniciar-Bot
        Write-Host "RECORDATORIO: el bot de Telegram ($NombreTareaBot) debe correr en UNA sola PC a la vez para evitar 409 Conflict."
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
        }
        else {
            & gh auth status 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "Aviso: gh CLI no esta autenticado; ejecuta 'gh auth login' o abre el PR manualmente."
            }
            else {
                $prsRaw = (& gh pr list --head $rama --base main --state open --json number,url 2>$null | Out-String).Trim()
                if ($LASTEXITCODE -eq 0 -and $prsRaw -and $prsRaw -ne '[]') {
                    $prs = $prsRaw | ConvertFrom-Json
                    foreach ($pr in $prs) {
                        Write-Host "PR abierto existente #$($pr.number): $($pr.url)"
                    }
                    Write-Host "No se hace merge automatico: cuando CI este en verde usa 'gh pr merge --merge' (sin borrar ramas)."
                }
                else {
                    Write-Host ">> Creando PR de '$rama' hacia 'main' ..."
                    & gh pr create --base main --head $rama --fill
                    if ($LASTEXITCODE -ne 0) {
                        Write-Host "Aviso: no se pudo crear el PR automaticamente; revisa gh pr create --base main --head $rama."
                    }
                    else {
                        Write-Host "No se hace merge automatico: cuando CI este en verde usa 'gh pr merge --merge' (sin borrar ramas)."
                    }
                }
            }
        }

        # Al final del cierre (tras verificar y subir), detener y deshabilitar el bot en esta PC.
        Detener-Y-Deshabilitar-Bot $py
        exit 0
    }
}
finally {
    Pop-Location
}
