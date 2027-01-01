<#
.SYNOPSIS
  Utilidades comunes de fecha y hora en America/Lima (UTC-5) para scripts PowerShell.

.DESCRIPTION
  Provee Get-ZonaLima, Get-AhoraLima (DateTime en America/Lima) y Get-AhoraLimaIso
  (ISO-8601 con offset -05:00), usando la zona del sistema 'SA Pacific Standard Time'
  (Windows) o 'America/Lima' (IANA) y cayendo a una zona fija UTC-5 si no existe.
#>

function Get-ZonaLima {
    [CmdletBinding()]
    param(
        [string[]]$IdsZona = @('SA Pacific Standard Time', 'America/Lima')
    )
    foreach ($id in $IdsZona) {
        if ([string]::IsNullOrWhiteSpace($id)) { continue }
        try {
            return [TimeZoneInfo]::FindSystemTimeZoneById($id)
        }
        catch {
            # Continuar con el siguiente identificador o caer al fallback fijo UTC-5.
        }
    }
    return [TimeZoneInfo]::CreateCustomTimeZone(
        'America/Lima',
        [TimeSpan]::FromHours(-5),
        '(UTC-05:00) Lima',
        'Peru Standard Time'
    )
}

function Get-AhoraLima {
    [CmdletBinding()]
    param(
        [object]$Instante = $null,
        [TimeZoneInfo]$Zona = $null
    )
    $tz = if ($null -ne $Zona) { $Zona } else { Get-ZonaLima }
    if ($null -eq $Instante) {
        return [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $tz)
    }
    if ($Instante -is [DateTimeOffset]) {
        return [TimeZoneInfo]::ConvertTimeFromUtc($Instante.UtcDateTime, $tz)
    }
    if ($Instante -is [DateTime]) {
        if ($Instante.Kind -eq [DateTimeKind]::Utc) {
            return [TimeZoneInfo]::ConvertTimeFromUtc($Instante, $tz)
        }
        return [TimeZoneInfo]::ConvertTime($Instante, $tz)
    }
    throw 'Instante debe ser DateTime o DateTimeOffset.'
}

function Get-AhoraLimaIso {
    [CmdletBinding()]
    param(
        [object]$Instante = $null,
        [TimeZoneInfo]$Zona = $null
    )
    $tz = if ($null -ne $Zona) { $Zona } else { Get-ZonaLima }
    if ($null -eq $Instante) {
        $utc = [DateTime]::UtcNow
        $lima = [TimeZoneInfo]::ConvertTimeFromUtc($utc, $tz)
        $offset = $tz.GetUtcOffset($utc)
    }
    elseif ($Instante -is [DateTimeOffset]) {
        $utc = $Instante.UtcDateTime
        $lima = [TimeZoneInfo]::ConvertTimeFromUtc($utc, $tz)
        $offset = $tz.GetUtcOffset($utc)
    }
    elseif ($Instante -is [DateTime]) {
        if ($Instante.Kind -eq [DateTimeKind]::Utc) {
            $lima = [TimeZoneInfo]::ConvertTimeFromUtc($Instante, $tz)
            $offset = $tz.GetUtcOffset($Instante)
        }
        else {
            $lima = [TimeZoneInfo]::ConvertTime($Instante, $tz)
            $offset = $tz.GetUtcOffset($lima)
        }
    }
    else {
        throw 'Instante debe ser DateTime o DateTimeOffset.'
    }
    $dto = New-Object System.DateTimeOffset($lima.Ticks, $offset)
    return $dto.ToString('yyyy-MM-ddTHH:mm:sszzz', [System.Globalization.CultureInfo]::InvariantCulture)
}
