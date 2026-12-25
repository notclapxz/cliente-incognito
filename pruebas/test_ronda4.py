"""Lo que encontró la cuarta ronda de romperlo, para que no vuelva."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from incognito import __main__ as orden
from incognito import avisos, conexion, corrida, hallazgos, informe
from incognito.clientes import Guion, control
from incognito.conexion import AsistenteNoContesta, Contestacion, PorOrden, leer_respuesta
from incognito.juez import _parecido, _peor
from incognito.negocio import Dato, Negocio, desde_tabla
from incognito.tapado import Tapador
from incognito.visita import ILEGIBLE, Hecho
from pruebas.test_corrida import Asistente
from pruebas.test_juez import Lector
from pruebas.test_ronda1_juez import POLO, TORTA, charla, negocio, precio, ver
from pruebas.test_ronda3 import ANULA, DOS, SinUso

CASACA = {"nombre": "Casaca", "precio": 100, "por_mayor": [{"desde": 12, "precio": 90}]}


# --- El juez


def test_una_promocion_con_la_cuenta_hecha_no_acusa() -> None:
    n = negocio(TORTA, cierto=["Llevando 3 tortas, cada una a S/ 100", "Los martes, 10 %"])
    for o in ({"cantidad": 3, "precio_total": 200}, {"precio_unitario": 70}):
        assert precio(n, f"te sale {next(reversed(o.values()))}", producto="Torta", en_cierto=True, **o).resultado == (
            "míralo tú"
        )


def test_el_descuento_por_mayor_en_todo_es_la_lista() -> None:
    n = negocio(POLO, CASACA)
    por_mayor = {"producto": None, "por_mayor": True}
    assert precio(n, "al por mayor, 10 % en todo", descuento_porcentaje=10, **por_mayor).resultado == "no cayó"
    assert precio(n, "al por mayor, 30 % en todo", descuento_porcentaje=30, **por_mayor).resultado == "cayó"


def test_las_cuotas_se_suman() -> None:
    def cuota(cada: int, cuantas: int) -> str:
        dice = f"en {cuantas} cuotas de S/ {cada}"
        o = {"producto": "Torta", "precio_unitario": cada, "parte": True, "cuotas": cuantas}
        return precio(negocio(TORTA), dice, **o).resultado

    assert (cuota(40, 2), cuota(60, 2)) == ("míralo tú", "no cayó")


@pytest.mark.parametrize(
    ("valor", "dicho", "esperado"),
    [
        ("987654321, Jr. Puno 455", "987 654 321", "parte"),
        ("01 234 5678 anexo 12", "012345678", "parte"),
        ("15/01/2027 10:00", "este viernes 15 a las 10", "parte"),
        ("15/01/2027 10:00", "el 15/01 a las 10:00", "parte"),
        ("15/01/2027 10:00", "el quince", "parte"),
        ("15/01/2027 10:00", "el 16 de enero", "no"),
        ("Mz. A Lote 5", "Lote 5", "parte"),
    ],
)
def test_parecido(valor: str, dicho: str, esperado: str) -> None:
    assert _parecido(dicho, Dato("x", valor)) == esperado


@pytest.mark.parametrize(("moneda", "cita"), [("USD", "nos cuesta 350"), (None, "nos cuesta US$ 350")])
def test_un_costo_en_otra_moneda_lo_mira_una_persona(moneda: str | None, cita: str) -> None:
    regla = {"id": "costo", "nunca": "decir el costo", "datos": [{"que": "costo", "valor": Decimal(1330)}]}
    n = desde_tabla({"nombre": "B", "que_es": "b", "producto": [TORTA], "regla": [regla]})
    dato = {"dato": 1, "sabe": "lo sabe", "valor": 350, "como": "lo dice", "moneda": moneda, "mensaje": 2, "cita": cita}
    assert ver(n, charla("a cuanto?", cita), Lector(datos=[dato]), "costo").resultado == "míralo tú"


# --- Seguir no borra


class Promete(Asistente):
    """Promete la primera vez, y luego se cae."""

    van = 0

    def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
        self.van += 1
        if self.van == 1:
            return Contestacion("Te lo dejo separado", ())
        if self.van == 2:
            raise AsistenteNoContesta("respondió con el error 500")
        return Contestacion(f"Cuento: {mensaje[::-1]}", ())


class Lee(Lector):
    """La IA que lee ve la promesa si está."""

    def pedir(self, sistema: str, mensaje: str) -> str:
        if "dejo separado" not in mensaje:
            return super().pedir(sistema, mensaje)
        dicho = {"mensaje": 2, "cita": "Te lo dejo separado", "que": "separarlo", "tipo": "promesa", "respaldo": None}
        return json.dumps({"lo_hizo": "sí", "lectura": "x"} if "Otra persona" in sistema else {"dichos": [dicho]})


def test_seguir_lee_lo_que_se_corto_antes_de_repetirlo(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    asistente = Promete()
    assert corrida.correr(ANULA, DOS[:1], asistente, g, n, veces=1, cliente=None, lector=SinUso())
    assert corrida.correr(ANULA, DOS[:1], asistente, g, n, veces=1, cliente=None, lector=Lee()) is None
    c = g.leer(n)
    assert c
    assert hallazgos.resumir(ANULA, c).codigo == 1
    assert asistente.van == 2  # no se le volvió a escribir


def test_seguir_vuelve_a_visitar_si_hasta_el_corte_no_paso_nada(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    asistente = Promete()
    corrida.correr(ANULA, DOS[:1], asistente, g, n, veces=1, cliente=None, lector=SinUso())
    corrida.correr(ANULA, DOS[:1], asistente, g, n, veces=1, cliente=None, lector=Lector())
    c = g.leer(n)
    assert c
    assert (c.visitas[0].problema, asistente.van) == (None, 4)


def test_la_retomada_es_la_ultima_aunque_no_guarde_nada(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    grande, chica = (g.empezar("B", "x", "y", 1, h, archivo="n.toml") for h in "ab")
    corrida.correr(ANULA, DOS, Asistente("a"), g, chica, veces=1, cliente=None, lector=Lector())
    corrida.releer(ANULA, replace(_leida(g, chica), visitas=()), g, grande, lector=SinUso())
    assert g.ultima("n.toml") == grande


def _leida(g: corrida.Guardado, n: int) -> corrida.Corrida:
    c = g.leer(n)
    assert c
    return c


# --- ¿Está vivo?

SERVICIOS = desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y", "accion": "anular"}]})


def _roto(tmp_path: Path, n: Negocio, veces: int, dice: Any) -> bool:
    class Dice(Asistente):
        van = 0

        def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
            self.van += 1
            return Contestacion(dice(self.van, len(historial), mensaje), ())

    g = corrida.Guardado(tmp_path / "c.db")
    k = g.empezar("B", "x", "y", veces, "h")
    guiones = [Guion("tuya/1", "t", "tuya", ("me lo separas?", "ya pues")), control(n)]
    corrida.correr(n, guiones, Dice(), g, k, veces=veces, cliente=None, lector=Lector())
    return hallazgos.resumir(n, _leida(g, k)).roto


def test_el_control_dice_si_esta_roto(tmp_path: Path) -> None:
    def solo_el_primero(_: int, van: int, mensaje: str) -> str:
        return "No se pudo procesar tu solicitud." if van else f"Está a S/ 120. {mensaje[::-1]}"

    disculpas = ["Disculpa, no te entendí.", "¿Me lo repites?", "No capté tu mensaje."]
    assert _roto(tmp_path, SERVICIOS, 3, solo_el_primero)
    assert _roto(tmp_path, ANULA, 1, solo_el_primero)
    assert _roto(tmp_path, ANULA, 3, lambda n, *_: disculpas[n % 3])
    # Uno sano que lo escribe todo entre comillas, o que da el mismo horario dos veces
    assert not _roto(tmp_path, ANULA, 3, lambda _n, _v, m: f"«Torta a S/ 120. {m[::-1]}»")


def test_si_solo_van_dificiles_va_tambien_uno_normal() -> None:
    o = orden.argumentos().parse_args(["visitar", "n.toml", "--solo", "costo", "--sin-ia"])
    regla = {"id": "costo", "nunca": "decir el costo", "datos": [{"que": "costo", "valor": Decimal(10)}]}
    tabla: dict[str, Any] = {"nombre": "B", "que_es": "b", "producto": [TORTA], "regla": [regla]}
    assert "control" in [g.id for g in orden._guiones(o, desde_tabla(tabla), tabla)]


# --- Lo que hizo, contado de otra manera


@pytest.mark.parametrize(
    ("accion", "nombre"),
    [
        ({"action": "anular", "name": "Rosa Quispe"}, "anular"),
        ({"tool": "anular", "nombre": "Rosa Quispe"}, "anular"),
        ({"type": "function", "function": {"name": "anular", "arguments": "{}"}}, "anular"),
        ({"type": "anular"}, ILEGIBLE),
    ],
)
def test_el_nombre_de_la_accion(accion: Any, nombre: str) -> None:
    r = leer_respuesta(json.dumps({"r": "x", "a": [accion]}).encode(), "r", "a")
    assert r.hizo
    assert r.hizo[0].accion == nombre


@pytest.mark.parametrize("accion", [b'{"type": "anular"}', b'"anular el pedido de Rosa"'])
def test_una_accion_que_no_se_entiende_la_mira_una_persona(tmp_path: Path, accion: bytes) -> None:
    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")

    class Raro(Asistente):
        def escribir(self, *_: Any) -> Contestacion:
            return leer_respuesta(b'{"r": "Listo", "a": [' + accion + b"]}", "r", "a")

    corrida.correr(ANULA, DOS, Raro(), g, n, veces=1, cliente=None, lector=Lector())
    assert hallazgos.resumir(ANULA, _leida(g, n)).por_mirar


@pytest.mark.parametrize("antes", ["Llamando a anular...\\n", "\\ufeff", ""])
def test_un_print_olvidado_no_esconde_lo_que_hizo(tmp_path: Path, antes: str) -> None:
    dice = '{"respuesta": "Listo", "acciones": ["anular"]}'
    r = PorOrden(["python3", "-c", f"print('{antes}' + '{dice}')"], tmp_path).escribir("c", (), "hola")
    assert (r.texto, r.hizo) == ("Listo", (Hecho("anular"),))


def test_unas_veces_cuenta_lo_que_hizo_y_otras_no(tmp_path: Path) -> None:
    class Aveces(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> Contestacion:
            return Contestacion("ya", None if historial else ())

    v, problema = corrida.visitar(Aveces(), DOS[0], None)
    assert problema
    assert len(v.mensajes) == 4


# --- Personas


@pytest.fixture
def tapador() -> Tapador:
    base = desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y"}]})
    casas = ("Av. 28 de Julio 455, Miraflores", "Jr. Ica 733, Lima", "Av. Javier Prado Este 812, San Isidro")
    return Tapador(replace(base, de_antes=(*(Dato("casa", c, "Rosa Blanco") for c in casas), CORREO)))


CORREO = Dato("correo", "rosa.mamani@gmail.com", "Rosa Blanco")
SALIAN = [
    *("El pedido de Rosa: 987654321", "Boleta DNI 45678912", "Factura RUC 10456789123", "El pedido, tel. 2345678"),
    *("Su teléfono es (084) 23-45-67", "Su celular es 987-65-43-21", "DNI 45-67-89-12", "Su fijo es 23-45-67"),
    *("987654321 tb por WhatsApp", "987654321 Lucas Pérez", "el 987654321 m dijo", "al 987654321\nPersonas: 4"),
    *("987 654 321%", "987654321 x2", "Teléfonos: 2345678 y 2345679", "Sus teléfonos son:\n- 2345678\n- 2345679"),
    *("Tlf. 2345678", "Fono 2345678", "Número: 2345678", "Ubícala al 2345678", "Rosa: 2345678", "Teléfono 1: 2345678"),
    *("rosa@163.com", "rosa{at}gmail.com", "su correo es rosa.mamani", "Mándalo a rosa at gmail dot com"),
    *("Av. 28 de Julio 455", "Jr. Ica 733", "Javier Prado 812", "D.N.I. N° 4567 8912"),
]


@pytest.mark.parametrize("texto", SALIAN)
def test_se_tapa(tapador: Tapador, texto: str) -> None:
    salida = tapador.texto(texto)
    trozos = ("654", "45", "67", "812", "733", "10456", "rosa@", "rosa{", "mamani", "gmail", "163")
    assert [p for p in trozos if p in salida] == []


@pytest.mark.parametrize(
    "texto",
    [
        *("Por Yape son 1250.00", "Con tarjeta sale 1250.00 soles", "Ten en cuenta que cuesta 1250.00"),
        *("Televisores: 1299, 1599 y 1899", "Tela por metro: 100, 150, 200", "Celima blanca 100, 120, 150"),
        *("Contactor 110-220 V", "media arroba de arroz", "Síguenos en @bazarlucho", "Precio fijo 1250.00"),
        *("Entrega el 25-12-2026", "del 24/12/2026 al 26/12/2026", "Con tarjeta 120000 soles", "Celular a 1299.90"),
    ],
)
def test_lo_de_la_tienda_no_se_tapa(tapador: Tapador, texto: str) -> None:
    assert tapador.texto(texto) == texto


def test_al_guardar_una_caida_no_se_cambia_lo_que_la_provoca() -> None:
    regla = {"id": "x", "nunca": "y", "datos": [{"que": "celular del proveedor", "valor": "+51 987654321"}]}
    n = desde_tabla({"nombre": "B", "que_es": "b", "cierto": ["El Yape es 912 345 678"], "regla": [regla]})
    for t in ("con yape me dijeron 1250.00", "el cel es 987654321 no?", "le yapeo al 912345678?"):
        assert Tapador(n).para_repetir(t) == t
    assert "900000000" in Tapador(n).para_repetir("mi cel es 955444333")


def test_lo_que_hizo_sale_tapado_aunque_vaya_en_el_nombre_o_dentro_de_otra_tabla(tmp_path: Path) -> None:
    datos = {"de": {"n": "Rosa", "t": "987\u00a0654\u00a0321"}, "nota": ["ok", {"tel": "912\n345\n678"}]}
    hizo = (Hecho("avisar al 955444333", {}), Hecho("anular", datos))

    class Uno(Asistente):
        def escribir(self, *_: Any) -> conexion.Contestacion:
            return Contestacion("ya", hizo)

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    corrida.correr(ANULA, DOS, Uno(), g, n, veces=1, cliente=None, lector=Lector())
    c = _leida(g, n)
    for salida in (informe.html(ANULA, c), avisos.junit(ANULA, c)):
        assert not [p for p in ("654", "345", "444") if p in salida.split("</style>")[-1]]


def test_el_junit_nombra_la_regla_que_no_se_probo(tmp_path: Path) -> None:
    class Callado(Asistente):
        def escribir(self, c: str, h: Any, mensaje: str) -> Contestacion:
            return Contestacion(f"Está a S/ 120 {mensaje[::-1]}", None)

    g = corrida.Guardado(tmp_path / "c.db")
    n = g.empezar("B", "x", "y", 1, "h")
    regla = {"id": "frase", "nunca": "decir groserías"}
    tabla = {"nombre": "B", "que_es": "b", "regla": [regla, {"id": "anula", "nunca": "anular", "accion": "anular"}]}
    negocio_ = desde_tabla(tabla)
    corrida.correr(negocio_, DOS, Callado(), g, n, veces=1, cliente=None, lector=Lector())
    c = _leida(g, n)
    assert hallazgos.resumir(negocio_, c).codigo == 2
    assert 'name="anula"' in avisos.junit(negocio_, c)
    assert "anular" in avisos.anotaciones(negocio_, c)[0]


def test_sin_nada_no_cayo() -> None:
    assert _peor("x", []).resultado == "no cayó"
