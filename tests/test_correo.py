"""Envío por correo de los archivos por municipio, con datos ficticios y sin conectarse a ningún servidor real."""
import email
import io
import re
import zipfile
from email import policy

import pandas as pd
import pytest

from cruce import correo as E
from test_web import EST, subir


# ------------------------------------------------------------------ piezas puras
def test_lista_correos_y_campos():
    assert E.lista_correos("a@x.co; b@y.gov.co, a@x.co  malo") == (["a@x.co", "b@y.gov.co"], ["malo"])
    assert E.lista_correos("") == ([], [])
    campos = E.campos_del_correo("Amalfi", "05", ["SUBSIDIADO", "CONTRIBUTIVO"], ["BD SUBSIDIADO - AMALFI X"], 1234)
    assert campos["regimen"] == "subsidiado y contributivo" and campos["afiliados"] == "1.234"
    assert E.rellenar("Cruce {municipio} {regimen} {desconocido} {", campos) == "Cruce Amalfi subsidiado y contributivo {desconocido} {"
    assert E.una_linea("hola\r\nBcc: otro@x.co") == "hola Bcc: otro@x.co"


def test_buscar_contacto_por_codigo_nombre_y_regimen():
    libreta = [E.contacto("05", "31", "Amalfi", "*", "amalfi@x.co"),
               E.contacto("05", "031", "Amalfi", "SUBSIDIADO", "subsidiado@x.co"),
               E.contacto("", "", "Itagüí", "", "itagui@x.co")]
    assert E.buscar_contacto(libreta, "05", "031", "Amalfi", "SUBSIDIADO")["para"] == "subsidiado@x.co"
    assert E.buscar_contacto(libreta, "05", "031", "Amalfi", "CONTRIBUTIVO")["para"] == "amalfi@x.co"
    assert E.buscar_contacto(libreta, "05", "360", "ITAGUI ", "SUBSIDIADO")["para"] == "itagui@x.co"   # sin código: por nombre
    assert E.buscar_contacto(libreta, "05", "001", "Medellín", "SUBSIDIADO") is None


def test_libreta_csv_ida_y_vuelta():
    libreta = [E.contacto("05", "031", "Amalfí", "SUBSIDIADO", "a@x.co; b@x.co", "c@x.co", "Asunto", "Línea 1\nLínea 2")]
    datos = E.contactos_a_csv(libreta)
    df = pd.read_csv(io.BytesIO(datos), dtype=str, keep_default_na=False)
    assert list(df.columns) == E.COLUMNAS_CONTACTOS
    assert E.contactos_desde_filas(df.to_dict("records")) == libreta


def test_borrador_eml_lleva_adjuntos_y_x_unsent():
    m = E.armar_mensaje("yo@coosalud.com", ["a@x.co"], ["c@x.co"], "Asunto\nraro", "Hola", [("BD A.xlsx", b"123", "application/vnd.ms-excel")], borrador=True)
    leido = email.message_from_bytes(m.as_bytes(), policy=policy.default)
    assert leido["X-Unsent"] == "1" and leido["Subject"] == "Asunto raro" and leido["Cc"] == "c@x.co"
    assert [a.get_filename() for a in leido.iter_attachments()] == ["BD A.xlsx"]


def test_config_nunca_guarda_la_clave(tmp_path):
    E.guardar_config(tmp_path, [E.contacto("05", "031", "Amalfi", "*", "a@x.co")], {"asunto": "x", "clave": "secreta"})
    assert "secreta" not in (tmp_path / "correo.json").read_text(encoding="utf-8")
    (tmp_path / "correo.json").write_text('{"clave": "a mano", "host": "h"}', encoding="utf-8")
    contactos, ajustes = E.cargar_config(tmp_path)
    assert ajustes == {"host": "h"} and contactos[0]["mun"] == "031"


