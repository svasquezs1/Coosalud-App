"""Aplicación de escritorio: abrir archivos desde el disco y guardar las descargas donde la persona elija
(los diálogos del sistema se reemplazan por funciones de prueba)."""
import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from cruce.config import ESTADOS_VIGENTES_CONOCIDOS as EST

D = Path(__file__).resolve().parent.parent / "datos_prueba_ficticios"
BDUA = ["AFI_BDUA_DEMO", "AFI_EPSS42_DEMO", "AFI_ESSC24_DEMO", "AFI_EPS042_DEMO"]


@pytest.fixture()
def escritorio(tmp_path, monkeypatch):
    import app as m
    m.app.config["TESTING"] = True
    elegidos, guardados = {"rutas": []}, []
    def guardar(nombre):
        ruta = str(tmp_path / nombre); guardados.append(ruta); return ruta
    monkeypatch.setitem(m.ESCRITORIO, "abrir", lambda varios=False: elegidos["rutas"])
    monkeypatch.setitem(m.ESCRITORIO, "guardar", guardar)
    monkeypatch.setitem(m.ESCRITORIO, "llave", "llave-de-prueba")
    return m.app.test_client(), elegidos, guardados, tmp_path


def test_sin_la_llave_de_la_ventana_no_se_puede_entrar(escritorio):
    cli, *_ = escritorio
    assert cli.get("/paso/1").status_code == 403
    assert cli.get("/entrar?llave=otra").status_code == 403
    assert cli.get("/entrar?llave=llave-de-prueba", follow_redirects=True).status_code == 200
    assert cli.get("/paso/1").status_code == 200


def test_flujo_de_escritorio_abre_del_disco_y_guarda_en_la_carpeta_elegida(escritorio, tmp_path):
    cli, elegidos, guardados, carpeta = escritorio
    cli.get("/entrar?llave=llave-de-prueba")
    # el CSV de la base nacional se lee directo del disco (sin subirlo); Windows-1252 como lo guarda Excel
    nac = pd.read_excel(D / "BD_SINERGIA_DEMO.xlsx", dtype=str, keep_default_na=False)
    ruta_nac = tmp_path / "BD_SINERGIA.csv"
    ruta_nac.write_bytes(nac.to_csv(index=False, sep=";").encode("cp1252", errors="replace"))
    elegidos["rutas"] = [str(ruta_nac)]
    h = cli.post("/paso/1/abrir", data={"que": "nac"}, follow_redirects=True).get_data(as_text=True)
    assert "Cambiar archivo" in h and "654" in h
    elegidos["rutas"] = [str(D / f"{n}.xlsx") for n in BDUA]
    cli.post("/paso/1/abrir", data={"que": "bdua"})
    cli.post("/paso/1/continuar", data={"estado": EST, "deps": "05,17,27"})
    h = cli.post("/paso/2/ejecutar", data={"llave": "tipo_numero"}, follow_redirects=True).get_data(as_text=True)
    assert ">522<" in h and ">492<" in h
    cli.post("/paso/3/accion", data={"accion": "ejecutar", "aplicar": "1"})
    from cruce.config import reglas_documento_por_defecto
    reglas = reglas_documento_por_defecto()
    cli.post("/paso/4/accion", data={"accion": "ejecutar", "fecha_ref": "2026-10-15", "excluir_cn": "1",
                                     "d_tipo": [r["tipo"] for r in reglas], "d_min": [r["min"] for r in reglas],
                                     "d_max": [r["max"] for r in reglas], "d_dias": [r["dias"] for r in reglas]})
    h = cli.get("/descargar?clave=base_final_depurada&formato=csv", headers={"Referer": "/paso/5"}, follow_redirects=True).get_data(as_text=True)
    assert "Archivo guardado" in h
    final = pd.read_csv(guardados[-1], dtype=str, keep_default_na=False, encoding="utf-8-sig")
    assert len(final) == 517 and "NUMERO_IDENTIFICACION" in final.columns
    cli.get("/descargar?clave=contactos_para_envio&formato=xlsx")
    assert len(pd.read_excel(guardados[-1], dtype=str)) == 179 + 260 + 40
    cli.get("/descargar_zip?formato=csv")
    with zipfile.ZipFile(guardados[-1]) as z:
        assert len(z.namelist()) > 10 and all(n.endswith(".csv") for n in z.namelist())
    h = cli.get("/reglas_ips.csv", headers={"Referer": "http://localhost/paso/3"}, follow_redirects=True).get_data(as_text=True)
    assert "Archivo guardado" in h and "IPS por municipio</h1>" in h and str(guardados[-1]).endswith("reglas_IPS.csv")   # la ventana no descarga: se elige dónde
    assert not [p for p in carpeta.iterdir() if ".parte" in p.name]          # no quedan archivos de apoyo


def test_la_ventana_recuerda_el_modo_oscuro(tmp_path, monkeypatch):
    """La ventana de escritorio no conserva cookies al cerrarse: el modo queda en la carpeta de configuración."""
    import app as m
    monkeypatch.setenv("CRUCE_CARPETA_CONFIG", str(tmp_path))
    monkeypatch.setitem(m.ESCRITORIO, "abrir", lambda varios=False: [])
    assert 'data-modo="claro"' in m.app.test_client().get("/paso/1").get_data(as_text=True)
    m.app.test_client().post("/modo", data={"modo": "oscuro"})
    assert 'data-modo="oscuro"' in m.app.test_client().get("/paso/1").get_data(as_text=True)       # otra ventana, sin cookies


def test_excel_de_mas_de_un_millon_de_filas_sigue_en_otra_hoja(tmp_path, monkeypatch):
    from cruce import exportar as E
    monkeypatch.setattr(E, "FILAS_POR_HOJA", 3)
    df = pd.DataFrame({"A": [str(i) for i in range(7)], "B": ["x"] * 7})
    datos, _ = E.a_bytes(df, "xlsx")
    hojas = pd.read_excel(io.BytesIO(datos), sheet_name=None, dtype=str)
    assert list(hojas) == ["Datos", "Datos 2", "Datos 3"] and [len(h) for h in hojas.values()] == [3, 3, 1]


def test_modo_con_apoyo_en_disco_borra_su_carpeta_al_cerrar(tmp_path, monkeypatch):
    """Equipos con poca RAM (8 GB): la base va a una carpeta de trabajo privada y se borra al cerrar."""
    from cruce import lectura as L, motor
    monkeypatch.setenv("CRUCE_CARPETA_TRABAJO", str(tmp_path))
    monkeypatch.setenv("CRUCE_MEMORIA", "1GB")
    con = motor.conectar()
    tabla, _ = L.cargar_archivo(con, "BD_SINERGIA_DEMO.xlsx", ruta=str(D / "BD_SINERGIA_DEMO.xlsx"))
    assert len(tabla) == 654 and any(p.name.startswith("sesion-") for p in tmp_path.iterdir())
    motor.cerrar(con)
    assert not any(tmp_path.iterdir())
