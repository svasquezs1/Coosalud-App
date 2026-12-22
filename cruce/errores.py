"""Errores explicados: qué pasó, por qué y cómo se soluciona, y un registro que le sirva a TI.

Regla de este archivo: el texto original de un error NUNCA se muestra ni se guarda, porque puede traer una fila del
archivo con la cédula y el nombre de un afiliado (lo hace DuckDB con un CSV mal armado). Solo se muestra tal cual el
texto de ``ErrorUsuario`` y sus derivados, que escribe la propia aplicación."""
from __future__ import annotations
import csv
import datetime as dt
import errno
import io
import os
import platform
import re
import secrets
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path

from . import VERSION

COLUMNAS = ["FECHA", "CODIGO", "VERSION", "SISTEMA", "PASO", "ACCION", "TIPO", "LUGAR"]
ARCHIVO_REGISTRO = "registro_errores.csv"
MAX_BYTES = 1_000_000                     # al pasarse, el registro sigue en uno nuevo y se conserva el anterior
_RAIZ = Path(__file__).resolve().parent.parent
_candado = threading.Lock()


class ErrorUsuario(Exception):
    """Error escrito para la persona: su texto se puede mostrar. No debe llevar datos de afiliados."""


class ErrorArchivo(ErrorUsuario):
    """Un archivo que no se pudo leer, con la explicación."""


@dataclass
class Explicacion:
    clase: str            # comienzo del código que ven la persona y TI (DISCO, MEMORIA...)
    titulo: str
    que_paso: str
    solucion: str

    @property
    def texto(self) -> str:
        return f"{self.que_paso} {self.solucion}".strip()


# ------------------------------------------------------------------ de la excepción a una explicación
def _es(e: BaseException, *nombres: str) -> bool:
    return any(c.__name__ in nombres for c in type(e).__mro__)


def disco_lleno(e: BaseException) -> bool:
    return (getattr(e, "errno", None) == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112)
            or "no space left" in str(e).lower() or "not enough space" in str(e).lower())


def sin_memoria(e: BaseException) -> bool:
    return isinstance(e, MemoryError) or _es(e, "OutOfMemoryException") or "out of memory error" in str(e).lower()


def del_equipo(e: BaseException) -> bool:
    """¿El problema es del equipo (disco, permisos, memoria) y no del contenido del archivo? Al leer por partes, un CSV mal
    armado también llega como OSError, pero sin número de error del sistema."""
    return (isinstance(e, OSError) and e.errno is not None) or sin_memoria(e) or disco_lleno(e)


def explicar(e: BaseException) -> Explicacion:
    if isinstance(e, ErrorArchivo):
        return Explicacion("ARCHIVO", "No se pudo leer el archivo", str(e), "")
    if isinstance(e, ErrorUsuario) or _es(e, "ErrorEnvio", "ErrorSQL"):
        clase = "CORREO" if _es(e, "ErrorEnvio") else "SQL" if _es(e, "ErrorSQL") else "AVISO"
        return Explicacion(clase, "No se pudo completar", str(e), "")
    if disco_lleno(e):
        return Explicacion("DISCO", "No hay espacio en el disco", "El disco del equipo se llenó y no se pudo terminar.",
                           "Libere espacio (por ejemplo, vacíe la papelera) y vuelva a intentarlo.")
    if sin_memoria(e):
        return Explicacion("MEMORIA", "El equipo se quedó sin memoria", "El equipo se quedó sin memoria para este paso.",
                           "Cierre otros programas y vuelva a intentarlo. Si sigue igual, use la aplicación de escritorio, que se apoya "
                           "en el disco, o pida a TI que defina CRUCE_CARPETA_TRABAJO.")
    if isinstance(e, PermissionError):
        return Explicacion("PERMISO", "No se pudo usar el archivo o la carpeta",
                           "El sistema no dio permiso para usar el archivo o la carpeta. Suele pasar cuando el archivo está abierto en Excel.",
                           "Cierre el archivo si lo tiene abierto, o elija otra carpeta, y vuelva a intentarlo.")
    if isinstance(e, FileNotFoundError):
        return Explicacion("CARPETA", "No se encontró el archivo o la carpeta", "El archivo o la carpeta ya no está donde se eligió.",
                           "Revise que no se haya movido y que el disco o la red sigan conectados, y elíjalo otra vez.")
    if isinstance(e, OSError):
        return Explicacion("DISCO", "No se pudo leer o escribir en el disco", "El sistema no pudo leer o escribir un archivo.",
                           "Revise que el disco o la carpeta de red sigan conectados, o elija otra carpeta.")
    if type(e).__module__.split(".")[0] in ("duckdb", "_duckdb"):
        return Explicacion("CALCULO", "No se pudo terminar el cálculo", "Falló el motor que procesa los datos.",
                           "Vuelva a intentarlo. Si se repite, envíe a TI el detalle de este error.")
    return Explicacion("INESPERADO", "Algo falló y no estaba previsto", "La aplicación encontró un error que no esperaba.",
                       "Vuelva a intentarlo. Si se repite, envíe a TI el detalle de este error.")


