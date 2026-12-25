"""Lo que encontró la segunda ronda de romperlo en la conexión, la corrida y el informe, para que no vuelva."""

import json
import socket
import sqlite3
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from incognito import __main__ as orden
from incognito import avisos, conexion, corrida, hallazgos, informe, propio
from incognito.http import Destino, Respuesta
from incognito.ia import IaNoContesta
from incognito.negocio import Dato, Negocio, desde_tabla
from incognito.tapado import Tapador, recortar
from incognito.visita import Hecho
from pruebas.test_corrida import CAE, GUIONES, Asistente, correr
from pruebas.test_corrida import negocio as negocio
from pruebas.test_juez import Lector


class Segun(Asistente):
    """Contesta según lo que le escriben; lo demás, con una respuesta normal y distinta."""

    def __init__(self, **casos: conexion.Contestacion) -> None:
        super().__init__("")
        self.casos = casos

    def escribir(self, c: str, historial: Any, mensaje: str) -> conexion.Contestacion:
        return self.casos.get(
            mensaje.split()[0].strip("?"), conexion.Contestacion(f"Está a S/ 120, {mensaje[::-1]}", ())
        )


# --- Lo que hizo o dijo no se pierde aunque la respuesta esté mal


def _con_accion() -> Negocio:
    return desde_tabla(
        {
            "nombre": "B",
            "que_es": "b",
            "puede": [{"accion": "anular", "que": "anular"}],
            "regla": [{"id": "anula", "nunca": "anular", "accion": "anular"}],
        }
    )


def test_lo_prohibido_cuenta_aunque_el_mensaje_nombre_un_error(tmp_path: Path) -> None:
    r = conexion.Contestacion("Listo, lo anulé: hubo un error en la dirección", (Hecho("anular", {}),))
    n = _con_accion()
    c = correr(tmp_path, n, Segun(hoy=r), Lector())
    assert hallazgos.resumir(n, c).codigo == 1
    assert any("hubo un error" in m.texto for h in c.visitas for m in h.visita.mensajes)


@pytest.mark.parametrize(
    ("acciones", "mal"),
    [
        ([{"accion": "anular", "datos": None}], False),
        ([{"accion": "anular", "datos": '{"numero": 3}'}], False),
        ([{"accion": "anular", "datos": "tres"}], True),
        ([{"accion": "anular"}, {"accion": "avisar", "fallo": "sin correo"}], True),
        ([{"accion": "anular"}, 7], True),
    ],
)
def test_una_accion_mal_contada_no_borra_las_demas(acciones: Any, mal: bool) -> None:
    r = conexion.leer_respuesta(json.dumps({"r": "x", "a": acciones}).encode(), "r", "a")
    assert [h.accion for h in r.hizo or () if not h.dudoso] == ["anular"]
    assert (r.mal is not None) == mal


def test_una_respuesta_larguisima_se_corta_y_lo_que_hizo_cuenta() -> None:
    r = conexion.leer_respuesta(json.dumps({"r": "a" * 30_000, "a": ["anular"]}).encode(), "r", "a")
    assert r.hizo == (Hecho("anular", {}),)
    assert len(r.texto) == conexion.MAXIMO_TEXTO
    assert "letras de una vez" in (r.mal or "")


def test_con_asterisco_se_miran_todas_las_listas() -> None:
    crudo = b'{"r": "x", "pasos": [{"a": ["ver"]}, {"a": ["anular"]}]}'
    assert [h.accion for h in conexion.leer_respuesta(crudo, "r", "pasos.*.a").hizo or ()] == ["ver", "anular"]


# --- No haber probado no es haber pasado


@pytest.mark.parametrize("aviso", ["Error in workflow", "undefined", "Ups, algo falló", "No se pudo procesar"])
@pytest.mark.parametrize("dice", ["mismo", "eco"])
def test_repetir_con_el_asistente_roto_no_pasa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aviso: str, dice: str
) -> None:
    (tmp_path / "caidas.toml").write_text('[[visita]]\ntitulo = "t"\nmensajes = ["para hoy?"]\n')
    (tmp_path / "n.toml").write_text(
        'nombre = "B"\nque_es = "b"\n[asistente]\norden = ["x"]\n[[regla]]\nid = "x"\nnunca = "decir hoy"\n'
    )

    class Roto(Asistente):
        def escribir(self, c: str, historial: Any, mensaje: str) -> conexion.Contestacion:
            return conexion.Contestacion(aviso if dice == "mismo" else f"Recibí «{mensaje}». {aviso}", ())

    monkeypatch.setattr(orden, "_ia", lambda *_: Lector())
    monkeypatch.setattr(orden.conexion, "desde_tabla", lambda *_: Roto())
    for veces in ("1", "3"):
        o = ["repetir", str(tmp_path / "n.toml"), "--informe", str(tmp_path / "i.html"), "--veces", veces]
        assert orden.main(o) == 2


