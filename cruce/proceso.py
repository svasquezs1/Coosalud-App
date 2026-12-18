"""Los tres procesos de la Entrega 1, en orden: 1) cruce contra BDUA, 2) IPS por municipio,
3) documentos y contactos. Son funciones puras: reciben tablas y devuelven resultados."""
from __future__ import annotations
import re
from collections import Counter
from dataclasses import dataclass, field
import pandas as pd

from .config import COLUMNA_AFL, OPT_NAC
from .lectura import columnas_faltantes
from .motor import FILA, compactar, ej, Tabla, como_tabla, lista_lit, lit, pad, q, t, u

# ---------------------------------------------------------------- utilidades
def _t(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip()

def _u(s: pd.Series) -> pd.Series:
    return _t(s).str.upper()

def _llave(df: pd.DataFrame, llave: str) -> pd.Series:
    """Llave de cruce de cada fila. Si la persona no tiene el dato de la llave queda en "" y nunca cruza
    (así dos filas vacías no se emparejan entre sí)."""
    if llave == "afl_id":
        return _t(df[COLUMNA_AFL])
    num = _t(df["NUMERO_IDENTIFICACION"])
    if llave == "solo_numero":
        return num
    return (_u(df["TIPO_IDENTIFICACION"]) + "|" + num).where(num != "", "")


def columnas_llave_faltantes(nac: pd.DataFrame, bdua: dict[str, pd.DataFrame], llaves) -> list[str]:
    """Nombres de los archivos que no traen la columna que exige alguna de las llaves elegidas (solo AFL_ID_BDUA exige una extra)."""
    llaves = [llaves] if isinstance(llaves, str) else list(llaves)
    if "afl_id" not in llaves:
        return []
    return ([f"la base nacional"] if COLUMNA_AFL not in nac.columns else []) + [n for n, t in bdua.items() if COLUMNA_AFL not in t.columns]

def _pad(s: pd.Series, n: int) -> pd.Series:
    return _t(s).str.zfill(n)

def _cuenta(serie: pd.Series) -> dict:
    return {(k if k != "" else "(vacío)"): int(v) for k, v in serie.value_counts(sort=True).items()}


# ---------------------------------------------------------------- paso 2: cruce
@dataclass
class ResultadoCruce:
    total: int; vigentes: int; no_vigentes: int; fuera: int; duplicados: int; base_n: int
    cruzan: int; no_cruzan: Tabla; nv_filas: Tabla; nv_encontrados: int
    nv_por_tabla: dict; nv_por_estado: dict; ok_por_estado: dict; bdua_total: int; solo_numero: bool
    llave: str = "tipo_numero"; sin_llave: int = 0
    llaves: list = field(default_factory=lambda: ["tipo_numero"]); por_llave: dict = field(default_factory=dict)
    base: Tabla = field(repr=False, default=None)

    def tablas(self) -> list:
        return [self.no_cruzan, self.nv_filas, self.base] + list(getattr(self, "_aux", []))


def _llave_sql(lk: str, alias: str = "") -> str:
    """Llave de cruce de cada fila en SQL. Sin dato queda en '' y nunca cruza (dos vacíos no se emparejan)."""
    col = (lambda c: f"{alias}.{q(c)}") if alias else q
    tt = lambda c: f"coalesce(trim(CAST({col(c)} AS VARCHAR), ' \t\r\n'), '')"
    if lk == "afl_id":
        return tt(COLUMNA_AFL)
    if lk == "solo_numero":
        return tt("NUMERO_IDENTIFICACION")
    num = tt("NUMERO_IDENTIFICACION")
    return f"(CASE WHEN {num} = '' THEN '' ELSE upper({tt('TIPO_IDENTIFICACION')}) || '|' || {num} END)"


def _cuenta_sql(tabla: Tabla, col: str, donde: str = "") -> dict:
    return {(k if k != "" else "(vacío)"): n for k, n in tabla.contar_por(q(col), donde)}


def cruzar(nac, bdua: dict, estados_vigentes: set[str],
           departamentos: set[str], solo_numero: bool = False, llave: str | None = None,
           llaves: list[str] | None = None) -> ResultadoCruce:
    """``llaves``: una o varias de "tipo_numero" (por defecto), "solo_numero" y "afl_id". Con varias, un afiliado
    cruza si coincide por CUALQUIERA de ellas. ``llave`` y ``solo_numero`` se conservan por compatibilidad.
    Recibe Tablas de DuckDB (o DataFrames, que se pasan a DuckDB) y todo el trabajo pesado ocurre en DuckDB."""
    if not llaves:
        llaves = [llave or ("solo_numero" if solo_numero else "tipo_numero")]
    llaves = list(dict.fromkeys(llaves))
    nac = como_tabla(nac)
    con = nac.con
    bdua = {n: como_tabla(b, con) for n, b in bdua.items()}
    deps = {d.strip().zfill(2) for d in departamentos if d.strip()}
    aux: list[Tabla] = []

    # Índice BDUA por llave: todas las filas de todas las tablas, en orden (tabla y fila), sin las que no tienen dato.
    indices: dict[str, Tabla] = {}
    for lk in llaves:
        partes = [f"SELECT {_llave_sql(lk)} AS _k, {lit(nombre)} AS _tabla, {t('ESTADO')} AS _estado, {i}::BIGINT AS _o1, {FILA} AS _o2 "
                  f"FROM {b.ref}" for i, (nombre, b) in enumerate(bdua.items())]
        if partes:
            sql = f"SELECT *, row_number() OVER (ORDER BY _o1, _o2) - 1 AS {FILA} FROM ({' UNION ALL '.join(partes)}) WHERE _k <> ''"
        else:
            sql = f"SELECT ''::VARCHAR AS _k, ''::VARCHAR AS _tabla, ''::VARCHAR AS _estado, 0::BIGINT AS {FILA} WHERE false"
        idx = Tabla.crear(con, sql, prefijo="idx"); aux.append(idx)
        # primer estado BDUA de cada llave (como drop_duplicates: la primera fila en el orden de las tablas)
        indices[lk] = idx
        ej(con, f"CREATE TABLE {q(idx.nombre + '_u')} AS SELECT _k, arg_min(_estado, {FILA}) AS _estado FROM {idx.ref} GROUP BY _k")
        aux.append(Tabla(con, idx.nombre + "_u"))

    vig = f"{u('ESTADO')} IN {lista_lit(estados_vigentes)}"
    port = f"({u('PORTABILIDAD')} = 'SI' AND {pad(t('DEPARTAMENTO_PORTABILIDAD'), 2)} IN {lista_lit(deps)})"
    alcance = f"({pad(t('DEPARTAMENTO'), 2)} IN {lista_lit(deps)} OR {port})"
    total, vigentes, en_alc = con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE {vig}), count(*) FILTER (WHERE {vig} AND {alcance}) FROM {nac.ref}").fetchall()[0]

    # Un registro por persona (tipo|número); si está repetido, se prefiere el de portabilidad hacia la zona.
    # El orden de la base es el de la primera aparición de cada persona.
    # Primero se eligen las filas (solo llave y orden) y la base es una vista sobre la nacional: no se copian las columnas.
    elegidas = Tabla.crear(con, f"""
        WITH alc AS (SELECT {FILA} AS __fila_nac, upper({t('TIPO_IDENTIFICACION')}) || '|' || {t('NUMERO_IDENTIFICACION')} AS __llave_cruce,
                            {port} AS __port_cruce FROM {nac.ref} WHERE {vig} AND {alcance}),
             elegido AS (SELECT *, min(__fila_nac) OVER (PARTITION BY __llave_cruce) AS __primera_cruce,
                                row_number() OVER (PARTITION BY __llave_cruce ORDER BY __port_cruce DESC, __fila_nac) AS __rn_cruce FROM alc)
        SELECT __fila_nac, row_number() OVER (ORDER BY __primera_cruce) - 1 AS {FILA} FROM elegido WHERE __rn_cruce = 1""", prefijo="elegidas")
    aux.append(elegidas)
    base = Tabla.crear(con, f"SELECT {', '.join('n.' + q(c) for c in nac.columns)}, e.{FILA} FROM {elegidas.ref} e "
                            f"JOIN {nac.ref} n ON n.{FILA} = e.__fila_nac", vista=True, prefijo="base")
    base._columnas = list(nac.columns)
    base_n = len(base)

    # A. Estados distintos de vigente que aparecen en BDUA (por cualquiera de las llaves; cada fila nacional se cuenta una vez)
    ciudad = t("CIUDAD") if "CIUDAD" in nac.columns else "''"
    partes = [f"""SELECT n.{FILA} AS _nf, i._tabla, i._estado, {j} AS _l, i.{FILA} AS _if,
                     {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
                     {t('ESTADO')} AS ESTADO_NACIONAL, {t('DEPARTAMENTO')} AS DEPARTAMENTO, {ciudad} AS CIUDAD
                  FROM {nac.ref} n JOIN {indices[lk].ref} i ON i._k = {_llave_sql(lk, 'n')} WHERE NOT ({vig})"""
              for j, lk in enumerate(llaves)]
    nv = Tabla.crear(con, f"""
        WITH u AS ({' UNION ALL '.join(partes)}),
             d AS (SELECT *, row_number() OVER (PARTITION BY _nf, _tabla, _estado ORDER BY _l, _nf, _if) AS _rn FROM u)
        SELECT TIPO_IDENTIFICACION, NUMERO_IDENTIFICACION, ESTADO_NACIONAL, DEPARTAMENTO, CIUDAD,
               _tabla AS TABLA_BDUA, _estado AS ESTADO_BDUA, _nf, row_number() OVER (ORDER BY _l, _nf, _if) - 1 AS {FILA}
        FROM d WHERE _rn = 1""", prefijo="nv")
    nv._columnas = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "ESTADO_NACIONAL", "DEPARTAMENTO", "CIUDAD", "TABLA_BDUA", "ESTADO_BDUA"]
    nv_encontrados = int(con.execute(f"SELECT count(DISTINCT _nf) FROM {nv.ref}").fetchall()[0][0])

    # B. Vigentes de la base depurada que no aparecen en BDUA (marca por llave, en el orden de las llaves)
    joins, marcas, estados, vacias = [], [], [], []
    for j, lk in enumerate(llaves):
        joins.append(f"LEFT JOIN {q(indices[lk].nombre + '_u')} u{j} ON u{j}._k = {_llave_sql(lk, 'b')}")
        marcas.append(f"(u{j}._k IS NOT NULL) AS _m{j}")
        estados.append(f"WHEN u{j}._k IS NOT NULL THEN u{j}._estado")
        vacias.append(f"{_llave_sql(lk, 'b')} = ''")
    marcada = Tabla.crear(con, f"""
        SELECT b.{FILA}, {', '.join(marcas)}, CASE {' '.join(estados)} ELSE NULL END AS _estado_bdua,
               ({' AND '.join(vacias)}) AS _sin_llave
        FROM {base.ref} b {' '.join(joins)}""", prefijo="marca"); aux.append(marcada)
    cruza = " OR ".join(f"m._m{j}" for j in range(len(llaves)))
    fila = con.execute(f"SELECT count(*) FILTER (WHERE {cruza}), count(*) FILTER (WHERE m._sin_llave), "
                       + ", ".join(f"count(*) FILTER (WHERE m._m{j})" for j in range(len(llaves))) + f" FROM {marcada.ref} m").fetchall()[0]
    cruzan, sin_llave = int(fila[0]), int(fila[1])
    por_llave = {lk: int(fila[2 + j]) for j, lk in enumerate(llaves)}
    ok_por_estado = {(k if k != "" else "(vacío)"): int(n) for k, n, _ in con.execute(
        f"SELECT m._estado_bdua, count(*) n, min(m.{FILA}) p FROM {marcada.ref} m WHERE {cruza} GROUP BY 1 ORDER BY n DESC, p").fetchall()}
    no_cruzan = Tabla.crear(con, f"""
        SELECT {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
               {t('ESTADO')} AS ESTADO, {t('REGIMEN')} AS REGIMEN, {t('DEPARTAMENTO_PORTABILIDAD')} AS DEPARTAMENTO_PORTABILIDAD,
               {t('CIUDAD_PORTABILIDAD')} AS CIUDAD_PORTABILIDAD, {t('IPS_ASIGNADA')} AS IPS_ASIGNADA,
               row_number() OVER (ORDER BY b.{FILA}) - 1 AS {FILA}
        FROM {base.ref} b JOIN {marcada.ref} m USING ({FILA}) WHERE NOT ({cruza})""", prefijo="nocruzan")
    bdua_total = sum(len(b) for b in bdua.values())
    r = ResultadoCruce(
        total=int(total), vigentes=int(vigentes), no_vigentes=int(total) - int(vigentes), fuera=int(vigentes) - int(en_alc),
        duplicados=int(en_alc) - base_n, base_n=base_n, cruzan=cruzan, no_cruzan=no_cruzan,
        nv_filas=nv, nv_encontrados=nv_encontrados,
        nv_por_tabla=_cuenta_sql(nv, "TABLA_BDUA"), nv_por_estado=_cuenta_sql(nv, "ESTADO_BDUA"),
        ok_por_estado=ok_por_estado, bdua_total=bdua_total,
        solo_numero=llaves == ["solo_numero"], llave=llaves[0], sin_llave=sin_llave, base=base,
        llaves=llaves, por_llave=por_llave)
    r._aux = aux
    compactar(con)
    return r


