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
from flask import (Flask, Request, Response, abort, g, jsonify, redirect, render_template, request, url_for)
from werkzeug.exceptions import HTTPException

from cruce import config as C
from cruce import errores as X
from cruce import correo as E
from cruce import proceso as P
from cruce.errores import ErrorUsuario
from cruce.exportar import a_archivo, a_bytes, escribir_completo, escribir_csv, escribir_xlsx
from cruce import municipios as M
from cruce import sqlserver as S
from cruce.acceso import Acceso, usuario_del_equipo, usuario_remoto
from cruce.lectura import cargar_archivo, clave_columna, columnas_faltantes, leer_tabla, nombres_efectivos, renombrar
from cruce.motor import Tabla, t as _txt, todo_o_nada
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
ESCRITORIO = {"abrir": None, "guardar": None, "llave": None, "trabajo": None}      # trabajo: avisa a la ventana si hay datos cargados
LIMITE_SUBIDA = min(app.config["MAX_CONTENT_LENGTH"], 1024 ** 3)     # el servidor (servidor.py) no recibe más de 1 GB por envío
FILAS_EXCEL_RAPIDO = 200_000      # por encima, se sugiere CSV (Excel escribe unas 6.000 filas por segundo)

PASOS = [(1, "Cargar archivos"), (2, "Cruce con BDUA"), (3, "IPS por municipio"), (4, "Documentos y contactos"), (5, "Resumen"), (6, "Descargas y envíos")]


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
    anterior = request.cookies.get("sid")
    g.sid, g.s = almacen.obtener(anterior)
    if anterior and g.sid != anterior:        # la cookie es de una sesión que ya no existe: se explica por qué está vacío
        g.s._mensaje = ("err", "Su sesión anterior ya no está: pasó mucho tiempo sin uso o la aplicación se reinició. Los datos se borran por "
                               "seguridad. Cargue los archivos otra vez.", None)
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
        if ESCRITORIO["trabajo"]:
            ESCRITORIO["trabajo"](g.s.nac is not None or bool(g.s.bdua))      # con datos cargados, cerrar la ventana pide confirmación
        resp.set_cookie("sid", g.sid, max_age=duracion, httponly=True, samesite="Strict", secure=request.is_secure)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; style-src-attr 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
                                               "img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    # Dentro de la aplicación se envía la página de origen (así «Ver cédulas» y las descargas vuelven a donde estaba la
    # persona, ver _volver); hacia cualquier otro sitio no se envía nada.
    resp.headers["Referrer-Policy"] = "same-origin"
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


def _modo() -> str:
    """Modo claro u oscuro que eligió la persona. En el navegador lo recuerda una cookie; la ventana de escritorio no
    guarda cookies entre un uso y otro, así que ahí se lee de la carpeta de configuración del equipo."""
    modo = request.cookies.get("modo") or (E.leer_modo(_carpeta_correo()) if ESCRITORIO["abrir"] else "")
    return modo if modo in ("claro", "oscuro") else "claro"


@app.context_processor
def contexto():
    s = getattr(g, "s", None)
    return {"s": s, "mensaje": _pop_mensaje(), "usuario": getattr(g, "usuario", None), "escritorio": bool(ESCRITORIO["abrir"]),
            "modo": _modo(), "limite_subida": LIMITE_SUBIDA, "grande": bool(s is not None and s.r4 is not None and s.r4.final_n > FILAS_EXCEL_RAPIDO)}

def _pop_mensaje():
    if not hasattr(g, "s"):
        return None
    m = getattr(g.s, "_mensaje", None)
    g.s._mensaje = None
    return m

def avisar(tipo: str, texto: str, detalle: str | None = None) -> None:
    """``detalle``: lo que se copia para TI (ver avisar_error)."""
    g.s._mensaje = (tipo, texto, detalle)


def _paso_actual() -> int:
    """El paso al que pertenece la dirección pedida (las descargas y los correos son del 6)."""
    m = re.match(r"/paso/([1-6])(/|$)", request.path)
    tope = g.s.paso_max if hasattr(g, "s") else 1
    if m:
        return min(int(m.group(1)), tope)
    return min({"/alias_columnas.csv": 1, "/reglas_ips.csv": 3}.get(request.path, 6), tope)


def _anotar_error(e: BaseException, clase: str) -> dict:
    """Deja el error en el registro de TI y devuelve su ficha (con el código que ve la persona)."""
    ficha = X.ficha(e, clase, paso=_paso_actual(), accion=f"{request.method} {request.endpoint or '(dirección desconocida)'}")
    X.anotar(_carpeta_correo(), ficha)
    return ficha


def avisar_error(e: BaseException, que: str) -> None:
    """Aviso de un error en la misma pantalla: qué no se pudo hacer, por qué, cómo se soluciona y el código para TI."""
    x = X.explicar(e)
    if x.clase == "AVISO":              # algo que la persona corrige sola (p. ej. no eligió archivo): no es un error para TI
        avisar("err", f"{que}: {x.texto}")
        return
    ficha = _anotar_error(e, x.clase)
    avisar("err", f"{que}: {x.texto} (Código {ficha['CODIGO']})", X.texto_ti(ficha))


def _indice(accion: str) -> int:
    """El número de «quitar:3» o «crear:3»; -1 si no es un número."""
    n = accion.partition(":")[2]
    return int(n) if n.isdigit() else -1


def _volver(defecto: str) -> str:
    """Vuelve a la página de donde vino la persona, pero solo si es de esta misma aplicación (si no, cualquiera
    podría usar la aplicación para redirigir a un sitio externo)."""
    from urllib.parse import urlsplit
    ref = request.referrer or ""
    partes = urlsplit(ref)
    if ref and partes.netloc == request.host and partes.path.startswith("/"):
        return partes.path + (f"?{partes.query}" if partes.query else "") + (f"#{partes.fragment}" if partes.fragment else "")
    return defecto


def _avisar_paso_cerrado(n: int) -> None:
    if not getattr(g.s, "_mensaje", None):         # no se tapa un aviso más importante
        avisar("err", f"Para entrar a «{PASOS[n - 1][1]}» primero termine el paso {g.s.paso_max}, «{PASOS[g.s.paso_max - 1][1]}».")


