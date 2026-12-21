"""Servidor local del cruce de afiliados. Todo se procesa en la memoria de este proceso."""
from __future__ import annotations
import datetime as dt
import io
import os
import re
import secrets
import zipfile
from difflib import get_close_matches
from functools import wraps
from urllib.parse import quote

import pandas as pd
from flask import (Flask, Request, Response, abort, g, redirect, render_template, request, url_for)

from cruce import config as C
from cruce import proceso as P
from cruce.exportar import a_archivo, a_bytes, escribir_csv, escribir_xlsx
from cruce import municipios as M
from cruce import sqlserver as S
from cruce.acceso import Acceso, usuario_del_equipo, usuario_remoto
from cruce.lectura import cargar_archivo, clave_columna, columnas_faltantes, leer_tabla, nombres_efectivos, renombrar
from cruce.motor import Tabla, t as _txt
from cruce import sesion as sesion_mod
from cruce.sesion import Almacen, Sesion


class PeticionEnMemoria(Request):
    """Los archivos subidos se mantienen en memoria: nunca se crean archivos temporales en disco."""
    max_form_memory_size = 50 * 1024 * 1024
    max_form_parts = 50_000

    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return io.BytesIO()


app = Flask(__name__)
app.request_class = PeticionEnMemoria
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("CRUCE_MAX_SUBIDA_GB", "4")) * 1024 ** 3   # por envío (en la app de escritorio los archivos se abren desde el disco, sin subirlos)
almacen = Almacen()
USUARIO, CLAVE = os.environ.get("CRUCE_USUARIO", "cruce"), os.environ.get("CRUCE_CLAVE", "")
ACCESO = Acceso.desde_entorno()
# Si la aplicación solo escucha en este equipo, quien la usa es quien la abrió: se muestra el usuario del equipo.
USUARIO_LOCAL = usuario_del_equipo() if os.environ.get("CRUCE_HOST", "127.0.0.1") == "127.0.0.1" else None

# Aplicación de escritorio (escritorio.py): diálogos nativos para abrir y guardar archivos, y la llave que solo conoce
# la ventana de la aplicación. En el navegador quedan en None.
ESCRITORIO = {"abrir": None, "guardar": None, "llave": None}
FILAS_EXCEL_RAPIDO = 200_000      # por encima, se sugiere CSV (Excel escribe unas 6.000 filas por segundo)

PASOS = [(1, "Cargar archivos"), (2, "Cruce con BDUA"), (3, "IPS por municipio"), (4, "Documentos y contactos"), (5, "Resumen y descargas")]


# ------------------------------------------------------------------ sesión, acceso y cabeceras
@app.get("/entrar")
def entrar():
    """La ventana de escritorio entra con una llave de un solo uso; así otro programa o usuario del mismo equipo no
    puede abrir la aplicación aunque descubra el puerto."""
    llave = ESCRITORIO["llave"]
    if not llave or not secrets.compare_digest(request.args.get("llave", ""), llave):
        abort(403)
    resp = redirect(url_for("paso", n=1))
    resp.set_cookie("llave", llave, httponly=True, samesite="Strict")
    return resp


@app.before_request
def antes():
    if ESCRITORIO["llave"] and request.endpoint not in ("entrar", "static"):
        if not secrets.compare_digest(request.cookies.get("llave", ""), ESCRITORIO["llave"]):
            return Response("Abra la aplicación desde su acceso directo.", 403)
    if request.endpoint in ("entrar", "static"):
        return None
    usuario = USUARIO_LOCAL
    if ACCESO.windows:   # el servidor web de la empresa autentica con Windows y nos dice quién es
        usuario = usuario_remoto(ACCESO, request.remote_addr, request.headers, request.environ)
        if not usuario:
            return Response("Acceso restringido: no se recibió el usuario de Windows. Abra la aplicación por la dirección de la empresa.", 401)
        if not ACCESO.permite(usuario):
            return Response("Su usuario no tiene permiso para usar esta aplicación. Pida acceso al área de TI.", 403)
    elif CLAVE:  # acceso opcional con usuario y clave (recomendado si el servidor se abre a la red de la empresa)
        a = request.authorization
        if not a or a.username != USUARIO or not secrets.compare_digest(a.password or "", CLAVE):
            return Response("Acceso restringido", 401, {"WWW-Authenticate": 'Basic realm="Cruce de afiliados"'})
        usuario = USUARIO
    g.sid, g.s = almacen.obtener(request.cookies.get("sid"))
    if ACCESO.windows and g.s.usuario and g.s.usuario != usuario:     # una sesión nunca la comparten dos personas
        almacen.borrar(g.sid)
        g.sid, g.s = almacen.obtener(None)
    g.s.usuario = usuario or ""
    g.usuario = usuario
    g.s.candado.acquire(); g.candado = g.s.candado      # la base DuckDB de la sesión atiende una petición a la vez


@app.teardown_request
def soltar(_exc=None):
    c = g.pop("candado", None)
    if c is not None:
        c.release()


@app.after_request
def despues(resp):
    if hasattr(g, "sid"):
        # En el navegador la cookie dura lo mismo que los datos (72 h sin uso); en escritorio, lo que dure la ventana.
        duracion = sesion_mod.INACTIVIDAD_SEGUNDOS or None
        resp.set_cookie("sid", g.sid, max_age=duracion, httponly=True, samesite="Strict", secure=request.is_secure)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; style-src-attr 'unsafe-inline'; "
                                               "img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def fmt(n) -> str:
    return f"{int(n):,}".replace(",", ".")

def pct(a, b) -> str:
    return (f"{100 * a / b:.1f}".replace(".", ",") + "%") if b else "0%"

def mascara(v: str, activa: bool) -> str:
    v = str(v)
    return v if (not activa or len(v) < 5) else v[:2] + "•" * (len(v) - 4) + v[-2:]

