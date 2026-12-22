# Armado de la aplicación de escritorio con PyInstaller:  pyinstaller empaquetado/coosalud.spec
# Sale en dist/CruceCoosalud/ (una carpeta con el ejecutable; arranca más rápido que un solo .exe).
# Se arma en cada sistema: el de Windows en Windows (o con el flujo de GitHub Actions «Escritorio»).
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

RAIZ = Path(SPECPATH).parent
datos = [(str(RAIZ / "templates"), "templates"), (str(RAIZ / "static"), "static"), (str(RAIZ / "datos"), "datos"),
         (str(RAIZ / "datos_prueba_ficticios"), "datos_prueba_ficticios")]
binarios, ocultos = [], ["waitress", "xlsxwriter", "openpyxl", "fsspec"]
for paquete in ("duckdb", "pyarrow", "python_calamine", "webview"):
    d, b, h = collect_all(paquete)
    datos += d; binarios += b; ocultos += h
if sys.platform == "win32":      # envío por correo con el Outlook del equipo (cruce/correo.py)
    ocultos += ["win32com.client", "pythoncom", "pywintypes"]

a = Analysis([str(RAIZ / "escritorio.py")], pathex=[str(RAIZ)], datas=datos, binaries=binarios, hiddenimports=ocultos,
             excludes=["tkinter", "matplotlib", "IPython", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CruceCoosalud", console=False,
          icon=None, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="CruceCoosalud", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="CruceCoosalud.app", bundle_identifier="co.coosalud.cruce",
                 info_plist={"NSAppleEventsUsageDescription": "Para enviar los archivos por correo con su Outlook."})