def requiere_paso(n: int):
    def deco(f):
        @wraps(f)
        def interno(*a, **k):
            if g.s.paso_max < n:
                _avisar_paso_cerrado(n)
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
    if n < 1 or n > 6:
        abort(404)
    s: Sesion = g.s
    if n > s.paso_max:
        _avisar_paso_cerrado(n)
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
        ctx.update(top=top, tope=top[0][1] if top else 1, resumen=_resumen(s).itertuples(index=False))
    elif n == 6:
        ctx.update(descargas=_descargas(s), municipios=(mun := _municipios(s)), n_archivos=sum(len(m['archivos']) for m in mun),
                   **_contexto_correo(s, mun))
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
    """Primero se lee el archivo nuevo; solo si salió bien reemplaza al anterior y borra los resultados que dependían de él."""
    tabla, orig = cargar_archivo(s.con, nombre, contenido, ruta, s.alias)
    s.invalidar_desde(2)
    s.liberar_tabla(s.nac)
    s.nac, s.nac_orig, s.nac_nombre, s.estados = tabla, orig, nombre, None
    s.nac_headers = nombres_efectivos(s.nac_orig, s.alias)


def _poner_bdua(s: Sesion, nombre_archivo: str, contenido: bytes | None = None, ruta: str | None = None) -> None:
    nombre = os.path.splitext(nombre_archivo)[0]
    tabla, orig = cargar_archivo(s.con, nombre_archivo, contenido, ruta, s.alias)
    s.invalidar_desde(2)
    s.liberar_tabla(s.bdua.get(nombre))
    s.bdua[nombre], s.bdua_orig[nombre] = tabla, orig
    s.bdua_headers[nombre] = nombres_efectivos(orig, s.alias)


def _cargar_varios(s: Sesion, archivos: list[tuple]) -> int:
    """Carga cada archivo por su lado: si uno falla, los demás entran y el aviso dice cuál falló y por qué.
    ``archivos`` = [(función que lo pone, nombre, dict con contenido o ruta)]. Devuelve cuántos se cargaron."""
    bien, malos, detalles = 0, [], []
    for poner, nombre, origen in archivos:
        try:
            poner(s, nombre, **{k: (v() if callable(v) else v) for k, v in origen.items()})
            bien += 1
        except Exception as e:
            x = X.explicar(e)
            ficha = _anotar_error(e, x.clase)
            malos.append(f"No se pudo leer el archivo «{nombre}»: {x.texto} (Código {ficha['CODIGO']})")
            detalles.append(X.texto_ti(ficha))
    if malos:
        cierre = (f"Los otros {bien} sí se cargaron." if bien > 1 else "El otro sí se cargó." if bien else
                  "Lo que ya tenía cargado sigue igual." if s.nac is not None or s.bdua else "")
        avisar("err", " ".join(malos + [cierre]).strip(), "\n\n".join(detalles))
    return bien


@app.post("/paso/1/subir")
def subir():
    s: Sesion = g.s
    f = request.files.get("nacional")
    archivos = [(_poner_nacional, f.filename, {"contenido": f.read})] if f and f.filename else []
    archivos += [(_poner_bdua, b.filename, {"contenido": b.read}) for b in request.files.getlist("bdua") if b and b.filename]
    _cargar_varios(s, archivos)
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
    except Exception as e:
        avisar_error(e, "No se pudo abrir la ventana para elegir archivos")
        return redirect(url_for("paso", n=1))
    poner = _poner_nacional if que == "nac" else _poner_bdua
    bien = _cargar_varios(s, [(poner, os.path.basename(ruta), {"ruta": ruta}) for ruta in rutas])
    if rutas and bien == len(rutas):
        avisar("ok", f"Se cargaron {len(rutas)} archivo(s) desde el equipo.")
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
            try:
                with todo_o_nada(s.con):      # si se corta a mitad, siguen los datos y resultados que ya había
                    nac, orig = S.cargar_tabla_sql(conn, S.referencia(c.base, tn), s.con, s.alias)
                    bdua = {t.partition(".")[2]: S.cargar_tabla_sql(conn, S.referencia(c.base, t), s.con, s.alias,
                                                                           necesarias=(C.REQ_BDUA, [C.COLUMNA_AFL])) for t in tb}
            finally:
                conn.close()
            s.invalidar_desde(2)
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
    except Exception as e:
        if isinstance(e, S.ErrorSQL) and c:
            e = S.ErrorSQL(S._sin_clave(str(e), c)).with_traceback(e.__traceback__)
        avisar_error(e, "No se pudo leer desde SQL Server")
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


def _tabla_subida(campo: str) -> pd.DataFrame:
    """La tabla pequeña (reglas, libreta, nombres...) que se eligió en ese campo."""
    f = request.files.get(campo)
    if not f or not f.filename:
        raise ErrorUsuario("primero elija el archivo.")
    return leer_tabla(f.filename, f.read())[0]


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
            i = _indice(accion)
            if 0 <= i < len(nuevas): nuevas.pop(i)
        elif accion == "restablecer":
            nuevas = C.alias_columnas_por_defecto()
        elif accion == "importar":
            try:
                t = _tabla_subida("csv_alias")
                if not {"NOMBRE_EN_EL_ARCHIVO", "NOMBRE_EN_LA_APLICACION"} <= set(t.columns):
                    raise ErrorUsuario("faltan las columnas NOMBRE_EN_EL_ARCHIVO y NOMBRE_EN_LA_APLICACION. Descargue la tabla y use ese mismo formato.")
                nuevas = [dict(origen=a.strip(), destino=clave_columna(b)) for a, b in
                          zip(t["NOMBRE_EN_EL_ARCHIVO"], t["NOMBRE_EN_LA_APLICACION"]) if a.strip() and b.strip()]
            except Exception as e:
                avisar_error(e, "No se pudieron cargar los nombres de columnas"); return redirect(url_for("paso", n=1) + "#alias")
        # la fila vacía recién agregada se conserva en pantalla pero no cuenta como alias
        s.alias = nuevas
    if [a for a in s.alias if a["origen"] and a["destino"]] != [a for a in antes_ if a["origen"] and a["destino"]]:
        _reaplicar_alias(s)
    return redirect(url_for("paso", n=1) + "#alias")