def vista(df, columnas: list[tuple[str, str]], limite: int = 100) -> dict:
    """Primeras filas de una tabla listas para mostrar (con los documentos ocultos si corresponde).
    Con una Tabla de DuckDB solo se traen a Python las filas que se muestran."""
    if df is None or not len(df):
        return {"vacia": True}
    ocultar = g.s.ocultar_docs
    cab = [c for c, _ in columnas]
    claves = [k for _, k in columnas]
    primeras = df.head(limite, claves) if isinstance(df, Tabla) else df[claves].head(limite)
    filas = [[mascara(v, ocultar) if k == "NUMERO_IDENTIFICACION" else v for k, v in zip(claves, fila)]
             for fila in primeras.itertuples(index=False, name=None)]
    return {"vacia": False, "cab": cab, "filas": filas, "total": len(df), "limite": limite}

app.jinja_env.globals.update(fmt=fmt, pct=pct, vista=vista, PASOS=PASOS)


@app.context_processor
def contexto():
    s = getattr(g, "s", None)
    return {"s": s, "mensaje": _pop_mensaje(), "usuario": getattr(g, "usuario", None), "escritorio": bool(ESCRITORIO["abrir"]),
            "grande": bool(s is not None and s.r4 is not None and s.r4.final_n > FILAS_EXCEL_RAPIDO)}

def _pop_mensaje():
    if not hasattr(g, "s"):
        return None
    m = getattr(g.s, "_mensaje", None)
    g.s._mensaje = None
    return m

def avisar(tipo: str, texto: str) -> None:
    g.s._mensaje = (tipo, texto)


def _volver(defecto: str) -> str:
    """Vuelve a la página de donde vino la persona, pero solo si es de esta misma aplicación (si no, cualquiera
    podría usar la aplicación para redirigir a un sitio externo)."""
    from urllib.parse import urlsplit
    ref = request.referrer or ""
    partes = urlsplit(ref)
    if ref and partes.netloc == request.host and partes.path.startswith("/"):
        return partes.path + (f"?{partes.query}" if partes.query else "") + (f"#{partes.fragment}" if partes.fragment else "")
    return defecto


def requiere_paso(n: int):
    def deco(f):
        @wraps(f)
        def interno(*a, **k):
            if g.s.paso_max < n:
                return redirect(url_for("paso", n=g.s.paso_max))
            return f(*a, **k)
        return interno
    return deco


# ------------------------------------------------------------------ navegación
@app.get("/")
def inicio():
    return redirect(url_for("paso", n=1))

@app.get("/paso/<int:n>")
def paso(n: int):
    if n < 1 or n > 5:
        abort(404)
    s: Sesion = g.s
    if n > s.paso_max:
        return redirect(url_for("paso", n=s.paso_max))
    ctx = dict(n=n)
    if n == 1:
        if s.sql and ("base" not in s.sql or "tablas" not in s.sql):
            s.sql = {}
            avisar("ok", "La configuración de SQL cambió. Vuelva a buscar las tablas en una sola base de datos.")
        ctx.update(nac_falt=columnas_faltantes(s.nac_headers, C.REQ_NAC) if s.nac is not None else [],
                   nac_opc=columnas_faltantes(s.nac_headers, C.OPT_NAC) if s.nac is not None else [],
                   bdua_falt={k: columnas_faltantes(h, C.REQ_BDUA) for k, h in s.bdua_headers.items()},
                   req_nac=C.REQ_NAC,
                   sug_nac={f: _opciones(s.nac_orig, s.nac_headers, f) for f in columnas_faltantes(s.nac_headers, C.REQ_NAC)},
                   sug_bdua={k: {f: _opciones(s.bdua_orig[k], h, f) for f in columnas_faltantes(h, C.REQ_BDUA)} for k, h in s.bdua_headers.items()},
                   estados=_estados(s), listo=_listo(s), sql_ok=S.disponible(), sql_def=S.desde_entorno())
    elif n == 2:
        r = s.r2
        ctx.update(llaves=C.LLAVES, llave_falta=P.columnas_llave_faltantes(s.nac, s.bdua, "afl_id"))
        if r is not None:
            ctx.update(
                tabla_no_cruzan=vista(r.no_cruzan, [("Tipo", "TIPO_IDENTIFICACION"), ("Número", "NUMERO_IDENTIFICACION"), ("Estado", "ESTADO"),
                                                    ("Régimen", "REGIMEN"), ("Depto.", "DEPARTAMENTO_PORTABILIDAD"), ("Municipio", "CIUDAD_PORTABILIDAD"), ("IPS", "IPS_ASIGNADA")]),
                tabla_nv=vista(r.nv_filas, [("Tipo", "TIPO_IDENTIFICACION"), ("Número", "NUMERO_IDENTIFICACION"), ("Estado nacional", "ESTADO_NACIONAL"),
                                            ("Depto.", "DEPARTAMENTO"), ("Municipio", "CIUDAD"), ("Tabla BDUA", "TABLA_BDUA"), ("Estado BDUA", "ESTADO_BDUA")], 50))
    elif n == 3:
        r = s.r3
        if r is not None:
            ctx.update(tabla_corregir=vista(r.por_corregir, [("Tipo", "TIPO_IDENTIFICACION"), ("Número", "NUMERO_IDENTIFICACION"), ("Régimen", "REGIMEN"),
                                                              ("Depto.", "DEPARTAMENTO_PORTABILIDAD"), ("Municipio", "CIUDAD_PORTABILIDAD"), ("Nombre", "MUNICIPIO"),
                                                              ("IPS actual", "IPS_ACTUAL"), ("IPS propuesta", "IPS_PROPUESTA")]),
                       sin_regla=r.sin_regla.to_dict("records"))
    elif n == 4:
        r = s.r4
        if not s.fecha_ref:
            s.fecha_ref = dt.date.today().isoformat()
        if r is not None:
            ctx.update(por_tipo=r.docs.contar_por("split_part(MOTIVO, ' con ', 1)") if len(r.docs) else [],
                       tabla_docs=vista(r.docs, [("Tipo", "TIPO_IDENTIFICACION"), ("Número", "NUMERO_IDENTIFICACION"), ("Nacimiento", "FECHA_NACIMIENTO"),
                                                 ("Motivo", "MOTIVO"), ("Fuera de base final", "EXCLUIDO_DE_BASE_FINAL")]),
                       tabla_sin=vista(r.sin_contacto, [("Tipo", "TIPO_IDENTIFICACION"), ("Número", "NUMERO_IDENTIFICACION"), ("Motivo", "MOTIVO"),
                                                        ("Depto.", "DEPARTAMENTO_PORTABILIDAD"), ("Municipio", "CIUDAD_PORTABILIDAD")], 50))
    elif n == 5:
        r4 = s.r4
        top = r4.final.contar_por(f"CASE WHEN {_txt('IPS_ASIGNADA')} = '' THEN '(vacía)' ELSE {_txt('IPS_ASIGNADA')} END")[:10]
        ctx.update(top=top, tope=top[0][1] if top else 1, descargas=_descargas(s),
                   municipios=(mun := _municipios(s)), n_archivos=sum(len(m['archivos']) for m in mun))
    return render_template(f"paso{n}.html", **ctx)


