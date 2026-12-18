"""Aplicación de escritorio: abre las mismas pantallas en una ventana propia (sin navegador).
Windows usa Microsoft Edge WebView2 (ya viene en Windows 10 y 11); Mac usa el WebKit del sistema; Linux necesita
GTK (python3-gi y WebKit2GTK) o Qt.

El servidor solo escucha en este equipo (127.0.0.1), en un puerto libre que se elige al abrir, y solo atiende a la
ventana de la aplicación (llave de un solo uso). Al cerrar la ventana se cierra todo y los datos desaparecen.

Ejecutar:  python escritorio.py          (o el ejecutable que arma PyInstaller, ver empaquetado/)"""
from __future__ import annotations
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

TITULO = "Cruce de afiliados — Coosalud"
TIPOS_ENTRADA = ("Archivos de datos (*.csv;*.txt;*.xlsx)", "Todos los archivos (*.*)")


def _puerto_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _esperar(puerto: int, segundos: float = 20) -> None:
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            with socket.create_connection(("127.0.0.1", puerto), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("El servidor interno no arrancó.")


def _carpeta_documentos() -> str:
    for c in (Path.home() / "Documents", Path.home() / "Documentos", Path.home()):
        if c.is_dir():
            return str(c)
    return ""


def main() -> None:
    os.environ.setdefault("CRUCE_HOST", "127.0.0.1")
    if getattr(sys, "frozen", False):                      # ejecutable de PyInstaller: plantillas y datos van dentro
        os.chdir(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    import webview
    from waitress import serve

    import app as aplicacion
    from cruce import sesion

    sesion.INACTIVIDAD_SEGUNDOS = 0          # una sola persona en su equipo: la sesión dura lo que dure la ventana
    llave = secrets.token_urlsafe(32)
    puerto = _puerto_libre()
    ventana = None
    ultima_carpeta = {"ruta": _carpeta_documentos()}

    def abrir(varios: bool = False) -> list[str]:
        rutas = ventana.create_file_dialog(webview.FileDialog.OPEN, directory=ultima_carpeta["ruta"],
                                           allow_multiple=varios, file_types=TIPOS_ENTRADA) or []
        rutas = [str(r) for r in (rutas if isinstance(rutas, (list, tuple)) else [rutas])]
        if rutas:
            ultima_carpeta["ruta"] = os.path.dirname(rutas[0])
        return rutas

    def guardar(nombre: str) -> str | None:
        ext = os.path.splitext(nombre)[1].lower()
        tipos = {".csv": ("CSV (*.csv)",), ".xlsx": ("Excel (*.xlsx)",), ".zip": ("ZIP (*.zip)",)}.get(ext, ("Todos (*.*)",))
        r = ventana.create_file_dialog(webview.FileDialog.SAVE, directory=ultima_carpeta["ruta"], save_filename=nombre, file_types=tipos)
        if not r:
            return None
        ruta = str(r[0] if isinstance(r, (list, tuple)) else r)
        if ext and not ruta.lower().endswith(ext):
            ruta += ext
        ultima_carpeta["ruta"] = os.path.dirname(ruta)
        return ruta

    aplicacion.ESCRITORIO.update(abrir=abrir, guardar=guardar, llave=llave)
    hilo = threading.Thread(target=serve, args=(aplicacion.app,), daemon=True,
                            kwargs=dict(host="127.0.0.1", port=puerto, threads=4, channel_timeout=3600,
                                        max_request_body_size=1024 ** 3, inbuf_overflow=1024 ** 3, outbuf_overflow=1024 ** 3))
    hilo.start()
    _esperar(puerto)
    if "--comprobar" in sys.argv:          # prueba sin ventana (CI y soporte): arranca, carga los datos de prueba y sale
        sys.exit(_comprobar(puerto, llave))
    ventana = webview.create_window(TITULO, f"http://127.0.0.1:{puerto}/entrar?llave={llave}",
                                    width=1280, height=860, min_size=(900, 600), text_select=True)
    webview.start(private_mode=True)       # sin caché ni cookies guardadas en disco
    os._exit(0)                            # al cerrar la ventana termina todo (y la memoria con los datos se libera)


def _comprobar(puerto: int, llave: str) -> int:
    """Hace el flujo completo con los datos ficticios contra el servidor interno. Devuelve 0 si todo está bien."""
    import http.cookiejar
    import urllib.parse
    import urllib.request
    from cruce import motor
    from cruce.lectura import cargar_archivo
    base = f"http://127.0.0.1:{puerto}"
    abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with abridor.open(f"{base}/entrar?llave={llave}") as r:
        assert r.status == 200
    carpeta = Path("datos_prueba_ficticios")
    con = motor.conectar()
    tabla, _ = cargar_archivo(con, "BD_SINERGIA_DEMO.xlsx", ruta=str(carpeta / "BD_SINERGIA_DEMO.xlsx"))
    assert len(tabla) == 654, len(tabla)
    print(f"OK: servidor interno en el puerto {puerto}, DuckDB {__import__('duckdb').__version__}, 654 filas de prueba leídas.")
    return 0


if __name__ == "__main__":
    main()