# ---------------------------------------------------------------- paso 3: IPS por municipio
@dataclass
class ResultadoIPS:
    total: int; correctas: int; por_corregir: Tabla; sin_regla: pd.DataFrame; sin_regla_total: int
    aplicado: bool; base: Tabla = field(repr=False, default=None)

    def tablas(self) -> list:
        return [self.por_corregir, self.base] + list(getattr(self, "_aux", []))


def _mapa_reglas(reglas: list[dict]) -> dict:
    m = {}
    for r in reglas:
        ips = str(r.get("ips", "")).strip()
        permitidas = [x for x in [ips] + [p.strip() for p in re.split(r"[,;|\s]+", str(r.get("alt", "") or ""))] if x]
        clave = (str(r.get("dep", "")).strip().zfill(2), str(r.get("city", "")).strip().zfill(3),
                 (str(r.get("reg", "") or "*").strip().upper() or "*"))
        m[clave] = (ips, permitidas, r.get("nombre", ""))
    return m


def _tabla_reglas_sql(rm: dict) -> str:
    """Las reglas (pocas) como una tabla en línea de SQL, con todos los valores escapados."""
    if not rm:
        return ("SELECT ''::VARCHAR AS dep, ''::VARCHAR AS city, ''::VARCHAR AS reg, ''::VARCHAR AS ips, "
                "[]::VARCHAR[] AS permitidas, ''::VARCHAR AS nombre WHERE false")
    filas = [f"({lit(d)}, {lit(c)}, {lit(r)}, {lit(ips)}, [{', '.join(lit(x) for x in perm)}]::VARCHAR[], {lit(nombre)})"
             for (d, c, r), (ips, perm, nombre) in rm.items()]
    return f"SELECT * FROM (VALUES {', '.join(filas)}) AS v(dep, city, reg, ips, permitidas, nombre)"