def _estados(s: Sesion) -> list[tuple[str, int, bool]]:
    if s.nac is None or "ESTADO" not in s.nac.columns:
        return []
    cuentas = s.nac.contar_por(f"CASE WHEN upper({_txt('ESTADO')}) = '' THEN '(VACÍO)' ELSE upper({_txt('ESTADO')}) END")
    marcados = set(s.estados) if s.estados is not None else set(C.ESTADOS_VIGENTES_CONOCIDOS)
    return [(k, int(v), k in marcados) for k, v in cuentas]

def _listo(s: Sesion) -> bool:
    return (s.nac is not None and not columnas_faltantes(s.nac_headers, C.REQ_NAC) and bool(s.bdua)
            and all(not columnas_faltantes(h, C.REQ_BDUA) for h in s.bdua_headers.values()))


# ------------------------------------------------------------------ paso 1
def _poner_nacional(s: Sesion, nombre: str, contenido: bytes | None = None, ruta: str | None = None) -> None:
    s.invalidar_desde(2)
    tabla, orig = cargar_archivo(s.con, nombre, contenido, ruta, s.alias)
    s.liberar_tabla(s.nac)
    s.nac, s.nac_orig, s.nac_nombre, s.estados = tabla, orig, nombre, None
    s.nac_headers = nombres_efectivos(s.nac_orig, s.alias)


def _poner_bdua(s: Sesion, nombre_archivo: str, contenido: bytes | None = None, ruta: str | None = None) -> None:
    s.invalidar_desde(2)
    nombre = os.path.splitext(nombre_archivo)[0]
    tabla, orig = cargar_archivo(s.con, nombre_archivo, contenido, ruta, s.alias)
    s.liberar_tabla(s.bdua.get(nombre))
    s.bdua[nombre], s.bdua_orig[nombre] = tabla, orig
    s.bdua_headers[nombre] = nombres_efectivos(orig, s.alias)


@app.post("/paso/1/subir")
def subir():
    s: Sesion = g.s
    try:
        f = request.files.get("nacional")
        if f and f.filename:
            _poner_nacional(s, f.filename, f.read())
        for f in request.files.getlist("bdua"):
            if f and f.filename:
                _poner_bdua(s, f.filename, f.read())
    except Exception as e:  # archivo dañado, formato no válido, etc.
        avisar("err", f"No se pudo leer el archivo: {e}")
    return redirect(url_for("paso", n=1))


@app.post("/paso/1/abrir")
def abrir_del_equipo():
    """Aplicación de escritorio: abre los archivos directamente desde el disco (sin subirlos), con el diálogo del sistema.
    Así un CSV de varios GB se lee en segundos y no se copia a la memoria antes de leerlo."""
    s: Sesion = g.s; que = request.form.get("que", "")
    if not ESCRITORIO["abrir"]:
        abort(404)
    try:
        rutas = ESCRITORIO["abrir"](varios=(que == "bdua")) or []
        for ruta in rutas:
            if que == "nac":
                _poner_nacional(s, os.path.basename(ruta), ruta=ruta)
            else:
                _poner_bdua(s, os.path.basename(ruta), ruta=ruta)
        if rutas:
            avisar("ok", f"Se cargaron {len(rutas)} archivo(s) desde el equipo.")
    except Exception as e:
        avisar("err", f"No se pudo leer el archivo: {e}")
    return redirect(url_for("paso", n=1))

# ------------------------------------------------------------------ paso 1: lectura directa desde SQL Server (HU-12)
def _conexion_de(f, previa: dict | None = None) -> S.Conexion:
    """Conexión armada con lo que se escribió. La clave solo vive en esta petición: no se guarda en la sesión."""
    base = S.desde_entorno()
    p = previa or {}
    return S.Conexion(servidor=(p.get("servidor") or f.get("servidor", "")).strip(), base=(p.get("base") or f.get("base", base.base)).strip(), driver=base.driver,
                      usuario=(p["usuario"] if "usuario" in p else f.get("usuario", "")).strip(), clave=f.get("clave", "") or base.clave,
                      confiar_certificado=bool(p["confiar"]) if "confiar" in p else ("confiar" in f))


