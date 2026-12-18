#!/usr/bin/env bash
# Cruce de afiliados - arranque en Mac/Linux. Abre la aplicación en su propia ventana.
# Para usarla en el navegador (http://localhost:8080):  ./iniciar.sh --navegador
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv || exit 1
if [ "$1" = "--navegador" ]; then
  .venv/bin/python -m pip install -r requirements.txt || exit 1
  exec .venv/bin/python app.py
fi
.venv/bin/python -m pip install -r requirements-escritorio.txt || exit 1
exec .venv/bin/python escritorio.py
