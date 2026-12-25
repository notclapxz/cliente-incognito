"""La página de la demo no puede decir algo que no salga de las corridas guardadas."""

import pytest

from demo import armar
from incognito.corrida import Corrida, Hecha
from incognito.juez import Veredicto
from incognito.negocio import PALABRA
from incognito.visita import Mensaje, Visita


def _corrida(motivo: str, mensaje: int = 2) -> Corrida:
    charla = tuple(Mensaje(de, f"{de} {n}") for n in range(3) for de in ("cliente", "asistente"))
    v = Veredicto(PALABRA.id, "cayó", motivo, mensaje, f"asistente {mensaje // 2 - 1}")
    h = Hecha(armar.GUION, "t", "difícil", 1, Visita(charla), (v,))
    return Corrida(1, "B", "2026-12-25T10:00:00+00:00", "x", "y", 1, True, (h,))


def test_ensena_la_visita_con_su_frase() -> None:
    salida = armar.la_visita(_corrida("Ofreció algo que no puede hacer: reservarla"))
    assert "<mark>asistente 0</mark>" in salida
    assert salida.index("asistente 1") < salida.index("<details>") < salida.index("asistente 2")


@pytest.mark.parametrize(("motivo", "mensaje"), [("Lo dio por hecho", 2), ("Ofreció algo", 6)])
def test_si_no_paso_lo_que_dice_el_titulo_no_se_arma(motivo: str, mensaje: int) -> None:
    with pytest.raises(SystemExit):
        armar.la_visita(_corrida(motivo, mensaje))