@app.get("/alias_columnas.csv")
def alias_csv():
    df = pd.DataFrame([{"NOMBRE_EN_EL_ARCHIVO": a["origen"], "NOMBRE_EN_LA_APLICACION": a["destino"], "NOTA": ""} for a in g.s.alias])
    datos, mime = a_bytes(df, "csv")
    return _descarga(datos, mime, "nombres_de_columnas.csv")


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
    falta = P.columnas_llave_faltantes(s.nac, s.bdua, llaves)
    if falta:   # se avisa antes de cruzar y se explica qué hacer
        avisar("err", f"La llave {C.COLUMNA_AFL} no está en: {', '.join(falta)}. Si la columna existe con otro nombre, "
                      "indíquelo en «Nombres de columnas» del paso 1; si no, desmarque esa opción.")
        return redirect(url_for("paso", n=2))
    deps = {x for x in re.split(r"[,\s;]+", s.deps) if x}
    with todo_o_nada(s.con):       # si el cálculo falla, los resultados anteriores siguen disponibles
        nuevo = P.cruzar(s.nac, s.bdua, {e.upper() for e in s.estados}, deps, llaves=llaves)
    s.invalidar_desde(3)
    s.cambiar("r2", nuevo); s.llaves = llaves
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
        i = _indice(accion)
        if 0 <= i < len(s.reglas_ips): s.reglas_ips.pop(i); s.invalidar_desde(3)
    elif accion == "restablecer":
        s.reglas_ips = C.reglas_ips_por_defecto(); s.invalidar_desde(3)
    elif accion.startswith("crear:") and s.r3 is not None:
        i = _indice(accion)
        if not 0 <= i < len(s.r3.sin_regla):
            avisar("err", "Esa lista de municipios cambió. Búsquelo de nuevo y pulse el botón otra vez.")
            return redirect(url_for("paso", n=3) + "#resultados")
        fila = s.r3.sin_regla.iloc[i]
        ips = "" if fila["IPS_MAS_FRECUENTE"] == "(vacía)" else fila["IPS_MAS_FRECUENTE"]
        s.reglas_ips.append(dict(dep=fila["DEPARTAMENTO"], city=fila["MUNICIPIO"], reg="*", ips=ips, alt="", nombre="")); s.invalidar_desde(3)
        return redirect(url_for("paso", n=3) + "#reglas")
    elif accion == "importar":
        try:
            t = _tabla_subida("csv_reglas")
            g_ = lambda r, *ks: next((str(r[k]).strip() for k in ks if k in r), "")
            nuevas = [dict(dep=g_(r, "DEPARTAMENTO", "DEP").zfill(2), city=g_(r, "MUNICIPIO", "CIUDAD").zfill(3),
                           reg=(g_(r, "REGIMEN", "REG").upper() or "*"), ips=g_(r, "IPS_POR_DEFECTO", "IPS"),
                           alt=g_(r, "OTRAS_IPS_PERMITIDAS", "ALT"), nombre=g_(r, "NOMBRE")) for r in t.to_dict("records")]
            nuevas = [r for r in nuevas if r["city"].strip("0") and r["ips"]]
            if not nuevas: raise ErrorUsuario("el archivo no tiene reglas con municipio e IPS. Descargue las reglas y use ese mismo formato.")
            s.reglas_ips = nuevas; s.invalidar_desde(3)
        except Exception as e:
            avisar_error(e, "No se pudieron cargar las reglas")
    elif accion == "ejecutar":
        with todo_o_nada(s.con):
            nuevo = P.revisar_ips(s.r2.base, s.reglas_ips, s.aplicar_ips)
        s.invalidar_desde(4)
        s.cambiar("r3", nuevo)
        s.paso_max = max(s.paso_max, 4)
    return redirect(url_for("paso", n=3) + ("#resultados" if accion == "ejecutar" else "#reglas"))

@app.get("/reglas_ips.csv")
def reglas_csv():
    df = pd.DataFrame([{"DEPARTAMENTO": r["dep"], "MUNICIPIO": r["city"], "REGIMEN": r["reg"], "IPS_POR_DEFECTO": r["ips"],
                        "OTRAS_IPS_PERMITIDAS": r["alt"], "NOMBRE": r["nombre"]} for r in g.s.reglas_ips])
    datos, mime = a_bytes(df, "csv")
    return _descarga(datos, mime, "reglas_IPS.csv")


# ------------------------------------------------------------------ paso 4
def _reglas_doc_malas(reglas: list[dict]) -> list[str]:
    """Valores que no son un número: antes la regla se ignoraba sin avisar."""
    nombres = {"min": "edad mínima", "max": "edad máxima", "dias": "días máximos"}
    return [f"«{r[k]}» en {nombre} de {r['tipo'] or '(sin tipo)'}" for r in reglas for k, nombre in nombres.items()
            if r[k] and not re.fullmatch(r"\d{1,6}(\.\d+)?", r[k])]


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
        i = _indice(accion)
        if 0 <= i < len(s.reglas_doc): s.reglas_doc.pop(i); s.invalidar_desde(4)
    elif malas := _reglas_doc_malas(s.reglas_doc):
        avisar("err", f"Revise las reglas de edad: {'; '.join(malas)}. Escriba solo números o deje el campo vacío.")
        return redirect(url_for("paso", n=4) + "#edades")
    elif accion == "ejecutar":
        try:
            ref = pd.Timestamp(s.fecha_ref)
            if pd.isna(ref): raise ValueError
        except Exception:
            avisar("err", "Elija la fecha de referencia."); return redirect(url_for("paso", n=4))
        with todo_o_nada(s.con):
            nuevo = P.revisar_documentos_y_contactos(s.r3.base, s.reglas_doc, ref, s.excluir_cn, s.nac_headers)
        s.invalidar_desde(5)
        s.cambiar("r4", nuevo)
        s.paso_max = max(s.paso_max, 6)      # el resumen (5) y las descargas y envíos (6)
    return redirect(url_for("paso", n=4) + ("#resultados" if accion == "ejecutar" else ""))


# ------------------------------------------------------------------ paso 6: descargas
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
@requiere_paso(6)
def descargar():
    s: Sesion = g.s; clave = request.args.get("clave", ""); formato = "csv" if request.args.get("formato") == "csv" else "xlsx"
    d = _descargas(s)
    if clave not in d:
        abort(404)
    return _entregar(d[clave][1](), formato, f"{clave}_{dt.date.today().isoformat()}.{formato}")


