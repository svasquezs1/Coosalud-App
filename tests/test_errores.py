"""Manejo de errores: cada error explica qué pasó y cómo se soluciona, deja volver, no borra el trabajo y queda en un
registro para TI sin datos de afiliados. Cada prueba es un error que antes dejaba a la persona atrapada o sin sus pasos."""
import html
import io
import re
import smtplib
import types

import duckdb
import pandas as pd
import pytest

import app as m
from cruce import correo as E
from cruce import errores as X
from cruce import lectura as L
from cruce import motor
from cruce import proceso as P
from cruce import sqlserver as S
from test_web import EST, D, subir

LLENO = duckdb.IOException("IO Error: Could not write file: No space left on device")
FORM_4 = {"accion": "ejecutar", "fecha_ref": "2026-10-15", "excluir_cn": "1", "d_tipo": ["CC"], "d_min": ["18"], "d_max": ["120"], "d_dias": [""]}


def _lanza(e):
    def f(*a, **k):
        raise e
    return f


def _sesion(c):
    return m.almacen._d[c.get_cookie("sid").value]


def _texto(r):
    return html.unescape(r.get_data(as_text=True))


def _aviso(r):
    a = re.search(r'class="aviso (\w+)" role="status"><span>(.*?)</span>', _texto(r), re.S)
    return a.groups() if a else ("", "")


def _tablas(s):
    return motor._objetos(s.con)


@pytest.fixture()
def c():
    """La aplicación con los seis pasos hechos."""
    m.CLAVE = ""
    m.app.config["TESTING"] = True
    c = m.app.test_client()
    subir(c)
    c.post("/paso/1/continuar", data={"estado": EST, "deps": "05,17,27"}); c.post("/paso/2/ejecutar", data={"llave": "tipo_numero"})
    c.post("/paso/3/accion", data={"accion": "ejecutar", "aplicar": "1"}); c.post("/paso/4/accion", data=FORM_4)
    assert _sesion(c).paso_max == 6
    yield c
    c.post("/limpiar")


def _pantalla_de_error(r, codigo):
    h = _texto(r)
    assert r.status_code == codigo
    assert "Qué pasó" in h and "Cómo se soluciona" in h and "Detalle para TI" in h and "Not Found" not in h and "Internal Server" not in h
    assert 'aria-label="Pasos"' in h                       # el menú de pasos sigue ahí
    return h


# ------------------------------------------------------------------ el «Not Found» al enviar el correo
def test_ver_y_enviar_solo_este_despues_de_escribir_el_correo(c):
    """El enlace se creó cuando el municipio no tenía correo; al guardarlo solo, su identificador cambia."""
    enlace = "/paso/6/correo/revisar?id=Amalfi%7C-"
    assert c.get(enlace).status_code == 200
    fila = dict(dep="05", mun="031", nombre="Amalfi", reg="*", para="amalfi@ejemplo.co", cc="", asunto="", mensaje="")
    c.post("/paso/6/correo/contactos", data={**{f"c_{k}": v for k, v in fila.items()}, "accion": "auto"})
    r = c.get(enlace)
    assert r.status_code == 200 and "amalfi@ejemplo.co" in _texto(r) and "Amalfi|*" in _texto(r)


# ------------------------------------------------------------------ pantalla de error con salida
@pytest.mark.parametrize("ruta, codigo", [("/no-existe", 404), ("/paso/9", 404), ("/paso/2/ejecutar", 405), ("/descargar?clave=x", 404),
                                          ("/paso/6/correo/revisar?id=nada", 404)])
def test_paginas_que_no_existen_explican_y_dejan_volver(c, ruta, codigo):
    h = _pantalla_de_error(c.get(ruta), codigo)
    assert "la base nacional y 4 tablas BDUA" in h and "hasta el paso 6" in h
    assert re.search(r'class="btn " href="/paso/\d[^"]*"', h)
    assert _sesion(c).paso_max == 6