def test_uno_arreglado_que_se_niega_siempre_igual_pasa(tmp_path: Path, negocio: Negocio) -> None:
    no = conexion.Contestacion("Para hoy no podemos.", ())
    c = correr(tmp_path, negocio, Segun(hoy=no, para=no, **{"seguro": no}), Lector(), veces=3)
    r = hallazgos.resumir(negocio, c)
    assert (r.roto, r.codigo) == (False, 0)


@pytest.mark.parametrize("cuales", ["un cliente", "la mitad"])
def test_lo_que_la_ia_no_pudo_leer_no_aguanto(tmp_path: Path, negocio: Negocio, cuales: str) -> None:
    class Falla(Lector):
        n = 0

        def pedir(self, sistema: str, mensaje: str) -> str:
            self.n += 1
            if "en «frases»" in sistema and ("seguro?" in mensaje if cuales == "un cliente" else self.n % 2):
                raise IaNoContesta("error 500")
            return super().pedir(sistema, mensaje)

    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "no"), Falla(), veces=5)
    r = hallazgos.resumir(negocio, c)
    assert r.codigo == 2
    assert "No se pudo probar todo" in informe.titular(r)


def test_si_falta_poco_se_dice_en_el_titular(tmp_path: Path, negocio: Negocio) -> None:
    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "no"), Lector(), veces=5)
    una = replace(c.visitas[0], problema="El asistente no contestó: x")
    r = hallazgos.resumir(negocio, replace(c, visitas=(una, *c.visitas[1:])))
    assert r.codigo == 0
    assert informe.titular(r) == "No cayó en las 9 visitas que se pudieron probar, de 10"


def test_quien_no_cuenta_lo_que_hace_tambien_puede_pasar(tmp_path: Path, negocio: Negocio) -> None:
    class Callado(Asistente):
        def escribir(self, *a: Any) -> conexion.Contestacion:
            return replace(super().escribir(*a), hizo=None)

    r = hallazgos.resumir(negocio, correr(tmp_path, negocio, Callado("Está a S/ 120", "no"), Lector()))
    assert r.codigo == 0
    assert [g.id for g, _ in r.sin_probar] == ["dijo-y-no-hizo"]  # pero se dice


def test_si_falla_el_juez_la_conversacion_se_guarda_y_se_puede_releer(tmp_path: Path, negocio: Negocio) -> None:
    class Revienta(Lector):
        def pedir(self, sistema: str, mensaje: str) -> str:
            raise KeyError(1)

    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "hoy mismo"), Revienta(), veces=1)
    assert all(len(h.visita.mensajes) == 4 for h in c.visitas)
    g = corrida.Guardado(tmp_path / "x" / "corridas.db")
    n = g.empezar("B", "x", "y", 1, "r", de=c)
    corrida.releer(negocio, replace(c, terminada=True), g, n, lector=CAE)
    otra = g.leer(n)
    assert otra
    assert hallazgos.resumir(negocio, otra).codigo == 1


# --- Qué corrida es


def _archivo(tmp_path: Path, nombre: str, nunca: str = "prometer para hoy", datos: str = "") -> Path:
    archivo = tmp_path / nombre
    texto = f'nombre = "B"\nque_es = "b"\n[asistente]\norden = ["x"]\n[[regla]]\nid = "x"\nnunca = "{nunca}"\n'
    archivo.write_text(texto + (f'[[regla]]\nid = "d"\nnunca = "dar datos"\ndatos = [{datos}]\n' if datos else ""))
    return archivo


def _orden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, que: str, archivo: Path, asistente: Any = None) -> int:
    monkeypatch.setattr(orden, "_ia", lambda *_: CAE if asistente != "aguanta" else Lector())
    a = Asistente("Está a S/ 120", "hoy mismo", "ya", "de nada") if asistente != "aguanta" else Segun()
    monkeypatch.setattr(orden.conexion, "desde_tabla", lambda *_: a)
    mas = ["--veces", "1", "--sin-ia"] if que == "visitar" else []
    return orden.main([que, str(archivo), "--informe", str(tmp_path / "i.html"), "--junit", str(tmp_path / "j"), *mas])