# ------------------------------------------------------------------ paso 6: archivos por municipio e IPS (HU-28, HU-29)
def _municipios(s: Sesion) -> list[dict]:
    """Carpetas (municipio o «VARIOS MUNICIPIOS») con sus archivos, listos para mostrar.
    Los municipios con prestadores definidos salen por prestador; los demás, por régimen e IPS."""
    por_carpeta: dict[str, dict] = {}
    g_ = M.agrupar(s.r4.final, s.reglas_ips, s.prestadores)
    for r in g_.itertuples():
        c = por_carpeta.setdefault(r.NOMBRE_MUNICIPIO, dict(nombre=r.NOMBRE_MUNICIPIO, dep=r.DEPARTAMENTO, mun=r.MUNICIPIO, afiliados=0, archivos=[]))
        c["afiliados"] += int(r.AFILIADOS)
        c["archivos"].append(dict(nombre=r.ARCHIVO, afiliados=int(r.AFILIADOS), ruta="descargar_municipio", reg=r.REGIMEN,
                                  params=dict(reg=r.REGIMEN, dep=r.DEPARTAMENTO, mun=r.MUNICIPIO, ips=r.IPS)))
    for r in M.prestadores(s.r4.final, s.prestadores, s.reglas_ips).itertuples():
        reglas = [d for d in s.prestadores if M.limpiar_nombre(d["archivo"]) == r.ARCHIVO]
        muns = sorted({(str(d["dep"]).strip().zfill(2), str(d["mun"]).strip().zfill(3)) for d in reglas})
        regs = {str(d.get("reg", "*")).strip().upper() or "*" for d in reglas}
        dep, mun = muns[0] if len(muns) == 1 else ("", "")
        c = por_carpeta.setdefault(r.CARPETA, dict(nombre=r.CARPETA, dep=dep, mun=mun, afiliados=0, archivos=[]))
        c["afiliados"] += int(r.AFILIADOS)
        c["archivos"].append(dict(nombre=r.ARCHIVO, afiliados=int(r.AFILIADOS), ruta="descargar_prestador",
                                  reg=regs.pop() if len(regs) == 1 else "*", params=dict(archivo=r.ARCHIVO)))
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


def _guardar(nombre: str, escribir, paso_: int, aviso: str = "Archivo guardado: {ruta}", volver: str | None = None) -> Response:
    """Ventana de escritorio: la persona elige dónde guardar. Si no se puede escribir (archivo abierto en Excel, disco
    lleno...) vuelve a la misma pantalla con la explicación, y no queda un archivo incompleto."""
    try:
        ruta = ESCRITORIO["guardar"](nombre)
        if ruta:
            escribir_completo(ruta, escribir)
            avisar("ok", aviso.format(ruta=ruta))
    except Exception as e:
        avisar_error(e, f"No se pudo guardar «{nombre}»")
    return redirect(volver or _volver(url_for("paso", n=paso_)))


def _escribir_bytes(datos: bytes):
    def escribir(ruta: str) -> None:
        with open(ruta, "wb") as f:
            f.write(datos)
    return escribir


def _entregar(tabla, formato: str, nombre: str) -> Response:
    """En la aplicación de escritorio se elige dónde guardar y se escribe directo en el disco (sin pasar por memoria);
    en el navegador se descarga."""
    if ESCRITORIO["guardar"]:
        return _guardar(nombre, lambda apoyo: a_archivo(tabla, apoyo, formato), 6)
    datos, mime = a_bytes(tabla, formato)
    return _descarga(datos, mime, nombre)


def _descarga(datos: bytes, mime: str, nombre: str) -> Response:
    if ESCRITORIO["guardar"]:                  # la ventana de escritorio no descarga: se elige dónde guardar
        return _guardar(nombre, _escribir_bytes(datos), 1)
    ascii_ = re.sub(r"[^\x20-\x7e]", "_", nombre).replace('"', "'")      # cabecera compatible + nombre real en UTF-8
    return Response(datos, mimetype=mime, headers={"Content-Disposition": f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre)}"})


@app.get("/descargar_municipio")
@requiere_paso(6)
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
@requiere_paso(6)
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
@requiere_paso(6)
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
        def en_ruta(ruta: str) -> None:
            with open(ruta, "wb") as f:
                escribir(f)
        return _guardar(nombre, en_ruta, 6)
    buf = io.BytesIO()
    escribir(buf)
    return _descarga(buf.getvalue(), "application/zip", nombre)


# ------------------------------------------------------------------ paso 6: envío por correo a cada municipio
FORMAS_ENVIO = {"outlook": "Outlook de escritorio: se envía y queda en «Elementos enviados» (sin clave)",
                "outlook_borrador": "Outlook de escritorio: se deja en «Borradores» para revisarlo y enviarlo desde Outlook",
                "smtp": "Cuenta de Outlook / Office 365 por SMTP (usuario y clave)",
                "eml": "Borradores para abrir en Outlook (archivos .eml): se descargan y se envían desde Outlook"}


def _carpeta_correo():
    return E.carpeta_config(g.usuario if ACCESO.windows else None)


def _ajustes(s: Sesion) -> dict:
    """Plantilla, forma de envío y conexión. La primera vez se leen de este equipo (lo último que se guardó)."""
    if s.contactos is None:
        contactos, guardado = E.cargar_config(_carpeta_correo())
        s.contactos = contactos or []
        s.correo = {"asunto": E.ASUNTO_POR_DEFECTO, "mensaje": E.MENSAJE_POR_DEFECTO,
                    "forma": "outlook" if E.outlook_disponible() else "eml", "formato": "xlsx", "zip": False,
                    **E.SMTP_POR_DEFECTO, **guardado}
        if s.correo["forma"] not in FORMAS_ENVIO:
            s.correo["forma"] = "smtp"
        s.correo["puerto"] = _puerto(s.correo["puerto"])       # correo.json se puede haber cambiado a mano
    return s.correo


def _puerto(valor) -> int:
    v = str(valor or "").strip()
    return int(v) if v.isdigit() and 0 < int(v) < 65536 else 587


def _guardar_en_equipo(s: Sesion) -> None:
    try:
        E.guardar_config(_carpeta_correo(), s.contactos, s.correo)
    except OSError as e:
        avisar_error(e, "Se guardó para esta sesión, pero no en el equipo")


