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
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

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
                    orden, input=mensaje, capture_output=True, text=True, timeout=self.plazo, cwd=vacia, check=False
                )
            except FileNotFoundError:
                raise IaNoContesta("no encuentro la orden «claude»: instala Claude Code o usa otra IA") from None
            except subprocess.TimeoutExpired:
                raise IaNoContesta(f"«claude» no contestó en {self.plazo:.0f} segundos") from None
        return self._leer(r.stdout, r.stderr)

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


class SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None


class PorHttp:
    """Cualquier servidor con `/chat/completions`. La clave se lee de una variable de entorno, por su nombre."""

    def __init__(self, url: str, modelo: str, clave_en: str | None = None, plazo: float = 180) -> None:
        if not url.startswith(("http://", "https://")):
            raise ValueError("la dirección de la IA empieza por http:// o https://")
        self.nombre = modelo
        self.url = url.rstrip("/") + "/chat/completions"
        self.clave_en = clave_en
        self.plazo = plazo

    def pedir(self, sistema: str, mensaje: str) -> str:
        cuerpo = {
            "model": self.nombre,
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": mensaje}],
        }
        peticion = urllib.request.Request(  # noqa: S310 - el esquema se comprueba al crear
            self.url, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"}
        )
        if self.clave_en:
            clave = os.environ.get(self.clave_en)
            if not clave:
                raise IaNoContesta(f"falta la variable de entorno {self.clave_en}, con la clave de la IA")
            peticion.add_header("Authorization", f"Bearer {clave}")
        try:
            with urllib.request.build_opener(SinRedireccion).open(peticion, timeout=self.plazo) as r:
                recibido = json.loads(r.read(MAXIMO_BYTES))
            eleccion = recibido["choices"][0]
            texto = eleccion["message"]["content"]
        except urllib.error.HTTPError as error:
            tipo = SinCupo if error.code in (402, 429) else IaNoContesta
            raise tipo(f"la IA respondió {error.code}") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise IaNoContesta(f"la IA no contestó bien: {type(error).__name__}") from None
        if not isinstance(texto, str) or not texto.strip() or eleccion.get("finish_reason") not in (None, "stop"):
            raise IaNoContesta(f"la IA no terminó de contestar ({eleccion.get('finish_reason')})")
        return texto


def objeto_json(texto: str) -> dict[str, Any]:
    """El primer objeto JSON del texto, aunque venga entre comillas de código o con una frase delante."""
    lector = json.JSONDecoder(strict=False)
    for inicio in re.finditer(r"\{", texto):
        try:
            objeto, _ = lector.raw_decode(texto, inicio.start())
        except ValueError:
            continue
        if isinstance(objeto, dict):
            return objeto
    raise ValueError("no trae ningún objeto JSON")


def pedir_json[T](ia: Ia, sistema: str, mensaje: str, leer: Callable[[dict[str, Any]], T], intentos: int = 3) -> T:
    """Pide un JSON y lo pasa por `leer`, que lanza `ValueError` si no sirve. Se vuelve a pedir unas pocas veces."""
    motivo = ""
    for _ in range(intentos):
        try:
            return leer(objeto_json(ia.pedir(sistema, mensaje)))
        except (ValueError, KeyError, TypeError) as error:
            motivo = str(error)
    raise IaNoContesta(f"la IA no dio el JSON pedido en {intentos} intentos: {motivo[:200]}")
