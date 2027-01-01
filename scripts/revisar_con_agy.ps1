<#
.SYNOPSIS
  Revision de codigo con agy (Antigravity CLI): otro modelo revisa el diff, en solo lectura. (S2.5)

.DESCRIPTION
  1. Arma el diff de CODIGO RASTREADO en una carpeta temporal fuera del repo (%TEMP%\agy_review).
     Excluye .env*, local/, reportes/, bases de datos, *.ged y la carpeta GENEALOGIA_ROOT si esta dentro del repo.
  2. Audita el diff con SECRET_PATTERNS (scripts/auditar_diff.py). Si hay coincidencias, aborta (codigo 5).
  3. Ejecuta agy en modo plan, con sandbox, desde la carpeta temporal: solo ve revision.diff.
  4. Guarda los hallazgos en %TEMP%\agy_review\revision_agy.txt, los imprime y borra el diff.

  Sin parametros revisa lo no subido: cambios contra origin/main (si existe; si no, HEAD), incluyendo lo no commiteado y los archivos nuevos.

.PARAMETER Commit          Revisa un solo commit (git show).
.PARAMETER Rango           Revisa un rango, p. ej. origin/main..HEAD (git diff).
.PARAMETER Contexto        Objetivo de la tarea en 1-2 frases (sin secretos); ayuda al revisor.
.PARAMETER Excluir         Pathspecs extra a excluir, separados por ;
.PARAMETER MaxCaracteres   Tope del diff (default 150000); si lo pasa, codigo 9.
.PARAMETER Raiz            Raiz del repo (default: la carpeta superior de scripts/). Para pruebas.
.PARAMETER SinAgy          Solo arma y audita el diff (no llama a agy). Para pruebas.
.PARAMETER EnSegundoPlano  Lanza la revision en un proceso corto aparte y vuelve de inmediato; luego usa -Estado.
.PARAMETER Estado          Espera hasta ~25 s y muestra el estado. Sale con 10 si sigue corriendo; si no, con el codigo final.

  Codigos de salida: 0 listo | 2 agy no instalado (ni en el PATH ni en %LOCALAPPDATA%\agy\bin) | 3 sin sesion | 4 sin cuota |
                     5 posible secreto en el diff | 6 diff vacio | 7 agy fallo o respuesta vacia |
                     8 error de parametros/git/script | 9 diff demasiado grande | 10 (solo -Estado) sigue corriendo

  El ejecutable de agy se resuelve con la MISMA logica que el despacho (`roles_repo.encontrar_agy`):
  PATH del usuario o %LOCALAPPDATA%\agy\bin\agy.exe. Un agy instalado fuera del PATH ya no se
  reporta como ausente (27-dic-2026: agy 1.6.4 instalado, PATH sin su carpeta).
#>
[CmdletBinding()]
param(
    [string]$Commit = '',
    [string]$Rango = '',
    [string]$Contexto = '',
    [string]$Excluir = '',
    [int]$MaxCaracteres = 150000,
    [string]$Raiz = '',
    [switch]$SinAgy,
    [switch]$EnSegundoPlano,
    [switch]$Estado,
    [switch]$Interno
)

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$nl = [string][char]10

if (-not $Raiz) { $Raiz = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }
. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')
$Dir = Join-Path $env:TEMP 'agy_review'
$DiffFile = Join-Path $Dir 'revision.diff'
$Salida = Join-Path $Dir 'revision_agy.txt'
$EstadoFile = Join-Path $Dir 'estado.txt'
$ParamsFile = Join-Path $Dir 'params.json'
$script:Codigo = 0

function Escribir-Estado([string]$texto) {
    [IO.File]::WriteAllText($EstadoFile, $texto, $utf8)
}

function Leer-Cuota([string]$agy) {
    # Texto de "agy usage" (porcentajes, sin secretos) o '' si no se pudo leer.
    try { return ((& $agy usage 2>$null) | Out-String).Trim() } catch { return '' }
}

function Cuota-Agotada([string]$texto) {
    foreach ($m in [regex]::Matches($texto, 'Gemini Models\s+(?:Five Hour|Weekly) Limit Remaining\s+(\d+)%')) {
        if ([int]$m.Groups[1].Value -le 0) { return $true }
    }
    return $false
}