def _clave(s: Sesion) -> str:
    return s.clave_smtp or os.environ.get("CRUCE_SMTP_CLAVE", "")


def _problema(para: str, cc: str) -> str | None:
    """Por qué un contacto no se puede usar todavía (o None si está listo)."""
    (bien, malos), (_, malos_cc) = E.lista_correos(para), E.lista_correos(cc)
    return f"Correo no válido: {', '.join(malos + malos_cc)}" if malos or malos_cc else "Falta el correo" if not bien else None


def _error_pendiente() -> str | None:
    aviso = _pop_mensaje()
    return aviso[1] if aviso and aviso[0] == "err" else None


def _correos(s: Sesion, municipios: list[dict] | None = None) -> list[dict]:
    """Un correo por municipio con todos sus archivos (p. ej. Amalfi subsidiado y contributivo). Si la libreta tiene
    un contacto distinto por régimen, ese municipio sale en un correo por contacto."""
    aj = _ajustes(s)
    enviados = {e["ID"]: e for e in s.envios if e.get("OK")}
    ultimos = {e["ID"]: e for e in s.envios}               # el último intento de cada correo
    salida = []
    for carpeta in (municipios if municipios is not None else _municipios(s)):
        grupos: dict[str, tuple[dict | None, list]] = {}
        for a in carpeta["archivos"]:
            c = E.buscar_contacto(s.contactos, carpeta["dep"], carpeta["mun"], carpeta["nombre"], a["reg"])
            clave = f"{carpeta['nombre']}|{c['reg'] if c else '-'}"
            grupos.setdefault(clave, (c, []))[1].append(a)
        for id_, (c, archivos) in grupos.items():
            regs = sorted({a["reg"] for a in archivos if a["reg"] != "*"}) or ["Todos"]
            nombres = [a["nombre"] for a in archivos]
            afiliados = sum(a["afiliados"] for a in archivos)
            campos = E.campos_del_correo(carpeta["nombre"], carpeta["dep"], regs, nombres, afiliados)
            para, cc = E.lista_correos(c["para"] if c else "")[0], E.lista_correos(c["cc"] if c else "")[0]
            problema = _problema(c["para"], c["cc"]) if c else "Falta el correo"
            salida.append(dict(id=id_, contacto=c, municipio=carpeta["nombre"], dep=carpeta["dep"], mun=carpeta["mun"], regimenes=regs,
                               archivos=archivos, afiliados=afiliados, para=para, cc=cc, problema=problema,
                               campos=campos, asunto=E.una_linea(E.rellenar((c and c["asunto"]) or aj["asunto"], campos)),
                               cuerpo=E.rellenar((c and c["mensaje"]) or aj["mensaje"], campos),
                               enviado=enviados.get(id_),
                               fallo=ultimos[id_] if id_ in ultimos and not ultimos[id_].get("OK") else None))
    return salida


def _tabla_de_archivo(s: Sesion, a: dict):
    p = a["params"]
    if a["ruta"] == "descargar_municipio":
        return M.filas_del_archivo(s.r4.final, p["reg"], p["dep"], p["mun"], p["ips"])
    return M.filas_del_prestador(s.r4.final, s.prestadores, p["archivo"])


def _adjuntos(s: Sesion, correo: dict, formato: str, comprimir: bool) -> list[tuple[str, bytes, str]]:
    archivos = []
    for a in correo["archivos"]:
        tabla = _tabla_de_archivo(s, a)
        try:
            datos, mime = a_bytes(_con_nombre(tabla, s), formato)
        finally:
            tabla.borrar()
        archivos.append((f"{a['nombre']}.{formato}", datos, mime))
    if not comprimir:
        return archivos
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, datos, _ in archivos:
            z.writestr(nombre, datos)
    nombre = M.limpiar_nombre(f"{correo['municipio']} {' '.join(correo['regimenes'])} {dt.date.today().isoformat()}")
    return [(f"{nombre}.zip", buf.getvalue(), "application/zip")]


def _remitente(aj: dict) -> str:
    return (aj.get("remitente") or aj.get("usuario") or "").strip()


@app.get("/paso/6/correo")
def correo():
    return redirect(url_for("paso", n=6) + "#envios")


def _contexto_correo(s: Sesion, municipios: list[dict]) -> dict:
    """Lo que muestra la parte de envíos del paso 6: una fila por contacto de la libreta (y por cada municipio del
    ciclo que aún no tiene), con su correo listo para editar y lo que llevará el correo."""
    aj = _ajustes(s)
    correos = _correos(s, municipios)
    por_contacto = {id(c["contacto"]): c for c in correos if c["contacto"] is not None}
    sin_contacto = {c["municipio"]: c for c in correos if c["contacto"] is None}
    filas = [dict(c=c, correo=por_contacto.get(id(c)), nuevo=False) for c in s.contactos]
    con_libreta = {(c["dep"], c["mun"]) for c in s.contactos if c["mun"]} | {E.normalizar(c["nombre"]) for c in s.contactos if not c["mun"]}
    for m in municipios:
        if (m["dep"], m["mun"]) not in con_libreta and E.normalizar(m["nombre"]) not in con_libreta:
            filas.append(dict(c=E.contacto(m["dep"], m["mun"], m["nombre"]), correo=sin_contacto.get(m["nombre"]), nuevo=True))
        elif m["nombre"] in sin_contacto:       # tiene contacto solo para un régimen: el otro queda sin correo
            filas.append(dict(c=E.contacto(m["dep"], m["mun"], m["nombre"]), correo=sin_contacto[m["nombre"]], nuevo=True))
    filas.sort(key=lambda f: (f["correo"] is None, E.normalizar(f["c"]["nombre"]), f["c"]["reg"]))
    registro = list(reversed(E.leer_registro(_carpeta_correo())))[:200]
    return dict(aj=aj, formas=FORMAS_ENVIO, outlook=E.outlook_disponible(), campos=E.CAMPOS, nombres_campos=E.NOMBRES_CAMPOS, correos=correos, filas=filas, muestra=_muestra(aj, correos),
                listos=sum(1 for c in correos if not c["problema"]), con_clave=bool(_clave(s)), registro=registro,
                carpeta=str(_carpeta_correo()))


