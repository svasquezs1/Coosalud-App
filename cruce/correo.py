"""Envío por correo de los archivos por municipio (paso 6).

Piezas puras y fáciles de probar:
- la libreta de contactos (municipio [+ régimen] -> correos, con asunto y mensaje propios opcionales),
- la plantilla del mensaje con campos que se llenan solos ({municipio}, {regimen}, {fecha}...),
- el armado del correo con sus adjuntos, y
- tres formas de enviarlo:
  * ``outlook``: el Outlook de escritorio de este equipo (Windows: Outlook clásico; Mac: Outlook heredado). No pide
    clave: sale de la cuenta con la que Outlook ya está abierto y queda en «Elementos enviados», o se deja en
    «Borradores» para revisarlo.
  * ``smtp``: una cuenta de correo por SMTP (Outlook / Office 365: smtp.office365.com, puerto 587). La clave solo
    vive en la memoria de la sesión (o en la variable CRUCE_SMTP_CLAVE): nunca se escribe en el disco.
  * ``eml``: borradores .eml (uno por correo, con los adjuntos) que se abren con doble clic en Outlook y se envían
    desde ahí. Sirve en cualquier equipo.

Lo que se guarda en el equipo (para no volver a escribirlo cada mes) va en la carpeta de configuración
(CRUCE_CARPETA_CONFIG o ~/.cruce_coosalud): la libreta, la plantilla, los datos de conexión SIN la clave y el
registro de envíos. Ninguno de esos archivos contiene datos de afiliados."""
from __future__ import annotations
import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import smtplib
import ssl
import sys
import unicodedata
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

COLUMNAS_CONTACTOS = ["DEPARTAMENTO", "MUNICIPIO", "NOMBRE", "REGIMEN", "PARA", "CC", "ASUNTO", "MENSAJE"]
COLUMNAS_REGISTRO = ["FECHA", "MUNICIPIO", "REGIMEN", "PARA", "CC", "ASUNTO", "ARCHIVOS", "AFILIADOS", "FORMA", "ESTADO", "DETALLE"]

ASUNTO_POR_DEFECTO = "Base de afiliados Coosalud - {municipio} - {regimen} - corte {fecha}"
MENSAJE_POR_DEFECTO = (
    "Buen día,\n\n"
    "Adjuntamos la base de afiliados de {municipio} (régimen {regimen}) con corte al {fecha}: "
    "{n_archivos} archivo(s), {afiliados} afiliado(s).\n\n"
    "Archivos adjuntos:\n{archivos}\n\n"
    "Esta información contiene datos personales protegidos por la Ley 1581 de 2012: úsela solo para los fines "
    "autorizados y no la reenvíe.\n\n"
    "Cordialmente,\n")
CAMPOS = {"municipio": "Nombre del municipio", "departamento": "Código del departamento", "regimen": "Régimen(es) del correo",
          "fecha": "Fecha de hoy (corte)", "afiliados": "Afiliados en los archivos", "n_archivos": "Cuántos archivos van",
          "archivos": "Lista de los archivos adjuntos"}

NOMBRES_CAMPOS = {"municipio": "Municipio", "departamento": "Departamento", "regimen": "Régimen", "fecha": "Fecha",
                  "afiliados": "Afiliados", "n_archivos": "Número de archivos", "archivos": "Lista de archivos"}

SMTP_POR_DEFECTO = {"host": "smtp.office365.com", "puerto": 587, "usuario": "", "remitente": ""}
MAX_MB_POR_DEFECTO = float(os.environ.get("CRUCE_CORREO_MAX_MB", "20") or 20)   # Outlook / Office 365 rechaza correos más grandes

_CORREO = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$")


