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


def _ram_total_gb() -> float:
    """RAM física del equipo, sin paquetes extra (Windows, Mac y Linux)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Estado(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            e = Estado(); e.dwLength = ctypes.sizeof(Estado)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e))
            return e.ullTotalPhys / 1024 ** 3
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
    except Exception:
        return 8.0


def _carpeta_trabajo() -> str:
    """Carpeta privada del usuario para el apoyo en disco (no la carpeta temporal compartida del sistema)."""
    if sys.platform == "win32":
        raiz = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        raiz = str(Path.home() / "Library" / "Caches")
    else:
        raiz = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return os.path.join(raiz, "CruceCoosalud", "trabajo")


def configurar_memoria() -> None:
    """Para que un equipo de 8 GB procese 20 millones de afiliados sin quedarse sin memoria: DuckDB usa como máximo
    ~25 % de la RAM (entre 1,5 y 8 GB) y se apoya en una carpeta privada del usuario. Tarda algo más, pero no se cae.
    Con CRUCE_SOLO_MEMORIA=1 se trabaja solo en memoria (nada en disco; requiere mucha más RAM)."""
    ram = _ram_total_gb()
    os.environ.setdefault("CRUCE_MEMORIA", f"{max(1.5, min(8.0, ram * 0.25)):.1f}GB")
    if os.environ.get("CRUCE_SOLO_MEMORIA", "").strip() not in ("1", "si", "sí", "true"):
        carpeta = os.environ.setdefault("CRUCE_CARPETA_TRABAJO", _carpeta_trabajo())
        os.makedirs(carpeta, exist_ok=True)


def _mostrar_fallo(texto: str) -> None:
    """La aplicación no alcanzó a abrir su ventana (y en Windows no hay consola): se avisa con un mensaje del sistema."""
    print(texto, file=sys.stderr)
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, texto, TITULO, 0x10)
        elif sys.platform == "darwin":
            import subprocess
            subprocess.run(["osascript", "-e", "on run argv", "-e", "display alert (item 1 of argv) message (item 2 of argv) as critical",
                            "-e", "end run", TITULO, texto], timeout=300, capture_output=True)
    except Exception:
        pass


def arrancar() -> None:
    try:
        main()
    except Exception as e:
        from cruce import correo, errores
        ficha = errores.ficha(e, "ARRANQUE", accion="abrir la aplicación")
        carpeta = correo.carpeta_config()
        anotado = errores.anotar(carpeta, ficha)
        causa = ("Falta instalar un componente. Cierre y abra con el iniciador (iniciar.bat o iniciar.sh) para que lo instale."
                 if isinstance(e, ImportError) else errores.explicar(e).texto)
        _mostrar_fallo(f"No se pudo abrir la aplicación. {causa}\n\nCódigo para TI: {ficha['CODIGO']}\n{ficha['TIPO']}"
                       + (f"\nRegistro: {carpeta / errores.ARCHIVO_REGISTRO}" if anotado else ""))
        sys.exit(1)


def main() -> None:
    os.environ.setdefault("CRUCE_HOST", "127.0.0.1")
    configurar_memoria()
    if getattr(sys, "frozen", False):                      # ejecutable de PyInstaller: plantillas y datos van dentro
        os.chdir(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    import webview
    from waitress import serve

    import app as aplicacion
    from cruce import motor, sesion

    motor.limpiar_carpeta_trabajo()           # restos de un cierre forzado anterior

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

    def trabajo(hay: bool) -> None:           # con datos cargados, cerrar la ventana pide confirmación
        if ventana is not None:
            ventana.confirm_close = hay

    aplicacion.ESCRITORIO.update(abrir=abrir, guardar=guardar, llave=llave, trabajo=trabajo)
    hilo = threading.Thread(target=serve, args=(aplicacion.app,), daemon=True,
                            kwargs=dict(host="127.0.0.1", port=puerto, threads=4, channel_timeout=3600,
                                        max_request_body_size=1024 ** 3, inbuf_overflow=1024 ** 3, outbuf_overflow=1024 ** 3))
    hilo.start()
    _esperar(puerto)
    if "--comprobar" in sys.argv:          # prueba sin ventana (CI y soporte): arranca, carga los datos de prueba y sale
        codigo = _comprobar(puerto, llave)
        _cerrar_todo(aplicacion, motor)
        sys.exit(codigo)
    ventana = webview.create_window(TITULO, f"http://127.0.0.1:{puerto}/entrar?llave={llave}",
                                    width=1280, height=860, min_size=(900, 600), text_select=True)
    textos = {"global.quitConfirmation": "Al cerrar se borran los archivos cargados y los resultados. ¿Cerrar la aplicación?",
              "global.quit": "Cerrar", "global.cancel": "Cancelar"}
    webview.start(private_mode=True, localization=textos)       # sin caché ni cookies guardadas en disco
    _cerrar_todo(aplicacion, motor)
    os._exit(0)                            # al cerrar la ventana termina todo (y la memoria con los datos se libera)


def _cerrar_todo(aplicacion, motor) -> None:
    """Cierra las bases de las sesiones y borra la carpeta de trabajo (en Windows un archivo abierto no se puede borrar)."""
    aplicacion.almacen.borrar_todas()
    motor.limpiar_carpeta_trabajo()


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
    try:
        tabla, _ = cargar_archivo(con, "BD_SINERGIA_DEMO.xlsx", ruta=str(carpeta / "BD_SINERGIA_DEMO.xlsx"))
        assert len(tabla) == 654, len(tabla)
        limite = con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0]
    finally:
        motor.cerrar(con)
    print(f"OK: servidor interno en el puerto {puerto}, DuckDB {__import__('duckdb').__version__}, 654 filas de prueba leídas; "
          f"límite de memoria {limite}; carpeta de trabajo: {os.environ.get('CRUCE_CARPETA_TRABAJO') or 'ninguna (solo memoria)'}.")
    return 0


if __name__ == "__main__":
    arrancar()
