"""Lectura de archivos Excel/CSV directamente desde la memoria (nada se escribe en disco)."""
from __future__ import annotations
import io
import re
import pandas as pd

_FECHA_HORA = r"^(\d{4})-(\d{2})-(\d{2}) 00:00:00$"


def clave_columna(nombre: str) -> str:
    """Forma comparable de un encabezado: MAYÚSCULAS y espacios/guiones bajos repetidos como uno solo."""
    return re.sub(r"[\s_]+", "_", str(nombre).strip().upper())


def nombres_efectivos(originales: list[str], alias: list[dict]) -> list[str]:
    """Aplica la tabla de alias (nombre en el archivo -> nombre que usa la aplicación) a los encabezados.
    Si el archivo ya trae una columna con el nombre de destino, no se renombra (evita columnas repetidas)."""
    mapa: dict[str, str] = {}
    for a in alias or []:
        o, d = clave_columna(a.get("origen", "")), clave_columna(a.get("destino", ""))
        if o and d and o != d:
            mapa.setdefault(o, d)
    usados = {clave_columna(h) for h in originales}
    res = []
    for h in originales:
        d = mapa.get(clave_columna(h))
        if d and d not in usados:
            usados.add(d)
            res.append(d)
        else:
            res.append(h)
    return res


def renombrar(df, originales: list[str], alias: list[dict]) -> list[str]:
    """Vuelve a poner los nombres de columna a partir de los encabezados originales (cuando cambian los alias).
    Sirve para un DataFrame o para una Tabla cargada en DuckDB (ahí solo se rehace la vista, sin copiar datos)."""
    efectivos = nombres_efectivos(originales, alias)
    if hasattr(df, "cruda"):
        _rehacer_vista(df, efectivos)
    else:
        df.columns = [e.upper() for e in efectivos]
    return efectivos


def _motor_excel() -> str:
    """calamine lee Excel unas 2 veces más rápido que openpyxl y deja los mismos textos; si no está, openpyxl."""
    try:
        import python_calamine  # noqa: F401
        return "calamine"
    except ImportError:
        return "openpyxl"


def decodificar(contenido: bytes) -> str:
    """CSV en UTF-8 (con o sin BOM) o, si no lo es, en Windows-1252 (lo que guarda Excel en Windows con «CSV»).
    Antes se usaba UTF-8 con reemplazo y las Ñ y tildes quedaban dañadas sin aviso."""
    try:
        return contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contenido.decode("cp1252", errors="replace")