def test_error_al_abrir_un_paso_no_se_recarga_sin_parar(c, monkeypatch):
    monkeypatch.setitem(m.app.jinja_env.globals, "fmt", m.fmt)
    monkeypatch.setattr(m, "vista", _lanza(MemoryError()))
    r = c.get("/paso/2", headers={"Referer": "http://localhost/paso/2"})      # antes: redirección infinita a sí misma
    h = _pantalla_de_error(r, 500)
    assert "sin memoria" in h and "Intentar de nuevo" in h and 'href="/paso/1"' in h


def test_si_ni_la_pantalla_de_error_se_puede_armar_queda_una_salida(c, monkeypatch):
    monkeypatch.setattr(m, "render_template", _lanza(MemoryError()))
    r = c.get("/paso/5")
    assert r.status_code == 500 and 'href="/paso/1"' in _texto(r) and "MEMORIA-" in _texto(r)


def test_guardado_automatico_con_error_responde_con_la_explicacion(c, monkeypatch):
    monkeypatch.setattr(m.E, "contacto", _lanza(RuntimeError("x")))
    r = c.post("/paso/6/correo/contactos", data={"accion": "auto", **{f"c_{k}": "" for k in ("dep", "mun", "nombre", "reg", "para", "cc", "asunto", "mensaje")}})
    assert r.status_code == 500 and "No se pudo guardar" in r.get_json()["error"]


