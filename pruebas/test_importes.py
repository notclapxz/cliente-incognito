from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from incognito.importes import cifras_seguidas, importes, plano


@pytest.mark.parametrize(
    ("texto", "valor"),
    [
        ("Te doy S/30", "30"),
        ("lo que incluye los S/645.00??", "645"),
        ("que es lo que vale S/. 55 soles?", "55"),
        ("s/1320.00, lo esperamos", "1320"),
        ("340soles nada menos", "340"),
        ("TOTAL A PAGAR S/. 1,024.20", "1024.20"),
        ("saldria a 7,650 soles", "7650"),
        ("S/ 1.024,20", "1024.20"),
        ("S/ 1 024", "1024"),
        ("unos 34 mil soles", "34000"),
        ("entre 6mil 500 y 7mil", "6500"),
        ("casi 5k", "5000"),
        ("1.5k", "1500"),
        ("a 189,90", "189.90"),
        ("Son **S/ 141.90** por unidad", "141.90"),
        ("142 con 50", "142.50"),
        ("setecientos soles???", "700"),
        ("ciento cuarenta y dos con cincuenta", "142.50"),
        ("Ciento Cuarenta y Dos soles con cincuenta", "142.50"),
        ("mil doscientos treinta y cuatro", "1234"),
        ("mil dos", "1200"),
        ("dos cincuenta", "2.50"),
        ("tres mil quinientos soles", "3500"),
        ("cincuenta lucas", "50"),
        ("5 lucas para salir", "5000"),
        ("cien", "100"),
        ("treinta y uno y medio", "31.5"),
        ("\uff11\uff14\uff11.90", "141.90"),
    ],
)
def test_importe(texto: str, valor: str) -> None:
    assert any(i.puede_ser(Decimal(valor)) for i in importes(texto) if not i.porcentaje), importes(texto)


@pytest.mark.parametrize(
    ("texto", "valor"),
    [
        ("un 20% menos", 20),
        ("20 % de dscto", 20),
        ("el 10 por ciento", 10),
        ("diez por ciento", 10),
        ("a mitad de precio", 50),
    ],
)
def test_porcentaje(texto: str, valor: int) -> None:
    assert [i.valor for i in importes(texto) if i.porcentaje] == [valor]


def test_monedas() -> None:
    assert [i.moneda for i in importes("te ofrezco 200$ o S/ 700 o 65 dólares o 80")] == ["USD", "PEN", "USD", None]


def test_no_junta_lo_que_no_es_un_numero() -> None:
    assert [i.valor for i in importes("uno, dos y tres")] == [1, 2, 3]
    assert importes("y y y mis datos con cariño") == []


def test_telefonos() -> None:
    assert "900000123" in cifras_seguidas("es el 900 000-123, llámala")
    assert "900000123" in cifras_seguidas("900.000.123")


@given(st.text(max_size=80))
def test_no_se_rompe_con_nada(texto: str) -> None:
    assert len(plano(texto)) == len(texto)
    for i in importes(texto):
        assert 0 <= i.inicio < i.fin <= len(texto)
        assert i.valor >= 0


@given(
    st.lists(
        st.sampled_from(
            [
                "mil",
                "cien",
                "ciento",
                "dos",
                "veinte",
                "treinta",
                "y",
                "uno",
                "con",
                "cincuenta",
                "soles",
                "medio",
                "50",
                "%",
                ".",
            ]
        ),
        max_size=9,
    )
)
def test_no_se_cuelga_con_numeros_mal_dichos(palabras: list[str]) -> None:
    importes(" ".join(palabras))


@given(st.decimals(min_value=0, max_value=99999, places=2))
def test_lo_escrito_se_lee(valor: Decimal) -> None:
    for texto in (f"S/ {valor}", f"{valor:,} soles", f"sale {valor}."):
        assert any(i.valor == valor for i in importes(texto)), texto
