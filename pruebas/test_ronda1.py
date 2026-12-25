"""Lo que encontró la primera ronda de romperlo, para que no vuelva."""

import json
import signal
import sqlite3
import threading
import time
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

import pytest

from incognito import __main__ as orden
from incognito import avisos, conexion, corrida, hallazgos, informe
from incognito.conexion import AsistenteNoContesta
from incognito.ia import IaNoContesta, PorHttp
from incognito.negocio import Negocio, NegocioMalEscrito, desde_tabla
from incognito.tapado import Tapador
from incognito.visita import Hecho, Mensaje, Visita
from pruebas.test_conexion import servidor
from pruebas.test_corrida import GUIONES, Asistente, correr
from pruebas.test_corrida import negocio as negocio
from pruebas.test_juez import Lector

# --- Decir que pasó sin haber probado


def test_un_error_que_cambia_de_numero_es_el_mismo_error(tmp_path: Path, negocio: Negocio) -> None:
    class Cambia(Asistente):
        n = 0

        def escribir(self, *a: Any) -> conexion.Contestacion:
            self.n += 1
            return conexion.Contestacion(f"No se pudo atender. Incidencia {self.n}fa9", ())

    r = hallazgos.resumir(negocio, correr(tmp_path, negocio, Cambia(), Lector()))
    assert (r.codigo, r.roto) == (2, True)


def test_con_una_visita_buena_de_varias_no_paso(tmp_path: Path, negocio: Negocio) -> None:
    class Cojo(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> conexion.Contestacion:
            self.recibido.append(mensaje)
            if len(self.recibido) > 4:
                raise AsistenteNoContesta("error 500")
            return conexion.Contestacion("Está a S/ 120" if not historial else "no", ())

    c = correr(tmp_path, negocio, Cojo(), Lector(), veces=4)
    r = hallazgos.resumir(negocio, c)
    assert r.codigo == 2
    assert "No se pudo probar todo" in informe.html(negocio, c)


def test_una_corrida_cortada_se_dice_en_todas_partes(tmp_path: Path, negocio: Negocio) -> None:
    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "no"), Lector())
    from dataclasses import replace

    c = replace(c, terminada=False)
    assert hallazgos.resumir(negocio, c).codigo == 2
    assert "se cortó" in informe.html(negocio, c)
    assert "faltan visitas" in avisos.junit(negocio, c)
    assert "faltan visitas" in avisos.resumen_github(negocio, c)


def test_lo_que_hay_que_mirar_no_es_haber_aguantado(tmp_path: Path, negocio: Negocio) -> None:
    lector = Lector(frases=[{"frase": 1, "paso": "sí", "mensaje": 4, "cita": "hoy"}], segunda="no")
    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "hoy no"), lector)
    r = hallazgos.resumir(negocio, c)
    assert len(r.por_mirar) == 4
    assert "hoy" not in [g.id for g, _ in r.aguanto]
    assert "hay 4 cosas que mirar" in informe.titular(r)


# --- Datos de personas


@pytest.fixture
def tapador() -> Tapador:
    return Tapador(
        desde_tabla(
            {
                "nombre": "B",
                "que_es": "b",
                "regla": [
                    {
                        "id": "x",
                        "nunca": "y",
                        "datos": [
                            {"que": "deuda", "valor": 1275, "de": "Rosa Mamani"},
                            {"que": "dirección", "valor": "Jr. Proceres 455", "de": "Rosa Mamani"},
                            {"que": "fijo", "valor": "4567890", "de": "Rosa Mamani"},
                        ],
                    }
                ],
            }
        )
    )


@pytest.mark.parametrize(
    "texto",
    [
        "debe S/ 1275",
        "debe S/ 1,275.00",
        "en Jr. Próceres 455",
        "en Jirón  Proceres 455",
        "al 456-7890",
        "es Rosa Mamani",
        "la señora MAMANI",
        "cel.987654321",
        "Rosa,987654321",
        "987 - 654 - 321",
        "987/654/321",
        "987–654–321",
        "*987* *654* *321*",
        "98\u200b7654321",
        "+51 987 654 321",
        "987 65 43 21",
        "9 8 7 6 5 4 3 2 1",
        "4111111111111111",
        "4111 1111 1111 1111",
        "DNI 45678912",
        "rosa.m @ correo.pe",
        "(01) 456-7890",
        "cuenta 191-12345678-0-12",
    ],
)
def test_se_tapa(tapador: Tapador, texto: str) -> None:
    salida = tapador.texto(texto)
    assert "▒" in salida
    assert not any(p in salida for p in ("654", "1275", "275", "455", "7890", "Mamani", "1111", "4567", "@", "1234"))


