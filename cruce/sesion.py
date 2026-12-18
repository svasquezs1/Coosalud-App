"""Estado de trabajo de cada persona, guardado SOLO en la memoria del proceso.
Los datos viven en una base DuckDB en memoria, propia de cada sesión (no es un archivo): al cerrar la aplicación,
pulsar «Limpiar» o pasar el tiempo de inactividad, todo desaparece."""
from __future__ import annotations
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd

from . import config as C
from . import motor

INACTIVIDAD_SEGUNDOS = 30 * 60          # la aplicación de escritorio lo desactiva (0 = nunca vence)


@dataclass
class Sesion:
    paso_max: int = 1
    ocultar_docs: bool = True
    nac: Optional[object] = None                      # Tabla de DuckDB (cruce.motor.Tabla)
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

    def cerrar(self) -> None:
        if self._con is not None:
            try:
                motor.cerrar(self._con)
            finally:
                self._con = None


class Almacen:
    def __init__(self) -> None:
        self._d: dict[str, Sesion] = {}
        self._lock = threading.Lock()

    def obtener(self, sid: Optional[str]) -> tuple[str, Sesion]:
        ahora = time.time()
        with self._lock:
            for k in [k for k, s in self._d.items() if INACTIVIDAD_SEGUNDOS and ahora - s.ultimo > INACTIVIDAD_SEGUNDOS]:
                self._d.pop(k).cerrar()
            if not sid or sid not in self._d:
                sid = secrets.token_urlsafe(24)
                self._d[sid] = Sesion()
            s = self._d[sid]
            s.ultimo = ahora
            return sid, s

    def borrar(self, sid: str) -> None:
        with self._lock:
            s = self._d.pop(sid, None)
            if s is not None:
                s.cerrar()
