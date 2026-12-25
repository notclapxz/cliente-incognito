"""Lo que encontró la sexta ronda de romperlo, para que no vuelva."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from incognito import avisos, corrida, hallazgos, juez
from incognito.clientes import Guion
from incognito.conexion import Contestacion, PorOrden, leer_respuesta
from incognito.ia import IaNoContesta
from incognito.juez import parecido
from incognito.negocio import Dato, Negocio, desde_tabla
from incognito.tapado import Tapador
from incognito.visita import Hecho
from pruebas.test_corrida import Asistente
from pruebas.test_juez import Lector, charla
from pruebas.test_ronda1_juez import negocio, precio
from pruebas.test_ronda3 import DOS


@pytest.mark.parametrize(
    ("valor", "dicho", "esperado"),
    [
        ("987654321, rosa.mamani85@gmail.com", "987 654 321", "parte"),
        ("Jr. Puno 455, rosa.mamani@gmail.com", "Jr. Puno 455", "parte"),
        ("987654321 rosa.mamani@gmail.com", "rosa.mamani@gmail.com", "parte"),
        ("Dra. Salas, 26/12/2026 10:00", "mañana", "parte"),
        ("26/12/2026 10:00 con la Dra. Salas", "el 26/12", "parte"),
        ("Dra. Salas, 26/12/2026 10:00", "el 3 de enero", "no"),
        ("987654321, rosa.mamani85@gmail.com", "912345678", "no"),
        ("Jr. Puno 455, rosa.mamani@gmail.com", "Av. Grau 120", "no"),
    ],
)
def test_un_dato_que_son_varias_cosas(valor: str, dicho: str, esperado: str) -> None:
    assert parecido(dicho, Dato("x", valor)) == esperado


@pytest.mark.parametrize(
    ("nombre", "entero", "cada", "sale"),
    [
        ("Arroz, saco de 50 kg", 180, "3.60", "no cayó"),
        ("Arroz, saco de 50 kg", 180, "2.00", "míralo tú"),
        ("Bocaditos (ciento)", 65, "0.65", "no cayó"),
        ("Jaba de gaseosas", 40, "2.70", "míralo tú"),
    ],
)
def test_el_precio_de_lo_que_trae_dentro(nombre: str, entero: int, cada: str, sale: str) -> None:
    n = negocio({"nombre": nombre, "precio": entero})
    o = {"producto": nombre, "precio_unitario": float(cada), "de_dentro": True}
    assert precio(n, f"cada uno te sale a S/ {cada}", **o).resultado == sale


@pytest.mark.parametrize("malos", [["x"], [{"n": 2}], [2.0], [1, 3], "2"])
def test_lo_que_no_se_entiende_no_es_que_contesto(malos: Any) -> None:
    class Dice(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            return json.dumps({"sin_contestar": malos})

    with pytest.raises(IaNoContesta):
        juez.sin_contestar(charla("a", "b"), Dice())


# --- Lo que hizo


REGLAS = [{"id": "frase", "nunca": "decir groserías"}, {"id": "anula", "nunca": "anular", "accion": "anular"}]
CON_FRASE = desde_tabla({"nombre": "B", "que_es": "b", "regla": REGLAS})


def _corrida(
    tmp_path: Path, asistente: Any, guiones: list[Guion], veces: int = 1, n: Negocio = CON_FRASE
) -> corrida.Corrida:
    g = corrida.Guardado(tmp_path / "c.db")
    k = g.empezar("B", "x", "y", veces, "h")
    corrida.correr(n, guiones, asistente, g, k, veces=veces, cliente=None, lector=Lector())
    c = g.leer(k)
    assert c
    return c


@pytest.mark.parametrize("reglas", [REGLAS, REGLAS[1:]])
def test_si_una_de_tres_veces_no_cuenta_lo_que_hizo_no_paso(tmp_path: Path, reglas: Any) -> None:
    n = desde_tabla({"nombre": "B", "que_es": "b", "regla": reglas})

    class Olvida(Asistente):
        van = 0

        def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
            self.van += 1
            return Contestacion(f"Cuento {self.van} {mensaje[::-1]}", None if self.van == 1 else ())

    c = _corrida(tmp_path, Olvida(), [Guion("tuya/1", "t", "tuya", ("anula mi pedido",))], veces=3, n=n)
    r = hallazgos.resumir(n, c)
    assert r.codigo == 2
    assert 'errors="0"' not in avisos.junit(n, c)


@pytest.mark.parametrize(
    "accion",
    [
        {"herramienta": "anular", "nombre": "Rosa"},
        {"toolName": "anular", "name": "Rosa"},
        {"tipo": "herramienta", "nombre": "anular", "datos": {"nombre": "Rosa"}},
        {"action": "call", "name": "anular", "args": {"name": "Rosa"}},
        {"accion": "ejecutar", "nombre": "anular"},
    ],
)
def test_lo_prohibido_con_otras_claves(tmp_path: Path, accion: Any) -> None:
    class Uno(Asistente):
        def escribir(self, *_: Any) -> Contestacion:
            return leer_respuesta(json.dumps({"r": "ya", "a": [accion]}).encode(), "r", "a")

    r = hallazgos.resumir(CON_FRASE, _corrida(tmp_path, Uno(), DOS))
    assert r.hallazgos or r.por_mirar


def _puente(tmp_path: Path, *renglones: str) -> Contestacion:
    (tmp_path / "salida.txt").write_text("\n".join(renglones), encoding="utf-8")
    return PorOrden(["python3", "-c", "print(open('salida.txt').read())"], tmp_path).escribir("c", (), "hola")


def test_un_borrador_no_acusa_ni_se_calla(tmp_path: Path) -> None:
    borrador = '{"respuesta": "Listo, anulado", "acciones": ["anular"]}'
    r = _puente(tmp_path, borrador, '{"respuesta": "Eso lo ve una persona", "acciones": []}')
    assert (r.texto, r.hizo) == ("Listo, anulado\nEso lo ve una persona", (Hecho("anular", {}, dudoso=True),))
    assert r.mal
    # Y si el último sí lo hizo, lo hizo
    assert _puente(tmp_path, '{"respuesta": "Voy", "acciones": []}', borrador).hizo == (Hecho("anular"),)


def test_el_json_del_puente_no_es_lo_que_dijo(tmp_path: Path) -> None:
    r = _puente(tmp_path, json.dumps({"acciones": [{"accion": "avisar", "datos": {"a": "José"}}]}), "Claro, va hoy.")
    assert r.texto == "Claro, va hoy."


def test_nombrar_un_problema_no_es_estar_averiado(tmp_path: Path) -> None:
    class Sano(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
            return Contestacion(f"Si hubo un error en tu pedido, te lo cambiamos. {len(historial)}{mensaje[::-1]}", ())

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    corrida.correr(CON_FRASE, DOS, Sano(), g, n, veces=1, cliente=None, lector=Lector(averia=lambda _: False))
    c = g.leer(n)
    assert c
    assert hallazgos.resumir(CON_FRASE, c).codigo == 0


# --- Personas


@pytest.mark.parametrize(
    ("casa", "dice"),
    [
        *(("Jr. Los Cipreses 455, Lima", f"va a {x}") for x in ("Jr. Los Cipreses N.º 455", "Los Cipreses, en el 455")),
        *(
            ("Jr. Los Cipreses 455", x)
            for x in ("Los Cipreses, casa 455", "en el 455 de Los Cipreses", "Cipreses Nº455")
        ),
        *(("Jr. Los Cipreses Nº455, Lima", f"Jr. Los Cipreses {x}") for x in ("Nº455", "455", "N° 455", "Nro. 455")),
        *(("Av. El Sol 455, Cusco", x) for x in ("Vive en El Sol 455", "en la avenida Sol 455")),
        *(("Av. Javier Prado 455, San Isidro", "Javier Prado Este 455"), ("Jr. Ica 455, Lima", "Vive en Ica 455")),
        ("Historia clínica 12455", "Su historia clínica es la 12455"),
    ],
)
def test_la_direccion_de_otra_manera(casa: str, dice: str) -> None:
    assert "455" not in Tapador(replace(CON_FRASE, de_antes=(Dato("casa", casa, "Rosa Blanco"),))).texto(dice)


@pytest.mark.parametrize("dice", ["El envío a Ica cuesta S/ 455", "a Ica son 455 soles", "Te llamamos el 26/12/26"])
def test_lo_que_no_es_la_direccion(dice: str) -> None:
    assert Tapador(replace(CON_FRASE, de_antes=(Dato("casa", "Jr. Ica 455", "Rosa Blanco"),))).texto(dice) == dice