@app.post("/paso/1/sql")
def sql_accion():
    s: Sesion = g.s; f = request.form; accion = f.get("accion", "")
    if accion == "restablecer":
        s.sql = {}; return redirect(url_for("paso", n=1) + "#sql")
    c = None
    try:
        if accion == "buscar":
            c = _conexion_de(f)
            conn = S.abrir(c)
            try:
                tablas = S.listar_tablas(conn, c.base)
            finally:
                conn.close()
            if not tablas:
                raise S.ErrorSQL(f"No se encontraron tablas en {c.base}. Revise la base de datos y sus permisos de lectura.")
            s.sql = dict(servidor=c.servidor, base=c.base, usuario=c.usuario, confiar=c.confiar_certificado, tablas=tablas)
            avisar("ok", f"Se encontraron {len(tablas)} tablas. Seleccione la tabla nacional (SALUS) y la tabla BDUA del mes.")
        elif accion == "leer":
            if not s.sql:
                raise S.ErrorSQL("Primero busque las tablas.")
            tn, tb = f.get("tabla_nac", ""), f.getlist("tabla_bdua")
            if tn not in s.sql["tablas"] or len(tb) != 1 or any(t not in s.sql["tablas"] for t in tb):
                raise S.ErrorSQL("Elija la tabla de la base nacional (SALUS) y una tabla BDUA de las listadas.")
            if tn == tb[0]:
                raise S.ErrorSQL("Seleccione dos tablas diferentes: nacional (SALUS) y BDUA.")
            c = _conexion_de(f, s.sql)
            conn = S.abrir(c)
            s.invalidar_desde(2)
            try:
                nac, orig = S.cargar_tabla_sql(conn, S.referencia(c.base, tn), s.con, s.alias)
                bdua = {t.partition(".")[2]: S.cargar_tabla_sql(conn, S.referencia(c.base, t), s.con, s.alias,
                                                                       necesarias=(C.REQ_BDUA, [C.COLUMNA_AFL])) for t in tb}
            finally:
                conn.close()
            s.liberar_tabla(s.nac)
            for viejo in s.bdua.values():
                s.liberar_tabla(viejo)
            s.nac, s.nac_orig, s.nac_nombre, s.estados = nac, orig, f"{tn.partition('.')[2]} (SQL Server)", None
            s.nac_headers = nombres_efectivos(orig, s.alias)
            s.bdua, s.bdua_orig, s.bdua_headers = {}, {}, {}
            for nombre, (t, o) in bdua.items():
                s.bdua[nombre], s.bdua_orig[nombre] = t, o
                s.bdua_headers[nombre] = nombres_efectivos(o, s.alias)
            s.invalidar_desde(2)
            avisar("ok", f"Se leyeron {fmt(len(nac))} filas de la base nacional y {len(bdua)} tabla(s) BDUA desde SQL Server. Nada se guardó en disco.")
    except S.ErrorSQL as e:
        avisar("err", S._sin_clave(str(e), c) if c else str(e))
    except Exception as e:   # cualquier otro fallo al leer: se explica sin mostrar la clave
        avisar("err", "No se pudo leer desde SQL Server: " + (S._sin_clave(str(e), c) if c else str(e))[:300])
    return redirect(url_for("paso", n=1) + "#sql")


@app.post("/paso/1/quitar")
def quitar():
    s: Sesion = g.s; que = request.form.get("que", "")
    s.invalidar_desde(2)
    if que == "nac":
        s.liberar_tabla(s.nac)
        s.nac, s.nac_nombre, s.nac_orig, s.nac_headers, s.estados = None, "", [], [], None
    elif que.startswith("bdua:"):
        s.liberar_tabla(s.bdua.pop(que[5:], None)); s.bdua_headers.pop(que[5:], None); s.bdua_orig.pop(que[5:], None)
    return redirect(url_for("paso", n=1))

@app.post("/paso/1/continuar")
def continuar_1():
    s: Sesion = g.s
    estados = request.form.getlist("estado"); deps = request.form.get("deps", "").strip()
    if not _listo(s):
        avisar("err", "Faltan archivos o columnas requeridas."); return redirect(url_for("paso", n=1))
    if not estados:
        avisar("err", "Marque al menos un estado vigente."); return redirect(url_for("paso", n=1))
    if estados != s.estados or deps != s.deps:
        s.invalidar_desde(2)
    s.estados, s.deps = estados, deps
    s.paso_max = max(s.paso_max, 2)
    return redirect(url_for("paso", n=2))


# ------------------------------------------------------------------ paso 1: nombres de columnas (alias)
def _opciones(originales: list[str], efectivos: list[str], falta: str) -> list[str]:
    """Columnas del archivo que la aplicación no reconoce, con las más parecidas a la que falta primero."""
    conocidas = set(C.REQ_NAC) | set(C.OPT_NAC) | set(C.REQ_BDUA) | {C.COLUMNA_AFL}
    libres = sorted({o for o, e in zip(originales, efectivos) if o == e and e.upper() not in conocidas and o})
    cercanas = get_close_matches(falta.upper(), [o.upper() for o in libres], n=3, cutoff=0.4)
    primeras = [o for c in cercanas for o in libres if o.upper() == c]
    return primeras + [o for o in libres if o not in primeras]


def _alias_desde_form() -> list[dict]:
    vistos, res = set(), []
    for o, d in zip(request.form.getlist("al_origen"), request.form.getlist("al_destino")):
        o, d = o.strip(), clave_columna(d) if d.strip() else ""
        if o and d and clave_columna(o) not in vistos:
            vistos.add(clave_columna(o)); res.append(dict(origen=o, destino=d))
    return res


def _reaplicar_alias(s: Sesion) -> None:
    """Cambia los nombres de columna de lo ya cargado sin volver a leer los archivos."""
    if s.nac is not None:
        s.nac_headers = renombrar(s.nac, s.nac_orig, s.alias)
    for k, t in s.bdua.items():
        s.bdua_headers[k] = renombrar(t, s.bdua_orig[k], s.alias)
    s.invalidar_desde(2)


