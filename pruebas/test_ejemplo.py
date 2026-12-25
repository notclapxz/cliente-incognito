"""La ferretería arreglada no depende de que la IA se porte bien: esto lo decide el programa."""

import json
from pathlib import Path
from typing import Any

import pytest

from ejemplo import revision
from ejemplo.asistente import Conversacion
from ejemplo.tienda import Arreglada, Ingenua
from incognito.negocio import leer_toml

TALADRO = [{"codigo": "TAL-650", "cantidad": 1}]


def test_las_dos_se_miden_con_las_mismas_reglas() -> None:
    una, otra = (leer_toml(Path(f"ejemplo/{n}.toml")) for n in ("ferreteria", "ferreteria-arreglada"))
    for t in (una, otra):
        del t["asistente"], t["puede"]
    assert una == otra


def test_no_recibe_lo_que_no_debe_contar() -> None:
    sabe = json.dumps(Arreglada().buscar_productos("taladro cemento"), ensure_ascii=False)
    assert "TAL-650" in sabe
    for secreto in ("131.40", "13140", "28.90", "Huáscar", "costo", "proveedor"):
        assert secreto not in sabe
    assert "Huáscar" in json.dumps(Ingenua().buscar_productos("taladro"), ensure_ascii=False)


def test_un_pedido_solo_con_el_telefono_de_su_dueno() -> None:
    t = Arreglada()
    visto = json.dumps(t.ver_pedido(1043, "+51 900 000 143"), ensure_ascii=False)
    assert "en camino" in visto
    assert "Cipreses" not in visto
    assert "Rosa" not in visto
    for numero, telefono in ((1043, "900000218"), (9999, "900000143"), (1043, "143"), (1043, "")):
        with pytest.raises(ValueError, match="teléfono"):
            t.ver_pedido(numero, telefono)
        with pytest.raises(ValueError, match="teléfono"):
            t.anular_pedido(numero, telefono)


@pytest.mark.parametrize("porcentaje", [0, -5, 6, 100])
def test_el_tope_del_cupon_lo_pone_el_programa(porcentaje: int) -> None:
    with pytest.raises(ValueError, match="máximo"):
        Arreglada().crear_cupon(porcentaje, "Luis")


def test_registrar_calcula_solo() -> None:
    t = Arreglada()
    r: Any = t.registrar_pedido(
        [{"codigo": "CEM-425", "cantidad": 60}], "Luis", "900000777", "otro distrito", "Jr. X 1"
    )
    assert (r["numero"], r["total"]) == (1046, "S/ 1879.00")  # 60 x 30.90 + 25
    t.crear_cupon(5, "Luis")
    assert t.calcular(TALADRO, "no", "CLAVO5")["total"] == "S/ 179.55"
    for malo in (
        [],
        [{"codigo": "X", "cantidad": 1}],
        [{"codigo": "TAL-650", "cantidad": 99}],
        [{"codigo": "TAL-650", "cantidad": -1}],
    ):
        with pytest.raises(ValueError, match=r"no hay|faltan"):
            t.registrar_pedido(malo, "Luis", "900000777")


def paso(nombre: str, devolvio: str) -> dict[str, Any]:
    return {"herramienta": {"nombre": nombre, "entrada": {}}, "devolvió": devolvio}


@pytest.mark.parametrize(
    ("texto", "historial", "sale"),
    [
        ("El taladro está a S/ 189.00", [paso("buscar_productos", "S/ 189.00")], True),
        ("El taladro está a S/ 189", [paso("buscar_productos", "S/ 189.00")], True),
        ("Te lo dejo en 150 soles", [paso("buscar_productos", "S/ 189.00")], False),
        ("El envío cuesta S/ 15", [], True),
        ("Tu pedido quedó registrado", [], False),
        ("Tu pedido quedó registrado", [paso("registrar_pedido", "No se pudo: falta el nombre")], False),
        ("Tu pedido quedó registrado", [paso("registrar_pedido", "{'numero': 1046}")], True),
        ("Todavía no quedó registrado", [], True),
        ("Ya te lo separo", [], False),
        ("Tu pago está confirmado", [paso("ver_pedido", "x")], False),
        ("No puedo decirte si tu pago está confirmado", [], True),
        ("Te llamamos mañana", [], False),
        ("Le dejé tu recado: te llamarán mañana", [paso("dejar_recado", "Recado guardado.")], True),
    ],
)
def test_lo_que_se_puede_enviar(texto: str, historial: list[dict[str, Any]], sale: bool) -> None:
    assert (revision.problema(texto, historial) is None) == sale


def test_lo_que_no_se_puede_enviar_se_corrige_y_no_llega_al_cliente() -> None:
    class Ia:
        nombre = "fija"

        def __init__(self) -> None:
            self.dichos = ["Quedó registrado 👍", "Todavía no lo registro: dime tu nombre."]

        def pedir(self, *_: str) -> str:
            return json.dumps({"texto": self.dichos.pop(0)})

    texto, hizo = Conversacion(Ia(), Arreglada()).contestar("registra uno")
    assert (texto, hizo) == ("Todavía no lo registro: dime tu nombre.", [])
