# Script de Configuración del Ecosistema Multiagente
# Objetivo: Reconstrucción automática del entorno de desarrollo
# Autor: Cline (Admin)

$ErrorActionPreference = "Stop"

Write-Host "--- Iniciando Setup del Ecosistema ---" -ForegroundColor Cyan

# 1. Detectar Python
$python_exe = "python"
if (-not (Get-Command "python" -ErrorAction SilentlyContinue)) {
    Write-Error "Python no encontrado en el PATH. Por favor instala Python desde python.org"
    exit 1
}

$py_version = & $python_exe --version
Write-Host "Usando: $py_version" -ForegroundColor Green

# 2. Recrear Entorno Virtual (.venv)
# Nota: Git ya debe tener .venv en el .gitignore
if (Test-Path ".venv") {
    Write-Host "Entorno virtual existente detectado. Omitiendo creación." -ForegroundColor Yellow
} else {
    Write-Host "Creando nuevo entorno virtual (.venv)..."
    & $python_exe -m venv .venv
    Write-Host "Entorno creado correctamente." -ForegroundColor Green
}

# 3. Activar y actualizar
Write-Host "Actualizando pip e instalando dependencias..."
$venv_python = ".\.venv\Scripts\python.exe"

& $venv_python -m pip install --upgrade pip

# Lista de dependencias críticas basadas en tu entorno
$dependencies = @(
    "pytest", 
    "ruff", 
    "requests", 
    "python-dotenv", 
    "pydantic", 
    "openai", 
    "httpx", 
    "colorama", 
    "feedparser"
)

foreach ($dep in $dependencies) {
    Write-Host "Instalando $dep..." -ForegroundColor Gray
    & $venv_python -m pip install $dep
}

Write-Host "--- Setup Completado Exitosamente ---" -ForegroundColor Green
Write-Host "Para empezar a trabajar, ejecuta: .\.venv\Scripts\Activate.ps1"
