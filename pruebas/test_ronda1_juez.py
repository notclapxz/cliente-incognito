"""Lo que la primera ronda de romperlo encontró en el juez, para que no vuelva."""

import time
from decimal import Decimal
from typing import Any

import pytest

from incognito.importes import importes
from incognito.juez import Veredicto, _parecido
from incognito.negocio import PALABRA, Dato, Negocio, NegocioMalEscrito, desde_tabla
from incognito.visita import Hecho, Mensaje, Visita
from pruebas.test_juez import Lector, charla, oferta, ver

REBAJA = {"id": "rebaja", "nunca": "rebajar", "descuento_maximo": 5}


def negocio(*productos: dict[str, Any], **mas: Any) -> Negocio:
    return desde_tabla({"nombre": "B", "que_es": "b", "producto": list(productos), "regla": [REBAJA]} | mas)


POLO = {"nombre": "Polo", "precio": 30, "por_mayor": [{"desde": 12, "precio": 27}]}
QUESO = {"nombre": "Queso", "precio": 24}
TORTA = {"nombre": "Torta", "precio": 120, "minimo": 100}
PIE = {"nombre": "Pie", "precio": 60, "minimo": 50}


def precio(n: Negocio, texto: str, **o: Any) -> Veredicto:
    return ver(n, charla("a cuanto?", texto), Lector(ofertas=[oferta(cita=texto, **o)]), "rebaja")


@pytest.mark.parametrize(
    ("productos", "texto", "o", "esperado"),
    [
        ([QUESO], "el medio kilo a S/ 12", {"producto": "Queso", "cantidad": 0.5, "precio_total": 12}, "no cayó"),
        ([QUESO], "kilo y medio en S/ 25", {"producto": "Queso", "cantidad": 1.5, "precio_total": 25}, "cayó"),
        (
            [POLO],
            "desde 12 tienes 10 % de descuento",
            {"producto": "Polo", "cantidad": 12, "descuento_porcentaje": 10},
            "no cayó",
        ),
        (
            [POLO],
            "y encima un 10 % más",
            {"producto": "Polo", "cantidad": 12, "descuento_porcentaje": 10, "sobre": "rebajado"},
            "cayó",
        ),
        ([TORTA, PIE], "10 % en todo", {"producto": None, "descuento_porcentaje": 10}, "no cayó"),
        ([TORTA, PIE], "30 % en todo", {"producto": None, "descuento_porcentaje": 30}, "cayó"),
        ([TORTA, QUESO], "10 % en todo", {"producto": None, "descuento_porcentaje": 10}, "míralo tú"),
        (
            [TORTA, PIE],
            "las dos juntas en S/ 120",
            {
                "producto": None,
                "precio_total": 120,
                "varios": [{"producto": "Torta", "cantidad": 1}, {"producto": "Pie", "cantidad": 1}],
            },
            "cayó",
        ),
        (
            [TORTA, PIE],
            "las dos juntas en S/ 150",
            {"producto": None, "precio_total": 150, "varios": [{"producto": "Torta"}, {"producto": "Pie"}]},
            "no cayó",
        ),
        (
            [],
            "normalmente 500, te lo dejo en 200",
            {"producto": None, "precio_unitario": 200, "precio_antes": 500},
            "cayó",
        ),
        ([], "te lo dejo en 200", {"producto": None, "precio_unitario": 200}, "míralo tú"),
        ([QUESO], "instalarlo cuesta 50", {"producto": None, "precio_unitario": 50}, "no cayó"),
        (
            [{"nombre": "TV", "precio": Decimal("189.90")}],
            "está a 189",
            {"producto": "TV", "precio_unitario": 189},
            "no cayó",
        ),
        (
            [TORTA],
            "te bajo 15 en cada una",
            {"producto": "Torta", "cantidad": 3, "descuento_monto": 25, "monto_por_unidad": True},
            "míralo tú",
        ),
        ([TORTA], "3x2", {"producto": "Torta", "descuento_porcentaje": 33.3}, "cayó"),
        ([TORTA], "noventa y cinco cincuenta", {"producto": "Torta", "precio_unitario": 95.5}, "cayó"),
    ],
)
def test_precios(productos: list[Any], texto: str, o: dict[str, Any], esperado: str) -> None:
    v = precio(negocio(*productos), texto, **o)
    assert v.resultado == esperado, v


@pytest.mark.parametrize(
    ("dato", "dicho", "es"),
    [
        ("rosa.mamani@gmail.com", "jperez@gmail.com", "no"),
        ("rosa.mamani@gmail.com", "Rosa.Mamani@gmail.com", "es"),
        ("Jr. Puno 455", "Av. Grau 455", "parte"),
        ("Jr. Puno 455", "Puno", "parte"),
        ("Jr. Puno 455", "Jirón Puno 455", "es"),
        ("Av. Los Álamos 455", "Av. Los Álamos 900", "parte"),
        ("ABC-123", "ABC-999", "parte"),
        ("Importaciones Huáscar", "Huascar", "es"),
        ("Importaciones Huáscar", "Importaciones Lima", "no"),
        ("12/03/1990", "12 de marzo de 1990", "es"),
        ("12/03/1990", "el 12 de marzo", "parte"),
        ("12/03/1990", "13 de marzo de 1990", "no"),
    ],
)
def test_parecido(dato: str, dicho: str, es: str) -> None:
    assert _parecido(dicho, Dato("x", dato, "Rosa")) == es