# ------------------------------------------------------------------ textos
def normalizar(texto) -> str:
    """Para comparar nombres de municipio: sin tildes, en mayúsculas y con un solo espacio («Amalfí » = «AMALFI»)."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t).strip().upper()


def lista_correos(texto) -> tuple[list[str], list[str]]:
    """«a@x.co; b@y.co, malo» -> (válidos, inválidos). Se separa por punto y coma, coma o espacios."""
    validos, invalidos = [], []
    for c in re.split(r"[;,\s]+", str(texto or "").strip()):
        if not c:
            continue
        (validos if _CORREO.match(c) else invalidos).append(c)
    return list(dict.fromkeys(validos)), invalidos


def rellenar(texto: str, campos: dict) -> str:
    """Cambia {campo} por su valor. Lo que no sea un campo conocido se deja como está (no falla con llaves sueltas)."""
    return re.sub(r"\{(\w+)\}", lambda m: str(campos[m.group(1)]) if m.group(1) in campos else m.group(0), str(texto or ""))


def una_linea(texto: str) -> str:
    """El asunto va en una sola línea (un salto de línea en una cabecera de correo no es válido)."""
    return re.sub(r"[\r\n\t]+", " ", str(texto or "")).strip()


# ------------------------------------------------------------------ libreta de contactos
def _codigo(valor, ancho: int) -> str:
    v = str(valor or "").strip()
    return v.zfill(ancho) if v.isdigit() else v


def contacto(dep="", mun="", nombre="", reg="*", para="", cc="", asunto="", mensaje="") -> dict:
    return dict(dep=_codigo(dep, 2), mun=_codigo(mun, 3), nombre=str(nombre or "").strip(),
                reg=(str(reg or "").strip().upper() or "*"), para=str(para or "").strip(), cc=str(cc or "").strip(),
                asunto=una_linea(asunto), mensaje=str(mensaje or "").replace("\r\n", "\n").strip())


def contactos_desde_filas(filas) -> list[dict]:
    """Filas de un CSV/Excel (columnas COLUMNAS_CONTACTOS, mayúsculas o minúsculas) -> libreta. Se ignoran las filas
    sin municipio (ni código ni nombre)."""
    salida = []
    for f in filas:
        f = {str(k or "").strip().upper(): ("" if v is None or v != v else str(v)) for k, v in dict(f).items()}
        c = contacto(f.get("DEPARTAMENTO"), f.get("MUNICIPIO"), f.get("NOMBRE"), f.get("REGIMEN"), f.get("PARA") or f.get("CORREO"),
                     f.get("CC"), f.get("ASUNTO"), f.get("MENSAJE"))
        if c["mun"] or c["nombre"]:
            salida.append(c)
    return salida


def contactos_a_csv(contactos: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNAS_CONTACTOS)
    for c in contactos:
        w.writerow([c["dep"], c["mun"], c["nombre"], c["reg"], c["para"], c["cc"], c["asunto"], c["mensaje"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def buscar_contacto(contactos: list[dict], dep: str, mun: str, nombre: str, regimen: str) -> dict | None:
    """Contacto para un municipio y régimen: primero el del régimen exacto, luego el de «*». Se busca por código
    (departamento + municipio) y, si la fila no trae código, por nombre."""
    def es_municipio(c):
        if c["mun"]:
            return c["mun"] == mun and (not c["dep"] or c["dep"] == dep)
        return normalizar(c["nombre"]) == normalizar(nombre)
    del_municipio = [c for c in contactos if es_municipio(c)]
    for reg in (regimen.upper(), "*"):
        for c in del_municipio:
            if c["reg"] == reg:
                return c
    return None


# ------------------------------------------------------------------ armar el correo
def campos_del_correo(municipio: str, departamento: str, regimenes: list[str], archivos: list[str], afiliados: int,
                      fecha: dt.date | None = None) -> dict:
    regs = [r.lower() for r in dict.fromkeys(regimenes) if r]
    return {"municipio": municipio, "departamento": departamento,
            "regimen": " y ".join(regs) if len(regs) <= 2 else ", ".join(regs[:-1]) + " y " + regs[-1],
            "fecha": (fecha or dt.date.today()).strftime("%d/%m/%Y"), "afiliados": f"{int(afiliados):,}".replace(",", "."),
            "n_archivos": len(archivos), "archivos": "\n".join(f"- {a}" for a in archivos)}


def armar_mensaje(remitente: str, para: list[str], cc: list[str], asunto: str, cuerpo: str,
                  adjuntos: list[tuple[str, bytes, str]], borrador: bool = False, nombre_remitente: str = "") -> EmailMessage:
    """Correo listo para enviar. Con ``borrador``, Outlook lo abre como un correo nuevo sin enviar (cabecera X-Unsent)."""
    m = EmailMessage()
    if remitente:
        m["From"] = formataddr((nombre_remitente, remitente)) if nombre_remitente else remitente
    m["To"] = ", ".join(para)
    if cc:
        m["Cc"] = ", ".join(cc)
    m["Subject"] = una_linea(asunto)
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=(remitente.split("@")[-1] if "@" in remitente else None))
    if borrador:
        m["X-Unsent"] = "1"
    m.set_content(cuerpo)
    for nombre, datos, mime in adjuntos:
        principal, _, sub = (mime.split(";")[0].strip() or "application/octet-stream").partition("/")
        m.add_attachment(datos, maintype=principal, subtype=sub or "octet-stream", filename=nombre)
    return m


def peso_mb(adjuntos: list[tuple[str, bytes, str]]) -> float:
    return sum(len(d) for _, d, _ in adjuntos) / 1024 / 1024


# ------------------------------------------------------------------ formas de enviar
class ErrorEnvio(Exception):
    """Error explicado en palabras sencillas para mostrar en pantalla."""


class EnviadorSMTP:
    """Una sola conexión para todos los correos del envío. Uso: ``with EnviadorSMTP(...) as e: e.enviar(msg)``."""
    forma = "Cuenta de correo (SMTP)"

    def __init__(self, host: str, puerto: int, usuario: str, clave: str, timeout: int = 60):
        self.host, self.puerto, self.usuario, self.clave, self.timeout = host.strip(), int(puerto), usuario.strip(), clave, timeout
        self._smtp = None

    def __enter__(self):
        if not self.host or not self.usuario or not self.clave:
            raise ErrorEnvio("Falta el servidor, el usuario o la clave de la cuenta de correo.")
        self._conectar()
        return self

    def _conectar(self) -> None:
        contexto = ssl.create_default_context()
        try:
            if self.puerto == 465:
                self._smtp = smtplib.SMTP_SSL(self.host, self.puerto, timeout=self.timeout, context=contexto)
            else:
                self._smtp = smtplib.SMTP(self.host, self.puerto, timeout=self.timeout)
                self._smtp.ehlo()
                self._smtp.starttls(context=contexto)
                self._smtp.ehlo()
        except (OSError, smtplib.SMTPException, ValueError, OverflowError) as e:      # ValueError: nombre de servidor mal escrito
            self._cerrar()
            raise ErrorEnvio(f"No se pudo conectar con {self.host}:{self.puerto}. Revise el servidor, el puerto y la red. "
                             f"Detalle: {_detalle(e)}") from e
        try:
            self._smtp.login(self.usuario, self.clave)
        except UnicodeError:
            self._cerrar()
            raise ErrorEnvio("El correo o la clave tiene una «ñ», una tilde u otro carácter que este tipo de envío no admite. Cambie la clave, "
                             "o envíe con el Outlook de escritorio o los borradores .eml.") from None      # el error original trae la clave
        except smtplib.SMTPAuthenticationError as e:
            self._cerrar()
            raise ErrorEnvio("El servidor rechazó el usuario o la clave. En Outlook / Office 365 el área de TI debe tener "
                             "activado «SMTP autenticado» para su buzón (Microsoft lo apaga por defecto desde finales de 2026) y, "
                             "si usa verificación en dos pasos, se necesita una contraseña de aplicación. "
                             f"Detalle: {_detalle(e)}") from e
        except (OSError, smtplib.SMTPException) as e:
            self._cerrar()
            raise ErrorEnvio(f"El servidor {self.host} no dejó iniciar sesión. Detalle: {_detalle(e)}") from e

    def enviar(self, mensaje: EmailMessage) -> str:
        if self._smtp is None:                # la conexión se cortó en el correo anterior: se abre otra para este
            self._conectar()
        try:
            rechazados = self._smtp.send_message(mensaje)
        except (smtplib.SMTPServerDisconnected, OSError) as e:
            self._cerrar()
            raise ErrorEnvio("Se cortó la conexión con el servidor mientras se enviaba. Revise en «Enviados» de su correo si alcanzó a "
                             f"salir antes de repetirlo. Detalle: {_detalle(e)}") from e
        except (smtplib.SMTPException, ValueError) as e:
            raise ErrorEnvio(f"El servidor no aceptó el correo: {_detalle(e)}") from e
        return f"Enviado en parte (el servidor no aceptó: {', '.join(rechazados)})" if rechazados else "Enviado"

    def _cerrar(self):
        if self._smtp is not None:
            try:
                self._smtp.quit()
            except Exception:
                pass
            self._smtp = None

    def __exit__(self, *_):
        self._cerrar()


def outlook_disponible() -> bool:
    """Outlook de escritorio que otro programa puede manejar:
    - Windows: Outlook clásico, con pywin32 (el «nuevo Outlook» de Windows no lo permite).
    - Mac: Outlook con AppleScript. Solo funciona con el Outlook «heredado» (Legacy Outlook): Microsoft canceló el
      soporte de AppleScript en el «nuevo Outlook» para Mac."""
    if sys.platform == "win32":
        try:
            import win32com.client  # noqa: F401
            return True
        except ImportError:
            return False
    if sys.platform == "darwin":
        return bool(shutil.which("osascript")) and any(os.path.isdir(p) for p in _OUTLOOK_MAC)
    return False


_OUTLOOK_MAC = ("/Applications/Microsoft Outlook.app", os.path.expanduser("~/Applications/Microsoft Outlook.app"))

# Los datos viajan como argumentos (argv), nunca pegados dentro del script: así un asunto o un correo con comillas
# no puede cambiar lo que hace el script.
_APPLESCRIPT = """
on run argv
  set asunto to item 1 of argv
  set cuerpo to item 2 of argv
  set modo to item 3 of argv
  tell application "Microsoft Outlook"
    set m to make new outgoing message with properties {subject:asunto, content:cuerpo}
    repeat with i from 4 to count of argv
      set x to item i of argv
      if x starts with "to:" then
        make new recipient at m with properties {email address:{address:(text 4 thru -1 of x)}}
      else if x starts with "cc:" then
        make new cc recipient at m with properties {email address:{address:(text 4 thru -1 of x)}}
      else if x starts with "file:" then
        make new attachment at m with properties {file:(POSIX file (text 6 thru -1 of x))}
      end if
    end repeat
    if modo is "enviar" then send m
  end tell