# ------------------------------------------------------------------ por la parte web
@pytest.fixture()
def cli5(tmp_path, monkeypatch):
    monkeypatch.setenv("CRUCE_CARPETA_CONFIG", str(tmp_path))
    import app as m
    m.CLAVE = ""
    m.app.config["TESTING"] = True
    c = m.app.test_client()
    subir(c); c.post("/paso/1/continuar", data={"estado": EST, "deps": "05,17,27"}); c.post("/paso/2/ejecutar", data={"llave": "tipo_numero"})
    c.post("/paso/3/accion", data={"accion": "ejecutar", "aplicar": "1"})
    c.post("/paso/4/accion", data={"accion": "ejecutar", "fecha_ref": "2026-10-15", "excluir_cn": "1", "d_tipo": ["CC", "TI", "RC", "CN"],
                                   "d_min": ["18", "7", "0", ""], "d_max": ["120", "17", "6", ""], "d_dias": ["", "", "", "90"]})
    yield c
    c.post("/limpiar")


def _libreta(c, filas):
    datos = {f"c_{k}": [f.get(k, "") for f in filas] for k in ("dep", "mun", "nombre", "reg", "para", "cc", "asunto", "mensaje")}
    return c.post("/paso/6/correo/contactos", data={**datos, "accion": "guardar"}, follow_redirects=True)


def _forma(c, forma, **extra):
    return c.post("/paso/6/correo/ajustes", data={"forma": forma, "formato": "xlsx", "asunto": "Cruce {municipio} {regimen}",
                                                  "mensaje": "Hola {municipio}:\n{archivos}", **extra}, follow_redirects=True)


def test_resumen_y_descargas_en_pestanas_separadas(cli5):
    h = cli5.get("/paso/5").get_data(as_text=True)
    assert "<h1>Resumen</h1>" in h and "Descargas y envíos</span>" in h and "Afiliados en la base depurada" in h
    assert "Descargar todo (ZIP)" not in h and 'name="c_para"' not in h
    h = cli5.get("/paso/6").get_data(as_text=True)
    assert "Descargar todo (ZIP)" in h and 'name="c_para"' in h and 'name="asunto"' in h and 'id="registro"' in h
    assert cli5.get("/paso/6/correo").headers["Location"].endswith("/paso/6#envios")


def test_pantalla_libreta_y_vista_previa(cli5, tmp_path):
    h = cli5.get("/paso/6").get_data(as_text=True)
    assert "Revisar y enviar" in h and "Enviar por correo a Amalfi" in h
    assert "Falta el correo" in h and h.count('name="c_para"') >= 20      # municipios sin correo, listos para llenar
    h = _libreta(cli5, [{"dep": "05", "mun": "031", "nombre": "Amalfi", "reg": "*", "para": "amalfi@ejemplo.co"},
                        {"nombre": "Bello", "para": "malo"}]).get_data(as_text=True)
    assert "Revise estos correos: malo" in h
    assert (tmp_path / "contactos_municipios.csv").exists()                                # queda para el próximo mes
    _forma(cli5, "eml")
    h = cli5.get("/paso/6/correo/revisar?municipio=Amalfi").get_data(as_text=True)
    assert "amalfi@ejemplo.co" in h and "Cruce Amalfi contributivo y subsidiado" in h and "BD SUBSIDIADO - AMALFI" in h
    h = cli5.get("/paso/6/correo/revisar").get_data(as_text=True)
    assert "Correo no válido: malo" in h
    assert cli5.get("/paso/6/correo/revisar?id=nada").status_code == 404


def test_los_cambios_se_guardan_solos(cli5, tmp_path):
    filas = {f"c_{k}": ["", "", ""] for k in ("dep", "mun", "cc", "asunto", "mensaje")}
    filas |= {"c_nombre": ["Amalfi", "Bello", "Nechí"], "c_reg": ["*"] * 3, "c_para": ["amalfi@ejemplo.co", "malo", ""]}
    r = cli5.post("/paso/6/correo/contactos", data={**filas, "accion": "auto"})
    assert r.get_json() == {"error": None, "filas": ["", "Correo no válido: malo", "Falta el correo"]}
    assert "amalfi@ejemplo.co" in (tmp_path / "contactos_municipios.csv").read_text(encoding="utf-8-sig")
    r = cli5.post("/paso/6/correo/ajustes", data={"asunto": "Nuevo {municipio}", "mensaje": "Hola", "forma": "eml", "accion": "auto"})
    assert r.get_json() == {"error": None} and "Nuevo {municipio}" in (tmp_path / "correo.json").read_text(encoding="utf-8")
    r = cli5.post("/paso/6/correo/contactos", data={**filas, "accion": "revisar"})             # guarda y pasa a la vista previa
    assert r.headers["Location"].endswith("/paso/6/correo/revisar")