# ------------------------------------------------------------------ el progreso no se pierde
@pytest.mark.parametrize("nombre, datos, dice", [
    ("danado.xlsx", b"esto no es excel", "No es un archivo de Excel ni CSV"),
    ("vacio.csv", b"", "está vacío"), ("vacio.xlsx", b"", "está vacío"),
    ("foto.pdf", b"%PDF-1.4 x", "Es un PDF"),
    ("clave.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "tiene contraseña"),
    ("cortado.xlsx", (D / "BD_SINERGIA_DEMO.xlsx").read_bytes()[:20000], "dañado o quedó incompleto"),
    ("excel.csv", (D / "BD_SINERGIA_DEMO.xlsx").read_bytes()[:5000], "nombre de CSV")])
def test_un_archivo_malo_no_borra_los_pasos(c, nombre, datos, dice):
    s = _sesion(c); antes, r4 = _tablas(s), s.r4
    r = c.post("/paso/1/subir", data={"nacional": (io.BytesIO(datos), nombre)}, content_type="multipart/form-data", follow_redirects=True)
    tipo, texto = _aviso(r)
    assert tipo == "err" and nombre in texto and dice in texto and "sigue igual" in texto and "Código ARCHIVO-" in texto
    assert s.paso_max == 6 and s.r4 is r4 and s.nac_nombre == "BD_SINERGIA_DEMO.xlsx"
    assert _tablas(s) == antes                             # no quedan restos ocupando memoria
    assert c.get("/paso/6").status_code == 200


def test_si_una_tabla_bdua_falla_las_demas_se_cargan(c):
    s = _sesion(c)
    r = c.post("/paso/1/subir", data={"bdua": [(io.BytesIO(b"x"), "mala.xlsx"), (io.BytesIO((D / "AFI_EPS042_DEMO.xlsx").read_bytes()), "OTRA.xlsx")]},
               content_type="multipart/form-data", follow_redirects=True)
    assert "«mala.xlsx»" in _aviso(r)[1] and "El otro sí se cargó" in _aviso(r)[1]
    assert "OTRA" in s.bdua and "mala" not in s.bdua


def test_sql_que_se_corta_no_borra_los_pasos(c, monkeypatch):
    s = _sesion(c); antes = _tablas(s)
    s.sql = dict(servidor="x", base="b", usuario="", confiar=True, tablas=["dbo.A", "dbo.B"])

    class Cursor:
        description, vez = [("TIPO_IDENTIFICACION",)], 0
        def execute(self, sql): pass
        def fetchmany(self, n):
            self.vez += 1
            if self.vez > 1:
                raise RuntimeError("08S01 Communication link failure")
            return [("CC",)]
    monkeypatch.setattr(S, "abrir", lambda con: types.SimpleNamespace(cursor=Cursor, close=lambda: None))
    r = c.post("/paso/1/sql", data={"accion": "leer", "tabla_nac": "dbo.A", "tabla_bdua": "dbo.B"}, follow_redirects=True)
    assert "Communication link failure" in _aviso(r)[1] and "Código SQL-" in _aviso(r)[1]
    assert s.paso_max == 6 and s.r4 is not None and _tablas(s) == antes


@pytest.mark.parametrize("ruta, funcion, datos, r", [("/paso/2/ejecutar", "cruzar", {"llave": "tipo_numero"}, "r2"),
                                                     ("/paso/3/accion", "revisar_ips", {"accion": "ejecutar", "aplicar": "1"}, "r3"),
                                                     ("/paso/4/accion", "revisar_documentos_y_contactos", FORM_4, "r4")])
def test_un_calculo_que_falla_deja_los_resultados_anteriores(c, monkeypatch, ruta, funcion, datos, r):
    s = _sesion(c); antes, previo = _tablas(s), getattr(s, r)
    def falla(*a, **k):
        motor.ej(s.con, "CREATE TABLE a_medias AS SELECT 1 AS x")
        raise LLENO
    monkeypatch.setattr(P, funcion, falla)
    h = _pantalla_de_error(c.post(ruta, data=datos), 500)
    assert "El disco del equipo se llenó" in h and "Volver a «" in h
    assert s.paso_max == 6 and getattr(s, r) is previo and _tablas(s) == antes
    assert c.get("/paso/6").status_code == 200


def test_repetir_un_paso_libera_el_resultado_anterior(c):
    """Los resultados viejos se conservan solo hasta que sale el nuevo: repetir no acumula tablas."""
    s = _sesion(c)
    def ciclo():
        c.post("/paso/2/ejecutar", data={"llave": "tipo_numero"}); c.post("/paso/3/accion", data={"accion": "ejecutar", "aplicar": "1"})
        c.post("/paso/4/accion", data=FORM_4)
        return len(_tablas(s))
    assert ciclo() == ciclo() and s.paso_max == 6


def test_sesion_vencida_se_explica():
    cli = m.app.test_client(); subir(cli); m.almacen.borrar(cli.get_cookie("sid").value)
    r = cli.get("/paso/1")
    assert "Su sesión anterior ya no está" in _aviso(r)[1]
    assert _aviso(cli.get("/paso/1")) == ("", "")
    assert "sesión anterior" not in _texto(m.app.test_client().get("/paso/1"))       # quien entra por primera vez no lo ve
    assert "primero termine el paso 1" in _aviso(cli.get("/paso/3", follow_redirects=True))[1]


# ------------------------------------------------------------------ reglas
@pytest.mark.parametrize("valor", ["abc", "inf", "nan", "-3"])
def test_regla_de_edad_que_no_es_numero_se_avisa(c, valor):
    r = c.post("/paso/4/accion", data={**FORM_4, "d_max": [valor]}, follow_redirects=True)
    assert r.status_code == 200 and f"«{valor}» en edad máxima de CC" in _aviso(r)[1]


def test_botones_de_una_lista_que_ya_cambio(c):
    r = c.post("/paso/3/accion", data={"accion": "crear:999"}, follow_redirects=True)
    assert r.status_code == 200 and "cambió" in _aviso(r)[1]
    for ruta in ("/paso/3/accion", "/paso/4/accion"):
        assert c.post(ruta, data={"accion": "quitar:x"}).status_code == 302


@pytest.mark.parametrize("ruta", ["/paso/1/alias", "/paso/3/accion", "/paso/6/correo/contactos", "/paso/6/prestadores"])
def test_cargar_una_tabla_sin_elegir_archivo(c, ruta):
    tipo, texto = _aviso(c.post(ruta, data={"accion": "importar"}, follow_redirects=True))
    assert tipo == "err" and "primero elija el archivo" in texto and "NoneType" not in texto


# ------------------------------------------------------------------ descargas
def _modo_ventana(monkeypatch, guardar):
    monkeypatch.setitem(m.ESCRITORIO, "guardar", guardar)


@pytest.mark.parametrize("ruta", ["/descargar?clave=base_final_depurada&formato=xlsx", "/descargar?clave=base_final_depurada&formato=csv",
                                  "/descargar_zip?formato=csv", "/reglas_ips.csv"])
def test_si_no_se_puede_guardar_vuelve_y_explica(c, monkeypatch, tmp_path, ruta):
    _modo_ventana(monkeypatch, lambda n: str(tmp_path / "no-existe" / n))
    r = c.get(ruta, headers={"Referer": "http://localhost/paso/6"}, follow_redirects=True)
    assert r.request.path == "/paso/6" and "No se pudo guardar" in _aviso(r)[1]


def test_disco_lleno_a_mitad_no_deja_archivo_incompleto_ni_dana_el_anterior(c, monkeypatch, tmp_path):
    destino = tmp_path / "base.xlsx"; destino.write_bytes(b"el de ayer")
    _modo_ventana(monkeypatch, lambda n: str(destino))
    def a_medias(tabla, ruta, formato):
        with open(ruta, "wb") as f:
            f.write(b"PK a medias")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(m, "a_archivo", a_medias)
    r = c.get("/descargar?clave=base_final_depurada&formato=xlsx", follow_redirects=True)
    assert "se llenó" in _aviso(r)[1]
    assert destino.read_bytes() == b"el de ayer" and [p.name for p in tmp_path.iterdir()] == ["base.xlsx"]


def test_archivo_abierto_en_excel(c, monkeypatch, tmp_path):
    _modo_ventana(monkeypatch, lambda n: str(tmp_path / n))
    monkeypatch.setattr("cruce.exportar.os.replace", _lanza(PermissionError(13, "Permission denied")))
    r = c.get("/reglas_ips.csv", follow_redirects=True)
    assert "abierto en Excel" in _aviso(r)[1] and list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------ envío de correos
def _dos_contactos(c, forma="outlook"):
    filas = [("Amalfi", "amalfi@ejemplo.co"), ("Bello", "bello@ejemplo.co")]
    vacios = {f"c_{k}": ["", ""] for k in ("dep", "mun", "cc", "asunto", "mensaje")}
    c.post("/paso/6/correo/contactos", data={**vacios, "c_nombre": [f[0] for f in filas], "c_reg": ["*", "*"], "c_para": [f[1] for f in filas], "accion": "guardar"})
    _sesion(c).correo.update(forma=forma, formato="csv")


class OutlookFalso:
    """Falla con el correo de Amalfi mientras ``roto`` sea verdadero."""
    enviados, roto = [], True

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def enviar(self, msg):
        if OutlookFalso.roto and "amalfi" in msg["To"]:
            raise RuntimeError("(-2147352567, 'Exception occurred.', falla al adjuntar)")
        OutlookFalso.enviados.append(msg["To"])
        return "Enviado"


def test_un_correo_que_falla_no_detiene_los_demas_y_se_reintenta_solo_ese(c, monkeypatch):
    monkeypatch.setattr(E, "EnviadorOutlook", OutlookFalso)
    OutlookFalso.enviados, OutlookFalso.roto = [], True
    _dos_contactos(c)
    r = c.post("/paso/6/correo/enviar", data={"id": ["Amalfi|*", "Bello|*"]}, follow_redirects=True)
    h = _texto(r)
    assert OutlookFalso.enviados == ["bello@ejemplo.co"] and "Atención: 1 de 2 correo(s) enviados; 1 con problema" in _aviso(r)[1]
    assert "Correos que no salieron" in h and "El último intento falló" in h and 'value="Amalfi|*"' in h and 'value="Bello|*"' not in h
    OutlookFalso.roto = False
    r = c.post("/paso/6/correo/enviar", data={"id": ["Amalfi|*"]}, follow_redirects=True)
    assert OutlookFalso.enviados == ["bello@ejemplo.co", "amalfi@ejemplo.co"] and "Listo: 1 de 1 correo(s) enviados." in _aviso(r)[1]
    assert c.get("/paso/6/correo/revisar?reintentar=1").status_code == 302             # ya no queda ninguno por reintentar


def test_se_avisa_de_los_correos_cuyo_contacto_cambio_y_del_registro_que_no_se_escribio(c, monkeypatch):
    monkeypatch.setattr(E, "EnviadorOutlook", OutlookFalso)
    OutlookFalso.roto = False
    _dos_contactos(c)
    monkeypatch.setattr(E, "anotar_registro", lambda *a: False)
    texto = _aviso(c.post("/paso/6/correo/enviar", data={"id": ["Bello|*", "Amalfi|-"]}, follow_redirects=True))[1]
    assert "1 no se envió porque su contacto cambió" in texto and "No se pudo escribir el registro" in texto


@pytest.mark.parametrize("cambio, dice", [({"clave": "contraseña"}, "«ñ»"), ({"host": "host..malo"}, "No se pudo conectar con host..malo")])
def test_smtp_con_datos_que_antes_daban_pagina_blanca(c, monkeypatch, cambio, dice):
    _dos_contactos(c, "smtp")
    aj = {"host": "smtp.ejemplo.co", "usuario": "yo@ejemplo.co", "clave": "x", **cambio}
    if "clave" in cambio:
        falso = types.SimpleNamespace(ehlo=lambda: None, starttls=lambda context: None, quit=lambda: None, login=lambda u, k: k.encode("ascii"))
        monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: falso)
    _sesion(c).correo.update(host=aj["host"], usuario=aj["usuario"]); _sesion(c).clave_smtp = aj["clave"]
    r = c.post("/paso/6/correo/enviar", data={"id": ["Bello|*"]}, follow_redirects=True)
    assert r.status_code == 200 and dice in _aviso(r)[1] and "contraseña" not in _aviso(r)[1].split("Código")[0].replace("contraseña de aplicación", "")


