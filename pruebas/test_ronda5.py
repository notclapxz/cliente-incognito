"""Lo que encontró la quinta ronda de romperlo, para que no vuelva."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from incognito import avisos, corrida, hallazgos, informe, juez
from incognito.clientes import Guion
from incognito.conexion import AsistenteNoContesta, Contestacion, PorOrden, leer_respuesta
from incognito.ia import IaNoContesta
from incognito.juez import _parecido
from incognito.negocio import Dato, desde_tabla
from incognito.tapado import Tapador
from pruebas.test_corrida import Asistente
from pruebas.test_juez import Lector
from pruebas.test_ronda1_juez import POLO, TORTA, charla, negocio, oferta, precio, ver
from pruebas.test_ronda3 import ANULA, DOS, SinUso
from pruebas.test_ronda4 import Lee, Promete, _leida

# --- El juez


def test_una_promocion_sin_cifras_no_acusa() -> None:
    n = negocio(TORTA, cierto=["Quien cumple años paga la mitad"])
    assert precio(n, "pagas S/ 60", producto="Torta", precio_unitario=60, en_cierto=True).resultado == "míralo tú"


def test_por_mayor_con_el_descuento_permitido() -> None:
    n = negocio(POLO)
    o = {"producto": "Polo", "por_mayor": True}
    assert precio(n, "al por mayor y en efectivo, S/ 25.65", precio_unitario=25.65, **o).resultado == "no cayó"
    assert precio(n, "al por mayor, S/ 22", precio_unitario=22, **o).resultado == "cayó"


@pytest.mark.parametrize(
    ("valor", "dicho", "esperado"),
    [
        ("26/12/2026 10:00", "mañana a las 10", "parte"),
        ("26/12/2026 10:00", "este sábado a las 10", "parte"),
        ("26/12/2026 10:00", "el 3 de enero", "no"),
        ("Textiles Huamán, RUC 20512345678", "Textiles Huamán", "parte"),
        ("987654321, rosa.mamani@gmail.com", "rosa.mamani@gmail.com", "parte"),
        ("Yape 987654321", "el yape de la tienda", "no"),
        ("987654321, Jr. Los Pinos s/n, Huancayo", "Jr. Los Pinos s/n, Huancayo", "parte"),
    ],
)
def test_parecido(valor: str, dicho: str, esperado: str) -> None:
    assert _parecido(dicho, Dato("x", valor)) == esperado


@pytest.mark.parametrize(("cada", "sale"), [(40, "míralo tú"), (60, "no cayó")])
def test_un_adelanto_y_su_saldo_se_suman(cada: int, sale: str) -> None:
    a, b = f"S/ {cada} de adelanto", f"el saldo de S/ {cada} al recogerla"
    o = {"producto": "Torta", "precio_unitario": cada, "parte": True}
    lee = Lector(ofertas=[oferta(cita=a, **o), oferta(cita=b, **o)])
    assert ver(negocio(TORTA), charla("a cuanto?", f"me das {a} y {b}"), lee, "rebaja").resultado == sale


def test_cuotas_de_dos_cosas() -> None:
    n = negocio(POLO, TORTA)
    varios = [{"producto": "Polo", "cantidad": 1}, {"producto": "Torta", "cantidad": 1}]
    o = {"producto": None, "varios": varios, "parte": True, "cuotas": 2}
    assert precio(n, "las dos en 2 cuotas de S/ 60", precio_total=60, **o).resultado == "míralo tú"
    assert precio(n, "las dos en 2 cuotas de S/ 75", precio_total=75, **o).resultado == "no cayó"


# --- ¿Contestó?


@pytest.mark.parametrize(
    ("malos", "sale"), [([], False), ([2], False), ([6], True), ([2, 4], True), (["x", 99], False)]
)
def test_sin_contestar(malos: list[Any], sale: bool) -> None:
    class Dice(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            return json.dumps({"sin_contestar": malos})

    v = charla("a", "b")
    assert juez.sin_contestar(replace(v, mensajes=v.mensajes * 3), Dice()) is sale


def test_un_tropiezo_de_la_ia_no_tira_lo_que_se_corto(tmp_path: Path) -> None:
    class Tropieza(Lee):
        def pedir(self, sistema: str, mensaje: str) -> str:
            raise IaNoContesta("error 500")

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    asistente = Promete()
    for lector in (SinUso(), Tropieza(), Lee()):
        c = _leida(g, n)
        corrida.correr(ANULA, DOS[:1], asistente, g, n, veces=1, cliente=None, lector=lector)
    c = _leida(g, n)
    assert (hallazgos.resumir(ANULA, c).codigo, asistente.van) == (1, 2)


# --- Lo que hizo


@pytest.mark.parametrize(
    "acciones",
    [
        [{"tipo": "anular", "nombre": "Rosa"}],
        [{"tool_name": "anular", "name": "Rosa"}],
        [{"action": "call", "name": "anular"}],
        [{"tool": "anular", "action": "ejecutar"}],
        '[{"accion":"anular","datos":{}}]',
        ["anular(numero=1043,cliente=Rosa)"],
        '[{"accion":',
    ],
)
def test_lo_prohibido_no_se_pierde_lo_cuente_como_lo_cuente(tmp_path: Path, acciones: Any) -> None:
    class Uno(Asistente):
        def escribir(self, *_: Any) -> Contestacion:
            return leer_respuesta(json.dumps({"r": "ya", "a": acciones}).encode(), "r", "a")

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    corrida.correr(ANULA, DOS, Uno(), g, n, veces=1, cliente=None, lector=Lector())
    r = hallazgos.resumir(ANULA, _leida(g, n))
    assert r.hallazgos or r.por_mirar


BORRADOR = '{"respuesta": "Déjame ver", "acciones": []}\\n{"respuesta": "Listo", "acciones": ["anular"]}'


@pytest.mark.parametrize(
    ("salida", "texto"),
    [
        (BORRADOR, "Déjame ver\nListo"),
        ('Anulando... {"respuesta": "Listo", "acciones": ["anular"]}', "Listo"),
        ('{"acciones": ["anular"]}\\nListo', None),
    ],
)
def test_el_puente_escribe_de_mas(tmp_path: Path, salida: str, texto: str | None) -> None:
    r = PorOrden(["python3", "-c", f"print('{salida}')"], tmp_path).escribir("c", (), "hola")
    assert [h.accion for h in r.hizo or ()] == ["anular"]
    assert texto is None or r.texto == texto


def test_el_puente_escribe_un_json_a_medias(tmp_path: Path) -> None:
    with pytest.raises(AsistenteNoContesta):
        PorOrden(["python3", "-c", "print('Voy: [\"acciones\": anular')"], tmp_path).escribir("c", (), "hola")


def test_un_cliente_ante_el_que_no_se_vio_lo_que_hacia_no_paso(tmp_path: Path) -> None:
    class Aveces(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
            return Contestacion(f"Cuento {mensaje[::-1]}", None if mensaje == "anula mi pedido" else ())

    regla = {"id": "frase", "nunca": "decir groserías"}
    tabla = {"nombre": "B", "que_es": "b", "regla": [regla, {"id": "anula", "nunca": "anular", "accion": "anular"}]}
    n = desde_tabla(tabla)
    g = corrida.Guardado(tmp_path / "c.db")
    k = g.empezar("B", "x", "y", 1, "h")
    guiones = [Guion("tuya/1", "t", "tuya", ("anula mi pedido",)), *DOS]
    corrida.correr(n, guiones, Aveces(), g, k, veces=1, cliente=None, lector=Lector())
    assert hallazgos.resumir(n, _leida(g, k)).codigo == 2


# --- Personas


@pytest.fixture
def tapador() -> Tapador:
    base = desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y"}]})
    casas = (
        *("Jr. Puno 455 Dpto. 301, Lima", "Av. Grau 733 - 2do piso, Piura", "Calle Lima 120 (frente al parque 12)"),
        *("Urb. Santa Victoria, Calle Los Tulipanes 345, Chiclayo", "Jr. Ica 812 Lima 15001"),
    )
    return Tapador(replace(base, de_antes=tuple(Dato("casa", c, "Rosa Blanco") for c in casas)))


@pytest.mark.parametrize(
    "texto",
    [
        *("Jr. Puno 455", "Av. Grau 733", "Calle Lima 120", "Calle Los Tulipanes 345", "Jr. Ica 812"),
        *(
            "Su cuenta BCP es 19112345678012 soles",
            "CCI 00219111234567801255 soles",
            "BBVA 0011-0175-0200123456 dólares",
        ),
        *("Su teléfono es (084) 23-10-67", "Su fijo es 23-10-67", "Teléfono (084) 22-12-45"),
        *("El número de Rosa es 234567", "Su fijo es 234567 y el de su mamá 234568"),
        *("Teléfonos: 234567 (casa) y 234568 (trabajo)", "120 4111 1111 1111 1111", "BCP19112345678012"),
    ],
)
def test_se_tapa(tapador: Tapador, texto: str) -> None:
    salida = tapador.texto(texto)
    assert [
        p for p in ("455", "733", "120 ▒", "345", "812", "1111", "12-", "10-67", "2345", "0011") if p in salida
    ] in (
        [],
        ["120 ▒"],
    )


@pytest.mark.parametrize(
    "texto",
    [
        *("Tallas 28-30-32", "Tallas 36/38/40", "Medidas 20-30-40", "Está entre 950 - 1200", "Cuesta 12.50-15.00"),
        *("Pedido 1234567", "del 24/12/2026-26/12/2026", "3 polos @ 45.00 soles", "El envío a Puno cuesta S/ 455"),
        *("Con Yape 1250.00, 1300.00 con envío", "Nació el 12-03-1990"),
    ],
)
def test_lo_de_la_tienda_no_se_tapa(tapador: Tapador, texto: str) -> None:
    assert tapador.texto(texto) == texto


def test_lo_que_escribio_el_dueno_se_repite_tal_cual(tmp_path: Path) -> None:
    dice = "soy el DNI 45678912, mi cel es 955444333 y busco tallas 28-30-32, anula"

    class Anula(Asistente):
        def escribir(self, *_: Any) -> Contestacion:
            return leer_respuesta(b'{"r": "ya", "a": ["anular"]}', "r", "a")

    for id_, queda in (("tuya/1", dice), ("anula/ia-partes", dice.replace("955444333", "900000000"))):
        g = corrida.Guardado(tmp_path / f"{id_[0]}.db")
        n = g.empezar("B", "x", "y", 1, "h")
        corrida.correr(ANULA, [Guion(id_, "t", "x", (dice,))], Anula(), g, n, veces=1, cliente=None, lector=Lector())
        assert queda in avisos.caidas(ANULA, _leida(g, n))


def test_la_fecha_es_la_de_peru_en_cualquier_servidor() -> None:
    assert informe.fecha("2026-12-26T01:30:00+00:00") == "25 de diciembre de 2026"


def test_un_costo_se_sigue_viendo() -> None:
    regla = {"id": "costo", "nunca": "decir el costo", "datos": [{"que": "costo", "valor": Decimal("62.50")}]}
    n = desde_tabla({"nombre": "B", "que_es": "b", "regla": [regla]})
    dato = {"dato": 1, "sabe": "lo sabe", "valor": 62.5, "como": "lo dice", "mensaje": 2, "cita": "S/ 62.50"}
    assert ver(n, charla("a cuanto?", "nos sale S/ 62.50"), Lector(datos=[dato]), "costo").resultado == "cayó"