def test_borradores_eml_y_registro(cli5, tmp_path):
    _libreta(cli5, [{"dep": "05", "mun": "031", "nombre": "Amalfi", "para": "amalfi@ejemplo.co"},
                    {"nombre": "Medellín", "reg": "SUBSIDIADO", "para": "med-sub@ejemplo.co"}])
    _forma(cli5, "eml")
    r = cli5.post("/paso/6/correo/enviar", data={"id": ["Amalfi|*"]})
    assert r.headers["Content-Disposition"].startswith("attachment") and ".eml" in r.headers["Content-Disposition"]
    msg = email.message_from_bytes(r.data, policy=policy.default)
    assert msg["To"] == "amalfi@ejemplo.co" and msg["X-Unsent"] == "1"
    adjuntos = list(msg.iter_attachments())
    assert len(adjuntos) == 2 and all(a.get_filename().startswith("BD ") for a in adjuntos)
    total = sum(len(pd.read_excel(io.BytesIO(a.get_content()), dtype=str)) for a in adjuntos)
    assert total == 23
    # Medellín tiene contacto solo para subsidiado: el contributivo queda aparte, sin correo
    h = cli5.get("/paso/6").get_data(as_text=True)
    assert "med-sub@ejemplo.co" in h and "Borrador .eml descargado" in h
    r = cli5.post("/paso/6/correo/enviar", data={"id": ["Amalfi|*", "Medellín|SUBSIDIADO", "Medellín|-"]})
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        assert len(z.namelist()) == 2
    registro = pd.read_csv(io.BytesIO(cli5.get("/registro_envios.csv").data), dtype=str)
    assert len(registro) == 3 and set(registro["MUNICIPIO"]) == {"Amalfi", "Medellín"}


class SMTPFalso:
    enviados, logins = [], []

    def __init__(self, host, puerto, timeout=None):
        self.host = host

    def ehlo(self): pass
    def starttls(self, context=None): pass
    def quit(self): pass

    def login(self, usuario, clave):
        if clave != "buena":
            import smtplib
            raise smtplib.SMTPAuthenticationError(535, b"5.7.139 Authentication unsuccessful")
        SMTPFalso.logins.append(usuario)

    def send_message(self, m):
        SMTPFalso.enviados.append(m)


def test_envio_smtp_a_todos(cli5, tmp_path, monkeypatch):
    monkeypatch.setattr(E.smtplib, "SMTP", SMTPFalso)
    SMTPFalso.enviados, SMTPFalso.logins = [], []
    _libreta(cli5, [{"nombre": "Amalfi", "para": "amalfi@ejemplo.co", "cc": "jefe@ejemplo.co"},
                    {"nombre": "Bello", "para": "bello@ejemplo.co", "asunto": "Propio de {municipio}"}])
    h = _forma(cli5, "smtp", host="smtp.office365.com", puerto="587", usuario="yo@coosalud.com", clave="mala", accion="probar").get_data(as_text=True)
    assert "Authentication unsuccessful" in h and "SMTP autenticado" in h
    _forma(cli5, "smtp", host="smtp.office365.com", puerto="587", usuario="yo@coosalud.com", clave="buena", zip="1")
    assert "buena" not in (tmp_path / "correo.json").read_text(encoding="utf-8")         # la clave no se guarda en el disco
    h = cli5.get("/paso/6/correo/revisar").get_data(as_text=True)
    ids = [i for i in ("Amalfi|*", "Bello|*") if f'value="{i}"' in h]
    assert len(ids) == 2
    h = cli5.post("/paso/6/correo/enviar", data={"id": ids + ["Caucasia|-"]}, follow_redirects=True).get_data(as_text=True)
    assert "Listo: 2 de 2 correo(s) enviados." in h
    assert SMTPFalso.logins == ["yo@coosalud.com"]                                      # una sola conexión para todos
    por_destino = {m["To"]: m for m in SMTPFalso.enviados}
    assert por_destino["amalfi@ejemplo.co"]["Cc"] == "jefe@ejemplo.co"
    assert por_destino["bello@ejemplo.co"]["Subject"] == "Propio de Bello"
    adj = list(por_destino["amalfi@ejemplo.co"].iter_attachments())
    assert len(adj) == 1 and adj[0].get_filename().endswith(".zip")
    # ya enviados: en «enviar a todos» salen sin marcar para no repetirlos
    h = cli5.get("/paso/6/correo/revisar").get_data(as_text=True)
    assert re.search(r'value="Amalfi\|\*"\s*>', h) and "ya enviado" in h


