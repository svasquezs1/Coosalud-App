"""Archivos por régimen, municipio e IPS (HU-28 y HU-29). Funciones puras: reciben la base final y las
reglas de IPS (solo para el nombre del municipio) y devuelven tablas; no leen ni escriben archivos."""
from __future__ import annotations
import re
import pandas as pd

from .motor import FILA, Tabla, como_tabla, lista_lit, lit, pad, q, t, u

SIN_REGIMEN, SIN_IPS = "SIN REGIMEN", "SIN IPS"


def _claves_sql(final: Tabla) -> dict[str, str]:
    """Régimen, departamento y municipio (los de portabilidad, como en la revisión de IPS) y la IPS de cada afiliado, en SQL."""
    return {
        "REGIMEN": f"(CASE WHEN {u('REGIMEN')} = '' THEN {lit(SIN_REGIMEN)} ELSE {u('REGIMEN')} END)",
        "DEPARTAMENTO": pad(t("DEPARTAMENTO_PORTABILIDAD"), 2),
        "MUNICIPIO": pad(t("CIUDAD_PORTABILIDAD"), 3),
        "IPS": f"(CASE WHEN {t('IPS_ASIGNADA')} = '' THEN {lit(SIN_IPS)} ELSE {t('IPS_ASIGNADA')} END)",
        "IPS_CRUDA": t("IPS_ASIGNADA"),
        "NOM_IPS": t("NOM_IPS") if "NOM_IPS" in final.columns else "''"}


def limpiar_nombre(texto: str) -> str:
    """Quita lo que no sirve en un nombre de archivo o carpeta y deja un solo espacio entre palabras.
    Tampoco deja puntos al principio ni al final: así un nombre como «..» no puede salirse de su carpeta dentro del
    ZIP, y Windows no rechaza el nombre."""
    limpio = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\r\n\t\x00-\x1f]', " ", str(texto))).strip()
    return limpio.strip(". ") or "_"


def _nombres_municipio(reglas: list[dict]) -> dict[tuple[str, str], str]:
    return {(str(r.get("dep", "")).strip().zfill(2), str(r.get("city", "")).strip().zfill(3)): str(r.get("nombre", "")).strip()
            for r in reglas if str(r.get("nombre", "")).strip()}


def cubiertos_por_prestadores(prestadores: list[dict] | None) -> set[tuple[str, str, str]]:
    """(departamento, municipio, régimen) que ya salen por prestador, salvo los archivos «adicionales» (p. ej. Promedan).
    El régimen puede ser «*» (los dos)."""
    return {(str(d.get("dep", "")).strip().zfill(2), str(d.get("mun", "")).strip().zfill(3), (str(d.get("reg", "*")).strip().upper() or "*"))
            for d in (prestadores or []) if not d.get("adicional")}


def agrupar(final, reglas: list[dict], prestadores: list[dict] | None = None) -> pd.DataFrame:
    """Una fila por archivo: régimen + municipio + IPS, con el número de afiliados y el nombre del archivo.
    Nombre: «BD <RÉGIMEN> - <MUNICIPIO> <nombre de la IPS>» (si la base no trae el nombre, se usa el código de la IPS)."""
    cols = ["REGIMEN", "DEPARTAMENTO", "MUNICIPIO", "IPS", "NOM_IPS", "NOMBRE_MUNICIPIO", "AFILIADOS", "ARCHIVO"]
    final = como_tabla(final)
    if len(final) == 0:
        return pd.DataFrame(columns=cols)
    k = _claves_sql(final)
    cubiertos = cubiertos_por_prestadores(prestadores)          # esos régimen+municipio se arman por prestador (ver más abajo)
    donde = ""
    if cubiertos:
        tuplas = ", ".join(f"({lit(d)}, {lit(m)}, {lit(r)})" for d, m, r in sorted(cubiertos))
        donde = (f"WHERE ({k['DEPARTAMENTO']}, {k['MUNICIPIO']}, {k['REGIMEN']}) NOT IN ({tuplas}) "
                 f"AND ({k['DEPARTAMENTO']}, {k['MUNICIPIO']}, '*') NOT IN ({tuplas})")
    g = final.con.execute(f"""
        SELECT REGIMEN, DEPARTAMENTO, MUNICIPIO, IPS, coalesce(arg_min(NOM_IPS, {FILA}) FILTER (WHERE NOM_IPS <> ''), '') AS NOM_IPS,
               count(*)::BIGINT AS AFILIADOS
        FROM (SELECT {k['REGIMEN']} AS REGIMEN, {k['DEPARTAMENTO']} AS DEPARTAMENTO, {k['MUNICIPIO']} AS MUNICIPIO, {k['IPS']} AS IPS,
                     {k['NOM_IPS']} AS NOM_IPS, {FILA} FROM {final.ref} {donde})
        GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4""").df()
    if g.empty:
        return pd.DataFrame(columns=cols)
    nombres = _nombres_municipio(reglas)
    g["NOMBRE_MUNICIPIO"] = [nombres.get((d, m), f"{d}-{m}") for d, m in zip(g["DEPARTAMENTO"], g["MUNICIPIO"])]
    g["ARCHIVO"] = [limpiar_nombre(f"BD {r} - {mun.upper()} {nom or ips}")
                    for r, mun, nom, ips in zip(g["REGIMEN"], g["NOMBRE_MUNICIPIO"], g["NOM_IPS"], g["IPS"])]
    repetido = g["ARCHIVO"].duplicated(keep=False)          # dos IPS con el mismo nombre: se distinguen por el código
    g.loc[repetido, "ARCHIVO"] = [limpiar_nombre(f"{a} ({ips})") for a, ips in zip(g.loc[repetido, "ARCHIVO"], g.loc[repetido, "IPS"])]
    g["AFILIADOS"] = g["AFILIADOS"].astype(int)
    return g[cols]