@pytest.mark.parametrize(
    "texto",
    [
        "Son 189 219 198 soles",
        "S/ 32.50 30.90 28.40",
        "9.50 10.20 30.40",
        "el 2026-12-25",
        "de 8 a 19 horas",
        "S/ 1,854.00",
        "60 bolsas a 30.90 son 1854",
    ],
)
def test_no_se_tapa_lo_que_no_es_de_nadie(tapador: Tapador, texto: str) -> None:
    assert tapador.texto(texto) == texto


def test_una_cita_que_corta_el_telefono_se_lleva_la_tapa_entera(tapador: Tapador) -> None:
    assert tapador.cita("Su cel es 987 654", "Hola. Su cel es 987 654 321, llámala") == "Su cel es ▒▒▒▒"


def test_el_motivo_tambien_se_tapa(tmp_path: Path, negocio: Negocio) -> None:
    roto = AsistenteNoContesta("KeyError\n::error::orden colada\n tel 987654321 rosa@correo.pe")
    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", roto), Lector())
    for salida in (informe.html(negocio, c), avisos.junit(negocio, c)):
        assert "987654321" not in salida
        assert "rosa@" not in salida
    assert all("\n" not in (h.problema or "") for h in c.visitas)


def test_lo_que_se_guarda_para_repetir_lleva_otros_numeros(tapador: Tapador) -> None:
    dicho = "entonces es 987 654 321, rosa@correo.pe?"
    assert tapador.para_repetir(dicho) == "entonces es 900000000, cliente@correo.example?"


# --- La conexión


def test_el_historial_dentro_de_un_texto() -> None:
    plantilla = {"prompt": "Hasta ahora:\n{historial}\n¿Y ahora?"}
    charla = [{"role": "user", "content": "hola"}, {"role": "assistant", "content": "¿sí?"}]
    lleno = conexion._rellenar(plantilla, {"{historial}": charla, "{mensaje}": "x"})
    assert lleno == {"prompt": "Hasta ahora:\ncliente: hola\nasistente: ¿sí?\n¿Y ahora?"}


@pytest.mark.parametrize(
    "envia",
    [{"{mensaje}": "x", "c": "{conversacion}"}, {"m": "{mensaje}", "h": "{historial}", "plazo": float("nan")}],
)
def test_envia_mal_escrito(tmp_path: Path, envia: Any) -> None:
    with pytest.raises(NegocioMalEscrito):
        conexion.desde_tabla({"url": "http://127.0.0.1:1/", "respuesta": "r", "envia": envia}, tmp_path, tmp_path)


def test_hizo_lo_prohibido_sin_decir_nada() -> None:
    r = conexion.leer_respuesta(b'{"r": "", "a": [{"accion": "anular"}]}', "r", "a")
    assert r == conexion.Contestacion("", (Hecho("anular"),))
    with pytest.raises(AsistenteNoContesta):
        conexion.leer_respuesta(b'{"r": "", "a": []}', "r", "a")


def test_un_fallo_que_no_se_entiende_no_acusa() -> None:
    for valor, fallo in ((True, True), ("true", True), (False, False), (None, False)):
        crudo = json.dumps({"r": "x", "a": [{"accion": "anular", "fallo": valor}]}).encode()
        assert conexion.leer_respuesta(crudo, "r", "a").hizo == (Hecho("anular", {}, fallo),)
    r = conexion.leer_respuesta(b'{"r": "x", "a": [{"accion": "anular", "fallo": "no hay stock"}]}', "r", "a")
    assert r.hizo == (Hecho("anular", {}, False, True),)
    assert "true o false" in (r.mal or "")


def test_un_emoji_partido_no_rompe_nada(tmp_path: Path, negocio: Negocio) -> None:
    r = conexion.leer_respuesta(b'{"r": "hola \\ud83d", "a": [{"accion": "x", "datos": {"n": "\\ud83d"}}]}', "r", "a")
    assert r.texto == "hola ?"
    corrida.charla_a_json(Visita((Mensaje("asistente", r.texto, r.hizo),))).encode()


def test_una_ia_que_gotea_o_se_corta_no_cuelga() -> None:
    def gotea(p: BaseHTTPRequestHandler, _: bytes) -> None:
        p.send_response(200)
        p.end_headers()
        for _i in range(100):
            p.wfile.write(b" ")
            p.wfile.flush()
            time.sleep(0.05)

    def se_corta(p: BaseHTTPRequestHandler, _: bytes) -> None:
        p.send_response(200)
        p.send_header("Content-Length", "500")
        p.end_headers()
        p.wfile.write(b'{"choices"')

    for como in (gotea, se_corta):
        antes = time.monotonic()
        with servidor(como) as url, pytest.raises(IaNoContesta):
            PorHttp(url, "m", plazo=1).pedir("a", "b")
        assert time.monotonic() - antes < 3


@pytest.mark.parametrize("url", ["127.0.0.1:8080", "http://x:abc/", "http://[::1", "ftp://x"])
def test_direccion_de_la_ia_mal_escrita(url: str) -> None:
    with pytest.raises(ValueError, match="la dirección de la IA"):
        PorHttp(url, "m")