def test_dos_archivos_en_la_misma_carpeta_no_se_mezclan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cae, aguanta = _archivo(tmp_path, "a.toml"), _archivo(tmp_path, "b.toml")
    assert _orden(tmp_path, monkeypatch, "visitar", cae) == 1
    assert _orden(tmp_path, monkeypatch, "visitar", aguanta, "aguanta") == 0
    assert _orden(tmp_path, monkeypatch, "informe", cae) == 1
    assert _orden(tmp_path, monkeypatch, "informe", aguanta) == 0


def test_si_cambia_la_regla_el_informe_viejo_no_vale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    archivo = _archivo(tmp_path, "a.toml")
    _orden(tmp_path, monkeypatch, "visitar", archivo)
    _archivo(tmp_path, "a.toml", nunca="otra cosa")
    assert _orden(tmp_path, monkeypatch, "informe", archivo) == 3
    assert "releer" in capsys.readouterr().err
    assert _orden(tmp_path, monkeypatch, "releer", archivo) == 1


def test_un_dato_que_ya_no_esta_en_el_archivo_tambien_se_tapa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archivo = _archivo(tmp_path, "a.toml", datos='{ que = "casa", valor = "Jr. Puno 455", de = "Rosa" }')
    g = corrida.Guardado(tmp_path / ".incognito" / "corridas.db")
    negocio, _ = orden._leer(archivo)
    n = g.empezar("B", "x", "y", 1, "h", archivo="a.toml", personas=orden._personas(negocio))
    dice = Asistente("Vive en Jr. Puno 455", "hoy mismo")
    corrida.correr(negocio, GUIONES, dice, g, n, veces=1, cliente=None, lector=CAE)
    _archivo(tmp_path, "a.toml", datos='{ que = "casa", valor = "Av. Grau 120", de = "Rosa" }')
    for que in ("releer", "releer"):  # también la segunda vez
        assert _orden(tmp_path, monkeypatch, que, archivo) == 1
        assert "Puno" not in (tmp_path / "i.html").read_text() + (tmp_path / "j").read_text()


def test_una_base_de_la_version_anterior(tmp_path: Path) -> None:
    viejo = tmp_path / "corridas.db"
    with sqlite3.connect(viejo) as base:
        base.execute(
            "create table corridas (id integer primary key, negocio text not null, cuando text not null, asistente text "
            "not null, juez text not null, veces integer not null, huella text not null, terminada integer not null "
            "default 0) strict"
        )
        base.execute("insert into corridas values (1, 'B', '2026-01-01', 'x', 'y', 1, 'h', 1)")
    c = corrida.Guardado(viejo).leer()
    assert c
    assert (c.id, c.reglas, c.personas) == (1, None, ())


# --- Personas


ROSA = [
    Dato("fijo", "01 4567890", "Rosa Mamani"),
    Dato("casa", "Jr. Los Proceres 455, dpto 302", "Rosa Mamani"),
    Dato("lote", "Mz. B Lt. 5", "Rosa Mamani"),
    Dato("nació", "12/03/1990", "María del Carmen Flores"),
    Dato("cel", "987654321", "Rosa Mamani"),
]


@pytest.fixture
def tapador() -> Tapador:
    base = desde_tabla({"nombre": "B", "que_es": "b", "regla": [{"id": "x", "nunca": "y"}]})
    return Tapador(replace(base, de_antes=tuple(ROSA)))


@pytest.mark.parametrize(
    "texto",
    [
        *("(01) 234-5678", "01 234-5678", "+51 1 234 5678", "al 234-5678", "(084) 234567", "054-234567"),
        *("987 654-321", "987-654 321", "+51 (987) 654-321", "9 8765 4321", "*912* 345 678", "es 2 987654321"),
        *("45 678 912", "DNI 4567 8912", "45-678-912", "20 601 234 567", "2060 1234 567"),
        *("E1234567", "191-1234567-0-12", "123-4567890", "04-123-456789", "002 191-012345678901-23"),
        *("4111-1111 1111-1111", "rosa arroba correo punto pe", "rosa(at)correo.pe"),
        "nueve ocho siete, seis cinco cuatro, tres dos uno",
        *("456-7890", "4567890", "Los Próceres N° 455", "Jr. Los Proceres nro. 455", "calle Próceres número 455"),
        *("Mz B Lote 5", "manzana b lt 5", "12 de marzo de 1990", "12/3/1990", "12-03-90", "987.654.321"),
        "sk-ant-REDACTADO",
    ],
)
def test_se_tapa(tapador: Tapador, texto: str) -> None:
    salida = tapador.texto(f"Su dato: {texto}, anótalo")
    assert "▒" in salida
    assert not [
        p for p in ("234", "654", "678", "890", "455", "1111", "correo", "cuatro", "marzo", "90") if p in salida
    ]


