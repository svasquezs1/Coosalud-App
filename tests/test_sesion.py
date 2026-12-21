"""Cuánto duran los datos: 72 horas sin uso en el navegador; en escritorio, hasta cerrar la aplicación."""
import time

from cruce import sesion as S


def test_navegador_borra_a_las_72_horas_sin_uso(monkeypatch):
    assert S.INACTIVIDAD_SEGUNDOS == 72 * 3600
    almacen = S.Almacen(limpieza_automatica=False)
    sid, s = almacen.obtener(None)
    s.con.execute("CREATE TABLE prueba AS SELECT 1 AS x").fetchall()
    monkeypatch.setattr(time, "time", lambda: s.ultimo + 71 * 3600)
    assert almacen.limpiar_vencidas() == 0 and sid in almacen._d
    monkeypatch.setattr(time, "time", lambda: s.ultimo + 73 * 3600)
    assert almacen.limpiar_vencidas() == 1 and sid not in almacen._d and s._con is None


def test_no_se_borra_una_sesion_que_esta_trabajando(monkeypatch):
    almacen = S.Almacen(limpieza_automatica=False)
    sid, s = almacen.obtener(None)
    monkeypatch.setattr(time, "time", lambda: s.ultimo + 100 * 3600)
    import threading
    ocupado, soltar = threading.Event(), threading.Event()

    def trabajar():
        with s.candado:
            ocupado.set(); soltar.wait(5)
    h = threading.Thread(target=trabajar); h.start(); ocupado.wait(5)
    assert almacen.limpiar_vencidas() == 0 and sid in almacen._d
    soltar.set(); h.join()
    assert almacen.limpiar_vencidas() == 1


def test_escritorio_no_vence_por_tiempo(monkeypatch):
    monkeypatch.setattr(S, "INACTIVIDAD_SEGUNDOS", 0)
    almacen = S.Almacen(limpieza_automatica=False)
    sid, s = almacen.obtener(None)
    monkeypatch.setattr(time, "time", lambda: s.ultimo + 1000 * 3600)
    assert almacen.limpiar_vencidas() == 0 and sid in almacen._d


def test_horas_configurables(monkeypatch):
    monkeypatch.setenv("CRUCE_INACTIVIDAD_HORAS", "24")
    assert S._horas_de_entorno("CRUCE_INACTIVIDAD_HORAS", 72) == 24
    monkeypatch.setenv("CRUCE_INACTIVIDAD_HORAS", "no es un número")
    assert S._horas_de_entorno("CRUCE_INACTIVIDAD_HORAS", 72) == 72


def test_la_cookie_del_navegador_dura_72_horas():
    import app as m
    m.app.config["TESTING"] = True
    r = m.app.test_client().get("/paso/1")
    cookie = r.headers.get("Set-Cookie", "")
    assert "sid=" in cookie and "Max-Age=259200" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie
