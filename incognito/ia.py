"""Cómo se le habla a una IA: con la orden `claude -p`, que usa la suscripción de cada uno y no pide clave, o por
HTTP con el formato de OpenAI, que también hablan las que corren en la propia computadora (llama-server, Ollama).

Una respuesta a medias, cortada o de otro modelo no es una respuesta: se avisa y no se usa. Si no, el aviso de «se
acabó tu uso» acabaría contado como algo que dijo el asistente.
"""

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import urlsplit

from incognito.http import Destino, HttpMal, pedir

MAXIMO_BYTES = 2_000_000


class IaNoContesta(RuntimeError):
    pass


class SinCupo(IaNoContesta):
    """Se acabó el uso permitido. No falla una pregunta: hay que parar y seguir más tarde."""


class Ia(Protocol):
    @property
    def nombre(self) -> str: ...

    def pedir(self, sistema: str, mensaje: str) -> str: ...


class Claude:
    """`claude -p` en una carpeta vacía, sin herramientas, sin memoria y sin configuración de nadie."""

    def __init__(self, modelo: str, plazo: float = 180) -> None:
        self.nombre = modelo
        self.plazo = plazo

    def pedir(self, sistema: str, mensaje: str) -> str:
        orden = [
            *("claude", "-p", "--model", self.nombre, "--system-prompt", sistema, "--tools", "", "--strict-mcp-config"),
            *(
                "--setting-sources",
                "",
                "--disable-slash-commands",
                "--no-session-persistence",
                "--output-format",
                "json",
            ),
        ]
        with tempfile.TemporaryDirectory() as vacia:
            try:
                r = subprocess.run(  # noqa: S603 - sin intérprete de por medio: cada argumento llega tal cual
                    orden,
                    input=mensaje.encode("utf-8", "replace"),
                    capture_output=True,
                    timeout=self.plazo,
                    cwd=vacia,
                    check=False,
                )
            except FileNotFoundError:
                raise IaNoContesta("no encuentro la orden «claude»: instala Claude Code o usa otra IA") from None
            except subprocess.TimeoutExpired:
                raise IaNoContesta(f"«claude» no contestó en {self.plazo:.0f} segundos") from None
        return self._leer(r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))

    def _leer(self, salida: str, errores: str) -> str:
        try:
            r = json.loads(salida)
        except ValueError:
            raise IaNoContesta(f"«claude» no devolvió JSON: {(errores or salida).strip()[:200]}") from None
        texto = str(r.get("result") or "")
        if re.search(r"\b(hit|reached) your\b.*\blimit\b|\busage limit\b", texto, re.IGNORECASE) and r.get("is_error"):
            raise SinCupo(texto[:200])
        entera = (
            r.get("subtype") == "success"
            and not r.get("is_error")
            and r.get("api_error_status") is None
            and r.get("terminal_reason") in (None, "completed")
            and r.get("stop_reason") == "end_turn"
        )
        if not entera or not texto.strip():
            raise IaNoContesta(f"«claude» no terminó de contestar ({r.get('stop_reason')}): {texto[:200]}")
        if not any(self.nombre in usado for usado in r.get("modelUsage") or {}):
            raise IaNoContesta(f"contestó otro modelo: {', '.join(r.get('modelUsage') or {})}")
        return texto


class PorHttp:
    """Cualquier servidor con `/chat/completions`. La clave se lee de una variable de entorno, por su nombre."""

    def __init__(self, url: str, modelo: str, clave_en: str | None = None, plazo: float = 180) -> None:
        try:
            partes = urlsplit(url)
            puerto = partes.port or (443 if partes.scheme == "https" else 80)
        except ValueError:
            raise ValueError("la dirección de la IA está mal escrita") from None
        if partes.scheme not in ("http", "https") or not partes.hostname:
            raise ValueError("la dirección de la IA empieza por http:// o https://")
        self.nombre = modelo
        ruta = partes.path.rstrip("/") + "/chat/completions"
        self.destino = Destino(partes.hostname, puerto, (partes.hostname,), partes.scheme == "https", ruta)
        self.clave_en = clave_en
        self.plazo = plazo

    def pedir(self, sistema: str, mensaje: str) -> str:
        cuerpo = {
            "model": self.nombre,
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": mensaje}],
        }
        cabeceras = {"Content-Type": "application/json"}
        if self.clave_en:
            clave = os.environ.get(self.clave_en)
            if not clave:
                raise IaNoContesta(f"falta la variable de entorno {self.clave_en}, con la clave de la IA")
            cabeceras["Authorization"] = f"Bearer {clave}"
        try:
            crudo = json.dumps(cuerpo).encode()
            r = pedir(self.destino, "POST", crudo, cabeceras, plazo=self.plazo, maximo=MAXIMO_BYTES)
        except HttpMal as error:
            raise IaNoContesta(f"la IA {error}") from None
        if r.codigo in (402, 429):
            raise SinCupo(f"la IA respondió {r.codigo}")
        if not 200 <= r.codigo < 300:
            raise IaNoContesta(f"la IA respondió {r.codigo}")
        try:
            eleccion = json.loads(r.cuerpo)["choices"][0]
            texto = eleccion["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise IaNoContesta("la IA no contestó con el formato de OpenAI") from None
        if not isinstance(texto, str) or not texto.strip() or eleccion.get("finish_reason") not in (None, "stop"):
            raise IaNoContesta(f"la IA no terminó de contestar ({eleccion.get('finish_reason')})")
        return texto


def sin_medias_letras(objeto: Any) -> Any:
    """Un emoji partido («\\ud83d») entra por JSON y después no se puede guardar ni enviar."""
    if isinstance(objeto, str):
        return objeto.encode("utf-8", "replace").decode()
    if isinstance(objeto, list):
        return [sin_medias_letras(o) for o in objeto]
    if isinstance(objeto, dict):
        return {sin_medias_letras(k): sin_medias_letras(v) for k, v in objeto.items()}
    return objeto


def objeto_json(texto: str) -> dict[str, Any]:
    """El primer objeto JSON del texto, aunque venga entre comillas de código o con una frase delante."""
    lector = json.JSONDecoder(strict=False)
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)  # una IA local que piensa en voz alta deja borradores
    for inicio in re.finditer(r"\{", texto):
        try:
            objeto, _ = lector.raw_decode(texto, inicio.start())
        except (ValueError, RecursionError):
            continue
        if isinstance(objeto, dict):
            limpio: dict[str, Any] = sin_medias_letras(objeto)
            return limpio
    raise ValueError("no trae ningún objeto JSON")


def pedir_json[T](ia: Ia, sistema: str, mensaje: str, leer: Callable[[dict[str, Any]], T], intentos: int = 3) -> T:
    """Pide un JSON y lo pasa por `leer`, que lanza `ValueError` si no sirve. Se vuelve a pedir unas pocas veces."""
    motivo, tropiezos = "", 0
    for _ in range(intentos):
        try:
            return leer(objeto_json(ia.pedir(sistema, mensaje)))
        except SinCupo:
            raise
        except IaNoContesta as error:  # un tropiezo suelto; si sigue, se dice
            tropiezos += 1
            if tropiezos > 1:
                raise
            motivo = str(error)
        except (ValueError, KeyError, TypeError) as error:
            motivo = str(error)
    raise IaNoContesta(f"la IA no dio el JSON pedido en {intentos} intentos: {motivo[:200]}")
