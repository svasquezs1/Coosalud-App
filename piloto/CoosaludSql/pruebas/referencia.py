"""Compara el ejecutable con el flujo SQL de Coosalud en LocalDB y datos sintéticos."""
import csv
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pyodbc
from cruce.config import alias_columnas_por_defecto, ESTADOS_VIGENTES_CONOCIDOS
from cruce.sqlserver import leer_tabla_sql
from cruce.proceso import cruzar


CAMPOS_SINERGIA = [
    "PRIMER_APELLIDO", "SEGUNDO_APELLIDO", "PRIMER_NOMBRE", "SEGUNDO_NOMBRE", "SEXO", "FECHA_NACIMIENTO",
    "DIVIPOLA", "DEPARTAMENTO", "CIUDAD", "TELEFONO", "CELULAR", "CORREO_ELECTRONICO",
    "FECHA_AFILIACION", "FECHA_FIN_AFILIACION",
]
DATOS_DEMO = ["Gómez", "Pérez", "Ana", "María", "F", "1990-01-02", "05001", "05", "Medellín",
              "0031234567", "0312345678", "ana@example.invalid", "2020-02-03", "2026-11-30"]


def conexion(base):
    disponibles = pyodbc.drivers()
    driver = next((d for d in ("ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server")
                   if d in disponibles), None)
    if not driver:
        raise RuntimeError(f"Controladores del runner: {disponibles}")
    return pyodbc.connect(
        f"Driver={{{driver}}};" + r"Server=(localdb)\PilotoBDUA;"
        f"Database={base};Trusted_Connection=Yes;TrustServerCertificate=Yes", autocommit=True)