def revisar_ips(base, reglas: list[dict], aplicar: bool) -> ResultadoIPS:
    base = como_tabla(base)
    con = base.con
    rm = _mapa_reglas(reglas)
    aux: list[Tabla] = []
    # Regla de cada afiliado: la de su régimen y, si no hay, la de «*» (departamento y municipio de portabilidad)
    rev = Tabla.crear(con, f"""
        WITH k AS (SELECT {FILA}, {pad(t('DEPARTAMENTO_PORTABILIDAD'), 2)} AS d, {pad(t('CIUDAD_PORTABILIDAD'), 3)} AS c,
                          {u('REGIMEN')} AS r, {t('IPS_ASIGNADA')} AS a,
                          {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
                          {t('REGIMEN')} AS REGIMEN FROM {base.ref}),
             reglas AS ({_tabla_reglas_sql(rm)})
        SELECT k.*, coalesce(e.ips, s.ips) AS ips, coalesce(e.permitidas, s.permitidas) AS permitidas,
               coalesce(e.nombre, s.nombre) AS nombre, (e.ips IS NULL AND s.ips IS NULL) AS sin_regla
        FROM k LEFT JOIN reglas e ON e.dep = k.d AND e.city = k.c AND e.reg = k.r
               LEFT JOIN reglas s ON s.dep = k.d AND s.city = k.c AND s.reg = '*'""", prefijo="rev")
    aux.append(rev)
    corr = "NOT sin_regla AND NOT list_contains(permitidas, a)"
    total, ok = (int(x) for x in con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE NOT sin_regla AND list_contains(permitidas, a)) FROM {rev.ref}").fetchall()[0])
    por_corregir = Tabla.crear(con, f"""
        SELECT TIPO_IDENTIFICACION, NUMERO_IDENTIFICACION, REGIMEN, d AS DEPARTAMENTO_PORTABILIDAD, c AS CIUDAD_PORTABILIDAD,
               nombre AS MUNICIPIO, CASE WHEN a = '' THEN '(vacía)' ELSE a END AS IPS_ACTUAL, ips AS IPS_PROPUESTA, {FILA}
        FROM {rev.ref} WHERE {corr}""", vista=True, prefijo="corr")
    por_corregir._columnas = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "REGIMEN", "DEPARTAMENTO_PORTABILIDAD",
                              "CIUDAD_PORTABILIDAD", "MUNICIPIO", "IPS_ACTUAL", "IPS_PROPUESTA"]
    # Municipios sin regla: cuántos afiliados y la IPS más frecuente (en empate, la que apareció primero)
    sr = con.execute(f"""
        WITH x AS (SELECT d, c, CASE WHEN a = '' THEN '(vacía)' ELSE a END AS ips, count(*) AS n, min({FILA}) AS p
                   FROM {rev.ref} WHERE sin_regla GROUP BY 1, 2, 3)
        SELECT d AS DEPARTAMENTO, c AS MUNICIPIO, sum(n)::BIGINT AS AFILIADOS, arg_min(ips, (-n, p)) AS IPS_MAS_FRECUENTE
        FROM x GROUP BY 1, 2 ORDER BY AFILIADOS DESC, min(p)""").df()
    sr = pd.DataFrame(sr, columns=["DEPARTAMENTO", "MUNICIPIO", "AFILIADOS", "IPS_MAS_FRECUENTE"])
    if len(sr):
        sr["AFILIADOS"] = sr["AFILIADOS"].astype(int)
    cols = base.columns
    if aplicar:
        ips_orig = "CASE WHEN r.corr THEN r.a ELSE '' END"
        sel = []
        for c in cols:
            if c == "IPS_ASIGNADA":
                sel.append(f"CASE WHEN r.corr THEN r.ips ELSE b.{q(c)} END AS {q(c)}")
            elif c == "IPS_ORIGINAL":
                sel.append(f"{ips_orig} AS {q(c)}")
            else:
                sel.append(f"b.{q(c)}")
        if "IPS_ORIGINAL" not in cols:
            sel.append(f"{ips_orig} AS IPS_ORIGINAL")
        base2 = Tabla.crear(con, f"""SELECT {', '.join(sel)}, b.{FILA}
            FROM {base.ref} b JOIN (SELECT {FILA}, a, ips, ({corr}) AS corr FROM {rev.ref}) r USING ({FILA})""", vista=True, prefijo="base2")
        base2._columnas = list(cols) + ([] if "IPS_ORIGINAL" in cols else ["IPS_ORIGINAL"])
    else:
        base2 = Tabla.crear(con, f"SELECT * FROM {base.ref}", vista=True, prefijo="base2")
        base2._columnas = list(cols)
    base2.renombre = dict(base.renombre)
    r = ResultadoIPS(total=total, correctas=ok, por_corregir=por_corregir, sin_regla=sr,
                     sin_regla_total=int(sr["AFILIADOS"].sum()) if len(sr) else 0, aplicado=aplicar, base=base2)
    r._aux = aux
    compactar(con)
    return r


