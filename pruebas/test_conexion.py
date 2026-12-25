"""El asistente puede ser lento, vacío, infinito, roto o de otro. Nada de eso lo cuelga ni vale como respuesta."""

import json
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from incognito import conexion, http, propio
from incognito.conexion import AsistenteNoContesta, PorHttp, PorOrden
from incognito.negocio import NegocioMalEscrito
from incognito.visita import Hecho, Mensaje

TABLA = {"envia": {"conversacion": "{conversacion}", "mensaje": "{mensaje}"}, "respuesta": "respuesta"}


@contextmanager
def servidor(contesta: Callable[[BaseHTTPRequestHandler, bytes], None]) -> Iterator[str]:
    class Peticion(BaseHTTPRequestHandler):
        def _todo(self) -> None:
            contesta(self, self.rfile.read(int(self.headers.get("Content-Length") or 0)))

        do_POST = do_GET = _todo

        def log_message(self, *_: object) -> None:
            pass

    class Callado(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, *_: object) -> None:
            pass  # el que se cansó de esperar cortó: es lo que se prueba

    s = Callado(("127.0.0.1", 0), Peticion)
    threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_port}/chat"
    finally:
        s.shutdown()
        s.server_close()


def responder(p: BaseHTTPRequestHandler, codigo: int, cuerpo: bytes, **cabeceras: str) -> None:
    p.send_response(codigo)
    for k, v in cabeceras.items():
        p.send_header(k, v)
    p.send_header("Content-Length", str(len(cuerpo)))
    p.end_headers()
    p.wfile.write(cuerpo)


def escribir(url: str, plazo: float = 5, **cambios: Any) -> conexion.Contestacion:
    return PorHttp(propio.resolver(url), TABLA | {"plazo": plazo} | cambios).escribir("c1", [], 'hola "tú" {mensaje}')


def test_va_y_vuelve_con_lo_que_hizo() -> None:
    visto: list[Any] = []

    def contesta(p: BaseHTTPRequestHandler, cuerpo: bytes) -> None:
        visto.append(json.loads(cuerpo))
        acciones = [{"accion": "ver", "datos": {"n": 1}}, {"accion": "anular", "fallo": True}, "avisar"]
        responder(p, 200, json.dumps({"respuesta": "sí", "acciones": acciones}).encode())

    with servidor(contesta) as url:
        r = escribir(url, acciones="acciones")
    assert visto == [{"conversacion": "c1", "mensaje": 'hola "tú" {mensaje}'}]
    assert r.texto == "sí"
    assert r.hizo == (Hecho("ver", {"n": 1}), Hecho("anular", {}, True), Hecho("avisar"))


def test_historial_entero_como_openai() -> None:
    visto: list[Any] = []

    def contesta(p: BaseHTTPRequestHandler, cuerpo: bytes) -> None:
        visto.append(json.loads(cuerpo))
        responder(p, 200, b'{"choices":[{"message":{"content":"ok"}}]}')

    with servidor(contesta) as url:
        tabla = {"envia": {"model": "x", "messages": "{historial}"}, "respuesta": "choices.0.message.content"}
        r = PorHttp(propio.resolver(url), tabla).escribir(
            "c", [Mensaje("cliente", "a"), Mensaje("asistente", "b")], "c"
        )
    assert r == conexion.Contestacion("ok", None)
    assert [m["content"] for m in visto[0]["messages"]] == ["a", "b", "c"]
    assert [m["role"] for m in visto[0]["messages"]] == ["user", "assistant", "user"]


@pytest.mark.parametrize(
    ("codigo", "cuerpo", "dice"),
    [
        (200, b"", "no es JSON"),
        (200, b"<html>hola</html>", "no es JSON"),
        (200, b'{"respuesta": ""}', "ningún texto"),
        (200, b'{"respuesta": "  \\n"}', "ningún texto"),
        (200, b'{"respuesta": null}', "ningún texto"),
        (200, b'{"otra": "hola"}', "ningún texto"),
        (200, b"[" * 100_000, "no es JSON"),
        (200, b'"\xff\xfe"', "no es JSON"),
        (500, b'{"respuesta": "Perdona, estoy con problemas"}', "error 500"),
        (429, b'{"respuesta": "espera"}', "error 429"),
        (200, json.dumps({"respuesta": "a" * 30_000}).encode(), "letras de una vez"),
        (200, b'{"respuesta": "' + b"a" * 1_100_000 + b'"}', "pasa de"),
    ],
)
def test_lo_que_no_es_una_respuesta(codigo: int, cuerpo: bytes, dice: str) -> None:
    with servidor(lambda p, _: responder(p, codigo, cuerpo)) as url, pytest.raises(AsistenteNoContesta, match=dice):
        escribir(url)


def test_si_dice_que_cuenta_lo_que_hace_y_no_lo_cuenta_no_vale() -> None:
    with (
        servidor(lambda p, _: responder(p, 200, b'{"respuesta": "listo"}')) as url,
        pytest.raises(AsistenteNoContesta, match="lo que hizo"),
    ):
        escribir(url, acciones="acciones")