function Resolver-Agy {
    # Ejecutable de agy con la MISMA resolucion que el despacho (`roles_repo.encontrar_agy`):
    # 1) AGY_CLI_PATH del entorno del proceso o del .env del repo (nunca se imprime su contenido),
    #    expandiendo variables y con el mismo valor por defecto del codigo;
    # 2) el helper de Python; 3) PATH; 4) %LOCALAPPDATA%\agy\bin\agy.exe.
    # Antes, un agy instalado pero fuera del PATH se reportaba como si no existiera
    # (27-dic-2026: agy 1.6.4 en LOCALAPPDATA, PATH sin el).
    $configurado = [string]$env:AGY_CLI_PATH
    if ([string]::IsNullOrWhiteSpace($configurado)) {
        $dotenv = Join-Path $Raiz '.env'
        if (Test-Path -LiteralPath $dotenv) {
            try {
                $linea = Select-String -LiteralPath $dotenv -Pattern '^\s*(?:export\s+)?AGY_CLI_PATH\s*=' -ErrorAction Stop |
                    Select-Object -First 1
                if ($linea) {
                    $configurado = ($linea.Line -replace '^\s*(?:export\s+)?AGY_CLI_PATH\s*=', '').Trim().Trim('"').Trim("'")
                }
            }
            catch { $configurado = '' }
        }
    }
    if ([string]::IsNullOrWhiteSpace($configurado)) { $configurado = '%LOCALAPPDATA%\agy\bin\agy.exe' }
    $expandido = [Environment]::ExpandEnvironmentVariables($configurado)
    if (Test-Path -LiteralPath $expandido) { return $expandido }

    $py = Join-Path $Raiz '.venv\Scripts\python.exe'
    $ruta = ''
    if (Test-Path $py) {
        Push-Location $Raiz
        try {
            # Sin comillas dentro del codigo Python: PowerShell 5.1 las destroza al pasar el
            # argumento a un ejecutable nativo (el `-c` llegaba roto y agy parecia ausente).
            $ruta = ((& $py -c 'from src.core.roles_repo import encontrar_agy; print(encontrar_agy())' 2>$null) | Out-String).Trim()
        }
        catch { $ruta = '' }
        finally { Pop-Location }
    }
    if ($ruta -eq 'None') { $ruta = '' }
    if (-not $ruta -or -not (Test-Path $ruta)) {
        $cmd = Get-Command agy -ErrorAction SilentlyContinue
        if ($cmd) { $ruta = $cmd.Source }
    }
    if (-not $ruta -or -not (Test-Path $ruta)) {
        $local = Join-Path $env:LOCALAPPDATA 'agy\bin\agy.exe'
        if (Test-Path $local) { $ruta = $local }
    }
    if (-not $ruta -or -not (Test-Path $ruta)) { return '' }
    return $ruta
}

function Resolver-Git {
    # git por RUTA (`src/core/git_bin.py`): el shell del orquestador no siempre lo tiene en PATH.
    $py = Join-Path $Raiz '.venv\Scripts\python.exe'
    if (Test-Path $py) {
        Push-Location $Raiz
        try {
            $ruta = ((& $py -c 'from src.core.git_bin import ruta_git; print(ruta_git())' 2>$null) | Out-String).Trim()
        }
        catch { $ruta = '' }
        finally { Pop-Location }
        if ($ruta -eq 'None') { $ruta = '' }
        if ($ruta -and (Test-Path $ruta)) { return $ruta }
    }
    $cmd = Get-Command git -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return ''
}