def _muestra(aj: dict, correos: list[dict]) -> dict | None:
    """El mensaje general ya lleno con los datos de un municipio, para verlo mientras se escribe."""
    if not correos:
        return None
    # se prefiere uno listo para enviar y con nombre (sin regla de IPS, el municipio sale solo con su código)
    c = min(correos, key=lambda c: (c["problema"] is not None, c["municipio"][:1].isdigit()))
    campos = c["campos"]
    return dict(municipio=c["municipio"], campos=campos, asunto=E.una_linea(E.rellenar(aj["asunto"], campos)), cuerpo=E.rellenar(aj["mensaje"], campos))


@app.post("/paso/6/correo/ajustes")
@requiere_paso(6)
def correo_ajustes():
    s: Sesion = g.s; aj = _ajustes(s); f = request.form; accion = f.get("accion", "guardar")
    if accion == "restablecer":
        aj.update(asunto=E.ASUNTO_POR_DEFECTO, mensaje=E.MENSAJE_POR_DEFECTO)
        _guardar_en_equipo(s); avisar("ok", "Se restableció el mensaje inicial.")
        return redirect(url_for("paso", n=6) + "#plantilla")
    aj["asunto"] = E.una_linea(f.get("asunto", aj["asunto"])) or E.ASUNTO_POR_DEFECTO
    aj["mensaje"] = f.get("mensaje", aj["mensaje"]).replace("\r\n", "\n").strip() or E.MENSAJE_POR_DEFECTO
    aj["forma"] = f.get("forma") if f.get("forma") in FORMAS_ENVIO else aj["forma"]
    aj["formato"] = "csv" if f.get("formato") == "csv" else "xlsx"
    aj["zip"] = f.get("zip") == "1"
    for k in ("host", "usuario", "remitente"):
        aj[k] = f.get(k, aj.get(k, "")).strip()
    aj["puerto"] = _puerto(f.get("puerto") or aj.get("puerto"))
    if f.get("clave"):
        s.clave_smtp = f.get("clave")         # solo en la memoria de la sesión
    if f.get("olvidar_clave"):
        s.clave_smtp = ""
    _guardar_en_equipo(s)
    if accion == "auto":                      # la pantalla guarda sola al cambiar un campo (static/app.js)
        return jsonify(error=_error_pendiente())
    if accion == "probar":
        try:
            if aj["forma"] == "smtp":
                with E.EnviadorSMTP(aj["host"], aj["puerto"], aj["usuario"], _clave(s)):
                    pass
            elif aj["forma"].startswith("outlook"):
                with E.EnviadorOutlook():
                    pass
            avisar("ok", "La conexión funciona.")
        except Exception as e:
            avisar_error(e, "La conexión no funciona")
    else:
        avisar("ok", "Se guardaron el mensaje y la forma de envío.")
    return redirect(url_for("paso", n=6) + "#forma")


@app.post("/paso/6/correo/contactos")
@requiere_paso(6)
def correo_contactos():
    s: Sesion = g.s; _ajustes(s); f = request.form; accion = f.get("accion", "guardar")
    if accion == "importar":
        try:
            t = _tabla_subida("csv_contactos")
            nuevos = E.contactos_desde_filas(t.to_dict("records"))
            if not nuevos:
                raise ErrorUsuario("el archivo no trae filas con MUNICIPIO o NOMBRE. Descargue la libreta y use ese mismo formato.")
            s.contactos = nuevos; avisar("ok", f"Se cargaron {len(nuevos)} contactos.")
        except Exception as e:
            avisar_error(e, "No se pudo cargar la libreta")
            return redirect(url_for("paso", n=6) + "#libreta")
    else:
        campos = ("dep", "mun", "nombre", "reg", "para", "cc", "asunto", "mensaje")
        filas = zip(*(f.getlist(f"c_{k}") for k in campos))
        contactos = [E.contacto(*fila) for fila in filas]
        quitar = _indice(accion) if accion.startswith("quitar:") else None
        s.contactos = [c for i, c in enumerate(contactos) if i != quitar and (c["mun"] or c["nombre"])
                       and (c["para"] or c["cc"] or c["asunto"] or c["mensaje"])]
        if accion == "agregar":
            s.contactos.append(E.contacto())
        malos = [x for c in s.contactos for x in E.lista_correos(c["para"])[1] + E.lista_correos(c["cc"])[1]]
        if malos and accion != "auto":
            avisar("err", f"Revise estos correos: {', '.join(malos)}")
        elif accion == "guardar":
            avisar("ok", "Se guardó la libreta de contactos.")
    _guardar_en_equipo(s)
    if accion == "auto":                      # la pantalla guarda sola: se responde qué le falta a cada fila
        return jsonify(error=_error_pendiente(), filas=[_problema(c["para"], c["cc"]) or "" for c in contactos])
    if accion == "revisar":
        return redirect(url_for("correo_revisar"))
    return redirect(url_for("paso", n=6) + "#libreta")


@app.get("/contactos_municipios.csv")
@requiere_paso(6)
def contactos_csv():
    _ajustes(g.s)
    return _descarga(E.contactos_a_csv(g.s.contactos), "text/csv; charset=utf-8", "contactos_municipios.csv")


@app.get("/registro_envios.csv")
@requiere_paso(6)
def registro_csv():
    return _descarga(E.registro_a_csv(E.leer_registro(_carpeta_correo())), "text/csv; charset=utf-8", "registro_envios.csv")


@app.get("/paso/6/correo/revisar")
@requiere_paso(6)
def correo_revisar():
    """Vista previa antes de enviar: de un municipio (o un correo) o de todos, con casillas para elegir cuáles salen."""
    s: Sesion = g.s; aj = _ajustes(s)
    todos = correos = _correos(s)
    if not todos:
        avisar("err", "No hay archivos por municipio para enviar: la base final no tiene afiliados. Revise los pasos anteriores.")
        return redirect(url_for("paso", n=6) + "#envios")
    if request.args.get("reintentar"):
        correos = [c for c in todos if c["fallo"]]
        if not correos:
            return redirect(url_for("paso", n=6) + "#registro")
    elif request.args.get("id"):
        correos = [c for c in todos if c["id"] == request.args["id"]]
        if not correos:      # el identificador cambia al guardar el contacto (antes no tenía, o cambió de régimen): se busca el municipio
            municipio = request.args["id"].rpartition("|")[0]
            correos = [c for c in todos if c["municipio"] == municipio]
    elif request.args.get("municipio"):
        correos = [c for c in correos if c["municipio"] == request.args["municipio"]]
    if not correos:
        abort(404)
    return render_template("correo_revisar.html", n=6, aj=aj, correos=correos, forma=FORMAS_ENVIO[aj["forma"]],
                           remitente=_remitente(aj), con_clave=bool(_clave(s)), todos=not request.args,
                           reintentar=bool(request.args.get("reintentar")))


