@echo off
rem Cruce de afiliados - arranque en Windows. Abre la aplicacion en su propia ventana.
rem Para usarla en el navegador (http://localhost:8080):  iniciar.bat --navegador
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  if errorlevel 1 goto error
)
if "%1"=="--navegador" (
  .venv\Scripts\python -m pip install -r requirements.txt
  if errorlevel 1 goto error
  .venv\Scripts\python app.py
  pause
  exit /b
)
.venv\Scripts\python -m pip install -r requirements-escritorio.txt
if errorlevel 1 goto error
.venv\Scripts\pythonw escritorio.py
exit /b

:error
echo No se pudieron instalar las dependencias. Revise el mensaje anterior.
pause
exit /b 1