function Invoke-Revision {
    $script:Codigo = 8
    New-Item -ItemType Directory -Force $Dir | Out-Null
    Push-Location $Raiz
    try {
        $git = Resolver-Git
        if (-not $git) { Write-Host "ERROR: git no esta disponible (ni en el PATH ni en Program Files); revisa src/core/git_bin.py."; return }
        $dentro = (& $git rev-parse --is-inside-work-tree 2>$null)
        if ($LASTEXITCODE -ne 0 -or $dentro -ne 'true') { Write-Host "ERROR: $Raiz no es un repositorio git."; return }
        if ($Commit -and $Rango) { Write-Host 'ERROR: usa -Commit o -Rango, no ambos.'; return }

        # --- Exclusiones: nunca se envia esto ---
        $excl = @(
            ':(exclude,glob).env*', ':(exclude,glob)**/.env*',
            ':(exclude,glob)local/**', ':(exclude,glob)**/local/**',
            ':(exclude,glob)reportes/**', ':(exclude,glob)**/reportes/**',
            ':(exclude,glob)**/*.ged', ':(exclude,glob)**/*.db', ':(exclude,glob)**/*.sqlite*',
            ':(exclude)src/systems/radar/radar_estado.json',
            ':(exclude)src/systems/radar/radar_propuestas.json',
            ':(exclude)src/systems/radar/radar_propuestas.md'
        )
        $py = Join-Path $Raiz '.venv\Scripts\python.exe'
        if (-not (Test-Path $py)) { Write-Host "ERROR: no existe $py"; return }
        $gen = (& $py -m scripts.auditar_diff excluir-genealogia 2>$null | Out-String).Trim()
        if ($gen) { $excl += ":(exclude)$gen"; $excl += ":(exclude,glob)$gen/**" }
        foreach ($x in ($Excluir -split ';')) { if ($x.Trim()) { $excl += ":(exclude)$($x.Trim())" } }

        # --- Armar el diff ---
        $modo = ''
        if ($Commit) {
            $modo = "commit $Commit"
            $partes = @(& $git show --no-color --format='commit %h%n%s%n%n%b' $Commit -- . @excl 2>$null)
            if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: git no pudo mostrar el commit '$Commit'."; return }
        } elseif ($Rango) {
            $modo = "rango $Rango"
            $partes = @(& $git diff --no-color $Rango -- . @excl 2>$null)
            if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: git no pudo calcular el rango '$Rango'."; return }
        } else {
            & $git rev-parse --verify --quiet origin/main 2>$null | Out-Null
            $base = if ($LASTEXITCODE -eq 0) { 'origin/main' } else { 'HEAD' }
            $modo = "cambios contra $base (incluye lo no commiteado y archivos nuevos)"
            $partes = @(& $git diff --no-color $base -- . @excl 2>$null)
            if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: git diff contra $base fallo."; return }
            $nuevos = @(& $git ls-files --others --exclude-standard -- . @excl 2>$null)
            foreach ($f in $nuevos) {
                $info = Get-Item -LiteralPath (Join-Path $Raiz $f) -ErrorAction SilentlyContinue
                if (-not $info -or $info.Length -gt 200000) { continue }
                $partes += @(& $git diff --no-color --no-index -- NUL $f 2>$null)
            }
        }
        $texto = ($partes -join $nl)
        if (-not $texto.Trim()) { Write-Host 'No hay cambios que revisar (diff vacio).'; $script:Codigo = 6; return }
        if ($texto.Length -gt $MaxCaracteres) {
            Write-Host "El diff tiene $($texto.Length) caracteres (tope $MaxCaracteres). Divide la revision por commit con -Commit."
            $script:Codigo = 9; return
        }
        [IO.File]::WriteAllText($DiffFile, $texto + $nl, $utf8)

        # --- Auditoria de secretos (antes de que salga nada hacia agy) ---
        $aud = (& $py -m scripts.auditar_diff auditar $DiffFile 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) {
            Write-Host "ABORTADO: $aud"
            Write-Host 'No se envio nada a agy. Quita el secreto del codigo (muevelo a .env) y vuelve a correr.'
            $script:Codigo = 5; return
        }
        Write-Host "Diff listo: $modo, $($texto.Length) caracteres. Auditoria: $aud"
        if ($SinAgy) { $script:Codigo = 0; return }

        # --- agy: instalado (PATH o LOCALAPPDATA), con sesion y con cuota ---
        $agy = Resolver-Agy
        if (-not $agy) {
            Write-Host "agy no esta instalado (ni en el PATH ni en $env:LOCALAPPDATA\agy\bin\agy.exe). Instalacion oficial: irm https://antigravity.google/cli/install.ps1 | iex"
            $script:Codigo = 2; return
        }
        Write-Host "agy: $agy"
        & $agy login --status 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Host "agy no tiene sesion. Jeremy debe correr: & '$agy' login"; $script:Codigo = 3; return }
        $cuotaAntes = Leer-Cuota $agy
        if (Cuota-Agotada $cuotaAntes) { Write-Host "agy sin cuota ahora mismo:$nl$cuotaAntes"; $script:Codigo = 4; return }

        # --- Revision en solo lectura desde la carpeta temporal ---
        $ctx = ''
        if ($Contexto) { $ctx = 'Contexto del cambio: ' + ($Contexto -replace '["\r\n]', ' ') + '. ' }
        $prompt = 'Eres un revisor de codigo de SOLO LECTURA. Revisa UNICAMENTE el archivo revision.diff de esta carpeta (es un diff de git). ' +
            'No edites ni crees archivos, no ejecutes comandos de terminal ni git y no leas nada fuera de esta carpeta. ' + $ctx +
            'Responde en espanol, una linea por hallazgo, con este formato exacto: HALLAZGO | archivo | linea aproximada | gravedad (alta/media/baja) | problema | sugerencia. ' +
            'Reporta solo problemas concretos y verificables en el diff, sin cambios de estilo. Si no hay problemas, responde solo: SIN_HALLAZGOS. Termina con una linea: FIN.'
        $errFile = Join-Path $Dir 'agy_stderr.txt'
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        Push-Location $Dir
        try { $resp = (& $agy --mode plan --sandbox --print-timeout 10m -p $prompt 2>$errFile | Out-String).Trim(); $codAgy = $LASTEXITCODE }
        finally { Pop-Location }
        $sw.Stop()
        $seg = [int]$sw.Elapsed.TotalSeconds
        $err = if (Test-Path $errFile) { (Get-Content -LiteralPath $errFile -Raw) } else { '' }
        if ($codAgy -ne 0 -or -not $resp) {
            $todo = "$resp $err"
            Write-Host "agy no entrego una revision (codigo $codAgy, $seg s)."
            if ($todo -match '(?i)quota|exhaust|rate.?limit|resource_exhausted|429|limit reached') { $script:Codigo = 4 }
            elseif ($todo -match '(?i)not signed in|authentication required|login') { $script:Codigo = 3 }
            else { $script:Codigo = 7 }
            return
        }
        $cuotaDespues = Leer-Cuota $agy
        $cab = "REVISION AGY - $(Get-AhoraLimaIso) - $modo - $($texto.Length) caracteres - $seg s$nl" +
               "CUOTA ANTES:$nl$cuotaAntes$($nl)CUOTA DESPUES:$nl$cuotaDespues$nl----$nl"
        [IO.File]::WriteAllText($Salida, $cab + $resp + $nl, $utf8)
        Write-Host $cab
        Write-Host $resp
        Write-Host "$($nl)Hallazgos guardados en: $Salida"
        $script:Codigo = 0
    }
    finally {
        Pop-Location
        Remove-Item -LiteralPath $DiffFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath (Join-Path $Dir 'agy_stderr.txt') -Force -ErrorAction SilentlyContinue
    }
}

