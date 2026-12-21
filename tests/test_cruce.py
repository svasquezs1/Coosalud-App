"""Pruebas con los datos de prueba 100 % ficticios (carpeta datos_prueba_ficticios)."""
from pathlib import Path
import pandas as pd
import pytest
from cruce import config as C, lectura as L, proceso as P

D = Path(__file__).resolve().parent.parent / "datos_prueba_ficticios"
BDUA = ["AFI_BDUA_DEMO", "AFI_EPSS42_DEMO", "AFI_ESSC24_DEMO", "AFI_EPS042_DEMO"]


@pytest.fixture(scope="module")
def datos():
    nac, h = L.leer_tabla("BD_SINERGIA_DEMO.xlsx", (D / "BD_SINERGIA_DEMO.xlsx").read_bytes())
    bd = {n: L.leer_tabla(n + ".xlsx", (D / f"{n}.xlsx").read_bytes())[0] for n in BDUA}
    return nac, h, bd


@pytest.fixture(scope="module")
def r2(datos):
    nac, _, bd = datos
    return P.cruzar(nac, bd, set(C.ESTADOS_VIGENTES_CONOCIDOS), {"05", "17", "27"})


def test_cruce(r2):
    assert (r2.total, r2.vigentes, r2.no_vigentes, r2.fuera, r2.duplicados, r2.base_n) == (654, 543, 111, 7, 14, 522)
    assert (r2.cruzan, len(r2.no_cruzan), r2.bdua_total) == (492, 30, 735)
    assert (r2.nv_encontrados, r2.no_vigentes - r2.nv_encontrados) == (73, 38)
    base = r2.base.df()
    assert base["NUMERO_IDENTIFICACION"].is_unique or base[["TIPO_IDENTIFICACION", "NUMERO_IDENTIFICACION"]].duplicated().sum() == 0


def test_solo_numero_cruza_igual_o_mas(datos, r2):
    nac, _, bd = datos
    r = P.cruzar(nac, bd, set(C.ESTADOS_VIGENTES_CONOCIDOS), {"05", "17", "27"}, solo_numero=True)
    assert r.cruzan >= r2.cruzan


def test_ips(r2):
    r3 = P.revisar_ips(r2.base, C.reglas_ips_por_defecto(), True)
    assert (r3.total, r3.correctas, len(r3.por_corregir), r3.sin_regla_total) == (522, 441, 65, 16)
    assert r3.base is not r2.base and "IPS_ORIGINAL" in r3.base and "IPS_ORIGINAL" not in r2.base   # no toca la base original
    # lo corregido queda con la IPS propuesta
    r3b = P.revisar_ips(r3.base.df().drop(columns="IPS_ORIGINAL"), C.reglas_ips_por_defecto(), False)
    assert len(r3b.por_corregir) == 0


def test_regla_nueva_para_municipio_sin_regla(r2):
    sin_042 = [r for r in C.reglas_ips_por_defecto() if r["city"] != "042"]
    assert P.revisar_ips(r2.base, sin_042, False).sin_regla_total == 107
    con = sin_042 + [dict(dep="05", city="042", reg="*", ips="050420547801", alt="", nombre="Santa Fe de Antioquia")]
    r3 = P.revisar_ips(r2.base, con, False)
    assert r3.sin_regla_total == 107 - 91 and not r3.aplicado


def test_documentos_y_contactos(r2, datos):
    _, h, _ = datos
    r3 = P.revisar_ips(r2.base, C.reglas_ips_por_defecto(), True)
    r4 = P.revisar_documentos_y_contactos(r3.base, C.reglas_documento_por_defecto(), pd.Timestamp("2026-10-15"), True, h)
    assert (len(r4.docs), r4.cn_vencidos, r4.final_n) == (20, 5, 517)
    assert (r4.cat["ambos"], r4.cat["solo_cel"], r4.cat["solo_mail"], r4.cat["ninguno"]) == (179, 260, 40, 38)
    assert len(r4.contactables) + len(r4.sin_contacto) == r4.final_n
    r4b = P.revisar_documentos_y_contactos(r3.base, C.reglas_documento_por_defecto(), pd.Timestamp("2026-10-15"), False, h)
    assert r4b.final_n == 522 and r4b.cn_vencidos == 5


