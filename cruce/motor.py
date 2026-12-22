"""Motor de datos: DuckDB dentro del mismo proceso (no es un servidor aparte ni hay que instalarlo).
Con 6 a 10 millones de afiliados, pandas necesita más de 20 GB de RAM; DuckDB guarda las columnas comprimidas,
usa todos los núcleos y cruza 10 millones de filas en menos de un segundo.

Una ``Tabla`` es el nombre de una tabla o vista de DuckDB con:
- una columna interna ``_fila`` que conserva el orden de las filas (el mismo orden del archivo de origen), y
- las columnas visibles, con los nombres que usa la aplicación (MAYÚSCULAS, alias aplicados), todo como texto.
Las funciones de ``cruce/`` reciben y devuelven Tablas; solo las vistas previas y los conteos pasan a pandas."""
from __future__ import annotations
import atexit
import itertools
import os
import shutil
import threading
from contextlib import contextmanager
from typing import Iterable

import pandas as pd

try:
    import duckdb
except ImportError as e:  # pragma: no cover
    raise ImportError("Falta el paquete duckdb: pip install -r requirements.txt") from e

FILA = "_fila"
_contador = itertools.count(1)
_contador_lock = threading.Lock()


def ej(con, sql: str, parametros=None) -> None:
    """Ejecuta una orden sin resultado (CREATE, DROP, SET) y la deja terminada: DuckDB no admite otra consulta en la
    misma conexión mientras quede un resultado pendiente."""
    r = con.execute(sql, parametros) if parametros is not None else con.execute(sql)
    try:
        r.fetchall()
    except Exception:
        pass


def nuevo_nombre(prefijo: str = "t") -> str:
    with _contador_lock:
        return f"{prefijo}{next(_contador)}"


def conectar() -> "duckdb.DuckDBPyConnection":
    """Base de datos privada de cada sesión.
    - Por defecto, EN MEMORIA y comprimida: nada se escribe en disco; si falta RAM la operación falla con un mensaje.
    - Con CRUCE_CARPETA_TRABAJO (o CRUCE_TEMP_DIR), la base va a un archivo en esa carpeta y DuckDB puede apoyarse en
      disco cuando la RAM no alcanza: más lento, pero un equipo de 8 GB procesa 20 millones de afiliados sin caerse.
      Los archivos se borran al cerrar la sesión o la aplicación (y al abrirla, si quedó alguno de un cierre forzado)."""
    con = duckdb.connect(":memory:")
    carpeta = os.environ.get("CRUCE_CARPETA_TRABAJO", "").strip() or os.environ.get("CRUCE_TEMP_DIR", "").strip()
    if carpeta:
        trabajo = os.path.join(carpeta, f"sesion-{os.getpid()}-{nuevo_nombre('s')}")
        os.makedirs(trabajo, exist_ok=True)
        ej(con, f"ATTACH {lit(os.path.join(trabajo, 'datos.duckdb'))} AS datos")
        ej(con, "USE datos")
        ej(con, "SET temp_directory = ?", [os.path.join(trabajo, "apoyo")])
        _CARPETAS[id(con)] = trabajo
    else:
        # Base en memoria COMPRIMIDA: 10 millones de filas x 37 columnas pasan de ~6,5 GB a menos de 1 GB de RAM.
        # La compresión se aplica en cada CHECKPOINT (ver compactar()).
        ej(con, "ATTACH ':memory:' AS datos (COMPRESS)")
        ej(con, "USE datos")
        ej(con, "SET temp_directory = ''")
    ej(con, "SET preserve_insertion_order = true")
    limite = os.environ.get("CRUCE_MEMORIA", "").strip()          # p. ej. «4GB»; por defecto DuckDB usa ~80 % de la RAM
    if limite:
        ej(con, "SET memory_limit = ?", [limite])
    hilos = os.environ.get("CRUCE_HILOS", "").strip()             # menos hilos = menos memoria al mismo tiempo
    if hilos:
        ej(con, f"SET threads = {int(hilos)}")
    return con


_CARPETAS: dict[int, str] = {}


def cerrar(con) -> None:
    """Cierra la base de la sesión y borra su carpeta de trabajo, si tenía."""
    carpeta = _CARPETAS.pop(id(con), None)
    try:
        con.close()
    finally:
        if carpeta:
            shutil.rmtree(carpeta, ignore_errors=True)


def limpiar_carpeta_trabajo() -> None:
    """Borra lo que haya quedado de sesiones anteriores (p. ej. si el equipo se apagó con la aplicación abierta)."""
    carpeta = os.environ.get("CRUCE_CARPETA_TRABAJO", "").strip() or os.environ.get("CRUCE_TEMP_DIR", "").strip()
    if carpeta and os.path.isdir(carpeta):
        for nombre in os.listdir(carpeta):
            if nombre.startswith("sesion-"):
                shutil.rmtree(os.path.join(carpeta, nombre), ignore_errors=True)


