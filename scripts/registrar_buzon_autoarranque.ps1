# Registrar el buzon de ordenes en el Programador de tareas (S2.30, parte 2).
#
# Que hace: deja registrada la tarea del buzon (`python -m src.core.buzon_ordenes iniciar`) SIN
# disparador de inicio de sesion y SIN privilegios elevados (`-RunLevel Limited`). No abre puertos ni
# instala servicios: el buzon escucha Telegram por long polling, asi que basta un proceso de usuario.
# Requisito (30-dic-2026): la tarea NO arranca sola al iniciar sesion; se habilita/inicia y se
# detiene/deshabilita mediante `scripts\sincronizar_pc.ps1 -Inicio` / `-Cierre` (o Start-ScheduledTask).
#
# Uso (desde la raiz del repo):
#   scripts\registrar_buzon_autoarranque.ps1 -Registrar   # por defecto; idempotente (-Force)
#   scripts\registrar_buzon_autoarranque.ps1 -Estado      # estado y ultimo resultado
#   scripts\registrar_buzon_autoarranque.ps1 -Quitar      # desregistra (si no existe, informa)
#
# Decisiones:
# - Sin trigger de inicio de sesion: evita conflictos 409 entre PCs; solo una PC la ejecuta a la vez.
# - `-RunLevel Limited`: el buzon no necesita elevacion y pedirla dejaria una ventana de UAC.
# - La raiz del repo se resuelve desde `$PSScriptRoot` (nada de rutas absolutas de otra maquina).
# - La accion usa el python del `.venv` del repo y `-WorkingDirectory` la raiz, para que
#   `src.core.buzon_ordenes` se importe igual que en la consola.
# - El buzon se NIEGA a arrancar con profundidad de delegacion > 0; el Programador de tareas arranca
#   a profundidad 0, que es justo lo que hace falta.
# - Este script no toca el repositorio (no sube nada) ni eleva privilegios: solo registra una tarea
#   del usuario actual en el Programador de tareas.

[CmdletBinding()]
param(
    [switch]$Registrar,
    [switch]$Quitar,
    [switch]$Estado
)

$ErrorActionPreference = 'Stop'

# Nombre FIJO de la tarea (una sola: registrar dos veces reemplaza, no duplica).
$NombreTarea = 'EcosistemaBuzonOrdenes'

# Raiz del repo = carpeta padre de este script (scripts\..).
$RaizRepo = Split-Path -Parent $PSScriptRoot
$PythonVenv = Join-Path $RaizRepo '.venv\Scripts\python.exe'
. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')

function Formatear-FechaTarea($valor) {
    if ($null -eq $valor) { return '' }
    if ($valor -is [DateTime]) {
        if ($valor -le [DateTime]::MinValue.AddDays(1)) { return '' }
        return Get-AhoraLimaIso -Instante $valor
    }
    return [string]$valor
}

function Get-TareaBuzon {
    Get-ScheduledTask -TaskName $NombreTarea -ErrorAction SilentlyContinue
}

function Registrar-Buzon {
    if (-not (Test-Path -LiteralPath $PythonVenv)) {
        Write-Error "No existe el python del entorno virtual: $PythonVenv"
        exit 1
    }
    $existia = $null -ne (Get-TareaBuzon)
    # La accion es una linea de comandos construida por codigo: sin interpolacion de nada externo.
    $accion = New-ScheduledTaskAction `
        -Execute 'powershell.exe' `
        -Argument "-NoProfile -WindowStyle Hidden -Command `"& '$PythonVenv' -m src.core.buzon_ordenes iniciar`"" `
        -WorkingDirectory $RaizRepo
    $ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    # -RunLevel Limited: sin elevacion de privilegios.
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask `
        -TaskName $NombreTarea `
        -Action $accion `
        -Settings $ajustes `
        -Principal $principal `
        -Description 'Buzon de ordenes del Ecosistema Multiagente (Telegram + cola local)' `
        -Force | Out-Null

    if ($existia) {
        Write-Output "Tarea '$NombreTarea' reemplazada (ya existia): sin disparador de inicio de sesion."
    }
    else {
        Write-Output "Tarea '$NombreTarea' registrada: sin disparador de inicio de sesion, sin privilegios elevados."
    }
    exit 0
}

function Quitar-Buzon {
    if ($null -eq (Get-TareaBuzon)) {
        Write-Output "La tarea '$NombreTarea' no existe: nada que quitar."
        exit 0
    }
    Unregister-ScheduledTask -TaskName $NombreTarea -Confirm:$false
    Write-Output "Tarea '$NombreTarea' eliminada."
    exit 0
}

function Mostrar-Estado {
    $tarea = Get-TareaBuzon
    if ($null -eq $tarea) {
        Write-Output "La tarea '$NombreTarea' no esta registrada."
        exit 0
    }
    $info = Get-ScheduledTaskInfo -TaskName $NombreTarea
    Write-Output "Tarea: $NombreTarea"
    Write-Output "Estado: $($tarea.State)"
    Write-Output "Ultimo resultado: $($info.LastTaskResult)"
    Write-Output "Ultima ejecucion: $(Formatear-FechaTarea $info.LastRunTime)"
    Write-Output "Proxima ejecucion: $(Formatear-FechaTarea $info.NextRunTime)"
    exit 0
}

if ($Quitar) { Quitar-Buzon }
if ($Estado) { Mostrar-Estado }
# Por defecto (o con -Registrar explicito) se registra.
Registrar-Buzon