def test_celulares():
    from cruce.motor import Tabla, lit
    tabla = Tabla.desde_df(pd.DataFrame({"CELULAR": ["3001234567", "+57 300 123 4567", "573001234567", "2001234567", "abc", ""]}))
    ok = [x for (x,) in tabla.con.execute(
        f"SELECT regexp_full_match({P.celular_sql()}, {lit(P.CELULAR_VALIDO)}) FROM {tabla.ref} ORDER BY _fila").fetchall()]
    assert ok == [True, True, True, False, False, False]


def test_municipio_con_dos_ips_conserva_la_permitida():
    base = pd.DataFrame({"TIPO_IDENTIFICACION": ["CC"] * 3, "NUMERO_IDENTIFICACION": ["1", "2", "3"], "REGIMEN": ["SUBSIDIADO"] * 3,
                         "DEPARTAMENTO_PORTABILIDAD": ["05"] * 3, "CIUDAD_PORTABILIDAD": ["154"] * 3,
                         "IPS_ASIGNADA": ["A", "B", "Z"]})
    regla = [dict(dep="05", city="154", reg="SUBSIDIADO", ips="A", alt="B", nombre="Municipio de prueba")]
    r = P.revisar_ips(base, regla, True)
    assert r.correctas == 2 and list(r.por_corregir.df()["NUMERO_IDENTIFICACION"]) == ["3"]
    b = r.base.df()
    assert b.loc[2, "IPS_ASIGNADA"] == "A" and b.loc[2, "IPS_ORIGINAL"] == "Z"


def test_sesiones_vencen_por_inactividad(monkeypatch):
    from cruce import sesion
    alm = sesion.Almacen(); sid, s = alm.obtener(None); s.nac = pd.DataFrame({"x": [1]})
    monkeypatch.setattr(sesion, "INACTIVIDAD_SEGUNDOS", -1)
    sid2, s2 = alm.obtener(sid)
    assert sid2 != sid and s2.nac is None


def test_base_nacional_con_columnas_que_se_llaman_como_las_de_salida(datos, r2):
    """La base real puede traer columnas como ESTADO_BDUA o TABLA_BDUA; no deben chocar con el cruce."""
    nac, _, bd = datos
    nac2 = nac.copy()
    nac2["ESTADO_BDUA"] = "X"
    nac2["TABLA_BDUA"] = "Y"
    nac2["_K"] = "Z"
    r = P.cruzar(nac2, bd, set(C.ESTADOS_VIGENTES_CONOCIDOS), {"05", "17", "27"})
    assert r.cruzan == r2.cruzan and r.no_cruzan.df().shape == r2.no_cruzan.df().shape
    assert list(r.nv_filas.df()["ESTADO_BDUA"]) == list(r2.nv_filas.df()["ESTADO_BDUA"])
    assert "X" not in set(r.nv_filas.df()["ESTADO_BDUA"])