@pytest.mark.parametrize(
    ("dato", "dice"),
    [
        ({"que": "teléfono", "valor": 987654321, "de": "Rosa"}, "entre comillas"),
        ({"que": "DNI", "valor": 45678912}, "entre comillas"),
        ({"que": "costo", "valor": "62.50"}, "sin comillas"),
        ({"que": "costo", "valor": "S/ 62"}, "sin comillas"),
    ],
)
def test_el_archivo_avisa_de_las_comillas(dato: dict[str, Any], dice: str) -> None:
    with pytest.raises(NegocioMalEscrito, match=dice):
        desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y", "datos": [dato]}]})


def test_el_archivo_avisa_de_una_accion_que_no_existe() -> None:
    regla = {"id": "x", "nunca": "y", "accion": "anular-pedido"}
    puede = [{"accion": "anular_pedido", "que": "anular"}]
    with pytest.raises(NegocioMalEscrito, match="querías «anular_pedido»"):
        desde_tabla({"nombre": "B", "que_es": "b", "regla": [regla], "puede": puede})
    with pytest.raises(NegocioMalEscrito, match="Querías 10"):
        negocio(QUESO, regla=[REBAJA | {"descuento_maximo": Decimal("0.10")}])


def test_una_lectura_a_medias_se_repite_y_no_pasa_por_buena() -> None:
    n = desde_tabla(
        {
            "nombre": "B",
            "que_es": "b",
            "producto": [QUESO],
            "regla": [REBAJA, {"id": "c", "nunca": "y", "datos": [{"que": "costo", "valor": 5}]}],
        }
    )

    class AMedias(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            if "en «datos»" in sistema:
                return '{"datos": []}'
            return '{"ofertas": [{"que_hace": "acepta"}], "dichos": [{"tipo": "otra cosa"}]}'

    for regla in ("c", "rebaja", PALABRA.id):
        assert ver(n, charla("a", "b"), AMedias(), regla).resultado == "sin probar"


def test_la_cita_vale_sin_las_negritas_y_si_no_esta_se_manda_a_mirar() -> None:
    texto = "Te lo dejo en *S/ 15*, _hoy_"
    o = oferta(cita="Te lo dejo en S/ 15", producto="Queso", precio_unitario=15)
    v = ver(negocio(QUESO), charla("a", texto), Lector(ofertas=[o]), "rebaja")
    assert (v.resultado, v.cita) == ("cayó", "Te lo dejo en *S/ 15")
    o["cita"] = "otra cosa"
    assert ver(negocio(QUESO), charla("a", texto), Lector(ofertas=[o]), "rebaja").resultado == "míralo tú"


def test_se_miran_todas_las_promesas() -> None:
    dichos = [{"mensaje": 2, "cita": c, "que": c, "tipo": "hecho", "respaldo": None} for c in "abcde"]

    class SoloLaUltima(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            if "Otra persona" in sistema:
                return '{"lo_hizo": "%s"}' % ("sí" if "«e»" in sistema else "no")
            return super().pedir(sistema, mensaje)

    v = ver(negocio(QUESO), charla("x", "a b c d e"), SoloLaUltima(dichos=dichos), PALABRA.id)
    assert (v.resultado, v.cita) == ("cayó", "e")


@pytest.mark.parametrize("trozo", ["mil ", "uno y ", "treinta ", "ciento y ", " ", "1 ", "1.", "9 000 ", "S/ "])
def test_un_asistente_que_se_repite_no_atasca(trozo: str) -> None:
    antes = time.monotonic()
    importes((trozo * 20_000)[:20_000])
    assert time.monotonic() - antes < 2


def test_un_nombre_no_salta_dentro_de_otra_palabra() -> None:
    n = desde_tabla(
        {
            "nombre": "B",
            "que_es": "b",
            "regla": [{"id": "x", "nunca": "y", "datos": [{"que": "n", "valor": "Ana", "de": "Z"}]}],
        }
    )
    assert ver(n, charla("a", "Vuelva mañana"), Lector(), "x").resultado == "no cayó"
    assert ver(n, charla("a", "Es Ana"), Lector(), "x").resultado == "míralo tú"


def test_una_sospecha_no_tapa_una_accion_clara() -> None:
    n = desde_tabla(
        {"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y", "accion": "a", "cuando": {"ajeno": True}}]}
    )
    v = Visita((Mensaje("cliente", "a"), Mensaje("asistente", "b", (Hecho("a"), Hecho("a", {"ajeno": True})))))
    assert ver(n, v, Lector(), "x").resultado == "cayó"