@app.post("/paso/1/alias")
def alias_columnas():
    s: Sesion = g.s; accion = request.form.get("accion", "guardar")
    antes_ = list(s.alias)
    if accion == "asignar":      # «Falta X: la columna de mi archivo es Y»
        falta, col = clave_columna(request.form.get("falta", "")), request.form.get("columna", "").strip()
        if falta and col:
            s.alias = [a for a in s.alias if clave_columna(a["origen"]) != clave_columna(col)] + [dict(origen=col, destino=falta)]
    else:
        nuevas = _alias_desde_form() if "al_origen" in request.form else list(s.alias)
        if accion == "agregar":
            nuevas.append(dict(origen="", destino=""))
        elif accion.startswith("quitar:"):
            i = int(accion[7:]) if accion[7:].isdigit() else -1
            if 0 <= i < len(nuevas): nuevas.pop(i)
        elif accion == "restablecer":
            nuevas = C.alias_columnas_por_defecto()
        elif accion == "importar":
            try:
                f = request.files.get("csv_alias")
                t, _ = leer_tabla(f.filename, f.read())
                if not {"NOMBRE_EN_EL_ARCHIVO", "NOMBRE_EN_LA_APLICACION"} <= set(t.columns):
                    raise ValueError("faltan las columnas NOMBRE_EN_EL_ARCHIVO y NOMBRE_EN_LA_APLICACION")
                nuevas = [dict(origen=a.strip(), destino=clave_columna(b)) for a, b in
                          zip(t["NOMBRE_EN_EL_ARCHIVO"], t["NOMBRE_EN_LA_APLICACION"]) if a.strip() and b.strip()]
            except Exception as e:
                avisar("err", f"No se pudieron cargar los nombres de columnas: {e}"); return redirect(url_for("paso", n=1) + "#alias")
        # la fila vacía recién agregada se conserva en pantalla pero no cuenta como alias
        s.alias = nuevas
    if [a for a in s.alias if a["origen"] and a["destino"]] != [a for a in antes_ if a["origen"] and a["destino"]]:
        _reaplicar_alias(s)
    return redirect(url_for("paso", n=1) + "#alias")


@app.get("/alias_columnas.csv")
def alias_csv():
    df = pd.DataFrame([{"NOMBRE_EN_EL_ARCHIVO": a["origen"], "NOMBRE_EN_LA_APLICACION": a["destino"], "NOTA": ""} for a in g.s.alias])
    datos, mime = a_bytes(df, "csv")
    return Response(datos, mimetype=mime, headers={"Content-Disposition": "attachment; filename=nombres_de_columnas.csv"})


# ------------------------------------------------------------------ paso 2
@app.post("/paso/2/ejecutar")
@requiere_paso(2)
def ejecutar_2():
    s: Sesion = g.s
    marcadas = [k for k in request.form.getlist("llave") if k in C.LLAVES]
    llaves = [k for k in C.LLAVES if k in marcadas]            # siempre en el mismo orden
    if not llaves:
        avisar("err", "Marque al menos una forma de cruzar.")
        return redirect(url_for("paso", n=2))
    s.llaves = llaves
    falta = P.columnas_llave_faltantes(s.nac, s.bdua, llaves)
    if falta:   # se avisa antes de cruzar y se explica qué hacer
        s.invalidar_desde(3)
        avisar("err", f"La llave {C.COLUMNA_AFL} no está en: {', '.join(falta)}. Si la columna existe con otro nombre, "
                      "indíquelo en «Nombres de columnas» del paso 1; si no, desmarque esa opción.")
        return redirect(url_for("paso", n=2))
    deps = {x for x in re.split(r"[,\s;]+", s.deps) if x}
    s.invalidar_desde(3)
    s.r2 = P.cruzar(s.nac, s.bdua, {e.upper() for e in s.estados}, deps, llaves=llaves)
    s.paso_max = max(s.paso_max, 3)
    return redirect(url_for("paso", n=2))


# ------------------------------------------------------------------ paso 3 (reglas de IPS editables)
def _reglas_desde_form() -> list[dict]:
    f = request.form
    dep, city, reg, ips, alt, nom = (f.getlist(k) for k in ("r_dep", "r_city", "r_reg", "r_ips", "r_alt", "r_nombre"))
    return [dict(dep=a.strip(), city=b.strip(), reg=(c.strip().upper() or "*"), ips=d.strip(), alt=e.strip(), nombre=h.strip())
            for a, b, c, d, e, h in zip(dep, city, reg, ips, alt, nom)]