def poblar(cn):
    cur = cn.cursor()
    cur.execute("""CREATE TABLE BD_SINERGIA_DEMO (TIPO_IDENTIFICACION nvarchar(8),
        NUMERO_IDENTIFICACION nvarchar(32), ESTADO nvarchar(100), DEPARTAMENTO varchar(2),
        PORTABILIDAD_VIGENTE varchar(2), DEPARTAMENTO_PORTABILIDAD varchar(2),
        CIUDAD_PORTABILIDAD varchar(8), REGIMEN varchar(30), CODIGOIPS nvarchar(60), AFL_ID_BDUA varchar(32))""")
    cur.execute("""CREATE TABLE AFI_DEMO (TIPO_IDENTIFICACION nvarchar(8), NUMERO_IDENTIFICACION nvarchar(32),
        ESTADO varchar(32), SERIAL_BDUA varchar(32))""")
    cur.execute("CREATE TABLE dbo.PERSONAS_NUMERICAS (NUMERO_IDENTIFICACION bigint)")
    cur.execute("INSERT INTO dbo.PERSONAS_NUMERICAS VALUES (152), (1520)")
    cur.execute("CREATE TABLE dbo.PERSONAS_TEXTO (NUMERO_IDENTIFICACION varchar(24))")
    cur.execute("INSERT INTO dbo.PERSONAS_TEXTO VALUES ('00152'), ('1520'), ('EX152')")
    cur.execute("CREATE SCHEMA cortes")
    for tabla in ("bdua_enero", "consolidado_BdUa_mes", "corte_salus", "otra"):
        cur.execute(f"CREATE TABLE cortes.{tabla} (id int)")
    cur.execute("SELECT TOP (0) * INTO cortes.consolidado_bdua FROM dbo.AFI_DEMO")
    nacional, bdua = [], []
    for i in range(312):
        doc = str(i).zfill(7)
        row = ("CC", doc, "VIGENTE", "05", "SI", "05", "001", "SUB", 'IPS; "Demo"', f"A{i}")
        nacional.append(row)
        if i % 2 == 0:
            bdua.append(("TI" if i % 4 == 0 else "CC", doc, "AC", f"B{i}"))
        if i % 3 == 0:
            bdua.extend([("CC", "otro", "AC", f"A{i}")] * 2)
    nacional.extend([
        ("CC", "0000001", "VIGENTE", "05", "NO", "05", "001", "SUB", "MENOR PRIORIDAD", "X"),
        ("CC", "0000001", "VIGENTE", "05", "SI", "05", "001", "SUB", "ZZZ EMPATE", "A0"),
        ("TI", "001", "VIGENTE", "99", "NO", "05", "001", "SUB", "DESTINO", "M"),
        ("TI", "002", "VIGENTE", "05", "NO", "99", "001", "SUB", "EXCLUIR", "Z"),
        ("CC", "003", "RETIRADO", "05", "SI", "05", "001", "SUB", "EXCLUIR", "Z"),
        ("TI", None, "VIGENTE", "05", "SI", "05", "001", "SUB", "VACÍO", None),
        ("TI", "00123.0", "VIGENTE", "05", "SI", "05", "001", "SUB", "CEROS", None),
    ])
    bdua.extend([("TI", "", "AC", ""), ("TI", "00123", "AC", None), ("CC", "0000006", "AC", "A6")])
    cur.executemany("INSERT BD_SINERGIA_DEMO VALUES (?,?,?,?,?,?,?,?,?,?)", nacional)
    nuevos = [campo for campo in CAMPOS_SINERGIA if campo != "DEPARTAMENTO"]
    definiciones = ", ".join(
        f"{campo} {'date' if campo.startswith('FECHA_') else 'nvarchar(100)'} NULL"
        for campo in nuevos
    )
    cur.execute(f"ALTER TABLE BD_SINERGIA_DEMO ADD {definiciones}")
    asignaciones = ", ".join(f"{campo}=?" for campo in nuevos)
    datos = dict(zip(CAMPOS_SINERGIA, DATOS_DEMO))
    cur.execute(f"UPDATE BD_SINERGIA_DEMO SET {asignaciones} WHERE NUMERO_IDENTIFICACION='0000001' AND AFL_ID_BDUA='A1'",
                [datos[campo] for campo in nuevos])
    cur.executemany("INSERT AFI_DEMO VALUES (?,?,?,?)", bdua)
    cur.execute("SELECT TIPO_IDENTIFICACION, NUMERO_IDENTIFICACION, ESTADO INTO cortes.corte_bdua FROM dbo.AFI_DEMO")
    cur.execute("INSERT cortes.consolidado_bdua SELECT * FROM dbo.AFI_DEMO")
    cur.execute("SELECT * INTO dbo.ANTERIOR_DEMO FROM dbo.BD_SINERGIA_DEMO WHERE NUMERO_IDENTIFICACION IS NULL OR NUMERO_IDENTIFICACION<>'0000002'")
    cur.execute("UPDATE dbo.ANTERIOR_DEMO SET CODIGOIPS='ANTERIOR' WHERE NUMERO_IDENTIFICACION='0000003'")
    cur.execute("UPDATE dbo.ANTERIOR_DEMO SET NUMERO_IDENTIFICACION='8888888' WHERE NUMERO_IDENTIFICACION='0000004'")