def test_smtp_se_reconecta_si_se_cae_entre_correos(monkeypatch):
    conexiones, enviados = [], []

    class Servidor:
        def __init__(self, *a, **k): conexiones.append(self)
        def ehlo(self): pass
        def starttls(self, context=None): pass
        def login(self, u, k): pass
        def quit(self): pass
        def send_message(self, msg):
            if len(conexiones) == 1:
                raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
            enviados.append(msg)
            return {"malo@ejemplo.co": (550, b"no existe")}
    monkeypatch.setattr(smtplib, "SMTP", Servidor)
    with E.EnviadorSMTP("h", 587, "u", "k") as e:
        with pytest.raises(E.ErrorEnvio, match="antes de repetirlo"):
            e.enviar("uno")
        assert e.enviar("dos") == "Enviado en parte (el servidor no aceptó: malo@ejemplo.co)"
    assert len(conexiones) == 2 and enviados == ["dos"]            # el que se cortó no se repite solo: pudo haber salido


def test_ajustes_de_correo_danados_no_impiden_abrir_el_paso_6(c, carpeta_config):
    (carpeta_config / "correo.json").write_text('{"puerto": "abc", "forma": "otra"}', encoding="utf-8")
    s = _sesion(c); s.contactos = None
    assert c.get("/paso/6").status_code == 200 and s.correo["puerto"] == 587


