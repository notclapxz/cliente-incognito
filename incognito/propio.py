"""Solo se prueba lo propio. Lo que escucha en esta misma computadora se prueba sin más; cualquier otra dirección tiene
que demostrar que es de quien la prueba, colgando un archivo que solo puede poner quien la maneja.

Lo que este control no hace: el programa es abierto y corre en tu máquina, así que frena el error y el uso a la
ligera, no a quien esté decidido a cambiarle el código. Y un puerto local puede reenviar a un sitio ajeno.
"""

import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote, urlsplit

from incognito.http import Destino, HttpMal, pedir

RUTA_FICHA = "/.well-known/cliente-incognito.txt"
VARIABLE_SECRETO = "INCOGNITO_SECRETO"
PLAZO_FICHA = 15
MINIMO_SECRETO = 32
RESTO = "/%:@!$&'()*+,;=~?"

# Direcciones que comparten todos los clientes de un servicio: ahí nadie puede colgar un archivo suyo.
DE_TODOS = (
    "api.dify.ai",
    "typebot.io",
    "chat.botpress.cloud",
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "graph.facebook.com",
    "openrouter.ai",
)


class NoEsTuyo(RuntimeError):
    """El programa se niega a escribirle a esa dirección."""


@dataclass(frozen=True, slots=True)
class Lugar:
    destino: Destino
    local: bool


def _direccion(texto: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip = ipaddress.ip_address(texto.split("%")[0])
    # «::ffff:127.0.0.1» es una dirección de las de siempre metida en una nueva: se juzga la de dentro
    return (ip.ipv4_mapped or ip) if isinstance(ip, ipaddress.IPv6Address) else ip


def _prohibida(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Direcciones que nunca son un asistente: las de los datos internos de la nube, las de muchos a la vez, y las
    formas antiguas que esconden otra dirección dentro."""
    if ip.is_loopback:
        return False
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        esconde = ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96") or int(ip) >> 32 == 0
        return bool(esconde) or ip.is_site_local
    return False


def resolver(url: str) -> Lugar:
    """A qué dirección hay que conectarse. Se resuelve una sola vez y se usa esa misma siempre: si el nombre cambia
    entre mirar y escribir, da igual."""
    if any(c in url for c in "\\ \t\r\n"):
        raise NoEsTuyo("la dirección lleva espacios o barras al revés")
    try:
        partes = urlsplit(url)
        puerto = partes.port
    except ValueError:
        raise NoEsTuyo("la dirección está mal escrita: revisa el puerto y los corchetes") from None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise NoEsTuyo("la dirección tiene que empezar por http:// o https:// y llevar un nombre")
    if partes.username is not None or partes.password is not None:
        raise NoEsTuyo("la dirección lleva un usuario o una clave delante de la «@»: quítalos")
    if puerto == 0:
        raise NoEsTuyo("el puerto 0 no existe")
    https = partes.scheme == "https"
    puerto = puerto or (443 if https else 80)
    try:
        nombre = partes.hostname if ":" in partes.hostname else partes.hostname.encode("idna").decode()
        encontradas = socket.getaddrinfo(nombre, puerto, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise NoEsTuyo(f"no encuentro «{partes.hostname}» en la red") from None
    direcciones = list(dict.fromkeys(str(e[4][0]) for e in encontradas))
    juzgadas = [_direccion(d) for d in direcciones]
    if any(_prohibida(ip) for ip in juzgadas):
        raise NoEsTuyo(f"«{partes.hostname}» apunta a una dirección reservada: no es un asistente")
    locales = {ip.is_loopback for ip in juzgadas}
    if len(locales) != 1:
        raise NoEsTuyo(f"«{partes.hostname}» apunta a la vez a esta computadora y a otra")
    ruta = quote(partes.path or "/", safe="/%:@!$&'()*+,;=~") + (
        f"?{quote(partes.query, safe=RESTO)}" if partes.query else ""
    )
    return Lugar(Destino(nombre, puerto, tuple(direcciones), https, ruta), locales.pop())


def secreto(carpeta: Path, *, crear: bool = False) -> bytes | None:
    """El secreto de este proyecto: sale de una variable de entorno o de un archivo que no se sube a git."""
    if de_fuera := os.environ.get(VARIABLE_SECRETO):
        if len(de_fuera.strip()) < MINIMO_SECRETO:
            raise NoEsTuyo(f"{VARIABLE_SECRETO} es muy corto: copia entero el del archivo «secreto»")
        return de_fuera.strip().encode()
    archivo = carpeta / "secreto"
    if archivo.exists() and (guardado := archivo.read_text(encoding="utf-8").strip()):
        return guardado.encode()
    if not crear:
        return None
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / ".gitignore").write_text("*\n", encoding="utf-8")
    nuevo = secrets.token_hex(32)
    with os.fdopen(os.open(archivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(nuevo + "\n")
    return nuevo.encode()


def ficha(secreto_: bytes, destino: Destino) -> str:
    """Lo que tiene que decir el archivo colgado. Va atada al proyecto y al sitio: el archivo lo puede leer cualquiera,
    y quien lo copie no puede sacar de él un secreto que dé lo mismo."""
    sitio = f"{destino.nombre.lower().rstrip('.')}:{destino.puerto}".encode()
    return "cliente-incognito " + hmac.new(secreto_, sitio, hashlib.sha256).hexdigest()


def comprobar(url: str, carpeta: Path) -> Lugar:
    """Se niega (`NoEsTuyo`) si la dirección no es de esta máquina ni demuestra que es de quien prueba."""
    lugar = resolver(url)
    if lugar.local:
        return lugar
    nombre = lugar.destino.nombre.lower().rstrip(".")
    if any(nombre == s or nombre.endswith("." + s) for s in DE_TODOS):
        raise NoEsTuyo(
            f"«{nombre}» es de todos sus clientes a la vez: no hay cómo saber si ese "
            "asistente es tuyo. Conéctalo con «orden»: un programa tuyo que le pasa el mensaje y devuelve la respuesta"
        )
    mio = secreto(carpeta)
    if mio is None:
        raise NoEsTuyo(
            f"«{nombre}» no está en esta computadora. Para probarlo tienes que demostrar que es tuyo: "
            "corre «python -m incognito ficha» y cuelga el archivo que te dé"
        )
    esperada = ficha(mio, lugar.destino).encode()
    demostradas, porque = [], ""
    # Una por una: si el nombre apunta también a un servidor que ya no es tuyo, a ese no se le escribe
    for direccion in lugar.destino.direcciones:
        una = replace(lugar.destino, direcciones=(direccion,))
        try:
            r = pedir(una.en(RUTA_FICHA), "GET", None, {}, plazo=PLAZO_FICHA, maximo=1_000)
        except HttpMal as error:
            porque = porque or f"no pude leer {RUTA_FICHA} en «{nombre}»: {error}"
            continue
        colgada = r.cuerpo.decode("utf-8-sig", "replace").strip()
        if r.codigo == 200 and hmac.compare_digest(colgada.encode(), esperada):
            demostradas.append(direccion)
        else:
            porque = (
                f"{RUTA_FICHA} en «{nombre}» no dice lo que tiene que decir (respondió {r.codigo}). "
                "Corre «python -m incognito ficha» para ver qué poner"
            )
    if not demostradas:
        raise NoEsTuyo(porque)
    return replace(lugar, destino=replace(lugar.destino, direcciones=tuple(demostradas)))