def comparar(cn, carpeta):
    alias = alias_columnas_por_defecto()
    nac, _ = leer_tabla_sql(cn, "[dbo].[BD_SINERGIA_DEMO]", alias, nacional=True)
    bdua, _ = leer_tabla_sql(cn, "[dbo].[AFI_DEMO]", alias)
    campos = ["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION", "ESTADO", "REGIMEN",
              "DEPARTAMENTO_PORTABILIDAD", "CIUDAD_PORTABILIDAD", "IPS_ASIGNADA"]
    ausentes = []
    for llave in ["tipo_numero", "afl_id"]:
        ref = cruzar(nac, {"AFI_DEMO": bdua}, set(ESTADOS_VIGENTES_CONOCIDOS), {"05", "17", "27"},
                     llaves=[llave], nacional_sql=True)
        ausentes.append(set(ref.no_cruzan[campos[:2]].fillna("").itertuples(index=False, name=None)))
    doc, afl = ausentes
    total = ref.base_n
    resumen = [total, total-len(doc), total-len(afl), len(doc-afl), total-len(doc & afl)]
    assert (carpeta / "piloto.resumen").read_text() == ",".join(map(str, resumen))
    def datos_nacionales(fila):
        if fila[1] == "0000001":
            return DATOS_DEMO
        return [fila[-1] if campo == "DEPARTAMENTO" else "" for campo in CAMPOS_SINERGIA]

    esperados = sorted([*r[:-1], "No" if r[:2] in doc else "Sí", "No" if r[:2] in afl else "Sí",
                        "No" if r[:2] in doc & afl else "Sí", *datos_nacionales(r)]
                       for r in ref.base[campos + ["DEPARTAMENTO"]].fillna("").itertuples(index=False, name=None))
    motivo = 10 + len(CAMPOS_SINERGIA)
    with (carpeta / "piloto.csv").open(encoding="utf-8-sig", newline="") as f:
        filas = csv.reader(f, delimiter=";")
        encabezado = next(filas)
        assert encabezado[7:motivo] == ["Tipo y número", "AFL_ID_BDUA", "Cruza", *CAMPOS_SINERGIA]
        assert encabezado[motivo] == "Motivo"
        detalle = sorted(filas)
        assert [fila[:motivo] for fila in detalle] == esperados
    conflictos = [fila for fila in detalle if fila[motivo] == "Llaves en filas distintas de BDUA"]
    assert len(conflictos) == 25
    assert encabezado[-1] == "Alerta de llaves BDUA"
    asociaciones = [fila for fila in detalle if fila[-1]]
    assert [(f[1], f[motivo], f[-1]) for f in asociaciones] == [
        ("0000006", "", "Documento con varios ID · ID con varios documentos")]
    assert next(fila for fila in conflictos if fila[1] == "0000018")[motivo + 1:motivo + 4] == ["A18", "B18", "CC otro"]
    assert [fila[1] for fila in detalle if fila[motivo] == "Sin llave utilizable"] == [""]
    pendientes = [fila for fila in esperados if fila[9] == "No"]
    with (carpeta / "piloto-sin-coincidencia.csv").open(encoding="utf-8-sig", newline="") as f:
        assert sorted(fila[:motivo] for fila in list(csv.reader(f, delimiter=";"))[1:]) == pendientes
    with (carpeta / "piloto-busqueda.csv").open(encoding="utf-8-sig", newline="") as f:
        assert [fila[:motivo] for fila in list(csv.reader(f, delimiter=";"))[1:]] == [fila for fila in pendientes if fila[1] == "0000001"]
    verificar_informe(carpeta / "piloto.xlsx", detalle, conflictos)
    elegidas = [0, 1, 12, 22, 23]
    exportacion = [[fila[i] for i in elegidas] for fila in [encabezado, *detalle] if fila[0] in ("Tipo", "CC")]
    assert len(exportacion) == 313
    with (carpeta / "piloto-filtrado.csv").open(encoding="utf-8-sig", newline="") as f:
        assert list(csv.reader(f, delimiter=";")) == exportacion
    with ZipFile(carpeta / "piloto-filtrado.xlsx") as libro:
        detalle_xml = ET.fromstring(libro.read("xl/worksheets/sheet2.xml"))
        assert [[celda.findtext(".//{*}t") or "" for celda in fila]
                for fila in detalle_xml.findall(".//{*}row")] == exportacion
    print(f"Base, documento, AFL, adicionales y cruce único: {resumen}")


def verificar_informe(archivo, detalle, conflictos):
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(archivo) as libro:
        hojas = ET.fromstring(libro.read("xl/workbook.xml")).findall("s:sheets/s:sheet", ns)
        assert [hoja.attrib["name"] for hoja in hojas] == ["Resumen", "Sin coincidencia", "Por verificar", "Detalle"]

        def filas(numero):
            raiz = ET.fromstring(libro.read(f"xl/worksheets/sheet{numero}.xml"))
            return [[celda.findtext("s:is/s:t", namespaces=ns)
                     if celda.attrib.get("t") == "inlineStr" else int(celda.findtext("s:v", namespaces=ns))
                     for celda in fila] for fila in raiz.findall("s:sheetData/s:row", ns)]

        resumen = dict(filas(1)[1:])
        assert resumen["Tabla nacional"] == "dbo.BD_SINERGIA_DEMO"
        assert resumen["Tabla BDUA"] == "cortes.consolidado_bdua"
        pendientes = [fila for fila in detalle if fila[9] == "No"]
        assert [resumen[k] for k in ("Filas recibidas", "Filas en alcance", "Duplicados descartados")] == [319, 317, 2]
        assert resumen["Base depurada"] == len(detalle)
        assert resumen["Sin coincidencia"] == len(pendientes)
        assert resumen["Cruzan"] == len(detalle) - len(pendientes)
        assert resumen["Por verificar por llaves"] == len(conflictos)
        assert sorted(filas(2)[1:]) == pendientes
        assert sorted(filas(3)[1:]) == conflictos
        assert sorted(filas(4)[1:]) == detalle


