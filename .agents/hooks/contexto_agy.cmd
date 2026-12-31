@echo off
rem Envoltorio del hook SessionStart de agy: ejecuta el adaptador que inyecta el contexto de
rem workspace (src/core/contexto_agy.py) con el interprete del proyecto y, si no existe, con `py -3`.
rem Usa %~dp0 (directorio de ESTE archivo) para no depender del cwd que imponga cmd.exe.
rem Si ninguno de los dos interpretes existe, agy arranca SIN contexto (fail open del hook); el
rem pre-chequeo contexto_workspace.verificar_hooks_agy es la capa que evita lanzar agy asi.
setlocal
set "RAIZ=%~dp0..\.."
if exist "%RAIZ%\.venv\Scripts\python.exe" (
  "%RAIZ%\.venv\Scripts\python.exe" "%RAIZ%\src\core\contexto_agy.py"
) else (
  py -3 "%RAIZ%\src\core\contexto_agy.py"
)
exit /b %ERRORLEVEL%