def leer_tabla(nombre: str, contenido: bytes, alias: list[dict] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Devuelve (tabla con columnas en MAYÚSCULAS y todo como texto, encabezados originales del archivo).
    Los encabezados originales quedan alineados con las columnas de la tabla."""
    bruto = io.BytesIO(contenido)
    if re.search(r"\.(csv|txt)$", nombre, re.I):
        texto = decodificar(contenido)
        primera = texto.split("\n", 1)[0]
        sep = ";" if primera.count(";") > primera.count(",") else ","
        df = pd.read_csv(io.StringIO(texto), dtype=str, keep_default_na=False, sep=sep)
    else:
        df = pd.read_excel(bruto, dtype=str, keep_default_na=False, na_filter=False, engine=_motor_excel())
    return preparar_tabla(df, alias)


def preparar_tabla(df: pd.DataFrame, alias: list[dict] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Deja una tabla (de un archivo o de SQL Server) en la forma que usa la aplicación: columnas en MAYÚSCULAS,
    todo como texto, fechas aaaa/mm/dd. Devuelve (tabla, encabezados originales alineados con sus columnas)."""
    df = df.copy()
    originales = [str(c).strip() for c in df.columns]
    nuevo = ~pd.Index([c.upper() for c in originales]).duplicated()     # por si hay columnas repetidas
    df = df.loc[:, nuevo]
    originales = [o for o, k in zip(originales, nuevo) if k]
    renombrar(df, originales, alias or [])
    for c in df.columns:
        s = df[c].astype(str).str.strip()
        s = s.str.replace(_FECHA_HORA, r"\1/\2/\3", regex=True)        # fechas de Excel o SQL -> aaaa/mm/dd
        s = s.str.replace(r"^(\d+)\.0$", r"\1", regex=True)             # 3001234567.0 -> 3001234567
        df[c] = s.replace({"nan": "", "NaT": "", "None": ""})
    return df.reset_index(drop=True), originales


def columnas_faltantes(encabezados: list[str], requeridas: list[str]) -> list[str]:
    tiene = {h.upper() for h in encabezados}
    return [c for c in requeridas if c not in tiene]


# ---------------------------------------------------------------- tablas grandes (DuckDB)
# Las tablas de afiliados (millones de filas) no pasan por pandas: se cargan en DuckDB y se normalizan allí, con
# las mismas reglas de preparar_tabla (texto sin espacios a los lados, fechas aaaa/mm/dd, «3001234567.0» -> «3001234567»).
_ESPACIOS = " \t\r\n\x0b\x0c\xa0"


def _normalizar_sql(expr: str) -> str:
    s = f"coalesce(trim(CAST({expr} AS VARCHAR), '{_ESPACIOS}'), '')"
    return (f"(CASE WHEN length({s}) = 19 AND regexp_full_match({s}, '\\d{{4}}-\\d{{2}}-\\d{{2}} 00:00:00') "
            f"THEN replace(substr({s}, 1, 10), '-', '/') "
            f"WHEN {s} LIKE '%.0' AND regexp_full_match({s}, '\\d+\\.0') THEN substr({s}, 1, length({s}) - 2) "
            f"WHEN {s} IN ('nan', 'NaT', 'None') THEN '' ELSE {s} END)")


def _crear_desde(con, origen_sql: str, columnas_origen: list[str], alias: list[dict] | None):
    from .motor import Tabla, ej, nuevo_nombre, q
    originales = [str(c).strip() for c in columnas_origen]
    vistos, idx = set(), []
    for i, o in enumerate(originales):                       # columnas repetidas (sin importar mayúsculas): la primera
        if o.upper() not in vistos:
            vistos.add(o.upper()); idx.append(i)
    originales = [originales[i] for i in idx]
    cruda = nuevo_nombre("crudo")
    cols = ", ".join(f"{_normalizar_sql(q(columnas_origen[i]))} AS c{j}" for j, i in enumerate(idx))
    ej(con, f"CREATE TABLE {q(cruda)} AS SELECT {cols} FROM {origen_sql}")
    tabla = Tabla(con, nuevo_nombre("v"))
    tabla.cruda, tabla.originales = cruda, originales
    renombrar(tabla, originales, alias or [])
    return tabla, originales


def _rehacer_vista(tabla, efectivos: list[str]) -> None:
    from .motor import FILA, ej, q
    cols = ", ".join(f"c{j} AS {q(e.upper())}" for j, e in enumerate(efectivos))
    ej(tabla.con, f"CREATE OR REPLACE VIEW {tabla.ref} AS SELECT rowid AS {FILA}, {cols} FROM {q(tabla.cruda)}")
    tabla._columnas = [e.upper() for e in efectivos]
    tabla._n = None


def cargar_df(con, df: pd.DataFrame, alias: list[dict] | None = None):
    """DataFrame (Excel o un lote de SQL Server) -> Tabla de DuckDB normalizada. Devuelve (tabla, encabezados originales)."""
    from .motor import nuevo_nombre, q
    src = nuevo_nombre("src")
    datos = df.copy()
    datos.columns = [str(c) for c in datos.columns]
    con.register(src, datos)
    try:
        return _crear_desde(con, q(src), list(datos.columns), alias)
    finally:
        con.unregister(src)


def _separador(primera_linea: str) -> str:
    return ";" if primera_linea.count(";") > primera_linea.count(",") else ","


def cargar_archivo(con, nombre: str, contenido: bytes | None = None, ruta: str | None = None, alias: list[dict] | None = None):
    """Archivo de afiliados -> Tabla de DuckDB. CSV/TXT: lo lee DuckDB directamente (de la ruta del equipo o de los bytes
    subidos), en UTF-8 o Windows-1252. Excel: calamine -> DuckDB (Excel admite como máximo 1.048.576 filas por hoja)."""
    import io as _io
    from .motor import ej, nuevo_nombre, q
    if re.search(r"\.(csv|txt)$", nombre, re.I):
        if ruta:
            with open(ruta, "rb") as f:
                cabeza = f.read(64 * 1024)
        else:
            cabeza = contenido[:64 * 1024]
        sep = _separador(decodificar(cabeza.split(b"\n", 1)[0]))
        if ruta:
            origen = _csv_sql(ruta, sep, "utf-8")
            try:
                con.execute(f"SELECT count(*) FROM {origen}").fetchall()[0]      # falla aquí si no es UTF-8
            except Exception as e:
                if "unicode" not in str(e).lower():
                    raise
                origen = _csv_sql(ruta, sep, "latin-1")
            columnas = [d[0] for d in con.execute(f"SELECT * FROM {origen} LIMIT 0").description]
            return _crear_desde(con, origen, columnas, alias)
        try:
            contenido.decode("utf-8")
            datos = contenido
        except UnicodeDecodeError:
            datos = contenido.decode("cp1252", errors="replace").encode("utf-8")
        rel = con.read_csv(_io.BytesIO(datos), header=True, all_varchar=True, delimiter=sep, quotechar='"', escapechar='"')
        src = nuevo_nombre("csv")
        rel.create_view(src)
        try:
            return _crear_desde(con, q(src), rel.columns, alias)
        finally:
            ej(con, f"DROP VIEW IF EXISTS {q(src)}")
    if ruta:
        with open(ruta, "rb") as f:
            contenido = f.read()
    df = pd.read_excel(_io.BytesIO(contenido), dtype=str, keep_default_na=False, na_filter=False, engine=_motor_excel())
    return cargar_df(con, df, alias)


def _csv_sql(ruta: str, sep: str, codificacion: str) -> str:
    from .motor import lit
    return (f"read_csv({lit(ruta)}, header = true, all_varchar = true, delim = {lit(sep)}, quote = '\"', escape = '\"', "
            f"encoding = {lit(codificacion)})")