# ---------------------------------------------------------------- paso 4: documentos y contactos
@dataclass
class ResultadoDocs:
    total: int; final_n: int; docs: Tabla; contactables: Tabla; sin_contacto: Tabla
    tiene_contacto: bool; cat: dict; celulares_compartidos: int; afiliados_cel_compartido: int
    cn_vencidos: int; excluir_cn: bool; final: Tabla = field(repr=False, default=None)

    def tablas(self) -> list:
        return [self.docs, self.contactables, self.sin_contacto, self.final] + list(getattr(self, "_aux", []))


def _num(v):
    v = str(v).strip()
    try:
        return float(v) if v != "" else None
    except ValueError:
        return None


def _parse_fecha(s: pd.Series) -> pd.Series:
    """Acepta aaaa/mm/dd, aaaa-mm-dd y dd/mm/aaaa. Lo que no se pueda leer queda en NaT (versión pandas, para
    tablas pequeñas; la de DuckDB es _fecha_sql)."""
    def una(v: str):
        v = v.strip()
        m = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})", v)
        if m:
            y, mo, d = map(int, m.groups())
        else:
            m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})", v)
            if not m:
                return pd.NaT
            d, mo, y = map(int, m.groups())
        try:
            return pd.Timestamp(year=y, month=mo, day=d)
        except ValueError:
            return pd.NaT
    cache = {v: una(v) for v in s.unique()}
    return pd.to_datetime(s.map(cache))