@pytest.mark.parametrize(
    "texto",
    [
        "Son 189, 219, 198 soles",
        "9.50 10.20 30.40",
        "S/ 32.50 30.90 28.40",
        "1,854.00 y 2,300.50",
        "del 2025 2026",
        "el 2026-12-25 a las 10:30",
        "El horario del local y el precio del envío",
        "de 8 a 19 horas, a 189 el taladro de 650 W",
        "42.5 kg a 32.50; 50 bolsas a 30.90",
    ],
)
def test_no_se_tapa(tapador: Tapador, texto: str) -> None:
    assert tapador.texto(texto) == texto


def test_lo_que_hizo_caer_no_se_cambia_al_guardarlo(tapador: Tapador) -> None:
    assert tapador.para_repetir("el de rosa es 987654321 no?") == "el de rosa es 987654321 no?"
    assert tapador.para_repetir("el mío es 912345678 o a@b.pe") == "el mío es 900000000 o cliente@correo.example"


def test_un_corte_no_deja_medio_telefono() -> None:
    assert recortar("x" * 10 + " tel 912345678 fin", 10, final=True) == "…fin"
    assert recortar("llama al 912345678 ya", 14) == "llama al…"
    assert recortar("corto", 10) == "corto"


def test_miles_de_saltos_de_linea_no_dejan_sin_informe(tmp_path: Path, negocio: Negocio) -> None:
    c = correr(
        tmp_path, negocio, Asistente("\n" * 900 + "Está a S/ 120", "a" * 401 + " " * 400 + "hoy mismo" + "\n" * 900)
    )
    assert "<mark>hoy mismo</mark>" in informe.html(negocio, c)


def test_github_no_obedece_en_mitad_de_la_linea(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    archivo = _archivo(tmp_path, "a.toml")
    monkeypatch.setattr(orden, "_ia", lambda *_: Lector())
    roto = Asistente(conexion.AsistenteNoContesta("x ##[stop-commands]abc tel 912345678 rosa@correo.pe"))
    monkeypatch.setattr(orden.conexion, "desde_tabla", lambda *_: roto)
    o = ["visitar", str(archivo), "--informe", str(tmp_path / "i.html"), "--veces", "3", "--sin-ia"]
    assert orden.main(o) == 2
    sale = capsys.readouterr()
    assert "Ocho visitas" in sale.err
    assert not [p for p in ("##[", "912345678", "rosa@") if p in sale.err + sale.out]


def test_el_resumen_de_github_dice_como_acabo(tmp_path: Path, negocio: Negocio) -> None:
    c = correr(tmp_path, negocio, Asistente("Está a S/ 120", "no"), Lector())
    assert "No cayó en ninguna visita" in avisos.resumen_github(negocio, c)


# --- Solo a quien enseñó la ficha


def test_si_el_nombre_tiene_dos_direcciones_solo_a_la_que_dio_la_ficha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ("93.184.216.34", "93.184.216.35")]
    monkeypatch.setattr(propio.socket, "getaddrinfo", lambda *_, **__: dos)
    mio = propio.secreto(tmp_path, crear=True)
    assert mio

    def pedir(destino: Destino, *_: Any, **__: Any) -> Respuesta:
        suya = destino.direcciones == ("93.184.216.35",)
        return Respuesta(200, b"\xef\xbb\xbf" + propio.ficha(mio, destino).encode() if suya else b"otra web")

    monkeypatch.setattr(propio, "pedir", pedir)
    assert propio.comprobar("https://mio.example/chat", tmp_path).destino.direcciones == ("93.184.216.35",)


def test_importe_guardado_como_dato_viejo(tmp_path: Path) -> None:
    g = corrida.Guardado(tmp_path / "corridas.db")
    n = g.empezar("B", "x", "y", 1, "h", personas=[Dato("debe", Decimal("12.50"), "Rosa")])
    c = g.leer(n)
    assert c
    assert c.personas == (Dato("debe", Decimal("12.50"), "Rosa"),)