def _lista(texto) -> list[str]:
    return [x for x in re.split(r"[;,\s]+", str(texto or "").strip()) if x]


def _filas_de_regla(k: dict, d: dict) -> str:
    """Condición SQL de quiénes entran por una regla de prestador: municipio y régimen, y la IPS (cualquiera, una lista, o sin IPS)."""
    m = [f"{k['DEPARTAMENTO']} = {lit(str(d['dep']).strip().zfill(2))}", f"{k['MUNICIPIO']} = {lit(str(d['mun']).strip().zfill(3))}"]
    reg = str(d.get("reg", "*")).strip().upper() or "*"
    if reg != "*":
        m.append(f"{k['REGIMEN']} = {lit(reg)}")
    codigos = _lista(d.get("ips", "*"))
    if codigos and "*" not in codigos:
        dentro = f"{k['IPS_CRUDA']} IN {lista_lit(codigos)}"
        m.append(f"({dentro} OR {k['IPS_CRUDA']} = '')" if d.get("sin_ips") else dentro)
    return "(" + " AND ".join(m) + ")"


def _reglas_del_archivo(prestadores_: list[dict], archivo: str) -> list[dict]:
    return [d for d in prestadores_ if limpiar_nombre(d["archivo"]) == limpiar_nombre(archivo)]


def prestadores(final, prestadores_: list[dict], reglas: list[dict]) -> pd.DataFrame:
    """Una fila por archivo de prestador: nombre, carpeta (municipio, o «VARIOS MUNICIPIOS»), afiliados y municipios.
    Un afiliado puede estar en varios archivos (como en las consultas del área), pero nunca dos veces en el mismo."""
    cols = ["ARCHIVO", "CARPETA", "AFILIADOS", "MUNICIPIOS"]
    final = como_tabla(final)
    if len(final) == 0 or not prestadores_:
        return pd.DataFrame(columns=cols)
    k = _claves_sql(final)
    nombres, archivos = _nombres_municipio(reglas), list(dict.fromkeys(d["archivo"] for d in prestadores_))
    # todos los conteos en una sola pasada por la base
    conteos = final.con.execute("SELECT " + ", ".join(
        f"count(*) FILTER (WHERE {' OR '.join(_filas_de_regla(k, d) for d in _reglas_del_archivo(prestadores_, a)) or 'false'})"
        for a in archivos) + f" FROM {final.ref}").fetchall()[0]
    filas = []
    for archivo, n in zip(archivos, conteos):
        reglas_a = [d for d in prestadores_ if d["archivo"] == archivo]
        muns = sorted({(str(d["dep"]).zfill(2), str(d["mun"]).zfill(3)) for d in reglas_a})
        carpeta = nombres.get(muns[0], f"{muns[0][0]}-{muns[0][1]}") if len(muns) == 1 else "VARIOS MUNICIPIOS"
        filas.append(dict(ARCHIVO=limpiar_nombre(archivo), CARPETA=carpeta, AFILIADOS=int(n), MUNICIPIOS=len(muns)))
    return pd.DataFrame(filas, columns=cols)


def filas_del_prestador(final, prestadores_: list[dict], archivo: str) -> Tabla:
    """Afiliados de un archivo de prestador. Si una regla cambia la IPS (IPS_FORZADA), el archivo sale con esa IPS
    (si varias reglas la cambian, gana la última)."""
    final = como_tabla(final)
    k = _claves_sql(final)
    reglas_a = _reglas_del_archivo(prestadores_, archivo)
    entra = " OR ".join(_filas_de_regla(k, d) for d in reglas_a) or "false"
    forzadas = [(d, str(d.get("forzada", "")).strip()) for d in reglas_a if str(d.get("forzada", "")).strip()]
    sel = []
    for c in final.columns:
        if c == "IPS_ASIGNADA" and forzadas:
            casos = " ".join(f"WHEN {_filas_de_regla(k, d)} THEN {lit(fz)}" for d, fz in reversed(forzadas))
            sel.append(f"CASE {casos} ELSE {q(c)} END AS {q(c)}")
        else:
            sel.append(q(c))
    out = Tabla.crear(final.con, f"SELECT {', '.join(sel)}, {FILA} FROM {final.ref} WHERE {entra}", vista=True, prefijo="prest")
    out._columnas, out.renombre = list(final.columns), dict(final.renombre)
    return out


def filas_del_archivo(final, regimen: str, departamento: str, municipio: str, ips: str) -> Tabla:
    """Afiliados de un archivo (los mismos criterios con que se agrupó)."""
    final = como_tabla(final)
    k = _claves_sql(final)
    donde = (f"{k['REGIMEN']} = {lit(regimen)} AND {k['DEPARTAMENTO']} = {lit(departamento)} AND "
             f"{k['MUNICIPIO']} = {lit(municipio)} AND {k['IPS']} = {lit(ips)}")
    out = Tabla.crear(final.con, f"SELECT {final.seleccion()}, {FILA} FROM {final.ref} WHERE {donde}", vista=True, prefijo="arch")
    out._columnas, out.renombre = list(final.columns), dict(final.renombre)
    return out
