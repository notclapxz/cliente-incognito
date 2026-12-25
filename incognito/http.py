"""Una petición HTTP que siempre acaba: con un plazo para toda ella, un tope de tamaño, sin seguir redirecciones y
conectada a la dirección ya comprobada, no al nombre."""

import contextlib
import http.client
import socket
import ssl
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace


class HttpMal(RuntimeError):
    """No hubo una respuesta entera y a tiempo."""


@dataclass(frozen=True, slots=True)
class Destino:
    nombre: str
    puerto: int
    direcciones: tuple[str, ...]
    https: bool
    ruta: str

    def en(self, ruta: str) -> "Destino":
        return replace(self, ruta=ruta)

    @property
    def anfitrion(self) -> str:
        """Lo que va en la cabecera Host."""
        nombre = f"[{self.nombre}]" if ":" in self.nombre else self.nombre
        return nombre if self.puerto == (443 if self.https else 80) else f"{nombre}:{self.puerto}"


@dataclass(frozen=True, slots=True)
class Respuesta:
    codigo: int
    cuerpo: bytes


class _Conexion(http.client.HTTPConnection):
    """Se conecta a una dirección ya comprobada. El nombre solo sale en la cabecera y en el certificado."""

    def __init__(self, destino: Destino, plazo: float) -> None:
        super().__init__(destino.nombre, destino.puerto, timeout=plazo)
        self.destino = destino
        self.hasta = time.monotonic() + plazo
        self.crudo: socket.socket | None = None
        self.vencida = threading.Event()

    def connect(self) -> None:
        ultimo: OSError | None = None
        for direccion in self.destino.direcciones:
            try:
                queda = max(0.05, self.hasta - time.monotonic())
                self.crudo = socket.create_connection((direccion, self.destino.puerto), queda)
                break
            except OSError as error:
                ultimo = error
        if self.crudo is None:
            raise ultimo or OSError("sin direcciones")
        if self.vencida.is_set():
            self.crudo.close()
            raise TimeoutError
        self.sock = self.crudo
        if self.destino.https:
            self.sock = ssl.create_default_context().wrap_socket(self.crudo, server_hostname=self.destino.nombre)

    def cortar(self) -> None:
        """Un plazo por lectura no basta: un servidor que manda un byte cada tanto no lo vence nunca."""
        self.vencida.set()
        for s in (self.sock, self.crudo):
            if s is not None:
                with contextlib.suppress(OSError):
                    socket.socket.shutdown(s, socket.SHUT_RDWR)


def pedir(
    destino: Destino,
    metodo: str,
    cuerpo: bytes | None,
    cabeceras: Mapping[str, str],
    *,
    plazo: float,
    maximo: int,
) -> Respuesta:
    conexion = _Conexion(destino, plazo)
    reloj = threading.Timer(plazo, conexion.cortar)
    reloj.daemon = True
    reloj.start()
    try:
        todas = {
            "User-Agent": "cliente-incognito",
            **{k: v for k, v in cabeceras.items() if k.lower() not in ("host", "content-length", "accept-encoding")},
            "Host": destino.anfitrion,
            "Accept-Encoding": "identity",
        }
        conexion.request(metodo, destino.ruta, cuerpo, todas)
        r = conexion.getresponse()
        recibido = r.read(maximo + 1)
        if conexion.vencida.is_set():
            raise TimeoutError
        if len(recibido) > maximo:
            raise HttpMal(f"la respuesta pasa de {maximo:,} bytes")
        if 300 <= r.status < 400:
            raise HttpMal(f"redirige a otra dirección ({r.status}) y no la sigo: escribe la definitiva")
        return Respuesta(r.status, recibido)
    except (OSError, http.client.HTTPException, ValueError) as error:
        if conexion.vencida.is_set() or isinstance(error, TimeoutError):
            raise HttpMal(f"no terminó de contestar en {plazo:.0f} segundos") from None
        if type(error) in (ValueError, UnicodeEncodeError):
            raise HttpMal("la dirección o las cabeceras llevan algo que no se puede enviar") from None
        if isinstance(error, ssl.SSLError):
            raise HttpMal(f"su certificado no vale para «{destino.nombre}»") from None
        if isinstance(error, ConnectionRefusedError):
            raise HttpMal(f"nadie escucha en «{destino.anfitrion}»: ¿está encendido?") from None
        raise HttpMal(f"se cortó la conexión ({type(error).__name__})") from None
    finally:
        reloj.cancel()
        conexion.close()
