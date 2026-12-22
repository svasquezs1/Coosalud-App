"""Genera los archivos de descarga. Con tablas grandes (millones de filas) se escribe por lotes: directo al archivo
que la persona eligió (aplicación de escritorio) o a memoria (navegador). No se usa la carpeta temporal del sistema:
lo que haga falta de apoyo se escribe junto al archivo de destino y se borra al terminar.
Excel admite como máximo 1.048.576 filas por hoja: si la tabla es más grande, sigue en las hojas «Datos 2», «Datos 3»...
Para millones de filas, CSV es mucho más rápido (segundos) que Excel (minutos)."""
from __future__ import annotations
import io
import os
import shutil
from typing import BinaryIO

import pandas as pd

from .motor import Tabla, ej, lit, q

FILAS_POR_HOJA = 1_048_575            # 1.048.576 filas de Excel menos el encabezado
MIME = {"csv": "text/csv; charset=utf-8", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _columnas(x) -> list[str]:
    return list(x.columns)


def _lotes(x, filas: int = 100_000):
    """DataFrames por lotes, con los nombres de columna que verá la persona."""
    if isinstance(x, Tabla):
        yield from x.lotes(filas=filas, renombrar=True)
    else:
        for i in range(0, max(len(x), 0), filas):
            yield x.iloc[i:i + filas]


def _nombres(x) -> list[str]:
    if isinstance(x, Tabla):
        return [x.renombre.get(c, c) for c in x.columns]
    return [str(c) for c in x.columns]


def escribir_csv(x, destino: BinaryIO) -> None:
    """CSV en UTF-8 con BOM (Excel lo abre con tildes y Ñ bien), igual que antes con pandas."""
    destino.write("\ufeff".encode("utf-8"))
    if not _columnas(x):
        destino.write(b"\n" if isinstance(x, Tabla) else pd.DataFrame(x).to_csv(index=False).encode("utf-8"))
        return
    encabezado = True
    for lote in _lotes(x):
        destino.write(lote.to_csv(index=False, header=encabezado).encode("utf-8"))
        encabezado = False
    if encabezado:      # tabla sin filas: solo el encabezado
        destino.write(pd.DataFrame(columns=_nombres(x)).to_csv(index=False).encode("utf-8"))


def escribir_xlsx(x, destino: BinaryIO, carpeta_apoyo: str | None = None) -> None:
    """Con ``carpeta_apoyo`` (la del archivo de destino) xlsxwriter escribe fila por fila sin guardar la hoja en memoria;
    sin ella (descarga por el navegador) todo se arma en memoria."""
    import xlsxwriter
    opciones = {"strings_to_numbers": False, "strings_to_formulas": False, "strings_to_urls": False}
    opciones.update({"constant_memory": True, "tmpdir": carpeta_apoyo} if carpeta_apoyo else {"in_memory": True})
    libro = xlsxwriter.Workbook(destino, opciones)
    negrita = libro.add_format({"bold": True, "border": 1, "align": "center", "valign": "top"})
    nombres = _nombres(x) if _columnas(x) else [""]
    hoja, n_hoja, fila = None, 0, 0

    def nueva():
        nonlocal hoja, n_hoja, fila
        n_hoja += 1
        hoja = libro.add_worksheet("Datos" if n_hoja == 1 else f"Datos {n_hoja}")
        for j, c in enumerate(nombres):
            hoja.write_string(0, j, str(c), negrita)
        fila = 1

    nueva()
    if _columnas(x):
        for lote in _lotes(x):
            for registro in lote.itertuples(index=False, name=None):
                if fila > FILAS_POR_HOJA:
                    nueva()
                for j, v in enumerate(registro):
                    if v is not None and v == v and v != "":
                        hoja.write_string(fila, j, str(v))
                fila += 1
    libro.close()


def a_bytes(df, formato: str = "xlsx") -> tuple[bytes, str]:
    """Tabla o DataFrame -> bytes del archivo (para descargar por el navegador)."""
    buf = io.BytesIO()
    if formato == "csv":
        escribir_csv(df, buf)
        return buf.getvalue(), MIME["csv"]
    escribir_xlsx(df, buf)
    return buf.getvalue(), MIME["xlsx"]


def escribir_completo(ruta: str, escribir) -> None:
    """``escribir(ruta_de_apoyo)`` trabaja sobre un archivo aparte que solo al final toma el nombre elegido: si algo falla
    no queda un archivo incompleto que parezca bueno, y el que ya hubiera con ese nombre se conserva."""
    apoyo = f"{ruta}.incompleto"
    try:
        escribir(apoyo)
        os.replace(apoyo, ruta)
    except BaseException:
        try:
            os.remove(apoyo)
        except OSError:
            pass
        raise


def a_archivo(df, ruta: str, formato: str = "xlsx") -> None:
    """Escribe directo en la ruta elegida (aplicación de escritorio). Para CSV de una Tabla usa la exportación de DuckDB,
    que escribe millones de filas en segundos."""
    if formato == "csv" and isinstance(df, Tabla) and df.columns:
        sel = ", ".join(f"nullif({q(c)}, '') AS {q(df.renombre.get(c, c))}" for c in df.columns)
        partes = []
        try:
            with open(ruta, "wb") as out:
                out.write("\ufeff".encode("utf-8"))
                for i, (a, b) in enumerate(df.rangos() or [(0, 0)]):        # por tramos: cada orden es pequeño
                    parte = f"{ruta}.parte{i}"
                    partes.append(parte)
                    ej(df.con, f"COPY (SELECT {sel} FROM {df.ref} WHERE _fila >= {a} AND _fila < {b} ORDER BY _fila) "
                               f"TO {lit(parte)} (FORMAT csv, HEADER {'true' if i == 0 else 'false'}, DELIMITER ',')")
                    with open(parte, "rb") as src:
                        shutil.copyfileobj(src, out, 16 * 1024 * 1024)
                    os.remove(parte)
        finally:
            for parte in partes:
                if os.path.exists(parte):
                    os.remove(parte)
        return
    with open(ruta, "wb") as out:
        if formato == "csv":
            escribir_csv(df, out)
        else:
            escribir_xlsx(df, out, os.path.dirname(os.path.abspath(ruta)))