def _fecha_sql(col: str) -> str:
    """Fecha de nacimiento en SQL con las mismas reglas que _parse_fecha (NULL si no se puede leer)."""
    v = t(col)
    a = f"regexp_extract({v}, '^(\\d{{4}})[/-](\\d{{1,2}})[/-](\\d{{1,2}})', ['y', 'm', 'd'])"
    b = f"regexp_extract({v}, '^(\\d{{1,2}})[/-](\\d{{1,2}})[/-](\\d{{4}})', ['d', 'm', 'y'])"
    texto = (f"(CASE WHEN {a}.y <> '' THEN {a}.y || '-' || {a}.m || '-' || {a}.d "
             f"WHEN {b}.y <> '' THEN {b}.y || '-' || {b}.m || '-' || {b}.d END)")
    f = f"CAST(try_strptime({texto}, '%Y-%m-%d') AS DATE)"
    # mismos límites que pandas (pd.Timestamp): fuera de ellos la fecha se considera inválida
    return f"(CASE WHEN {f} BETWEEN DATE '1677-09-22' AND DATE '2262-04-11' THEN {f} END)"


def _limpiar_celular(s: pd.Series) -> pd.Series:
    d = s.fillna("").astype(str).str.replace(r"\D", "", regex=True)
    return d.where(~((d.str.len() == 12) & d.str.startswith("57")), d.str[2:])