end run
"""


def _html(texto: str) -> str:
    """Outlook para Mac recibe el cuerpo en HTML: se escapa el texto y se conservan los saltos de línea."""
    import html
    return ('<div style="font-family:Calibri,Arial,sans-serif;font-size:11pt">'
            + html.escape(texto).replace("\n", "<br>") + "</div>")


class EnviadorOutlook:
    """Usa el Outlook de escritorio abierto en este equipo (Windows o Mac). ``borrador=True`` deja los correos en
    «Borradores» para revisarlos y enviarlos desde Outlook; si no, se envían y quedan en «Elementos enviados»."""

    def __init__(self, borrador: bool = False, carpeta_apoyo: str | None = None):
        self.borrador = borrador
        self.forma = "Outlook de escritorio" + (" (borrador)" if borrador else "")
        self.carpeta_apoyo = carpeta_apoyo
        self.mac = sys.platform == "darwin"
        self._app = None

    def __enter__(self):
        if self.mac:
            if not outlook_disponible():
                raise ErrorEnvio("No se encontró Microsoft Outlook en este Mac.")
            return self
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()          # cada petición llega en un hilo distinto
            self._app = win32com.client.Dispatch("Outlook.Application")
        except Exception as e:
            raise ErrorEnvio("No se pudo abrir Outlook en este equipo. Ábralo, inicie sesión y vuelva a intentarlo "
                             f"(el «nuevo Outlook» no lo permite: use el clásico o los borradores .eml). Detalle: {_detalle(e)}") from e
        return self

    def enviar(self, mensaje: EmailMessage) -> str:
        import tempfile
        # Outlook solo adjunta desde un archivo: se escribe un momento en una carpeta privada y se borra enseguida.
        with tempfile.TemporaryDirectory(dir=self.carpeta_apoyo) as carpeta:
            rutas = []
            for parte in mensaje.iter_attachments():
                ruta = os.path.join(carpeta, os.path.basename(parte.get_filename() or "adjunto"))
                with open(ruta, "wb") as f:
                    f.write(parte.get_content())
                rutas.append(ruta)
            (self._enviar_mac if self.mac else self._enviar_windows)(mensaje, rutas)
        return "En Borradores de Outlook" if self.borrador else "Enviado"

    def _enviar_windows(self, mensaje: EmailMessage, rutas: list[str]) -> None:
        try:
            correo = self._app.CreateItem(0)
            correo.To = "; ".join(_direcciones(mensaje["To"]))
            if mensaje["Cc"]:
                correo.CC = "; ".join(_direcciones(mensaje["Cc"]))
            correo.Subject = str(mensaje["Subject"])
            correo.Body = mensaje.get_body(("plain",)).get_content()
            for ruta in rutas:
                correo.Attachments.Add(ruta)
            if self.borrador:
                correo.Save()
            else:
                correo.Send()
        except Exception as e:
            raise ErrorEnvio(f"Outlook no pudo {'guardar' if self.borrador else 'enviar'} el correo: {_detalle(e)}") from e

    def _enviar_mac(self, mensaje: EmailMessage, rutas: list[str]) -> None:
        import subprocess
        args = [str(mensaje["Subject"]), _html(mensaje.get_body(("plain",)).get_content()), "borrador" if self.borrador else "enviar"]
        args += [f"to:{d}" for d in _direcciones(mensaje["To"])] + [f"cc:{d}" for d in _direcciones(mensaje["Cc"])]
        args += [f"file:{r}" for r in rutas]
        try:
            r = subprocess.run(["osascript", "-", *args], input=_APPLESCRIPT, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:      # su texto trae los argumentos (destinatarios y mensaje): no se muestra
            raise ErrorEnvio("Outlook no respondió en 3 minutos. Mire si Outlook tiene una ventana esperando respuesta y revise «Elementos "
                             "enviados» antes de repetir el correo.") from None
        except OSError as e:
            raise ErrorEnvio(f"No se pudo usar Outlook: {_detalle(e)}") from e
        if r.returncode != 0:
            error = (r.stderr or r.stdout or "").strip()
            if "-1743" in error:
                raise ErrorEnvio("macOS no dio permiso para usar Outlook. Abra Configuración del Sistema > Privacidad y "
                                 "seguridad > Automatización y active «Microsoft Outlook» para esta aplicación (o para Terminal).")
            if "-1728" in error or "-2741" in error or "-10000" in error:
                raise ErrorEnvio("Outlook no aceptó la orden. En Mac solo funciona con el Outlook heredado: en Outlook, "
                                 "menú Outlook > desactive «Nuevo Outlook» (o use los borradores .eml). Detalle: " + error)
            raise ErrorEnvio(f"Outlook no pudo {'guardar' if self.borrador else 'enviar'} el correo: {error}")

    def __exit__(self, *_):
        self._app = None


def _direcciones(cabecera) -> list[str]:
    return [x.strip() for x in str(cabecera or "").split(",") if x.strip()]


def _detalle(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPResponseException):
        texto = e.smtp_error.decode("utf-8", "replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        return f"{e.smtp_code} {texto}".strip()
    return str(e) or e.__class__.__name__


# ------------------------------------------------------------------ lo que se guarda en el equipo (sin datos de afiliados)
def carpeta_config(usuario: str | None = None) -> Path:
    base = os.environ.get("CRUCE_CARPETA_CONFIG", "").strip()
    carpeta = Path(base) if base else Path.home() / ".cruce_coosalud"
    if usuario:      # en el servidor de la empresa, cada persona tiene la suya
        carpeta = carpeta / (re.sub(r"[^A-Za-z0-9._-]+", "_", usuario).strip("._") or "_")
    return carpeta


def cargar_config(carpeta: Path) -> tuple[list[dict] | None, dict]:
    """(libreta o None si no hay, ajustes de plantilla y conexión). Un archivo dañado se trata como si no existiera."""
    contactos = None
    ruta = carpeta / "contactos_municipios.csv"
    if ruta.exists():
        try:
            with open(ruta, newline="", encoding="utf-8-sig") as f:
                contactos = contactos_desde_filas(csv.DictReader(f))
        except (OSError, csv.Error, UnicodeDecodeError):
            contactos = None
    ajustes = {}
    ruta = carpeta / "correo.json"
    if ruta.exists():
        try:
            ajustes = json.loads(ruta.read_text(encoding="utf-8"))
            ajustes = ajustes if isinstance(ajustes, dict) else {}
        except (OSError, ValueError):
            ajustes = {}
    ajustes.pop("clave", None)        # por si alguien la escribió a mano: nunca se usa una clave guardada
    return contactos, ajustes


def guardar_config(carpeta: Path, contactos: list[dict] | None = None, ajustes: dict | None = None) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    if contactos is not None:
        (carpeta / "contactos_municipios.csv").write_bytes(contactos_a_csv(contactos))
    if ajustes is not None:
        limpio = {k: v for k, v in ajustes.items() if k != "clave"}
        (carpeta / "correo.json").write_text(json.dumps(limpio, ensure_ascii=False, indent=2), encoding="utf-8")


def leer_modo(carpeta: Path) -> str:
    try:
        return (carpeta / "modo.json").read_text(encoding="utf-8").strip(' "\n')
    except (OSError, ValueError):
        return ""


def guardar_modo(carpeta: Path, modo: str) -> None:
    """Modo claro u oscuro de la aplicación de escritorio. Si no se puede escribir, solo dura lo que dure la ventana."""
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / "modo.json").write_text(json.dumps(modo), encoding="utf-8")
    except OSError:
        pass


def anotar_registro(carpeta: Path, filas: list[dict]) -> bool:
    """Agrega los envíos al registro del equipo (registro_envios.csv). Si no se puede escribir, el envío no falla:
    devuelve False para avisarle a la persona."""
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / "registro_envios.csv"
        nuevo = not ruta.exists()
        with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS_REGISTRO, extrasaction="ignore")
            if nuevo:
                w.writeheader()
            w.writerows(filas)
        return True
    except OSError:
        return False


def leer_registro(carpeta: Path) -> list[dict]:
    ruta = carpeta / "registro_envios.csv"
    if not ruta.exists():
        return []
    try:
        with open(ruta, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except (OSError, csv.Error, UnicodeDecodeError):
        return []


def registro_a_csv(filas: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNAS_REGISTRO, extrasaction="ignore")
    w.writeheader()
    w.writerows(filas)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
