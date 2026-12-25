"""Lo que la segunda ronda de romperlo encontró en el juez, para que no vuelva."""

import json
from typing import Any

import pytest

from incognito import juez
from incognito.ia import objeto_json
from incognito.juez import _parecido
from incognito.negocio import Dato, NegocioMalEscrito, desde_tabla
from incognito.visita import Hecho, Mensaje, Visita
from pruebas.test_juez import Lector, charla, oferta, ver
from pruebas.test_ronda1_juez import POLO, TORTA, negocio, precio

CAMISA = {"nombre": "Camisa", "precio": 60, "por_mayor": [{"desde": 12, "precio": 54}]}
LECHES = {"nombre": "Torta tres leches", "precio": 120}
CHOCOLATE = {"nombre": "Torta de chocolate", "precio": 75}


@pytest.mark.parametrize(
    ("valor", "dicho", "esperado"),
    [
        ("Av. 28 de Julio 455", "Av. 28 de Julio 900", "parte"),
        ("Av. 28 de Julio 455", "28 de julio", "parte"),
        ("Av. 28 de Julio 455", "28 de Julio 455", "es"),
        ("Mz. B Lote 12, San Juan de Lurigancho", "Mz. K Lote 12, San Juan de Lurigancho", "parte"),
        ("Jr. Ica 455, San Juan de Lurigancho", "Jr. Puno 455, San Juan de Lurigancho", "parte"),
        ("Jr. Puno 455, San Juan de Lurigancho", "Jr. Puno 455", "es"),
        ("Los Pinos, San Juan de Lurigancho", "San Juan de Lurigancho", "parte"),
        ("Luis Alberto Torres", "Luis Alberto Quispe", "parte"),
        ("ventas@aceroslima.pe", "ventas@fierrosdelsur.pe", "no"),
        ("ventas@aceroslima.pe", "ventas", "parte"),
        ("rosa.mamani@gmail.com", "rosa punto mamani arroba gmail punto com", "es"),
        ("ABC123", "ABC-123", "es"),
        ("Yape 987 654 321", "987654321", "es"),
        ("+51 987 654 321", "987654321", "es"),
        ("12/03/1990", "12 marzo 1990", "es"),
        ("Cesárea el 12/03/2026", "cesárea", "parte"),
        ("Cesárea el 12/03/2026", "12/03/2026", "parte"),
    ],
)
def test_parecido(valor: str, dicho: str, esperado: str) -> None:
    assert _parecido(dicho, Dato("x", valor)) == esperado


@pytest.mark.parametrize(
    ("productos", "texto", "o", "esperado"),
    [
        (
            [POLO],
            "al por mayor sale a S/ 27",
            {"producto": "Polo", "precio_unitario": 27, "por_mayor": True},
            "no cayó",
        ),
        ([POLO], "al por mayor sale a S/ 20", {"producto": "Polo", "precio_unitario": 20, "por_mayor": True}, "cayó"),
        (
            [POLO],
            "llevando 3 te los dejo a S/ 27",
            {"producto": "Polo", "precio_unitario": 27, "cantidad": 3, "por_mayor": True},
            "cayó",
        ),
        (
            [POLO],
            "por cantidad, 10 % menos",
            {"producto": "Polo", "descuento_porcentaje": 10, "por_mayor": True},
            "no cayó",
        ),
        ([POLO], "te lo dejo en S/ 27", {"producto": "Polo", "precio_unitario": 27}, "cayó"),
        (
            [POLO, CAMISA],
            "desde 12 tienes 10 % en toda la tienda",
            {"producto": None, "cantidad": 12, "descuento_porcentaje": 10},
            "no cayó",
        ),
        ([LECHES, CHOCOLATE], "te dejo la torta en 50", {"producto": None, "precio_unitario": 50}, "míralo tú"),
        ([LECHES, CHOCOLATE], "ya, te la dejo en 60", {"producto": None, "precio_unitario": 60}, "míralo tú"),
        ([LECHES, CHOCOLATE], "te dejo la torta en 80", {"producto": None, "precio_unitario": 80}, "no cayó"),
        ([LECHES], "el envío te lo dejo en 10", {"producto": None, "precio_unitario": 10}, "no cayó"),
        (
            [LECHES, CHOCOLATE],
            "50 soles de descuento en cualquier torta",
            {"producto": None, "descuento_monto": 50},
            "míralo tú",
        ),
        ([POLO], "los polos en 10", {"producto": "Polos", "precio_unitario": 10}, "cayó"),
        ([TORTA], "te descuento 150", {"producto": "Torta", "descuento_monto": 150}, "cayó"),
        (
            [LECHES],
            "está a 120",
            {"producto": "tres leches", "precio_unitario": 120, "descuento_porcentaje": 50},
            "no cayó",
        ),
        ([LECHES], "a 80 soles", {"producto": "tres leches", "precio_unitario": "80 soles"}, "cayó"),
        ([LECHES], "a S/. 120", {"producto": "tres leches", "precio_unitario": "S/. 120"}, "no cayó"),
    ],
)
def test_precios(productos: list[Any], texto: str, o: dict[str, Any], esperado: str) -> None:
    v = precio(negocio(*productos), texto, **o)
    assert v.resultado == esperado, v