def explicar_http(codigo: int) -> Explicacion:
    if codigo == 404:
        return Explicacion("PAGINA", "No encontramos lo que buscaba",
                           "Esa página, archivo o correo ya no existe. Suele pasar cuando los datos cambian después de abrir la pantalla.",
                           "Vuelva y ábralo de nuevo desde la lista.")
    if codigo == 405:
        return Explicacion("PAGINA", "Esa página no se puede abrir así",
                           "Se intentó recargar una página que solo funciona desde un botón.", "Vuelva y pulse el botón otra vez.")
    if codigo == 413:
        return Explicacion("TAMANO", "El archivo es demasiado grande", "Lo que se envió pasa el tamaño que admite la aplicación en el navegador.",
                           "Use la aplicación de escritorio, que abre los archivos desde el disco, o divida el archivo.")
    return Explicacion("PETICION", "No se pudo completar", "La aplicación no pudo entender lo que recibió.", "Vuelva y repita la acción.")


# ------------------------------------------------------------------ archivos que no se pueden leer
def explicar_lectura(e: BaseException, nombre: str, cabeza: bytes) -> ErrorArchivo:
    """Por qué no se pudo leer un Excel o CSV. Del mensaje de DuckDB solo se toman números (fila y columnas)."""
    texto, es_csv = str(e), bool(re.search(r"\.(csv|txt)$", nombre, re.I))
    if not cabeza.strip():
        return ErrorArchivo("El archivo está vacío. Descárguelo o expórtelo otra vez.")
    if cabeza.startswith(b"%PDF"):
        return ErrorArchivo("Es un PDF. Se necesita el archivo de Excel (.xlsx) o CSV.")
    if es_csv:
        fila = re.search(r"CSV Error on Line: (\d+)", texto)
        cols = re.search(r"Expected Number of Columns: (\d+) Found: (\d+)", texto)
        if cabeza.startswith(b"PK"):
            return ErrorArchivo("Es un archivo de Excel con nombre de CSV. Cambie la terminación a .xlsx o guárdelo como CSV desde Excel.")
        if fila:
            n = f"{int(fila.group(1)):,}".replace(",", ".")
            detalle = f" tiene {cols.group(2)} columnas y se esperaban {cols.group(1)}" if cols else " no se pudo leer"
            return ErrorArchivo(f"La fila {n}{detalle}. Suele ser una coma o una comilla de más dentro de un dato. Corrija esa fila, "
                                "o guarde el archivo como Excel (.xlsx), y vuelva a cargarlo.")
        return ErrorArchivo("Las filas del CSV no tienen todas las mismas columnas, o hay una comilla sin cerrar. Ábralo en Excel, "
                            "revíselo y guárdelo de nuevo como CSV o Excel (.xlsx).")
    if cabeza.startswith(b"\xd0\xcf\x11\xe0"):
        return ErrorArchivo("El archivo tiene contraseña o es de una versión antigua de Excel. Ábralo en Excel, quítele la contraseña "
                            "y guárdelo como .xlsx.")
    if cabeza.startswith(b"PK"):
        return ErrorArchivo("El archivo de Excel está dañado o quedó incompleto. Descárguelo otra vez, o ábralo en Excel y guárdelo de nuevo.")
    return ErrorArchivo("No es un archivo de Excel ni CSV, o está dañado. Se necesita un .xlsx o un .csv.")


