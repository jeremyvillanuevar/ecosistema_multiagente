<#
.SYNOPSIS
  Envoltorio heredado: delega en scripts\push_rama_pc.ps1.

.DESCRIPTION
  La rama `semana2` es historica (politica de ramas por PC, 29-dic-2026) y ya no se publica
  ni se trabaja en ella. Este script reenvia sus parametros y codigo de salida a
  `scripts\push_rama_pc.ps1`.
#>
param(
    [switch]$SoloVerificar,
    [switch]$Desacoplado,
    [switch]$Estado,
    [switch]$Trabajador
)

$ErrorActionPreference = 'Continue'
$destino = Join-Path $PSScriptRoot 'push_rama_pc.ps1'
if (-not (Test-Path $destino)) {
    Write-Host "ABORTADO: falta $destino"
    exit 1
}

$reenvio = @{}
if ($SoloVerificar) { $reenvio['SoloVerificar'] = $true }
if ($Desacoplado) { $reenvio['Desacoplado'] = $true }
if ($Estado) { $reenvio['Estado'] = $true }
if ($Trabajador) { $reenvio['Trabajador'] = $true }

Write-Host "Aviso: semana2 es historica; delegando en scripts\push_rama_pc.ps1 ..."
& $destino @reenvio @args
exit $LASTEXITCODE