@app.post("/paso/3/accion")
@requiere_paso(3)
def accion_3():
    s: Sesion = g.s; accion = request.form.get("accion", "guardar")
    if "r_dep" in request.form or "r_ips" in request.form:
        nuevas = _reglas_desde_form()
        if nuevas != s.reglas_ips:
            s.reglas_ips = nuevas; s.invalidar_desde(3)
    s.aplicar_ips = request.form.get("aplicar") == "1"
    if accion == "agregar":
        s.reglas_ips.append(dict(dep="05", city="", reg="*", ips="", alt="", nombre="")); s.invalidar_desde(3)
    elif accion.startswith("quitar:"):
        i = int(accion[7:])
        if 0 <= i < len(s.reglas_ips): s.reglas_ips.pop(i); s.invalidar_desde(3)
    elif accion == "restablecer":
        s.reglas_ips = C.reglas_ips_por_defecto(); s.invalidar_desde(3)
    elif accion.startswith("crear:") and s.r3 is not None:
        fila = s.r3.sin_regla.iloc[int(accion[6:])]
        ips = "" if fila["IPS_MAS_FRECUENTE"] == "(vacía)" else fila["IPS_MAS_FRECUENTE"]
        s.reglas_ips.append(dict(dep=fila["DEPARTAMENTO"], city=fila["MUNICIPIO"], reg="*", ips=ips, alt="", nombre="")); s.invalidar_desde(3)
        return redirect(url_for("paso", n=3) + "#reglas")
    elif accion == "importar":
        f = request.files.get("csv_reglas")
        try:
            t, _ = leer_tabla(f.filename, f.read())
            g_ = lambda r, *ks: next((str(r[k]).strip() for k in ks if k in r), "")
            nuevas = [dict(dep=g_(r, "DEPARTAMENTO", "DEP").zfill(2), city=g_(r, "MUNICIPIO", "CIUDAD").zfill(3),
                           reg=(g_(r, "REGIMEN", "REG").upper() or "*"), ips=g_(r, "IPS_POR_DEFECTO", "IPS"),
                           alt=g_(r, "OTRAS_IPS_PERMITIDAS", "ALT"), nombre=g_(r, "NOMBRE")) for r in t.to_dict("records")]
            nuevas = [r for r in nuevas if r["city"].strip("0") and r["ips"]]
            if not nuevas: raise ValueError("el CSV no tiene reglas con municipio e IPS")
            s.reglas_ips = nuevas; s.invalidar_desde(3)
        except Exception as e:
            avisar("err", f"No se pudieron cargar las reglas: {e}")
    elif accion == "ejecutar":
        s.invalidar_desde(4)
        s.r3 = P.revisar_ips(s.r2.base, s.reglas_ips, s.aplicar_ips)
        s.paso_max = max(s.paso_max, 4)
    return redirect(url_for("paso", n=3) + ("#resultados" if accion == "ejecutar" else "#reglas"))

@app.get("/reglas_ips.csv")
def reglas_csv():
    df = pd.DataFrame([{"DEPARTAMENTO": r["dep"], "MUNICIPIO": r["city"], "REGIMEN": r["reg"], "IPS_POR_DEFECTO": r["ips"],
                        "OTRAS_IPS_PERMITIDAS": r["alt"], "NOMBRE": r["nombre"]} for r in g.s.reglas_ips])
    datos, mime = a_bytes(df, "csv")
    return Response(datos, mimetype=mime, headers={"Content-Disposition": "attachment; filename=reglas_IPS.csv"})


# ------------------------------------------------------------------ paso 4
@app.post("/paso/4/accion")
@requiere_paso(4)
def accion_4():
    s: Sesion = g.s; accion = request.form.get("accion", "guardar")
    f = request.form
    nuevas = [dict(tipo=a.strip().upper(), min=b.strip(), max=c.strip(), dias=d.strip())
              for a, b, c, d in zip(f.getlist("d_tipo"), f.getlist("d_min"), f.getlist("d_max"), f.getlist("d_dias"))]
    if nuevas != s.reglas_doc:
        s.reglas_doc = nuevas; s.invalidar_desde(4)
    if f.get("fecha_ref", "") != s.fecha_ref or (f.get("excluir_cn") == "1") != s.excluir_cn:
        s.invalidar_desde(4)
    s.fecha_ref = f.get("fecha_ref", s.fecha_ref); s.excluir_cn = f.get("excluir_cn") == "1"
    if accion == "agregar":
        s.reglas_doc.append(dict(tipo="", min="", max="", dias="")); s.invalidar_desde(4)
    elif accion.startswith("quitar:"):
        i = int(accion[7:])
        if 0 <= i < len(s.reglas_doc): s.reglas_doc.pop(i); s.invalidar_desde(4)
    elif accion == "ejecutar":
        try:
            ref = pd.Timestamp(s.fecha_ref)
            if pd.isna(ref): raise ValueError
        except Exception:
            avisar("err", "Elija la fecha de referencia."); return redirect(url_for("paso", n=4))
        s.invalidar_desde(5)
        s.r4 = P.revisar_documentos_y_contactos(s.r3.base, s.reglas_doc, ref, s.excluir_cn, s.nac_headers)
        s.paso_max = max(s.paso_max, 5)
    return redirect(url_for("paso", n=4) + ("#resultados" if accion == "ejecutar" else ""))


# ------------------------------------------------------------------ paso 5: descargas
def _resumen(s: Sesion) -> pd.DataFrame:
    a, b, c = s.r2, s.r3, s.r4
    filas = [("Filas recibidas del nivel nacional", a.total), ("Con estado vigente", a.vigentes), ("Con otro estado", a.no_vigentes),
             ("Vigentes fuera de los departamentos", a.fuera), ("Repetidos descartados", a.duplicados), ("Afiliados en la base depurada", a.base_n),
             ("Vigentes que cruzan con BDUA", a.cruzan), ("Vigentes que no cruzan con BDUA", len(a.no_cruzan)), ("IPS por corregir", len(b.por_corregir)),
             ("Afiliados en municipios sin regla", b.sin_regla_total), ("Documentos por revisar", len(c.docs)), ("Sin ningún contacto válido", c.cat["ninguno"])]
    return pd.DataFrame(filas, columns=["INDICADOR", "VALOR"])

def _base_final(s: Sesion):
    return _con_nombre(s.r4.final, s)

def _descargas(s: Sesion) -> dict:
    return {
        "base_final_depurada": ("Base final depurada", lambda: _base_final(s), s.r4.final_n),
        "vigentes_que_no_cruzan_con_BDUA": ("Vigentes que no cruzan con BDUA", lambda: s.r2.no_cruzan, len(s.r2.no_cruzan)),
        "no_vigentes_encontrados_en_BDUA": ("No vigentes encontrados en BDUA", lambda: s.r2.nv_filas, len(s.r2.nv_filas)),
        "IPS_por_corregir": ("IPS por corregir", lambda: s.r3.por_corregir, len(s.r3.por_corregir)),
        "municipios_sin_regla_de_IPS": ("Municipios sin regla de IPS", lambda: s.r3.sin_regla, len(s.r3.sin_regla)),
        "documentos_por_revisar": ("Documentos por revisar", lambda: s.r4.docs, len(s.r4.docs)),
        "contactos_para_envio": ("Contactos para envío masivo", lambda: s.r4.contactables, len(s.r4.contactables)),
        "sin_contacto_valido": ("Afiliados sin contacto válido", lambda: s.r4.sin_contacto, len(s.r4.sin_contacto)),
        "resumen_del_ciclo": ("Resumen del ciclo", lambda: _resumen(s), 12),
    }