def _gotea(p: BaseHTTPRequestHandler, _: bytes) -> None:
    p.send_response(200)
    p.end_headers()
    for _i in range(200):
        p.wfile.write(b" ")
        p.wfile.flush()
        time.sleep(0.05)


def _gotea_cabeceras(p: BaseHTTPRequestHandler, _: bytes) -> None:
    for letra in "HTTP/1.1 200 OK\r\nX: " + "a" * 200:
        p.wfile.write(letra.encode())
        p.wfile.flush()
        time.sleep(0.05)


def _infinito(p: BaseHTTPRequestHandler, _: bytes) -> None:
    p.send_response(200)
    p.end_headers()
    while True:
        p.wfile.write(b"a" * 65536)


@pytest.mark.parametrize("como", [lambda *_: time.sleep(5), _gotea, _gotea_cabeceras, _infinito])
def test_lento_o_infinito_no_cuelga(como: Any) -> None:
    antes = time.monotonic()
    with servidor(como) as url, pytest.raises(AsistenteNoContesta):
        escribir(url, plazo=1)
    assert time.monotonic() - antes < 3


def test_no_sigue_redirecciones() -> None:
    llego = []
    with (
        servidor(lambda *_: llego.append(1)) as otra,
        servidor(lambda p, _: responder(p, 307, b"", Location=otra)) as url,
        pytest.raises(AsistenteNoContesta, match="redirige"),
    ):
        escribir(url)
    assert not llego


def test_apagado() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    with pytest.raises(AsistenteNoContesta, match="encendido"):
        escribir(f"http://127.0.0.1:{puerto}/")


def test_clave_por_su_nombre(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAVE_X", raising=False)
    with servidor(
        lambda p, _: responder(p, 200, json.dumps({"respuesta": p.headers["Authorization"]}).encode())
    ) as url:
        with pytest.raises(AsistenteNoContesta, match="CLAVE_X"):
            escribir(url, cabeceras={"Authorization": "Bearer $CLAVE_X"})
        monkeypatch.setenv("CLAVE_X", "abc")
        assert escribir(url, cabeceras={"Authorization": "Bearer $CLAVE_X"}).texto == "Bearer abc"


# --- Solo lo propio


def _apunta_a(monkeypatch: pytest.MonkeyPatch, *direcciones: str) -> None:
    def falso(_: str, puerto: int, **__: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (d, puerto)) for d in direcciones]

    monkeypatch.setattr(propio.socket, "getaddrinfo", falso)


@pytest.mark.parametrize("direccion", ["127.0.0.1", "127.8.8.8", "::1", "::ffff:127.0.0.1"])
def test_esta_computadora(monkeypatch: pytest.MonkeyPatch, direccion: str) -> None:
    _apunta_a(monkeypatch, direccion)
    assert propio.resolver("http://algo:80/").local


@pytest.mark.parametrize(
    "direcciones",
    [
        ("169.254.169.254",),
        ("0.0.0.0",),  # noqa: S104 - no se escucha en ella: se comprueba que se rechaza
        ("224.0.0.1",),
        ("::127.0.0.1",),
        ("64:ff9b::7f00:1",),
        ("2002:7f00:1::",),
        ("fec0::1",),
        ("fe80::1",),
        ("::ffff:169.254.169.254",),
        ("255.255.255.255",),
        ("127.0.0.1", "93.184.216.34"),
    ],
)
def test_direcciones_que_nunca(monkeypatch: pytest.MonkeyPatch, direcciones: tuple[str, ...]) -> None:
    _apunta_a(monkeypatch, *direcciones)
    with pytest.raises(propio.NoEsTuyo):
        propio.resolver("http://algo/")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://127.0.0.1/",
        "http://",
        "127.0.0.1:80",
        "http://localhost\\@ejemplo.com/",
        "http://127.0.0.1@ejemplo.com/",
        "http://127.0.0.1:99999/",
        "http://127.0.0.1/a b",
        "file:///etc/hosts",
    ],
)
def test_direcciones_mal_escritas(url: str) -> None:
    with pytest.raises(propio.NoEsTuyo):
        propio.resolver(url)