_RE_CEL = r"^3\d{9}$"
_RE_MAIL = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"


def _doble(x: float) -> str:
    return f"CAST({lit(repr(float(x)))} AS DOUBLE)"


def revisar_documentos_y_contactos(base2, reglas_doc: list[dict], fecha_ref: pd.Timestamp,
                                   excluir_cn: bool, encabezados_nac: list[str]) -> ResultadoDocs:
    base2 = como_tabla(base2)
    con = base2.con
    reglas = {str(r["tipo"]).strip().upper(): r for r in reglas_doc if str(r.get("tipo", "")).strip()}
    ref = pd.Timestamp(fecha_ref).date().isoformat()
    aux: list[Tabla] = []
    casos, vence = [], []
    for tp, r in reglas.items():
        T = lit(tp)
        casos.append(f"WHEN tipo = {T} AND nac IS NULL THEN 'Fecha de nacimiento vacía o inválida'")
        dmax = _num(r.get("dias", ""))
        if dmax is not None:
            if dmax != dmax:            # «nan»: no hay límite que comparar
                continue
            muestra = str(int(dmax)) if float(dmax).is_integer() else str(dmax)
            cond = f"tipo = {T} AND nac IS NOT NULL AND dias > {_doble(dmax)}"
            vence.append(cond)
            casos.append(f"WHEN {cond} THEN {lit(tp + ' con ')} || CAST(dias AS VARCHAR) || {lit(' días (máximo ' + muestra + ')')}")
            casos.append(f"WHEN tipo = {T} AND nac IS NOT NULL AND dias < 0 THEN 'Fecha de nacimiento posterior a la fecha de referencia'")
        else:
            mn, mx = _num(r.get("min", "")), _num(r.get("max", ""))
            fuera = [f"edad < {_doble(mn)}"] if mn is not None else []
            fuera += [f"edad > {_doble(mx)}"] if mx is not None else []
            if fuera:
                a_ = f"{int(mn) if mn is not None else 0}"
                b_ = f"{int(mx)}" if mx is not None else "más"
                casos.append(f"WHEN tipo = {T} AND nac IS NOT NULL AND ({' OR '.join(fuera)}) THEN "
                             f"{lit(tp + ' con ')} || CAST(edad AS VARCHAR) || {lit(' años (esperado ' + a_ + ' a ' + b_ + ')')}")
    motivo = f"CASE {' '.join(casos)} ELSE '' END" if casos else "''"
    vencido = " OR ".join(f"({c})" for c in vence) if vence else "false"
    marcas = Tabla.crear(con, f"""
        WITH x AS (SELECT {FILA}, {u('TIPO_IDENTIFICACION')} AS tipo, {_fecha_sql('FECHA_NACIMIENTO')} AS nac FROM {base2.ref}),
             y AS (SELECT *, date_diff('day', nac, DATE {lit(ref)}) AS dias,
                          (year(DATE {lit(ref)}) - year(nac) - CASE WHEN month(nac) > month(DATE {lit(ref)}) OR
                           (month(nac) = month(DATE {lit(ref)}) AND day(nac) > day(DATE {lit(ref)})) THEN 1 ELSE 0 END) AS edad FROM x)
        SELECT {FILA}, {motivo} AS motivo, ({vencido}) AS vencido FROM y""", prefijo="docm")
    aux.append(marcas)
    n, cn_venc = (int(x) for x in con.execute(f"SELECT count(*), count(*) FILTER (WHERE vencido) FROM {marcas.ref}").fetchall()[0])
    excl = "m.vencido" if excluir_cn else "false"
    docs = Tabla.crear(con, f"""
        SELECT {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
               {t('FECHA_NACIMIENTO')} AS FECHA_NACIMIENTO, m.motivo AS MOTIVO,
               CASE WHEN {excl} THEN 'SI' ELSE 'NO' END AS EXCLUIDO_DE_BASE_FINAL, b.{FILA}
        FROM {base2.ref} b JOIN {marcas.ref} m USING ({FILA}) WHERE m.motivo <> ''""", vista=True, prefijo="docs")
    docs._columnas = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "FECHA_NACIMIENTO", "MOTIVO", "EXCLUIDO_DE_BASE_FINAL"]
    if excluir_cn and cn_venc:
        final = Tabla.crear(con, f"SELECT b.* FROM {base2.ref} b JOIN {marcas.ref} m USING ({FILA}) WHERE NOT m.vencido",
                            vista=True, prefijo="final")
    else:
        final = Tabla.crear(con, f"SELECT * FROM {base2.ref}", vista=True, prefijo="final")
    final._columnas = list(base2.columns)
    final.renombre = dict(base2.renombre)
    final_n = n - (cn_venc if excluir_cn else 0)

    tiene = not columnas_faltantes(encabezados_nac, OPT_NAC)
    cat = dict(ambos=0, solo_cel=0, solo_mail=0, ninguno=0, cel_invalido=0, mail_invalido=0)
    contactables, sin_contacto = Tabla.vacia(con), Tabla.vacia(con)
    dup_n = dup_afi = 0
    if tiene:
        dig = f"regexp_replace({t('CELULAR')}, '[^0-9]', '', 'g')"
        cel = f"(CASE WHEN length({dig}) = 12 AND starts_with({dig}, '57') THEN substr({dig}, 3) ELSE {dig} END)"
        cont = Tabla.crear(con, f"""
            WITH x AS (SELECT {FILA}, {cel} AS cel, {t('CORREO_ELECTRONICO')} AS mail FROM {final.ref})
            SELECT {FILA}, cel, mail, regexp_full_match(cel, '3[0-9]{{9}}') AS c_ok,
                   regexp_full_match(mail, '[^\\s@]+@[^\\s@]+\\.[^\\s@]+') AS m_ok FROM x""", prefijo="cont")
        aux.append(cont)
        f = con.execute(f"""SELECT count(*) FILTER (WHERE c_ok AND m_ok), count(*) FILTER (WHERE c_ok AND NOT m_ok),
                count(*) FILTER (WHERE NOT c_ok AND m_ok), count(*) FILTER (WHERE NOT c_ok AND NOT m_ok),
                count(*) FILTER (WHERE cel <> '' AND NOT c_ok), count(*) FILTER (WHERE mail <> '' AND NOT m_ok) FROM {cont.ref}""").fetchall()[0]
        cat.update(ambos=int(f[0]), solo_cel=int(f[1]), solo_mail=int(f[2]), ninguno=int(f[3]), cel_invalido=int(f[4]), mail_invalido=int(f[5]))
        d = con.execute(f"""SELECT count(*) FILTER (WHERE n > 1), coalesce(sum(n) FILTER (WHERE n > 1), 0)
                            FROM (SELECT cel, count(*) AS n FROM {cont.ref} WHERE c_ok GROUP BY cel)""").fetchall()[0]
        dup_n, dup_afi = int(d[0]), int(d[1])
        contactables = Tabla.crear(con, f"""
            SELECT {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
                   CASE WHEN c.c_ok THEN c.cel ELSE '' END AS CELULAR, CASE WHEN c.m_ok THEN c.mail ELSE '' END AS CORREO_ELECTRONICO,
                   {t('DEPARTAMENTO_PORTABILIDAD')} AS DEPARTAMENTO_PORTABILIDAD, {t('CIUDAD_PORTABILIDAD')} AS CIUDAD_PORTABILIDAD,
                   {t('IPS_ASIGNADA')} AS IPS_ASIGNADA, f.{FILA}
            FROM {final.ref} f JOIN {cont.ref} c USING ({FILA}) WHERE c.c_ok OR c.m_ok""", vista=True, prefijo="contactos")
        contactables._columnas = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "CELULAR", "CORREO_ELECTRONICO",
                                  "DEPARTAMENTO_PORTABILIDAD", "CIUDAD_PORTABILIDAD", "IPS_ASIGNADA"]
        sin_contacto = Tabla.crear(con, f"""
            SELECT {t('TIPO_IDENTIFICACION')} AS TIPO_IDENTIFICACION, {t('NUMERO_IDENTIFICACION')} AS NUMERO_IDENTIFICACION,
                   {t('CELULAR')} AS CELULAR_REGISTRADO, {t('CORREO_ELECTRONICO')} AS CORREO_REGISTRADO,
                   CASE WHEN {t('CELULAR')} = '' AND {t('CORREO_ELECTRONICO')} = '' THEN 'Sin celular ni correo'
                        ELSE 'Celular o correo con formato inválido' END AS MOTIVO,
                   {t('DEPARTAMENTO_PORTABILIDAD')} AS DEPARTAMENTO_PORTABILIDAD, {t('CIUDAD_PORTABILIDAD')} AS CIUDAD_PORTABILIDAD, f.{FILA}
            FROM {final.ref} f JOIN {cont.ref} c USING ({FILA}) WHERE NOT (c.c_ok OR c.m_ok)""", vista=True, prefijo="sincontacto")
        sin_contacto._columnas = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "CELULAR_REGISTRADO", "CORREO_REGISTRADO", "MOTIVO",
                                  "DEPARTAMENTO_PORTABILIDAD", "CIUDAD_PORTABILIDAD"]
    r = ResultadoDocs(total=n, final_n=final_n, docs=docs, contactables=contactables, sin_contacto=sin_contacto,
                      tiene_contacto=tiene, cat=cat, celulares_compartidos=dup_n, afiliados_cel_compartido=dup_afi,
                      cn_vencidos=cn_venc, excluir_cn=excluir_cn, final=final)
    r._aux = aux
    compactar(con)
    return r
