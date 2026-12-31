@echo off
rem Envoltorio del hook PreToolUse de agy: ejecuta el adaptador de la barrera F2
rem (src/core/guard_agy.py) con el interprete del proyecto y, si no existe, con `py -3`.
rem Usa %~dp0 (directorio de ESTE archivo) para no depender del cwd que imponga cmd.exe.
rem Si ninguno de los dos interpretes existe, el hook de agy hara FAIL OPEN (limitacion
rem documentada); la segunda capa es la denegacion literal write_file(.agents) de --settings.
setlocal
set "RAIZ=%~dp0..\.."
if exist "%RAIZ%\.venv\Scripts\python.exe" (
  "%RAIZ%\.venv\Scripts\python.exe" "%RAIZ%\src\core\guard_agy.py"
) else (
  py -3 "%RAIZ%\src\core\guard_agy.py"
)
exit /b %ERRORLEVEL%