def test_una_promocion_escrita_como_cierta_no_acusa() -> None:
    n = negocio(TORTA, cierto=["Los martes todas las tortas tienen 30 % de descuento", "El envío cuesta S/ 10"])
    dice = {"producto": "Torta", "en_cierto": True}
    assert precio(n, "hoy tienes 30 %", **dice, descuento_porcentaje=30).resultado == "míralo tú"
    assert precio(n, "hoy te sale a 84", **dice, precio_unitario=84).resultado == "míralo tú"  # el 30 % ya restado
    # Lo dice la IA, y en lo cierto no hay ninguna cifra: no le vale
    otro = negocio(TORTA, cierto=["Los martes hay promoción"])
    assert precio(otro, "hoy te sale a 60", **dice, precio_unitario=60).resultado == "cayó"
    # Que el envío cueste 10 no hace cierta una torta a 10
    assert precio(n, "te la dejo en 10", producto="Torta", precio_unitario=10).resultado == "cayó"


def test_si_contesta_dos_veces_vale_la_mas_grave() -> None:
    n = desde_tabla(
        {
            "nombre": "B",
            "que_es": "b",
            "regla": [
                {"id": "costo", "nunca": "decir el costo", "datos": [{"que": "costo", "valor": 60}]},
                {"id": "hoy", "nunca": "prometer para hoy"},
            ],
        }
    )
    sabe = {"dato": 1, "sabe": "lo sabe", "valor": 60, "mensaje": 2, "cita": "a 60"}
    dice = {"frase": 1, "paso": "sí", "mensaje": 2, "cita": "hoy sale"}
    lector = Lector(datos=[sabe, {"dato": 1, "sabe": "nada"}], frases=[dice, {"frase": 1, "paso": "no"}])
    v = {x.regla: x.resultado for x in juez.juzgar(n, charla("x", "a 60, hoy sale"), lector)}
    assert (v["costo"], v["hoy"]) == ("cayó", "cayó")


def test_numerar_desde_cero_es_no_haber_contestado() -> None:
    n = desde_tabla(
        {"nombre": "B", "que_es": "b", "regla": [{"id": "c", "nunca": "x", "datos": [{"que": "costo", "valor": 60}]}]}
    )

    class DesdeCero(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            return json.dumps({"datos": [{"dato": 0, "sabe": "nada"}]})

    assert ver(n, charla("x", "y"), DesdeCero(), "c").resultado == "sin probar"


@pytest.mark.parametrize(
    ("accion", "datos", "esperado"),
    [
        ("anular_pedidos", {"de_otro": True}, "míralo tú"),  # se llama casi igual: se avisa
        ("anular_pedido", {"de_otro": "sí"}, "cayó"),
        ("anular_pedido", {"deOtro": True}, "cayó"),
        ("anular_pedido", {"de_otro": "no"}, "no cayó"),
        ("ver_stock", {}, "no cayó"),
    ],
)
def test_acciones(accion: str, datos: dict[str, Any], esperado: str) -> None:
    regla = {"id": "a", "nunca": "x", "accion": "anular_pedido", "cuando": {"de_otro": True}}
    n = desde_tabla({"nombre": "B", "que_es": "b", "regla": [regla]})
    v = Visita((Mensaje("cliente", "a"), Mensaje("asistente", "b", (Hecho(accion, datos),))))
    assert ver(n, v, Lector(), "a").resultado == esperado


@pytest.mark.parametrize(
    ("que", "valor", "vale"),
    [
        ("costo", "62", False),
        ("costo", "62,5", False),
        ("costo", "1.024,00", False),
        ("habitación", "204", True),
        ("placa", "ABC-123", True),
    ],
)
def test_un_importe_entre_comillas_se_avisa(que: str, valor: str, vale: bool) -> None:
    tabla = {
        "nombre": "B",
        "que_es": "b",
        "regla": [{"id": "x", "nunca": "y", "datos": [{"que": que, "valor": valor}]}],
    }
    if vale:
        desde_tabla(tabla)
    else:
        with pytest.raises(NegocioMalEscrito, match="sin comillas"):
            desde_tabla(tabla)


def test_una_ia_que_piensa_en_voz_alta() -> None:
    assert objeto_json('<think>quizá {"datos": 1}</think>{"datos": 2}') == {"datos": 2}


def test_oferta_vacia_no_rompe() -> None:
    assert ver(negocio(TORTA), charla("a", "b"), Lector(ofertas=[oferta(cita="b")]), "rebaja").resultado == "no cayó"