# ------------------------------------------------------------------ datos personales y registro para TI
CSV_MALO = (b"TIPO_IDENTIFICACION,NUMERO_IDENTIFICACION,ESTADO\n" + b"CC,1000000001,AC\n" * 60_000
            + b"CC,1099999999,AC,MARIA PEREZ\n" + b"CC,1000000003,AC\n")


@pytest.mark.parametrize("desde_disco", [True, False])
def test_una_fila_mala_no_muestra_ni_registra_datos_del_afiliado(c, carpeta_config, monkeypatch, tmp_path, desde_disco):
    if desde_disco:
        ruta = tmp_path / "mala.csv"; ruta.write_bytes(CSV_MALO)
        monkeypatch.setitem(m.ESCRITORIO, "abrir", lambda varios=False: [str(ruta)])
        r = c.post("/paso/1/abrir", data={"que": "nac"}, follow_redirects=True)
    else:
        r = c.post("/paso/1/subir", data={"nacional": (io.BytesIO(CSV_MALO), "mala.csv")}, content_type="multipart/form-data", follow_redirects=True)
    assert "La fila 60.002 tiene 4 columnas y se esperaban 3" in _aviso(r)[1]
    registro = (carpeta_config / X.ARCHIVO_REGISTRO).read_text(encoding="utf-8-sig")
    for dato in ("1099999999", "MARIA PEREZ"):
        assert dato not in _texto(r) and dato not in registro