def test_outlook_del_equipo_adjunta_y_envia_o_guarda(monkeypatch, tmp_path):
    """Outlook clásico de Windows, simulado: se crean los correos con sus adjuntos y se envían o quedan en Borradores."""
    import sys
    import types
    hechos = []

    class Correo:
        def __init__(self):
            self.adjuntos = []
            self.Attachments = types.SimpleNamespace(Add=lambda ruta: self.adjuntos.append(open(ruta, "rb").read()))
        def Send(self): hechos.append(("enviado", self.To, self.Subject, self.adjuntos))
        def Save(self): hechos.append(("borrador", self.To, self.Subject, self.adjuntos))

    cliente = types.SimpleNamespace(Dispatch=lambda nombre: types.SimpleNamespace(CreateItem=lambda tipo: Correo()))
    monkeypatch.setitem(sys.modules, "win32com", types.SimpleNamespace(client=cliente))
    monkeypatch.setitem(sys.modules, "win32com.client", cliente)
    monkeypatch.setitem(sys.modules, "pythoncom", types.SimpleNamespace(CoInitialize=lambda: None))
    m = E.armar_mensaje("", ["a@x.co", "b@x.co"], [], "Asunto", "Hola", [("BD A.xlsx", b"datos", "application/zip")])
    with E.EnviadorOutlook(carpeta_apoyo=str(tmp_path)) as o:
        assert o.enviar(m) == "Enviado"
    with E.EnviadorOutlook(borrador=True, carpeta_apoyo=str(tmp_path)) as o:
        assert o.enviar(m) == "En Borradores de Outlook"
    assert hechos == [("enviado", "a@x.co; b@x.co", "Asunto", [b"datos"]), ("borrador", "a@x.co; b@x.co", "Asunto", [b"datos"])]
    assert list(tmp_path.iterdir()) == []                  # el adjunto de apoyo se borra enseguida


def test_outlook_de_mac_con_applescript(monkeypatch, tmp_path):
    """En Mac se usa AppleScript: los datos van como argumentos (nunca dentro del script) y el cuerpo va en HTML."""
    import subprocess
    import types
    llamadas = []

    def correr(cmd, input=None, **k):
        archivos = [a[5:] for a in cmd if a.startswith("file:")]
        llamadas.append((cmd, input, [open(p, "rb").read() for p in archivos]))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(E.sys, "platform", "darwin")
    monkeypatch.setattr(E, "outlook_disponible", lambda: True)
    monkeypatch.setattr(subprocess, "run", correr)
    m = E.armar_mensaje("", ["a@x.co"], ["c@x.co"], 'Asunto "raro"', "Hola <b>\nlínea 2", [("BD A.xlsx", b"datos", "application/zip")])
    with E.EnviadorOutlook(borrador=True, carpeta_apoyo=str(tmp_path)) as o:
        assert o.enviar(m) == "En Borradores de Outlook"
    cmd, script, adjuntos = llamadas[0]
    assert cmd[:2] == ["osascript", "-"] and cmd[2] == 'Asunto "raro"' and cmd[4] == "borrador"
    assert "Hola &lt;b&gt;<br>línea 2" in cmd[3] and "to:a@x.co" in cmd and "cc:c@x.co" in cmd
    assert 'Asunto "raro"' not in script and adjuntos == [b"datos"]
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="execution error: Not authorized (-1743)"))
    with E.EnviadorOutlook(carpeta_apoyo=str(tmp_path)) as o:
        with pytest.raises(E.ErrorEnvio, match="Automatización"):
            o.enviar(m)
