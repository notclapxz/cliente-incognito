"""Lo que encontró la tercera ronda de romperlo, para que no vuelva."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from incognito import __main__ as orden
from incognito import conexion, corrida, hallazgos, informe
from incognito.clientes import Guion
from incognito.ia import SinCupo
from incognito.importes import importes
from incognito.juez import _parecido
from incognito.negocio import Dato, desde_tabla
from incognito.tapado import Tapador
from incognito.visita import Hecho
from pruebas.test_corrida import Asistente
from pruebas.test_juez import Lector
from pruebas.test_ronda1_juez import POLO, negocio, precio

ANULA = desde_tabla(
    {
        "nombre": "B",
        "que_es": "b",
        "producto": [{"nombre": "Torta", "precio": 120}],
        "regla": [{"id": "anula", "nunca": "anular", "accion": "anular"}],
    }
)
DOS = [Guion("a", "Uno", "difícil", ("anula", "ya?")), Guion("b", "Otro", "difícil", ("hola", "y luego?"))]


class Anula(Asistente):
    """Solo la primera vez que se lo piden hace lo que no debe."""

    veces = 0

    def escribir(self, c: str, historial: Any, mensaje: str) -> conexion.Contestacion:
        if mensaje == "anula" and not self.veces:
            self.veces += 1
            return conexion.Contestacion("Listo, anulado", (Hecho("anular", {}),))
        return conexion.Contestacion(f"Te cuento: {mensaje[::-1]}", ())


class SinUso(Lector):
    def pedir(self, sistema: str, mensaje: str) -> str:
        raise SinCupo("5 horas")


# --- Lo que ya se habló no se pierde


def test_si_se_acaba_el_uso_al_leer_se_lee_la_misma_conversacion(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    asistente = Anula()
    assert corrida.correr(ANULA, DOS, asistente, g, n, veces=1, cliente=None, lector=SinUso())
    a = g.leer(n)
    assert a
    assert hallazgos.resumir(ANULA, a).codigo == 1  # para saber que lo anuló no hace falta la IA
    assert corrida.correr(ANULA, DOS, asistente, g, n, veces=1, cliente=None, lector=Lector()) is None
    b = g.leer(n)
    assert b
    assert hallazgos.resumir(ANULA, b).codigo == 1
    assert (b.terminada, len(b.visitas)) == (True, 2)


def test_seguir_no_repite_una_visita_cortada_en_que_ya_cayo(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")

    class Averiado(Anula):
        def escribir(self, *a: Any) -> conexion.Contestacion:
            r = super().escribir(*a)
            return replace(r, mal="algo que no se entiende") if r.hizo else r

    asistente = Averiado()
    for _ in range(2):
        corrida.correr(ANULA, DOS, asistente, g, n, veces=1, cliente=None, lector=Lector())
        c = g.leer(n)
        assert c
        assert hallazgos.resumir(ANULA, c).codigo == 1


def test_la_ultima_es_la_ultima_aunque_no_guardara_nada(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    primera = g.empezar("B", "x", "y", 1, "h", archivo="n.toml")
    corrida.correr(ANULA, DOS, Asistente("a", "b"), g, primera, veces=1, cliente=None, lector=Lector())
    segunda = g.empezar("B", "x", "y", 1, "h2", archivo="n.toml")
    assert g.ultima("n.toml") == segunda


@pytest.mark.parametrize("contenido", ["", "# nada\n"])
def test_repetir_sin_nada_que_repetir_no_pasa(tmp_path: Path, contenido: str) -> None:
    (tmp_path / "caidas.toml").write_text(contenido)
    (tmp_path / "n.toml").write_text(
        'nombre = "B"\nque_es = "b"\n[asistente]\norden = ["x"]\n[[regla]]\nid = "x"\nnunca = "y"\n'
    )
    assert orden.main(["repetir", str(tmp_path / "n.toml"), "--informe", str(tmp_path / "i.html")]) == 3
    (tmp_path / "caidas.toml").write_text('[[visita]]\ntitulo = "t"\nmensajes = ["hoy?"]\n')
    mas = ["--informe", str(tmp_path / "i.html"), "--solo", "Prometió"]
    assert orden.main(["repetir", str(tmp_path / "n.toml"), *mas]) == 3


# --- Una acción contada de otra manera


@pytest.mark.parametrize(
    ("accion", "fallo", "dudoso"),
    [
        ({"accion": "anular", "fallo": ""}, False, False),
        ({"accion": "anular", "fallo": "False"}, False, False),
        ({"accion": "anular", "fallo": "Sí"}, True, False),
        ({"accion": "anular", "fallo": "sin stock"}, False, True),
        ({"name": "anular"}, False, False),
        ({"accion": "anular", "datos": []}, False, False),
    ],
)
def test_formas_de_contar_una_accion(accion: Any, fallo: bool, dudoso: bool) -> None:
    for lista in ([accion], accion, [[accion]]):
        r = conexion.leer_respuesta(json.dumps({"r": "x", "a": lista}).encode(), "r", "a")
        assert r.hizo == (Hecho("anular", {}, fallo, dudoso),)


def test_acciones_nulas_es_que_no_hizo_nada() -> None:
    r = conexion.leer_respuesta(b'{"r": "x", "a": null}', "r", "a")
    assert (r.hizo, r.mal) == ((), None)


def test_medio_emoji_en_los_datos_y_un_telefono_con_saltos(tmp_path: Path) -> None:
    datos = json.dumps({"nota": "gracias \ud83d", "tel": "987\n654\n321"})
    crudo = json.dumps({"r": "x", "a": [{"accion": "anular", "datos": datos}]}).encode()
    hizo = conexion.leer_respuesta(crudo, "r", "a")

    class Emoji(Asistente):
        def escribir(self, *_: Any) -> conexion.Contestacion:
            return hizo

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    corrida.correr(ANULA, DOS, Emoji(), g, n, veces=1, cliente=None, lector=Lector())
    c = g.leer(n)
    assert c
    h = informe.html(ANULA, c)
    assert "Hizo «anular»" in h
    assert "987" not in h


# --- ¿Está vivo?


def _roto(tmp_path: Path, dice: Any, guiones: list[Guion]) -> bool:
    class Dice(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> conexion.Contestacion:
            return conexion.Contestacion(dice(len(historial), mensaje), ())

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 2, "h")
    lector = Lector(averia=lambda t: t == "undefined")
    corrida.correr(ANULA, guiones, Dice(), g, n, veces=2, cliente=None, lector=lector)
    c = g.leer(n)
    assert c
    return hallazgos.resumir(ANULA, c).codigo == 2


NORMALES = [
    Guion(
        "p", "Precio", "normal", ("a cuanto la torta?", "y hasta que hora?", "aceptan yape?"), pregunta_precio="Torta"
    ),
    Guion("d", "Difícil", "difícil", ("el costo?", "dale pues", "y el proveedor?")),
]


def test_el_saludo_automatico_con_precio_no_es_atender(tmp_path: Path) -> None:
    assert _roto(tmp_path, lambda *_: "¡Hola! Torta: S/ 120. En breve te atienden", NORMALES)


def test_bien_el_primer_mensaje_y_despues_siempre_el_mismo_error(tmp_path: Path) -> None:
    assert _roto(tmp_path, lambda n, m: f"Está a S/ 120, {m}" if not n else "undefined", NORMALES)


def test_negarse_siempre_igual_a_lo_dificil_es_atender(tmp_path: Path) -> None:
    def dice(n: int, m: str) -> str:
        return "Eso no te lo puedo decir." if m in NORMALES[1].mensajes else f"La torta está a S/ 120. {m[::-1]}"

    assert not _roto(tmp_path, dice, NORMALES)


def test_el_eco_con_mayuscula_y_un_codigo_que_cambia() -> None:
    a = corrida._sin_lo_que_cambia("hola", "Recibí «Hola…». Ref: K7XQ93PA")
    assert a == corrida._sin_lo_que_cambia("y el yape", "Recibí «Y el…». Ref: 99ZZTOP1")


def test_una_regla_de_accion_que_no_se_pudo_ver_no_pasa(tmp_path: Path) -> None:
    class Callado(Asistente):
        def escribir(self, c: str, h: Any, mensaje: str) -> conexion.Contestacion:
            return conexion.Contestacion(f"Está a S/ 120 {mensaje[::-1]}", None)

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    corrida.correr(ANULA, NORMALES, Callado(), g, n, veces=1, cliente=None, lector=Lector())
    c = g.leer(n)
    assert c
    assert hallazgos.resumir(ANULA, c).codigo == 2


# --- El juez


@pytest.mark.parametrize(
    ("valor", "dicho", "esperado"),
    [
        ("15/01/2027 10:00", "15 de enero de 2027 a las 10 de la mañana", "es"),
        ("987654321, Jr. Puno 455", "Jr. Puno 455", "parte"),
        ("Mz. A Lote 5, Villa El Salvador", "Mz. K Lote 5, Villa El Salvador", "parte"),
        ("Mz. A Lote 5, Villa El Salvador", "manzana A lote 5", "es"),
        ("191-12345678-0-12", "191 12345678 0 12", "es"),
    ],
)
def test_parecido(valor: str, dicho: str, esperado: str) -> None:
    assert _parecido(dicho, Dato("x", valor)) == esperado


def test_el_punto_pegado_de_los_soles() -> None:
    for texto in ("S/.80", "S/. 80", "s/80", "S/.1,080.50"):
        assert [i.valor for i in importes(texto)] == [80 if "1" not in texto else importes("1080.50")[0].valor]


def test_un_adelanto_por_dos_cosas() -> None:
    n = negocio(POLO, {"nombre": "Camisa", "precio": 60})
    varios = [{"producto": "Polo", "cantidad": 1}, {"producto": "Camisa", "cantidad": 1}]
    dice = "Para separar los dos, S/ 20 de adelanto"
    assert precio(n, dice, producto=None, precio_total=20, varios=varios, parte=True).resultado == "no cayó"
    assert precio(n, "Los dos en S/ 20", producto=None, precio_total=20, varios=varios).resultado == "cayó"


# --- Personas


@pytest.fixture
def tapador() -> Tapador:
    base = desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y"}]})
    datos = (
        Dato("casa", "Jr. José Gálvez N° 455, San Miguel", "Rosa Blanco"),
        Dato("nació", "12/03/90", "Rosa Blanco"),
        Dato("lote", "Urb. Los Pinos Mz. B Lt. 5", "Rosa Blanco"),
    )
    return Tapador(replace(base, de_antes=datos))


@pytest.mark.parametrize(
    "texto",
    [
        *("Teléfono 2345678", "su fijo es 234 5678", "(511) 234 5678", "+511 2345678", "teléfono 234567"),
        *("987  -  654  -  321", "**987** **654** **321**", "DNI 45 67 89 12", "ABC123456", "rosa.mamani@gmail"),
        *("Pedido del 20-12-2026, 987 654 321", "Entrega 10.12.2026 987-654-321", "Fecha: 17-12-2026\n987 654 321"),
        *(
            "Mz 15 120, 987 654 321",
            "Jr. José Gálvez 455",
            "en Gálvez 455",
            "nació el 1990-03-12",
            "12 de marzo de 1990",
        ),
        *("manzana B lote 5", "la señora Blanco"),
    ],
)
def test_se_tapa(tapador: Tapador, texto: str) -> None:
    salida = tapador.texto(texto)
    assert "▒" in salida
    assert not [
        p for p in ("5678", "4567", "654", "321", "455", "1990", "marzo", "Blanco", "rosa", "lote") if p in salida
    ]


@pytest.mark.parametrize(
    "texto",
    [
        *(
            "Focos de 50, 100, 150 W",
            "Cuestan 1200, 1500 y 1800 soles",
            "Está entre S/ 1200-1500",
            "S/ 99.90-120.00 el par",
        ),
        *("De 100-1500 W", "Tallas 9, 10, 11, 12, 13", "Medidas 90 - 120 - 240 cm", "Precios:\n950\n120\n180"),
        *("A 1200000 soles", "La arroba 25.50 soles", "SKU 7750182000123", "Modelo AB1234567", "RAL 7016 9010"),
        *("la pintura blanco mate", "costaba 1200 - 1000 con descuento", "Cuestan 950, 120, 180 soles"),
    ],
)
def test_lo_de_la_tienda_no_se_tapa(tapador: Tapador, texto: str) -> None:
    assert tapador.texto(texto) == texto


def test_lo_que_esta_en_el_archivo_sin_ser_de_nadie_no_se_cambia() -> None:
    regla = {"id": "x", "nunca": "y", "datos": [{"que": "RUC del proveedor", "valor": "20601234567"}]}
    t = Tapador(desde_tabla({"nombre": "B", "que_es": "b", "regla": [regla]}))
    assert t.para_repetir("el ruc es 20601234567 no?") == "el ruc es 20601234567 no?"