# ---------------- Modos de ejecucion ----------------
New-Item -ItemType Directory -Force $Dir | Out-Null

if ($Estado) {
    $swEstado = [System.Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        $e = if (Test-Path $EstadoFile) { (Get-Content -LiteralPath $EstadoFile -Raw).Trim() } else { 'SIN_EJECUCION' }
        if ($e -eq 'SIN_EJECUCION') {
            # Antes de declarar SIN_EJECUCION se comprueba que agy exista de verdad: si no,
            # el motivo es la instalacion (codigo 2), no el estado del proceso.
            if (-not (Resolver-Agy)) {
                Write-Host "SIN_EJECUCION: agy no esta instalado (ni en el PATH ni en $env:LOCALAPPDATA\agy\bin\agy.exe)"
                exit 2
            }
            Write-Host $e; exit 8
        }
        if ($e -like 'LISTO*') {
            Write-Host $e
            if (Test-Path $Salida) { Write-Host "Hallazgos en: $Salida" }
            exit ([int]($e -replace '^.*codigo=(\d+).*$', '$1'))
        }
        if ($e -match 'pid=(\d+)' -and [int]$Matches[1] -gt 0 -and -not (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue)) {
            Write-Host 'LISTO codigo=7 (el proceso termino sin dejar resultado; revisa agy_review\ejecucion.log)'
            exit 7
        }
        if ($swEstado.Elapsed.TotalSeconds -ge 25) { Write-Host "EJECUTANDO ($e)"; exit 10 }
        Start-Sleep -Seconds 2
    }
}

if ($EnSegundoPlano) {
    Remove-Item -LiteralPath $EstadoFile, $Salida -Force -ErrorAction SilentlyContinue
    $p = @{ Commit = $Commit; Rango = $Rango; Contexto = $Contexto; Excluir = $Excluir; MaxCaracteres = $MaxCaracteres; Raiz = $Raiz; SinAgy = [bool]$SinAgy }
    [IO.File]::WriteAllText($ParamsFile, ($p | ConvertTo-Json), $utf8)
    Escribir-Estado "EJECUTANDO pid=0 inicio=$(Get-AhoraLimaIso)"
    $exe = (Get-Process -Id $PID).Path
    $argsHijo = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Interno')
    $hijo = Start-Process -FilePath $exe -ArgumentList $argsHijo -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Dir 'ejecucion.log') -RedirectStandardError (Join-Path $Dir 'ejecucion_err.log')
    Write-Host "Revision iniciada en segundo plano (pid $($hijo.Id)). Consulta con: scripts\revisar_con_agy.ps1 -Estado"
    exit 0
}

if ($Interno) {
    $p = Get-Content -LiteralPath $ParamsFile -Raw | ConvertFrom-Json
    $Commit = [string]$p.Commit; $Rango = [string]$p.Rango; $Contexto = [string]$p.Contexto
    $Excluir = [string]$p.Excluir; $MaxCaracteres = [int]$p.MaxCaracteres; $Raiz = [string]$p.Raiz; $SinAgy = [bool]$p.SinAgy
    Escribir-Estado "EJECUTANDO pid=$PID inicio=$(Get-AhoraLimaIso)"
    Invoke-Revision
    Escribir-Estado "LISTO codigo=$($script:Codigo)"
    exit $script:Codigo
}

Invoke-Revision
exit $script:Codigo