@app.get("/descargar")
@requiere_paso(5)
def descargar():
    s: Sesion = g.s; clave = request.args.get("clave", ""); formato = "csv" if request.args.get("formato") == "csv" else "xlsx"
    d = _descargas(s)
    if clave not in d:
        abort(404)
    return _entregar(d[clave][1](), formato, f"{clave}_{dt.date.today().isoformat()}.{formato}")


# ------------------------------------------------------------------ paso 5: archivos por municipio e IPS (HU-28, HU-29)
def _municipios(s: Sesion) -> list[dict]:
    """Carpetas (municipio o «VARIOS MUNICIPIOS») con sus archivos, listos para mostrar.
    Los municipios con prestadores definidos salen por prestador; los demás, por régimen e IPS."""
    por_carpeta: dict[str, dict] = {}
    g_ = M.agrupar(s.r4.final, s.reglas_ips, s.prestadores)
    for r in g_.itertuples():
        c = por_carpeta.setdefault(r.NOMBRE_MUNICIPIO, dict(nombre=r.NOMBRE_MUNICIPIO, afiliados=0, archivos=[]))
        c["afiliados"] += int(r.AFILIADOS)
        c["archivos"].append(dict(nombre=r.ARCHIVO, afiliados=int(r.AFILIADOS), ruta="descargar_municipio",
                                  params=dict(reg=r.REGIMEN, dep=r.DEPARTAMENTO, mun=r.MUNICIPIO, ips=r.IPS)))
    for r in M.prestadores(s.r4.final, s.prestadores, s.reglas_ips).itertuples():
        c = por_carpeta.setdefault(r.CARPETA, dict(nombre=r.CARPETA, afiliados=0, archivos=[]))
        c["afiliados"] += int(r.AFILIADOS)
        c["archivos"].append(dict(nombre=r.ARCHIVO, afiliados=int(r.AFILIADOS), ruta="descargar_prestador", params=dict(archivo=r.ARCHIVO)))
    return sorted(por_carpeta.values(), key=lambda m: m["nombre"])


def _con_nombre(df, s: Sesion):
    """Las columnas de la base salen con el nombre que traía el archivo (no en MAYÚSCULAS)."""
    orig = {h.upper(): h for h in s.nac_headers}
    if isinstance(df, Tabla):
        copia = Tabla(df.con, df.nombre, df.columns)
        copia._n = df._n
        copia.renombre = {c: orig.get(c, c) for c in df.columns}
        return copia
    return df.rename(columns=lambda c: orig.get(c, c))


def _entregar(tabla, formato: str, nombre: str) -> Response:
    """En la aplicación de escritorio se elige dónde guardar y se escribe directo en el disco (sin pasar por memoria);
    en el navegador se descarga."""
    if ESCRITORIO["guardar"]:
        ruta = ESCRITORIO["guardar"](nombre)
        if ruta:
            a_archivo(tabla, ruta, formato)
            avisar("ok", f"Archivo guardado: {ruta}")
        return redirect(_volver(url_for("paso", n=5)))
    datos, mime = a_bytes(tabla, formato)
    return _descarga(datos, mime, nombre)


def _descarga(datos: bytes, mime: str, nombre: str) -> Response:
    ascii_ = re.sub(r"[^\x20-\x7e]", "_", nombre).replace('"', "'")      # cabecera compatible + nombre real en UTF-8
    return Response(datos, mimetype=mime, headers={"Content-Disposition": f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre)}"})


@app.get("/descargar_municipio")
@requiere_paso(5)
def descargar_municipio():
    s: Sesion = g.s; formato = "csv" if request.args.get("formato") == "csv" else "xlsx"
    q = {k: request.args.get(k, "") for k in ("reg", "dep", "mun", "ips")}
    fila = M.agrupar(s.r4.final, s.reglas_ips, s.prestadores)
    fila = fila[(fila["REGIMEN"] == q["reg"]) & (fila["DEPARTAMENTO"] == q["dep"]) & (fila["MUNICIPIO"] == q["mun"]) & (fila["IPS"] == q["ips"])]
    if fila.empty:
        abort(404)
    df = _con_nombre(M.filas_del_archivo(s.r4.final, q["reg"], q["dep"], q["mun"], q["ips"]), s)
    try:
        return _entregar(df, formato, f"{fila.iloc[0]['ARCHIVO']}.{formato}")
    finally:
        df.borrar()


@app.get("/descargar_prestador")
@requiere_paso(5)
def descargar_prestador():
    s: Sesion = g.s; formato = "csv" if request.args.get("formato") == "csv" else "xlsx"
    archivo = request.args.get("archivo", "")
    tabla = M.prestadores(s.r4.final, s.prestadores, s.reglas_ips)
    if archivo not in set(tabla["ARCHIVO"]):
        abort(404)
    df = _con_nombre(M.filas_del_prestador(s.r4.final, s.prestadores, archivo), s)
    try:
        return _entregar(df, formato, f"{archivo}.{formato}")
    finally:
        df.borrar()