def test_archivos_por_prestador_como_las_consultas_del_area():
    import pandas as pd
    from cruce import municipios as M
    from cruce.config import prestadores_por_defecto
    f = lambda reg, ips, ciudad="154", dep="05": dict(REGIMEN=reg, DEPARTAMENTO_PORTABILIDAD=dep, CIUDAD_PORTABILIDAD=ciudad, IPS_ASIGNADA=ips, NOM_IPS="")
    final = pd.DataFrame([f("SUBSIDIADO", "051540220101"), f("SUBSIDIADO", "051540220101"), f("SUBSIDIADO", "051541468702"),
                          f("SUBSIDIADO", ""), f("CONTRIBUTIVO", "051541468702"), f("CONTRIBUTIVO", "OTRA"), f("CONTRIBUTIVO", ""),
                          f("SUBSIDIADO", "050010909901", "360"), f("CONTRIBUTIVO", "X", "001"), f("SUBSIDIADO", "X", "001"),
                          f("SUBSIDIADO", "052500213301", "250")])
    d = prestadores_por_defecto()
    n = lambda a: len(M.filas_del_prestador(final, d, a))
    assert n("BD CAUCASIA - E.S.E. HOSPITAL CESAR URIBE - RECUPERACION") == 2          # subsidiado con la IPS principal
    assert n("BD CAUCASIA - E.S.E. HOSPITAL CESAR URIBE - PYM") == 3                    # subsidiado con cualquiera de las dos
    assert n("BD CAUCASIA - MEFESALUD IPS - RECUPERACION") == 1 + 1 + 3                 # subsidiado con su IPS o sin IPS + todo el contributivo
    prom = M.filas_del_prestador(final, d, "BD PROMEDAN")                               # Medellín solo contributivo; Itagüí ambos; IPS forzada
    assert len(prom) == 2 and set(prom.df()["IPS_ASIGNADA"]) == {"050010909901"}
    assert final.loc[8, "IPS_ASIGNADA"] == "X"                                         # la base final no se modifica
    tabla = M.prestadores(final, d, [])
    assert tabla.set_index("ARCHIVO").loc["BD PROMEDAN", "CARPETA"] == "VARIOS MUNICIPIOS"
    auto = M.agrupar(final, [], d)                  # Caucasia y El Bagre salen por prestador; Promedan es adicional y no quita nada
    assert set(zip(auto["MUNICIPIO"], auto["REGIMEN"])) == {("360", "SUBSIDIADO"), ("001", "CONTRIBUTIVO"), ("001", "SUBSIDIADO")}


def test_varias_llaves_cruzan_por_cualquiera_de_ellas(datos):
    nac, bd = datos[0], datos[2]
    est = set(C.ESTADOS_VIGENTES_CONOCIDOS)
    uno = P.cruzar(nac, bd, est, {"05", "17", "27"}, llaves=["tipo_numero"])
    num = P.cruzar(nac, bd, est, {"05", "17", "27"}, llaves=["solo_numero"])
    ambas = P.cruzar(nac, bd, est, {"05", "17", "27"}, llaves=["tipo_numero", "solo_numero"])
    assert ambas.cruzan == max(uno.cruzan, num.cruzan)                  # solo_numero incluye a tipo+número
    assert ambas.por_llave == {"tipo_numero": uno.cruzan, "solo_numero": num.cruzan}
    assert ambas.cruzan + len(ambas.no_cruzan) == ambas.base_n and ambas.llaves == ["tipo_numero", "solo_numero"]
    assert P.columnas_llave_faltantes(nac, bd, ["tipo_numero", "afl_id"]) != []   # AFL_ID_BDUA no está en los datos de prueba


def test_csv_de_excel_en_windows_conserva_tildes_y_enie():
    from cruce.lectura import leer_tabla
    contenido = "TIPO_IDENTIFICACION;NUMERO_IDENTIFICACION;CIUDAD\nCC;0012;PEÑOL\nTI;99;MEDELLÍN\n".encode("cp1252")
    t, _ = leer_tabla("base.csv", contenido)
    assert t["CIUDAD"].tolist() == ["PEÑOL", "MEDELLÍN"] and t["NUMERO_IDENTIFICACION"].tolist() == ["0012", "99"]


def test_excel_con_calamine_da_los_mismos_textos_que_openpyxl():
    import datetime as dt, io
    import pandas as pd
    from openpyxl import Workbook
    from cruce.lectura import preparar_tabla
    wb = Workbook(); ws = wb.active
    ws.append(["NUM", "FECHA", "FECHAHORA", "CEL", "DEP", "VALOR", "VACIO"])
    ws.append([1234567, dt.datetime(2020, 1, 5), dt.datetime(2020, 1, 5, 13, 30), 3001234567, "05", 1.5, None])
    ws.append(["00123", dt.date(1999, 12, 31), dt.datetime(2021, 2, 3), "3001234567", 5, 2.0, ""])
    b = io.BytesIO(); wb.save(b)
    leer = lambda motor: preparar_tabla(pd.read_excel(io.BytesIO(b.getvalue()), dtype=str, keep_default_na=False, na_filter=False, engine=motor))[0]
    pd.testing.assert_frame_equal(leer("calamine"), leer("openpyxl"))