atexit.register(lambda: [shutil.rmtree(c, ignore_errors=True) for c in list(_CARPETAS.values())])


def _tiene_datos(con) -> bool:
    """¿La conexión tiene la base comprimida «datos»? (las de conectar() sí; un cursor nuevo arranca en «memory»)."""
    try:
        return bool(con.execute("SELECT count(*) FROM duckdb_databases() WHERE database_name = 'datos'").fetchall()[0][0])
    except Exception:
        return False


def compactar(con) -> None:
    """Comprime en memoria lo recién creado (las tablas grandes se comprimen al hacer CHECKPOINT)."""
    try:
        ej(con, "CHECKPOINT datos")
    except Exception:
        pass


def _objetos(con) -> set[tuple[str, str]]:
    return {(tipo, nombre) for tipo, nombre in con.execute(
        "SELECT 'TABLE', table_name FROM duckdb_tables() WHERE NOT internal UNION ALL "
        "SELECT 'VIEW', view_name FROM duckdb_views() WHERE NOT internal").fetchall()}


@contextmanager
def todo_o_nada(con):
    """Si la operación falla, borra las tablas que alcanzó a crear: los resultados anteriores quedan como estaban y
    no se pierde memoria ni disco con restos de un intento fallido."""
    antes = _objetos(con)
    try:
        yield
    except BaseException:
        try:
            for tipo, nombre in sorted(_objetos(con) - antes, reverse=True):       # primero las vistas
                ej(con, f"DROP {tipo} IF EXISTS {q(nombre)}")
        except Exception:
            pass                  # se conserva el error original, que es el que hay que explicar
        raise


_por_hilo = threading.local()


def conexion_por_defecto():
    """Conexión para cuando se llama a las funciones con DataFrames de pandas (pruebas, uso como librería)."""
    if getattr(_por_hilo, "con", None) is None:
        _por_hilo.con = conectar()
    return _por_hilo.con


def q(nombre: str) -> str:
    """Identificador entre comillas dobles (los nombres vienen de los archivos: nunca se pegan sin escapar)."""
    return '"' + str(nombre).replace('"', '""') + '"'


def lit(valor) -> str:
    """Literal de texto de SQL, escapado."""
    return "'" + str(valor).replace("'", "''") + "'"


def lista_lit(valores: Iterable) -> str:
    vs = [lit(v) for v in valores]
    return "(" + ", ".join(vs) + ")" if vs else "(NULL)"


# Expresiones de uso común (equivalentes a _t, _u y zfill de pandas)
def t(col: str) -> str:
    return f"coalesce(trim(CAST({q(col)} AS VARCHAR), ' \t\r\n'), '')"


def u(col: str) -> str:
    return f"upper({t(col)})"


def pad(expr: str, n: int) -> str:
    """Igual que str.zfill(n): rellena con ceros a la izquierda, sin cortar los textos más largos."""
    return f"(CASE WHEN length({expr}) >= {n} THEN {expr} ELSE lpad({expr}, {n}, '0') END)"


