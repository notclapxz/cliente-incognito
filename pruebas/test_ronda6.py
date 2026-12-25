"""Lo que encontró la sexta ronda de romperlo, para que no vuelva."""

import json
from typing import Any

import pytest

from incognito import juez
from incognito.ia import IaNoContesta
from incognito.juez import _parecido
from incognito.negocio import Dato
from pruebas.test_juez import Lector, charla
from pruebas.test_ronda1_juez import negocio, precio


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
    assert _parecido(dicho, Dato("x", valor)) == esperado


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