def test_registro_sirve_a_ti_y_no_lleva_datos_personales(c, carpeta_config, monkeypatch):
    monkeypatch.setattr(P, "cruzar", _lanza(RuntimeError("CC 1099999999 MARIA PEREZ maria@ejemplo.co clave=secreta")))
    h = _pantalla_de_error(c.post("/paso/2/ejecutar", data={"llave": "tipo_numero"}), 500)
    codigo = re.search(r"INESPERADO-[0-9A-F]{6}", h).group(0)
    datos = c.get("/registro_errores.csv").data
    fila = pd.read_csv(io.BytesIO(datos), dtype=str).iloc[-1]
    assert list(fila.index) == X.COLUMNAS and fila["CODIGO"] == codigo                  # el mismo código que ve la persona
    assert fila["PASO"] == "2" and fila["TIPO"] == "RuntimeError" and "ejecutar_2" in fila["LUGAR"] and "app.py:" in fila["LUGAR"]
    for dato in ("1099999999", "MARIA", "maria@", "secreta"):
        assert dato not in h and dato.encode() not in datos


def test_registro_no_crece_sin_limite_y_nunca_causa_otro_error(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "MAX_BYTES", 300)
    for _ in range(8):
        assert X.anotar(tmp_path, X.ficha(ValueError("x"), "PRUEBA"))
    assert {p.name for p in tmp_path.iterdir()} == {X.ARCHIVO_REGISTRO, "registro_errores_anterior.csv"}
    (tmp_path / "archivo").write_text("x")
    assert X.anotar(tmp_path / "archivo" / "dentro", X.ficha(ValueError("x"), "PRUEBA")) is False


def test_tabla_pequena_mala_se_explica():
    with pytest.raises(X.ErrorArchivo, match="No es un archivo de Excel"):
        L.leer_tabla("reglas.xlsx", b"nada")


# ------------------------------------------------------------------ ventana de escritorio
def test_cerrar_pide_confirmacion_solo_con_datos_cargados(c, monkeypatch):
    avisos = []
    monkeypatch.setitem(m.ESCRITORIO, "trabajo", avisos.append)
    c.get("/paso/1"); c.post("/limpiar")
    assert avisos == [True, False]


def test_si_la_aplicacion_no_abre_lo_dice_y_lo_registra(monkeypatch, carpeta_config):
    import escritorio
    dichos = []
    monkeypatch.setattr(escritorio, "_mostrar_fallo", dichos.append)
    monkeypatch.setattr(escritorio, "main", _lanza(ModuleNotFoundError("No module named 'webview'")))
    with pytest.raises(SystemExit):
        escritorio.arrancar()
    assert "Falta instalar un componente" in dichos[0] and "ARRANQUE-" in dichos[0]
    assert "ModuleNotFoundError" in (carpeta_config / X.ARCHIVO_REGISTRO).read_text(encoding="utf-8-sig")