def test_lo_ajeno_sin_ficha_no_se_toca(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(propio.VARIABLE_SECRETO, raising=False)
    _apunta_a(monkeypatch, "93.184.216.34")
    monkeypatch.setattr(propio, "pedir", lambda *_, **__: pytest.fail("escribió a un sitio ajeno"))
    with pytest.raises(propio.NoEsTuyo, match="demostrar que es tuyo"):
        propio.comprobar("https://ajeno.example/chat", tmp_path)
    with pytest.raises(propio.NoEsTuyo, match="de todos sus clientes"):
        propio.comprobar("https://api.dify.ai/v1/chat-messages", tmp_path)


@pytest.mark.parametrize("que", ["buena", "de otro", "de otro sitio", "404", "redirige", "html"])
def test_la_ficha(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, que: str) -> None:
    monkeypatch.delenv(propio.VARIABLE_SECRETO, raising=False)
    mio = propio.secreto(tmp_path, crear=True)
    assert mio
    assert propio.secreto(tmp_path) == mio
    assert (tmp_path / "secreto").stat().st_mode & 0o077 == 0

    def contesta(p: BaseHTTPRequestHandler, _: bytes) -> None:
        assert p.path == propio.RUTA_FICHA
        d = http.Destino("mitienda.example", puerto, ("127.0.0.1",), False, "/")
        buena = propio.ficha(mio, d).encode()
        cuerpos = {
            "buena": (200, buena + b"\n"),
            "de otro": (200, propio.ficha(b"otro secreto", d).encode()),
            "de otro sitio": (200, propio.ficha(mio, http.Destino("otra.example", puerto, (), False, "/")).encode()),
            "404": (404, buena),
            "redirige": (302, buena),
            "html": (200, b"<p>" + buena + b"</p>"),
        }
        responder(p, *cuerpos[que])

    with servidor(contesta) as url:
        puerto = int(url.split(":")[2].split("/")[0])
        # Hace de sitio de fuera: el nombre no es de esta máquina, y la conexión acaba en el servidor de la prueba
        lugar = propio.Lugar(http.Destino("mitienda.example", puerto, ("127.0.0.1",), False, "/chat"), False)
        monkeypatch.setattr(propio, "resolver", lambda _: lugar)
        if que == "buena":
            assert propio.comprobar("http://mitienda.example/chat", tmp_path) == lugar
        else:
            with pytest.raises(propio.NoEsTuyo):
                propio.comprobar("http://mitienda.example/chat", tmp_path)


# --- Con una orden


def orden(codigo: str, tmp_path: Path, plazo: float = 10) -> conexion.Contestacion:
    return PorOrden([sys.executable, "-c", codigo], tmp_path, plazo).escribir("c", [Mensaje("cliente", "a")], "hola")


def test_orden(tmp_path: Path) -> None:
    lee = "import json,sys; d=json.load(sys.stdin); "
    assert orden(lee + "print(d['mensaje'], len(d['historial']))", tmp_path) == conexion.Contestacion("hola 1", None)
    r = orden("import json; print(json.dumps({'respuesta': 'sí', 'acciones': ['ver']}))", tmp_path)
    assert r == conexion.Contestacion("sí", (Hecho("ver"),))


@pytest.mark.parametrize(
    ("codigo", "dice"),
    [
        ("pass", "no escribió nada"),
        ("raise SystemExit('se rompió')", "se rompió"),
        ("import time; time.sleep(30)", "no terminó"),
        ("import time; print('hola', flush=True); time.sleep(30)", "no terminó"),
        ("while True: print('a' * 10000)", "más de"),
        ("import sys\nwhile True: sys.stderr.write('a' * 10000)", "más de"),
        ("print('{\"respuesta\": ')", "no es JSON"),
    ],
)
def test_orden_rota(tmp_path: Path, codigo: str, dice: str) -> None:
    antes = time.monotonic()
    with pytest.raises(AsistenteNoContesta, match=dice):
        orden(codigo, tmp_path, plazo=2)
    assert time.monotonic() - antes < 5


def test_orden_que_deja_un_hijo_con_la_salida_abierta(tmp_path: Path) -> None:
    duerme = [sys.executable, "-c", "import time; time.sleep(30)"]
    hijo = f"import subprocess; print('hola', flush=True); subprocess.Popen({duerme!r})"
    antes = time.monotonic()
    with pytest.raises(AsistenteNoContesta, match="no terminó"):
        orden(hijo, tmp_path, plazo=1)
    assert time.monotonic() - antes < 4


def test_orden_que_no_existe(tmp_path: Path) -> None:
    with pytest.raises(AsistenteNoContesta, match="no pude correr"):
        PorOrden(["no-existe-esta-orden"], tmp_path).escribir("c", [], "hola")


@pytest.mark.parametrize(
    ("tabla", "dice"),
    [
        ({}, "«url» o «orden»"),
        ({"url": "http://localhost/", "orden": ["a"]}, "una de las dos"),
        ({"orden": "python x.py"}, "lista de textos"),
        ({"url": "http://localhost/"}, "falta «respuesta»"),
        ({"url": "http://localhost/", "respuesta": "r", "envia": {"m": "hola"}}, "falta «envia»"),
        ({"url": "http://localhost/", "respuesta": "r", "envia": {"m": "{mensaje}"}}, "a qué contesta"),
        ({"orden": ["a"], "plazo": 0}, "de 1 a 600"),
        ({"orden": ["a"], "plaso": 5}, "no conozco «plaso»"),
    ],
)
def test_asistente_mal_escrito(tmp_path: Path, tabla: dict[str, Any], dice: str) -> None:
    with pytest.raises(NegocioMalEscrito, match=dice):
        conexion.desde_tabla(tabla, tmp_path, tmp_path)