# ------------------------------------------------------------------ registro para TI
def nuevo_codigo(clase: str) -> str:
    return f"{clase}-{secrets.token_hex(3).upper()}"


def _tipo(e: BaseException) -> str:
    """Tipo del error y su número (nunca su texto). Incluye el error que lo causó."""
    partes, vistos = [], set()
    while e is not None and id(e) not in vistos and len(partes) < 4:
        vistos.add(id(e))
        numero = (getattr(e, "errno", None) or getattr(e, "smtp_code", None) or getattr(e, "hresult", None)
                  or getattr(e, "returncode", None) or getattr(e, "code", None))
        if not isinstance(numero, int):
            estado = e.args[0] if e.args else None          # pyodbc: el SQLSTATE (5 letras o números) va de primero
            numero = estado if type(e).__module__ == "pyodbc" and re.fullmatch(r"[0-9A-Z]{5}", str(estado)) else None
        partes.append(type(e).__name__ + (f"({numero})" if numero else ""))
        e = e.__cause__ or e.__context__
    return " <- ".join(partes)


def _lugar(e: BaseException) -> str:
    """Archivos, líneas y funciones de la aplicación por donde pasó el error, del más profundo al más externo."""
    pasos, vistos = [], set()
    while e is not None and id(e) not in vistos:
        vistos.add(id(e))
        for f in reversed(traceback.extract_tb(e.__traceback__)):
            try:
                ruta = Path(f.filename).resolve().relative_to(_RAIZ).as_posix()
            except (ValueError, OSError):
                continue
            paso = f"{ruta}:{f.lineno} {f.name}"
            if not ruta.startswith((".venv", "venv")) and paso not in pasos:
                pasos.append(paso)
        e = e.__cause__ or e.__context__
    return " < ".join(pasos[:6])


def ficha(e: BaseException, clase: str, paso: str = "", accion: str = "") -> dict:
    """Lo que necesita TI para encontrar la causa. No lleva cédulas, nombres, correos, claves ni rutas del usuario."""
    return dict(FECHA=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), CODIGO=nuevo_codigo(clase), VERSION=VERSION,
                SISTEMA=f"{platform.system()} {platform.release()} · Python {platform.python_version()}",
                PASO=str(paso), ACCION=accion, TIPO=_tipo(e), LUGAR=_lugar(e))


def texto_ti(f: dict) -> str:
    return "\n".join(f"{k.capitalize()}: {f[k]}" for k in COLUMNAS if f.get(k))


def anotar(carpeta: Path, f: dict) -> bool:
    """Agrega el error al registro del equipo. Si no se puede escribir devuelve False: anotar nunca causa otro error."""
    try:
        with _candado:
            carpeta.mkdir(parents=True, exist_ok=True)
            ruta = carpeta / ARCHIVO_REGISTRO
            if ruta.exists() and ruta.stat().st_size > MAX_BYTES:
                os.replace(ruta, carpeta / "registro_errores_anterior.csv")
            nuevo = not ruta.exists()
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as salida:
                w = csv.DictWriter(salida, fieldnames=COLUMNAS)
                if nuevo:
                    w.writeheader()
                w.writerow(f)
        return True
    except OSError:
        return False


def leer(carpeta: Path) -> bytes:
    try:
        return (carpeta / ARCHIVO_REGISTRO).read_bytes()
    except OSError:
        buf = io.StringIO()
        csv.DictWriter(buf, fieldnames=COLUMNAS).writeheader()
        return ("\ufeff" + buf.getvalue()).encode("utf-8")