def crear_corte_carga(cn):
    cn.execute("""WITH numeros AS (
        SELECT TOP (50000) ROW_NUMBER() OVER (ORDER BY a.object_id,b.object_id) AS i
        FROM sys.all_objects a CROSS JOIN sys.all_objects b
    ) SELECT N'CC' AS TIPO_IDENTIFICACION, CONVERT(nvarchar(32),i) AS NUMERO_IDENTIFICACION,
        N'VIGENTE' AS ESTADO, '05' AS DEPARTAMENTO, 'SI' AS PORTABILIDAD_VIGENTE,
        '05' AS DEPARTAMENTO_PORTABILIDAD, '001' AS CIUDAD_PORTABILIDAD, 'SUB' AS REGIMEN,
        N'IPS DEMO' AS CODIGOIPS INTO dbo.BD_SINERGIA_CARGA FROM numeros""")
    cn.execute("""SELECT TIPO_IDENTIFICACION, NUMERO_IDENTIFICACION, 'AC' AS ESTADO INTO dbo.AFI_CARGA
        FROM dbo.BD_SINERGIA_CARGA WHERE CONVERT(int,NUMERO_IDENTIFICACION)%2=0""")


def medir_python(destino):
    import psutil
    inicio = time.monotonic()
    with conexion("CoosaludPrueba") as cn:
        alias = alias_columnas_por_defecto()
        nac, _ = leer_tabla_sql(cn, "[dbo].[BD_SINERGIA_CARGA]", alias, nacional=True)
        bdua, _ = leer_tabla_sql(cn, "[dbo].[AFI_CARGA]", alias)
        ref = cruzar(nac, {"AFI_CARGA": bdua}, set(ESTADOS_VIGENTES_CONOCIDOS), {"05", "17", "27"},
                     llaves=["tipo_numero"], nacional_sql=True)
        memoria = psutil.Process().memory_info().peak_wset / 1048576
        (destino / "medicion-python.log").write_text(
            f"{ref.base_n},{ref.cruzan},{time.monotonic()-inicio:.2f},{memoria:.1f}")


if __name__ == "__main__":
    destino = Path(os.environ["RUNNER_TEMP"])
    if sys.argv[1] == "--medir-python":
        medir_python(destino)
        sys.exit(0)
    with conexion("master") as master:
        master.execute("CREATE DATABASE CoosaludPrueba")
        master.execute("CREATE DATABASE OtraBasePrueba")
    with conexion("CoosaludPrueba") as cn:
        poblar(cn)
        subprocess.run([sys.argv[1], "--verificar-ventana"], check=True, timeout=180)
        inicio = time.monotonic()
        subprocess.run([sys.argv[1], "--verificar-localdb", str(destino)], check=True, timeout=180)
        print(f"Verificación de los dos pasos: {time.monotonic()-inicio:.1f} s")
        comparar(cn, destino)

        crear_corte_carga(cn)
        subprocess.run([sys.argv[1], "--medir-localdb", str(destino)], check=True, timeout=180)
        subprocess.run([sys.executable, __file__, "--medir-python"], check=True, timeout=180)
        for nombre in ["piloto", "python"]:
            total, cruzan, segundos, mib = (destino / f"medicion-{nombre}.log").read_text().split(",")
            assert (total, cruzan) == ("50000", "25000")
            print(f"Medición {nombre}: {total} filas, {cruzan} coincidencias, {segundos} s, pico cliente {mib} MiB")