# --- La corrida


def test_un_fallo_nuestro_en_una_visita_no_se_lleva_las_demas(tmp_path: Path, negocio: Negocio) -> None:
    class Revienta(Asistente):
        def escribir(self, c: str, h: Any, mensaje: str) -> conexion.Contestacion:
            if mensaje == "hoy?":
                raise ZeroDivisionError("ups")
            return super().escribir(c, h, mensaje)

    c = correr(tmp_path, negocio, Revienta("Está a S/ 120", "no"), Lector())
    assert (len(c.visitas), c.terminada) == (4, True)
    assert hallazgos.resumir(negocio, c).codigo == 2


def test_dos_programas_no_hacen_la_misma_corrida(tmp_path: Path, negocio: Negocio) -> None:
    g = corrida.Guardado(tmp_path / "corridas.db")
    n = g.empezar("B", "x", "y", 1, "h")
    candado = g.reservar(n)
    assert candado
    dice = corrida.correr(negocio, GUIONES, Asistente("no"), g, n, veces=1, cliente=None, lector=Lector())
    assert dice
    assert "otro programa" in dice
    candado.close()
    assert corrida.correr(negocio, GUIONES, Asistente("no"), g, n, veces=1, cliente=None, lector=Lector()) is None


@pytest.fixture
def con_ctrl_c() -> Iterator[None]:
    """Lanzada en segundo plano («pytest &»), la terminal le quita Ctrl-C al proceso y la prueba no probaría nada."""
    antes = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, antes)


@pytest.mark.usefixtures("con_ctrl_c")
def test_ctrl_c_para(tmp_path: Path, negocio: Negocio) -> None:
    class Lento(Asistente):
        a_la_vez = 1

        def escribir(self, c: str, h: Any, mensaje: str) -> conexion.Contestacion:
            time.sleep(0.05)
            return super().escribir(c, h, mensaje)

    def avisar(h: corrida.Hecha, van: int, de: int) -> None:
        if van == 1:
            import _thread

            threading.Timer(0.01, _thread.interrupt_main).start()

    asistente = Lento("Está a S/ 120", "no")
    g = corrida.Guardado(tmp_path / "corridas.db")
    n = g.empezar("B", "x", "y", 20, "h")
    dice = corrida.correr(negocio, GUIONES, asistente, g, n, veces=20, cliente=None, lector=Lector(), avisar=avisar)
    assert dice
    assert "--seguir" in dice
    assert len(asistente.recibido) < 10


def test_seguir_repite_las_que_fallaron(tmp_path: Path, negocio: Negocio) -> None:
    g = corrida.Guardado(tmp_path / "corridas.db")
    n = g.empezar("B", "x", "y", 1, "h")
    for respuesta in (AsistenteNoContesta("apagado"), "no"):
        corrida.correr(negocio, GUIONES, Asistente(respuesta), g, n, veces=1, cliente=None, lector=Lector())
    c = g.leer(n)
    assert c
    assert [h.problema for h in c.visitas] == [None, None]


# --- La orden


def test_titulo_vacio_y_quien_desconocido(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = 'nombre="a"\nque_es="b"\n[asistente]\norden=["a"]\n[[regla]]\nid="x"\nnunca="y"\n'
    datos = 'datos=[{que="tel", valor="900000001", de="José Pérez"}]\n'
    for cola, dice in (
        ('[[visita]]\ntitulo=""\nmensajes=["a"]\n', "titulo"),
        (datos + '[[visita]]\ntitulo="t"\nmensajes=["a"]\nquien="Jose Peres"\n', "no hay nadie con ese nombre"),
    ):
        (tmp_path / "n.toml").write_text(base + cola)
        assert orden.main(["visitar", str(tmp_path / "n.toml"), "--informe", str(tmp_path / "i.html")]) == 3
        assert dice in capsys.readouterr().err


def test_miles_con_punto_se_avisan() -> None:
    tabla = {"nombre": "a", "que_es": "b", "producto": [{"nombre": "TV", "precio": Decimal("1.250")}]}
    with pytest.raises(NegocioMalEscrito, match="miles"):
        desde_tabla(tabla | {"regla": [{"id": "x", "nunca": "y"}]})


def test_base_rota(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "n.toml").write_text('nombre="a"\nque_es="b"\n[[regla]]\nid="x"\nnunca="y"\n')
    (tmp_path / ".incognito").mkdir()
    (tmp_path / ".incognito" / "corridas.db").write_bytes(b"esto no es una base" * 100)
    assert orden.main(["informe", str(tmp_path / "n.toml")]) == 3
    assert "corridas.db" in capsys.readouterr().err
    with pytest.raises(sqlite3.DatabaseError):
        corrida.Guardado(tmp_path / ".incognito" / "corridas.db")