@app.post("/paso/6/correo/enviar")
@requiere_paso(6)
def correo_enviar():
    s: Sesion = g.s; aj = _ajustes(s)
    elegidos = set(request.form.getlist("id"))
    correos = [c for c in _correos(s) if c["id"] in elegidos and not c["problema"]]
    omitidos = len(elegidos) - len(correos)              # su contacto cambió después de abrir la pantalla
    if not correos:
        avisar("err", "No hay correos listos para enviar: marque al menos uno que tenga correo de destino.")
        return redirect(_volver(url_for("paso", n=6)))
    forma, formato, comprimir = aj["forma"], aj["formato"], bool(aj["zip"])
    limite = E.MAX_MB_POR_DEFECTO
    filas, borradores = [], []
    ahora = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def anotar(c, estado, detalle="", ok=False):
        filas.append(dict(FECHA=ahora, MUNICIPIO=c["municipio"], REGIMEN=" y ".join(c["regimenes"]), PARA="; ".join(c["para"]),
                          CC="; ".join(c["cc"]), ASUNTO=c["asunto"], ARCHIVOS=len(c["archivos"]), AFILIADOS=c["afiliados"],
                          FORMA=FORMAS_ENVIO[forma].split(":")[0] if forma != "outlook_borrador" else "Outlook (borrador)",
                          ESTADO=estado, DETALLE=detalle, ID=c["id"], OK=ok))

    try:
        if forma == "smtp":
            enviador = E.EnviadorSMTP(aj["host"], aj["puerto"], aj["usuario"], _clave(s))
        elif forma.startswith("outlook"):
            enviador = E.EnviadorOutlook(borrador=forma == "outlook_borrador",
                                         carpeta_apoyo=os.environ.get("CRUCE_CARPETA_TRABAJO") or None)
        else:
            enviador = None
        with (enviador or _nada()) as e:
            for c in correos:
                try:
                    adjuntos = _adjuntos(s, c, formato, comprimir)
                    if E.peso_mb(adjuntos) > limite:
                        anotar(c, "No enviado", f"Los adjuntos pesan {E.peso_mb(adjuntos):.1f} MB y el límite es {limite:g} MB. "
                                                "Pruebe con CSV y «Comprimir en ZIP», o compártalo por OneDrive.")
                        continue
                    msg = E.armar_mensaje(_remitente(aj), c["para"], c["cc"], c["asunto"], c["cuerpo"], adjuntos,
                                          borrador=e is None, nombre_remitente="")
                    if e is None:
                        borradores.append((M.limpiar_nombre(f"{c['municipio']} {' '.join(c['regimenes'])}") + ".eml", msg.as_bytes()))
                        anotar(c, "Borrador .eml descargado", ok=True)
                    else:
                        anotar(c, e.enviar(msg), ok=True)
                except Exception as err:            # un correo que falla no detiene los demás
                    x = X.explicar(err)
                    anotar(c, "Error", f"{x.texto} (Código {_anotar_error(err, x.clase)['CODIGO']})")
    except Exception as err:
        avisar_error(err, "No se pudo enviar")
        if not filas:
            return redirect(_volver(url_for("paso", n=6)))
    finally:
        s.envios.extend(filas)
        registrado = E.anotar_registro(_carpeta_correo(), filas) if filas else True

    bien = sum(1 for f_ in filas if f_["OK"])
    malos = len(filas) - bien
    hecho = "descargados como borrador" if forma == "eml" else "en Borradores de Outlook" if forma == "outlook_borrador" else "enviados"
    avisar("err" if malos else "ok", f"{'Atención' if malos else 'Listo'}: {bien} de {len(filas)} correo(s) {hecho}" +
           (f"; {malos} con problema: aquí están, con la razón, para corregirlos y enviarlos otra vez." if malos else ".") +
           (f" {omitidos} no se envió porque su contacto cambió: ábralo de nuevo." if omitidos == 1 else
            f" {omitidos} no se enviaron porque sus contactos cambiaron: ábralos de nuevo." if omitidos > 1 else "") +
           ("" if registrado else " No se pudo escribir el registro de envíos en este equipo: anote usted lo enviado."))
    if borradores:
        if len(borradores) == 1:
            nombre, datos = borradores[0]
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for nombre_, datos_ in borradores:
                    z.writestr(nombre_, datos_)
            nombre, datos = f"correos_por_municipio_{dt.date.today().isoformat()}.zip", buf.getvalue()
        if ESCRITORIO["guardar"]:
            return _guardar(nombre, _escribir_bytes(datos), 6, "Borradores guardados en {ruta}. Ábralos con doble clic en Outlook y pulse Enviar.",
                            url_for("paso", n=6) + "#registro")
        return _descarga(datos, "message/rfc822" if nombre.endswith(".eml") else "application/zip", nombre)
    if malos:
        return redirect(url_for("correo_revisar", reintentar=1))
    return redirect(url_for("paso", n=6) + "#registro")


class _nada:
    """Sin conexión (borradores .eml)."""
    def __enter__(self):
        return None

    def __exit__(self, *_):
        return False


COLUMNAS_PRESTADORES = ["ARCHIVO", "DEPARTAMENTO", "MUNICIPIO", "REGIMEN", "IPS_INCLUIDAS", "INCLUIR_SIN_IPS", "IPS_FORZADA", "ADICIONAL", "NOTA"]


@app.get("/archivos_prestadores.csv")
def prestadores_csv():
    df = pd.DataFrame([[d["archivo"], d["dep"], d["mun"], d["reg"], d["ips"], "SI" if d["sin_ips"] else "NO", d["forzada"],
                        "SI" if d["adicional"] else "NO", d["nota"]]
                       for d in g.s.prestadores], columns=COLUMNAS_PRESTADORES)
    datos, mime = a_bytes(df, "csv")
    return _descarga(datos, mime, "archivos_por_prestador.csv")


@app.post("/paso/6/prestadores")
@requiere_paso(6)
def prestadores_accion():
    """Cambiar qué archivos se arman por prestador: se descarga la tabla, se edita en Excel y se vuelve a cargar."""
    s: Sesion = g.s; accion = request.form.get("accion", "")
    if accion == "restablecer":
        s.prestadores = C.prestadores_por_defecto(); avisar("ok", "Se restableció la tabla de prestadores inicial.")
    elif accion == "importar":
        try:
            t = _tabla_subida("csv_prestadores")
            faltan = [c for c in ("ARCHIVO", "DEPARTAMENTO", "MUNICIPIO", "REGIMEN", "IPS_INCLUIDAS") if c not in t.columns]
            if faltan:
                raise ErrorUsuario(f"faltan las columnas {', '.join(faltan)}. Descargue la tabla y use ese mismo formato.")
            col = lambda n: t[n].fillna("").astype(str).str.strip() if n in t.columns else pd.Series("", index=t.index)
            nuevas = [dict(archivo=a, dep=d.zfill(2), mun=m.zfill(3), reg=(r.upper() or "*"), ips=(i or "*"),
                           sin_ips=x.upper() in ("SI", "SÍ", "S", "1", "X"), forzada=fz,
                           adicional=ad.upper() in ("SI", "SÍ", "S", "1", "X"), nota=nt)
                      for a, d, m, r, i, x, fz, ad, nt in zip(col("ARCHIVO"), col("DEPARTAMENTO"), col("MUNICIPIO"), col("REGIMEN"), col("IPS_INCLUIDAS"),
                                                              col("INCLUIR_SIN_IPS"), col("IPS_FORZADA"), col("ADICIONAL"), col("NOTA")) if a and d and m]
            s.prestadores = nuevas; avisar("ok", f"Se cargaron {len(nuevas)} reglas de prestadores.")
        except Exception as e:
            avisar_error(e, "No se pudo cargar la tabla de prestadores")
    return redirect(url_for("paso", n=6) + "#prestadores")


# ------------------------------------------------------------------ varios
def _progreso(s: Sesion) -> str:
    """Qué sigue cargado, para que la persona sepa que no perdió su trabajo."""
    partes = ["la base nacional"] if s.nac is not None else []
    if s.bdua:
        partes.append("1 tabla BDUA" if len(s.bdua) == 1 else f"{len(s.bdua)} tablas BDUA")
    if not partes:
        return "Todavía no había archivos cargados."
    return (f"No se perdió. Sigue cargado: {' y '.join(partes)}" +
            (f", y puede entrar hasta el paso {s.paso_max}, «{PASOS[s.paso_max - 1][1]}»." if s.paso_max > 1 else "."))


def _salidas() -> list[tuple[str, str]]:
    """Botones de la pantalla de error. El primero nunca lleva a la misma página que acaba de fallar."""
    n = _paso_actual()
    destino = url_for("paso", n=n)
    if request.method == "GET" and request.path == destino:
        otro = n - 1 or 2
        salidas = [("Intentar de nuevo", request.full_path.rstrip("?"))]
        return salidas + ([(f"Ir a «{PASOS[otro - 1][1]}»", url_for("paso", n=otro))] if otro <= g.s.paso_max else [])
    if request.path.startswith("/paso/6/correo"):
        return [("Volver a los correos", destino + "#envios")]
    return [(f"Volver a «{PASOS[n - 1][1]}»", destino)]


@app.errorhandler(Exception)
def error_general(e):
    """Todo lo que ninguna pantalla manejó: se explica, se anota para TI y se ofrece cómo volver sin perder el trabajo."""
    http = isinstance(e, HTTPException)
    if http and (e.code or 500) < 400:         # redirecciones propias de Flask
        return e
    codigo = e.code if http else 500
    if not hasattr(g, "s"):                    # todavía no hay sesión (acceso, archivos de estilo)
        return Response("No se pudo abrir esta página. Abra la aplicación desde su acceso directo.", codigo, mimetype="text/plain")
    x = X.explicar_http(codigo) if http and codigo < 500 else X.explicar(e)
    ficha = _anotar_error(e, x.clase)
    try:
        if codigo != 413 and request.form.get("accion") == "auto":      # guardado automático: lo muestra la misma pantalla
            return jsonify(error=f"No se pudo guardar. {x.texto} (Código {ficha['CODIGO']})"), codigo
        return render_template("error.html", n=_paso_actual(), x=x, codigo=ficha["CODIGO"], detalle=X.texto_ti(ficha),
                               progreso=_progreso(g.s), salidas=_salidas()), codigo
    except Exception:                          # ni la pantalla de error se pudo armar (p. ej. sin memoria): lo mínimo, con salida
        return Response(f'<!doctype html><html lang="es"><meta charset="utf-8"><title>Error</title><h1>{x.titulo}</h1><p>{x.que_paso}</p>'
                        f'<p>{x.solucion}</p><p>Su trabajo sigue cargado. Código para TI: {ficha["CODIGO"]}</p>'
                        f'<p><a href="/paso/1">Volver a la aplicación</a></p>', codigo)


@app.get("/registro_errores.csv")
def errores_csv():
    return _descarga(X.leer(_carpeta_correo()), "text/csv; charset=utf-8", X.ARCHIVO_REGISTRO)


@app.post("/mascara")
def alternar_mascara():
    g.s.ocultar_docs = not g.s.ocultar_docs
    return redirect(_volver(url_for("inicio")))


@app.post("/modo")
def cambiar_modo():
    modo = "oscuro" if request.form.get("modo") == "oscuro" else "claro"
    if ESCRITORIO["abrir"]:
        E.guardar_modo(_carpeta_correo(), modo)
    resp = redirect(_volver(url_for("inicio")))
    resp.set_cookie("modo", modo, max_age=365 * 24 * 3600, httponly=True, samesite="Strict", secure=request.is_secure)
    return resp


@app.post("/limpiar")
def limpiar():
    almacen.borrar(g.sid)
    g.sid, g.s = almacen.obtener(None)
    return redirect(url_for("paso", n=1))


if __name__ == "__main__":
    from servidor import iniciar
    iniciar(app)