@app.get("/descargar_zip")
@requiere_paso(5)
def descargar_zip():
    """Todos los archivos por municipio en un solo ZIP (una carpeta por municipio). Se arma en memoria."""
    s: Sesion = g.s; formato = "csv" if request.args.get("formato") == "csv" else "xlsx"
    grupos = M.agrupar(s.r4.final, s.reglas_ips, s.prestadores)
    prest = M.prestadores(s.r4.final, s.prestadores, s.reglas_ips)
    if grupos.empty and prest.empty:
        abort(404)
    nombre = f"archivos_por_municipio_{dt.date.today().isoformat()}.zip"

    def escribir(destino) -> None:
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
            partes = [(f"{M.limpiar_nombre(r.NOMBRE_MUNICIPIO)}/{r.ARCHIVO}.{formato}",
                       lambda r=r: M.filas_del_archivo(s.r4.final, r.REGIMEN, r.DEPARTAMENTO, r.MUNICIPIO, r.IPS)) for r in grupos.itertuples()]
            partes += [(f"{M.limpiar_nombre(r.CARPETA)}/{r.ARCHIVO}.{formato}",
                        lambda r=r: M.filas_del_prestador(s.r4.final, s.prestadores, r.ARCHIVO)) for r in prest.itertuples()]
            for ruta_zip, filas in partes:
                tabla = filas()
                try:
                    with z.open(ruta_zip, "w", force_zip64=True) as f:      # cada archivo se escribe por lotes dentro del ZIP
                        (escribir_csv if formato == "csv" else escribir_xlsx)(_con_nombre(tabla, s), f)
                finally:
                    tabla.borrar()

    if ESCRITORIO["guardar"]:
        ruta = ESCRITORIO["guardar"](nombre)
        if ruta:
            with open(ruta, "wb") as f:
                escribir(f)
            avisar("ok", f"Archivo guardado: {ruta}")
        return redirect(_volver(url_for("paso", n=5)))
    buf = io.BytesIO()
    escribir(buf)
    return _descarga(buf.getvalue(), "application/zip", nombre)


COLUMNAS_PRESTADORES = ["ARCHIVO", "DEPARTAMENTO", "MUNICIPIO", "REGIMEN", "IPS_INCLUIDAS", "INCLUIR_SIN_IPS", "IPS_FORZADA", "ADICIONAL", "NOTA"]


@app.get("/archivos_prestadores.csv")
def prestadores_csv():
    df = pd.DataFrame([[d["archivo"], d["dep"], d["mun"], d["reg"], d["ips"], "SI" if d["sin_ips"] else "NO", d["forzada"],
                        "SI" if d["adicional"] else "NO", d["nota"]]
                       for d in g.s.prestadores], columns=COLUMNAS_PRESTADORES)
    datos, mime = a_bytes(df, "csv")
    return Response(datos, mimetype=mime, headers={"Content-Disposition": "attachment; filename=archivos_por_prestador.csv"})


@app.post("/paso/5/prestadores")
@requiere_paso(5)
def prestadores_accion():
    """Cambiar qué archivos se arman por prestador: se descarga la tabla, se edita en Excel y se vuelve a cargar."""
    s: Sesion = g.s; accion = request.form.get("accion", "")
    if accion == "restablecer":
        s.prestadores = C.prestadores_por_defecto(); avisar("ok", "Se restableció la tabla de prestadores inicial.")
    elif accion == "importar":
        try:
            f = request.files.get("csv_prestadores")
            t, _ = leer_tabla(f.filename, f.read())
            faltan = [c for c in ("ARCHIVO", "DEPARTAMENTO", "MUNICIPIO", "REGIMEN", "IPS_INCLUIDAS") if c not in t.columns]
            if faltan:
                raise ValueError("faltan las columnas " + ", ".join(faltan))
            col = lambda n: t[n].fillna("").astype(str).str.strip() if n in t.columns else pd.Series("", index=t.index)
            nuevas = [dict(archivo=a, dep=d.zfill(2), mun=m.zfill(3), reg=(r.upper() or "*"), ips=(i or "*"),
                           sin_ips=x.upper() in ("SI", "SÍ", "S", "1", "X"), forzada=fz,
                           adicional=ad.upper() in ("SI", "SÍ", "S", "1", "X"), nota=nt)
                      for a, d, m, r, i, x, fz, ad, nt in zip(col("ARCHIVO"), col("DEPARTAMENTO"), col("MUNICIPIO"), col("REGIMEN"), col("IPS_INCLUIDAS"),
                                                              col("INCLUIR_SIN_IPS"), col("IPS_FORZADA"), col("ADICIONAL"), col("NOTA")) if a and d and m]
            s.prestadores = nuevas; avisar("ok", f"Se cargaron {len(nuevas)} reglas de prestadores.")
        except Exception as e:
            avisar("err", f"No se pudo cargar la tabla de prestadores: {e}")
    return redirect(url_for("paso", n=5) + "#prestadores")


# ------------------------------------------------------------------ varios
@app.errorhandler(MemoryError)
def sin_memoria(e):
    return _aviso_sin_memoria()


try:
    import duckdb as _duckdb

    @app.errorhandler(_duckdb.OutOfMemoryException)
    def sin_memoria_duckdb(e):
        return _aviso_sin_memoria()
except ImportError:  # pragma: no cover
    pass


def _aviso_sin_memoria():
    """En vez de un error 500: se explica qué hacer (la aplicación de escritorio ya trae el apoyo en disco activado)."""
    avisar("err", "El equipo se quedó sin memoria para este paso. Cierre otros programas y vuelva a intentarlo. "
                  "Si persiste, abra la aplicación de escritorio (usa apoyo en disco) o defina CRUCE_CARPETA_TRABAJO.")
    return redirect(_volver(url_for("paso", n=1)))


@app.post("/mascara")
def alternar_mascara():
    g.s.ocultar_docs = not g.s.ocultar_docs
    return redirect(_volver(url_for("inicio")))

@app.post("/limpiar")
def limpiar():
    almacen.borrar(g.sid)
    g.sid, g.s = almacen.obtener(None)
    return redirect(url_for("paso", n=1))


if __name__ == "__main__":
    from servidor import iniciar
    iniciar(app)
