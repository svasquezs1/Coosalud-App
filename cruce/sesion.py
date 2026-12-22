"""Estado de trabajo de cada persona.

Los datos de cada sesión viven en su propia base DuckDB (ver cruce/motor.py): en memoria o, en la aplicación de
escritorio, con apoyo en una carpeta de trabajo privada. Desaparecen cuando:
- se pulsa «Limpiar todos los datos»,
- se cierra la aplicación (escritorio: es la ÚNICA forma; no hay vencimiento por tiempo), o
- en el navegador, pasan ``INACTIVIDAD_SEGUNDOS`` sin usarla (72 horas por defecto, CRUCE_INACTIVIDAD_HORAS).
  Un hilo revisa cada pocos minutos, así que se borra aunque nadie vuelva a abrir la página."""
from __future__ import annotations
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from . import config as C
from . import motor


def _horas_de_entorno(nombre: str, por_defecto: float) -> float:
    try:
        return float(os.environ.get(nombre, "").strip() or por_defecto)
    except ValueError:
        return por_defecto


# Navegador: 72 horas sin uso. La aplicación de escritorio lo pone en 0 (= nunca vence; se borra al cerrar).
INACTIVIDAD_SEGUNDOS = int(_horas_de_entorno("CRUCE_INACTIVIDAD_HORAS", 72) * 3600)
REVISION_SEGUNDOS = 5 * 60              # cada cuánto el hilo de limpieza busca sesiones vencidas


@dataclass
class Sesion:
    paso_max: int = 1
    ocultar_docs: bool = True
    nac: Optional[motor.Tabla] = None                 # base del nivel nacional
    nac_nombre: str = ""
    nac_orig: list = field(default_factory=list)      # encabezados tal como vienen en el archivo
    nac_headers: list = field(default_factory=list)   # encabezados ya con los alias aplicados
    bdua: dict = field(default_factory=dict)          # nombre -> Tabla
    bdua_orig: dict = field(default_factory=dict)
    bdua_headers: dict = field(default_factory=dict)
    alias: list = field(default_factory=C.alias_columnas_por_defecto)
    estados: Optional[list] = None                    # estados que se marcaron como vigentes
    deps: str = C.DEPARTAMENTOS_POR_DEFECTO
    llaves: list = field(default_factory=lambda: ["tipo_numero"])
    reglas_ips: list = field(default_factory=C.reglas_ips_por_defecto)
    aplicar_ips: bool = True
    usuario: str = ""                                  # quién abrió la sesión (con acceso por usuario de Windows)
    sql: dict = field(default_factory=dict)             # tablas encontradas en SQL Server (nunca la clave)
    prestadores: list = field(default_factory=C.prestadores_por_defecto)
    reglas_doc: list = field(default_factory=C.reglas_documento_por_defecto)
    fecha_ref: str = ""
    excluir_cn: bool = True
    formato: str = "xlsx"
    contactos: Optional[list] = None                   # libreta de correos por municipio (None = aún no se lee del equipo)
    correo: dict = field(default_factory=dict)         # plantilla, forma de envío y conexión (nunca la clave)
    clave_smtp: str = field(default="", repr=False)    # clave de la cuenta de correo: solo en memoria, nunca en disco
    envios: list = field(default_factory=list)          # registro de los envíos de esta sesión
    r2: object = None
    r3: object = None
    r4: object = None
    ultimo: float = field(default_factory=time.time)
    _con: object = field(default=None, repr=False)
    candado: object = field(default_factory=threading.RLock, repr=False)   # una petición a la vez sobre la base DuckDB

    @property
    def con(self):
        """Base DuckDB en memoria de esta sesión (se crea al cargar el primer archivo)."""
        if self._con is None:
            self._con = motor.conectar()
        return self._con

    @staticmethod
    def _liberar(resultado) -> None:
        for tabla in (resultado.tablas() if resultado is not None and hasattr(resultado, "tablas") else []):
            if isinstance(tabla, motor.Tabla):
                tabla.borrar()

    @staticmethod
    def liberar_tabla(tabla) -> None:
        """Libera la memoria de una tabla cargada (al reemplazar o quitar un archivo)."""
        if isinstance(tabla, motor.Tabla):
            tabla.borrar()
            if getattr(tabla, "cruda", None):
                motor.Tabla(tabla.con, tabla.cruda).borrar()

    def invalidar_desde(self, n: int) -> None:
        """Borra los resultados del paso n en adelante (cada paso depende del anterior) y libera su memoria."""
        self.paso_max = min(self.paso_max, 1 if n <= 2 else n)
        if n <= 4: self._liberar(self.r4); self.r4 = None
        if n <= 3: self._liberar(self.r3); self.r3 = None
        if n <= 2: self._liberar(self.r2); self.r2 = None

    def cambiar(self, cual: str, nuevo) -> None:
        """Pone el resultado nuevo de un paso (r2, r3 o r4) y libera la memoria del anterior."""
        anterior = getattr(self, cual)
        setattr(self, cual, nuevo)
        self._liberar(anterior)

    def cerrar(self) -> None:
        if self._con is not None:
            try:
                motor.cerrar(self._con)
            finally:
                self._con = None


class Almacen:
    """Sesiones abiertas, por identificador (cookie «sid»). Seguro para varios hilos."""

    def __init__(self, limpieza_automatica: bool = True) -> None:
        self._d: dict[str, Sesion] = {}
        self._lock = threading.Lock()
        if limpieza_automatica:
            threading.Thread(target=self._limpiar_siempre, name="limpieza-sesiones", daemon=True).start()

    def _vencidas(self, ahora: float) -> list[str]:
        if not INACTIVIDAD_SEGUNDOS:
            return []
        return [k for k, s in self._d.items() if ahora - s.ultimo > INACTIVIDAD_SEGUNDOS]

    def limpiar_vencidas(self) -> int:
        """Cierra y borra las sesiones sin uso por más de INACTIVIDAD_SEGUNDOS. Una sesión que está atendiendo una
        petición en este momento no se toca (se revisa en la siguiente vuelta)."""
        ahora, borradas = time.time(), 0
        with self._lock:
            for k in self._vencidas(ahora):
                s = self._d[k]
                if s.candado.acquire(blocking=False):
                    try:
                        del self._d[k]
                        s.cerrar()
                        borradas += 1
                    finally:
                        s.candado.release()
        return borradas

    def _limpiar_siempre(self) -> None:
        while True:
            time.sleep(REVISION_SEGUNDOS)
            try:
                self.limpiar_vencidas()
            except Exception:       # el hilo de limpieza nunca debe morir
                pass

    def obtener(self, sid: Optional[str]) -> tuple[str, Sesion]:
        """Sesión de la cookie, o una nueva si no existe o venció."""
        self.limpiar_vencidas()
        with self._lock:
            if not sid or sid not in self._d:
                sid = secrets.token_urlsafe(24)
                self._d[sid] = Sesion()
            s = self._d[sid]
            s.ultimo = time.time()
            return sid, s

    def borrar(self, sid: str) -> None:
        with self._lock:
            s = self._d.pop(sid, None)
        if s is not None:
            s.cerrar()

    def borrar_todas(self) -> None:
        """Al cerrar la aplicación: cierra todas las bases (en Windows, un archivo abierto no se puede borrar)."""
        with self._lock:
            sesiones, self._d = list(self._d.values()), {}
        for s in sesiones:
            try:
                s.cerrar()
            except Exception:
                pass