class Tabla:
    """Tabla o vista de DuckDB con orden (``_fila``) y columnas visibles. ``len()``, ``columns``, ``head()`` y
    ``df()`` permiten usarla casi como un DataFrame en pantallas y pruebas, sin traer millones de filas a Python."""

    def __init__(self, con, nombre: str | None, columnas: list[str] | None = None, renombre: dict | None = None):
        self.con, self.nombre = con, nombre
        self._columnas = list(columnas) if columnas is not None else None
        self._n: int | None = None if nombre else 0
        self.renombre = renombre or {}      # nombre interno -> nombre visible al exportar (encabezados originales)

    # -- creación
    @classmethod
    def vacia(cls, con=None) -> "Tabla":
        return cls(con, None, [])

    @classmethod
    def desde_df(cls, df: pd.DataFrame, con=None) -> "Tabla":
        con = con or conexion_por_defecto()
        nombre = nuevo_nombre("df")
        datos = df.reset_index(drop=True).copy()
        datos.columns = [str(c) for c in datos.columns]
        for c in datos.columns:
            datos[c] = datos[c].fillna("").astype(str)
        datos[FILA] = range(len(datos))
        con.register(nombre + "_src", datos)
        try:
            ej(con, f"CREATE TABLE {q(nombre)} AS SELECT * FROM {q(nombre + '_src')}")
        finally:
            con.unregister(nombre + "_src")
        return cls(con, nombre, [c for c in datos.columns if c != FILA])

    @classmethod
    def crear(cls, con, sql: str, vista: bool = False, prefijo: str = "t") -> "Tabla":
        """Crea una tabla (o vista) a partir de un SELECT que ya trae la columna _fila."""
        nombre = nuevo_nombre(prefijo)
        ej(con, f"CREATE {'VIEW' if vista else 'TABLE'} {q(nombre)} AS {sql}")
        return cls(con, nombre)

    # -- consulta
    @property
    def columns(self) -> list[str]:
        if self._columnas is None:
            if not self.nombre:
                self._columnas = []
            else:
                d = self.con.execute(f"SELECT * FROM {q(self.nombre)} LIMIT 0").description
                self._columnas = [x[0] for x in d if x[0] != FILA]
        return self._columnas

    def __contains__(self, col: str) -> bool:
        return col in self.columns

    def __len__(self) -> int:
        if self._n is None:
            self._n = int(self.con.execute(f"SELECT count(*) FROM {q(self.nombre)}").fetchall()[0][0])
        return self._n

    @property
    def ref(self) -> str:
        return q(self.nombre)

    def seleccion(self, columnas: list[str] | None = None, renombrar: bool = False) -> str:
        cols = columnas if columnas is not None else self.columns
        if renombrar:
            return ", ".join(f"{q(c)} AS {q(self.renombre.get(c, c))}" for c in cols)
        return ", ".join(q(c) for c in cols)

    def sql(self, columnas: list[str] | None = None, donde: str = "", limite: int | None = None, renombrar: bool = False) -> str:
        w = f" WHERE {donde}" if donde else ""
        lim = f" LIMIT {int(limite)}" if limite is not None else ""
        return f"SELECT {self.seleccion(columnas, renombrar)} FROM {self.ref}{w} ORDER BY {FILA}{lim}"

    def head(self, n: int = 5, columnas: list[str] | None = None) -> pd.DataFrame:
        if not self.nombre or not self.columns:
            return pd.DataFrame(columns=columnas or [])
        return self.con.execute(self.sql(columnas, limite=n)).df()

    def df(self, columnas: list[str] | None = None) -> pd.DataFrame:
        """Toda la tabla en pandas: solo para tablas pequeñas (pruebas, resúmenes)."""
        if not self.nombre or not self.columns:
            return pd.DataFrame(columns=columnas or [])
        return self.con.execute(self.sql(columnas)).df().reset_index(drop=True)

    def rangos(self, filas: int = 1_000_000):
        """Tramos de _fila de ~``filas`` filas. Ordenar 7 millones de filas anchas de una vez no cabe en memoria;
        por tramos, cada orden es pequeño y el resultado sale en el mismo orden."""
        if not self.nombre:
            return []
        lo, hi = self.con.execute(f"SELECT min({FILA}), max({FILA}) FROM {self.ref}").fetchall()[0]
        if lo is None:
            return []
        return [(a, min(a + filas, hi + 1)) for a in range(int(lo), int(hi) + 1, filas)]

    def lotes(self, columnas: list[str] | None = None, donde: str = "", filas: int = 100_000, renombrar: bool = False):
        """Recorre la tabla por lotes (DataFrames de pandas) sin cargarla entera en Python, tramo por tramo."""
        if not self.nombre or not self.columns:
            return
        cur = self.con.cursor()
        try:
            ej(cur, "USE datos") if _tiene_datos(cur) else None
            for a, b in self.rangos():
                tramo = f"{FILA} >= {a} AND {FILA} < {b}" + (f" AND ({donde})" if donde else "")
                cur.execute(self.sql(columnas, donde=tramo, renombrar=renombrar))
                while True:
                    lote = cur.fetch_df_chunk(max(1, filas // 2048))
                    if lote is None or len(lote) == 0:
                        break
                    yield lote
        finally:
            cur.close()

    def contar_por(self, expr: str, donde: str = "") -> list[tuple[str, int]]:
        """Conteo por valor, de mayor a menor (como value_counts)."""
        if not self.nombre:
            return []
        w = f" WHERE {donde}" if donde else ""
        filas = self.con.execute(f"SELECT {expr} AS v, count(*) AS n, min({FILA}) AS p FROM {self.ref}{w} GROUP BY 1 ORDER BY n DESC, p").fetchall()
        return [(v, int(n)) for v, n, _ in filas]

    def borrar(self) -> None:
        if self.nombre and self.con is not None:
            for tipo in ("VIEW", "TABLE"):
                try:
                    ej(self.con, f"DROP {tipo} IF EXISTS {self.ref}")
                except Exception:
                    pass

    def __repr__(self) -> str:  # pragma: no cover
        return f"Tabla({self.nombre}, {len(self.columns)} columnas)"


def como_tabla(x, con=None) -> Tabla:
    if isinstance(x, Tabla):
        return x
    if isinstance(x, pd.DataFrame):
        return Tabla.desde_df(x, con)
    raise TypeError(f"Se esperaba una Tabla o un DataFrame, no {type(x).__name__}")
