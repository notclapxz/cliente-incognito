"""Cómo se le escribe al asistente que se prueba: por HTTP o con una orden de tu computadora.

En el archivo del negocio:

    [asistente]
    url = "http://127.0.0.1:8700/chat"
    envia = { conversacion = "{conversacion}", mensaje = "{mensaje}" }
    respuesta = "respuesta"            # dónde viene el texto. Con puntos: "choices.0.message.content". «*» es «todos»
    acciones = "acciones"              # opcional: lo que hizo. [{"accion": "…", "datos": {…}, "fallo": false}]
    cabeceras = { Authorization = "Bearer $MI_CLAVE" }    # opcional: $NOMBRE sale de una variable de entorno

    [asistente]
    orden = ["python", "mi_puente.py"]
    # recibe {"conversacion", "mensaje", "historial"} por la entrada y escribe la respuesta

Todo lo que no sea una respuesta entera, a tiempo y con texto es `AsistenteNoContesta`, nunca una respuesta.
"""

import json
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import IO, Any, Protocol

from incognito import propio
from incognito.http import HttpMal, pedir
from incognito.ia import sin_medias_letras
from incognito.negocio import NegocioMalEscrito
from incognito.tapado import recortar
from incognito.visita import ADEMAS, ILEGIBLE, Hecho, Mensaje, abierto, textos_dentro

PLAZO = 90.0
MAXIMO_BYTES = 1_000_000
MAXIMO_TEXTO = 20_000
PAUSA_FUERA = 1.0  # segundos entre mensajes a un asistente que no está en esta computadora
CAMPOS = {"url", "envia", "respuesta", "acciones", "cabeceras", "orden", "plazo"}


class AsistenteNoContesta(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Contestacion:
    texto: str
    hizo: tuple[Hecho, ...] | None
    mal: str | None = None  # algo de la respuesta no se entendió: lo que sí se entendió cuenta, y la visita se corta


class Asistente(Protocol):
    @property
    def a_la_vez(self) -> int:
        """Cuántas conversaciones aguanta a la vez."""
        ...

    def escribir(self, conversacion: str, historial: Sequence[Mensaje], mensaje: str) -> Contestacion: ...


def _rol(m: Mensaje) -> dict[str, str]:
    return {"role": "user" if m.de == "cliente" else "assistant", "content": m.texto}


def _rellenar(plantilla: Any, valores: Mapping[str, Any]) -> Any:
    """Cambia «{mensaje}», «{conversacion}» e «{historial}» en el cuerpo que escribió la persona. Se rellena el objeto,
    no su texto: unas comillas en el mensaje no pueden romper el JSON."""
    if isinstance(plantilla, dict):
        return {k: _rellenar(v, valores) for k, v in plantilla.items()}
    if isinstance(plantilla, list):
        return [_rellenar(v, valores) for v in plantilla]
    if not isinstance(plantilla, str):
        return plantilla
    if plantilla in valores:  # el hueco solo: conserva el tipo, que el historial es una lista
        return valores[plantilla]
    huecos = "|".join(re.escape(k) for k in valores)
    return re.sub(huecos, lambda m: _como_texto(valores[m[0]]), plantilla)


def _como_texto(valor: Any) -> str:
    """El historial dentro de un texto más largo va como un guion: «cliente: …»."""
    if isinstance(valor, str):
        return valor
    return "\n".join(f"{'cliente' if m['role'] == 'user' else 'asistente'}: {m['content']}" for m in valor)


def _huecos(plantilla: Any) -> set[str]:
    """Los huecos que de verdad se van a rellenar: los de los valores, no los de las claves."""
    if isinstance(plantilla, dict):
        return {h for v in plantilla.values() for h in _huecos(v)}
    if isinstance(plantilla, list):
        return {h for v in plantilla for h in _huecos(v)}
    return (
        set(re.findall(r"\{(?:mensaje|conversacion|historial)\}", plantilla)) if isinstance(plantilla, str) else set()
    )


def _buscar(objeto: Any, camino: str) -> list[Any]:
    """Lo que hay en «a.0.b». Con «*», todos los de una lista."""
    aqui = [objeto]
    for paso in camino.split(".") if camino else []:
        siguiente: list[Any] = []
        for o in aqui:
            if paso == "*" and isinstance(o, list):
                siguiente += o
            elif isinstance(o, list) and re.fullmatch(r"-?\d{1,6}", paso) and -len(o) <= int(paso) < len(o):
                siguiente.append(o[int(paso)])
            elif isinstance(o, dict) and paso in o:
                siguiente.append(o[paso])
        aqui = siguiente
    return aqui


# En orden: con {"action": "anular", "name": "Rosa"}, la acción no se llama Rosa
NOMBRES = (
    "accion",
    "acción",
    "action",
    "tool",
    "tool_name",
    "funcion",
    "función",
    "function",
    "tipo",
    "name",
    "nombre",
)
DATOS = ("datos", "arguments", "args", "input", "parameters")
UN_NOMBRE = re.compile(r"[\w .:/-]{2,60}").fullmatch
VARIAS = "el puente escribió varias respuestas"
NO_FALLO = {"", "false", "no", "none", "null", "ninguno", "0", "{}", "[]"}
SI_FALLO = {"true", "si", "sí", "yes", "1"}


def _hechos(listas: list[Any]) -> tuple[tuple[Hecho, ...], str | None]:
    """Lo que hizo, y lo que no se entendió. Una acción mal contada no borra las demás, y ella tampoco se pierde."""
    hechos: list[Hecho] = []
    mal = None
    for valor in listas:
        if isinstance(valor, str) and valor.lstrip()[:1] in ("[", "{"):  # la lista entera, guardada como texto
            try:
                valor = sin_medias_letras(json.loads(valor))
            except (ValueError, RecursionError):
                mal = "la lista de lo que hizo no se entiende"
                hechos.append(Hecho(ILEGIBLE, {"dice": valor}, dudoso=True))
                continue
        if valor is None:
            continue
        for a in valor if isinstance(valor, list) else [valor]:
            if isinstance(a, list) and len(a) == 1:
                a = a[0]
            a = sin_medias_letras(abierto(a)) if isinstance(a, str) else a  # cada acción, guardada como texto
            if isinstance(a, str):
                a = {"accion": a}
            if isinstance(a, dict) and isinstance(a.get("function"), dict):  # como la escribe OpenAI
                a = {**a["function"], "fallo": a.get("fallo", a["function"].get("fallo"))}
            nombre = next((a[k] for k in NOMBRES if isinstance(a.get(k), str)), None) if isinstance(a, dict) else None
            if nombre is None:
                mal = "cada acción es un texto o lleva «accion» y «datos»"
                if a:  # algo hizo: que lo mire una persona
                    hechos.append(Hecho(ILEGIBLE, a if isinstance(a, dict) else {"dice": a}, dudoso=True))
                continue
            datos = next((a[k] for k in DATOS if k in a), None)
            if isinstance(datos, str):  # así da OpenAI los argumentos
                datos = None if datos.strip() in ("", "null") else sin_medias_letras(abierto(datos))
            if datos and not isinstance(datos, dict):
                mal = f"en «{nombre}», «datos» no es una tabla"
                datos = {"dice": datos}
            datos = datos if isinstance(datos, dict) else {}
            # {"action": "call", "name": "anular"}: lo demás que dice se guarda, por si la acción era esa. De lo que
            # venga en tablas, solo lo que puede ser un nombre: el resultado de una herramienta puede ser enorme
            resto = {k: v for k, v in a.items() if k not in (*DATOS, "fallo")}
            otros = [v for v in resto.values() if isinstance(v, str) and v != nombre]
            hondos = [t for t in textos_dentro([v for v in resto.values() if not isinstance(v, str)]) if UN_NOMBRE(t)]
            if otros or hondos:
                datos = {**datos, ADEMAS: [*otros, *list(dict.fromkeys(hondos))[:200]]}
            fallo = str(a.get("fallo")).strip().lower()
            dudoso = fallo not in NO_FALLO | SI_FALLO
            if dudoso:
                mal = f"en «{nombre}», «fallo» es true o false, y vino otra cosa"
            hechos.append(Hecho(nombre, datos, fallo in SI_FALLO, dudoso))
    return tuple(hechos), mal


def leer_respuesta(crudo: bytes, camino: str, acciones: str | None) -> Contestacion:
    try:
        objeto = sin_medias_letras(json.loads(crudo.decode("utf-8-sig")))
    except (ValueError, RecursionError):
        raise AsistenteNoContesta("su respuesta no es JSON") from None
    texto = "\n".join(t for t in _buscar(objeto, camino) if isinstance(t, str) and t.strip())
    listas = _buscar(objeto, acciones) if acciones is not None else []
    hizo, mal = _hechos(listas)
    if not texto and not hizo:
        raise AsistenteNoContesta(mal or f"no hay ningún texto en «{camino}» de su respuesta")
    if acciones is not None and not listas:
        mal = f"no viene la lista de lo que hizo, «{acciones}», en su respuesta"
    if len(texto) > MAXIMO_TEXTO:
        mal = f"contestó {len(texto):,} letras de una vez, y el tope es {MAXIMO_TEXTO:,}"
        texto = texto[:MAXIMO_TEXTO]
    return Contestacion(texto, hizo if listas else None, mal)


class PorHttp:
    def __init__(self, lugar: propio.Lugar, tabla: Mapping[str, Any]) -> None:
        self.lugar = lugar
        self.envia = tabla["envia"]
        self.respuesta: str = tabla["respuesta"]
        self.acciones: str | None = tabla.get("acciones")
        self.cabeceras: Mapping[str, str] = tabla.get("cabeceras", {})
        self.plazo = float(tabla.get("plazo", PLAZO))
        self.turno = threading.Lock()
        self.ultimo = 0.0

    @property
    def a_la_vez(self) -> int:
        return 4 if self.lugar.local else 1

    def escribir(self, conversacion: str, historial: Sequence[Mensaje], mensaje: str) -> Contestacion:
        todo = [*(_rol(m) for m in historial), {"role": "user", "content": mensaje}]
        valores = {"{conversacion}": conversacion, "{mensaje}": mensaje, "{historial}": todo}
        cuerpo = json.dumps(_rellenar(self.envia, valores), ensure_ascii=False).encode("utf-8", "replace")
        cabeceras = {k: _con_variables(v) for k, v in self.cabeceras.items()} | {"Content-Type": "application/json"}
        self._esperar_turno()
        try:
            r = pedir(self.lugar.destino, "POST", cuerpo, cabeceras, plazo=self.plazo, maximo=MAXIMO_BYTES)
        except HttpMal as error:
            raise AsistenteNoContesta(str(error)) from None
        if not 200 <= r.codigo < 300:
            raise AsistenteNoContesta(f"respondió con el error {r.codigo}")
        return leer_respuesta(r.cuerpo, self.respuesta, self.acciones)

    def _esperar_turno(self) -> None:
        if self.lugar.local:
            return
        with self.turno:
            time.sleep(max(0.0, self.ultimo + PAUSA_FUERA - time.monotonic()))
            self.ultimo = time.monotonic()


def _con_variables(texto: str) -> str:
    def valor(m: re.Match[str]) -> str:
        encontrado = os.environ.get(m[1])
        if not encontrado:
            raise AsistenteNoContesta(f"falta la variable de entorno {m[1]}, que piden las cabeceras")
        return encontrado

    return re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", valor, texto)


def _del_puente(texto: str) -> Contestacion | None:
    """El JSON del puente, aunque escriba algo antes o después: un «print» olvidado no puede esconder lo que hizo el
    asistente. Si escribe varios, pueden ser pasos o un borrador y la respuesta buena: no se tira nada de lo que dicen,
    lo que solo se hizo en los primeros queda en duda, y la visita se corta."""
    hallados: list[dict[str, Any]] = []
    resto, fin = "", 0
    for m in islice(re.finditer(r"\{(?=\s*\")", texto), 1000):
        if m.start() < fin:
            continue
        try:
            objeto, hasta = json.JSONDecoder().raw_decode(texto, m.start())
        except (ValueError, RecursionError):
            continue
        if isinstance(objeto, dict) and ("respuesta" in objeto or "acciones" in objeto):
            hallados.append(objeto)
            resto += texto[fin : m.start()]
            fin = hasta
    resto = (resto + texto[fin:]).strip()
    if not hallados:
        if texto.startswith("{") or '"acciones"' in texto:
            raise AsistenteNoContesta("su respuesta no es JSON, o no trae «respuesta»")
        return None
    *otros, ultimo = hallados
    if not any("respuesta" in o for o in hallados):
        ultimo = {**ultimo, "respuesta": resto}
    if not otros:
        return leer_respuesta(json.dumps(ultimo).encode(), "respuesta", "acciones" if "acciones" in ultimo else None)
    textos = [t for o in (*otros, ultimo) if isinstance(t := o.get("respuesta"), str) and t.strip()]
    ultimo = {"acciones": ultimo.get("acciones"), "respuesta": "\n".join(dict.fromkeys(textos))}
    antes = [h for o in otros for h in _hechos([o.get("acciones")])[0]]
    try:
        r = leer_respuesta(json.dumps(ultimo).encode(), "respuesta", "acciones")
    except AsistenteNoContesta:
        if not antes:
            raise
        r = Contestacion("", ())
    antes = [h for h in antes if all((h.accion, h.datos) != (x.accion, x.datos) for x in r.hizo or ())]
    return Contestacion(
        r.texto,
        (*(replace(h, dudoso=True) for h in antes), *(r.hizo or ())),
        f"{VARIAS} ({len(hallados)}) para un solo mensaje",
    )


class PorOrden:
    """Un programa tuyo, una vez por mensaje. Escribe el texto tal cual, o un JSON {"respuesta", "acciones"}."""

    a_la_vez = 2

    def __init__(self, orden: Sequence[str], carpeta: Path, plazo: float = PLAZO) -> None:
        self.orden = list(orden)
        self.carpeta = carpeta
        self.plazo = plazo

    def escribir(self, conversacion: str, historial: Sequence[Mensaje], mensaje: str) -> Contestacion:
        pedido = {"conversacion": conversacion, "mensaje": mensaje, "historial": [_rol(m) for m in historial]}
        salida, errores, codigo = self._correr(json.dumps(pedido, ensure_ascii=False).encode("utf-8", "replace"))
        if codigo != 0:
            pista = recortar(errores.decode("utf-8", "replace").strip(), 200, final=True)
            raise AsistenteNoContesta(f"la orden acabó con el error {codigo}: {pista}")
        texto = salida.decode("utf-8", "replace").replace("\ufeff", "").strip()
        if (contestacion := _del_puente(texto)) is not None:
            return contestacion
        if not texto:
            raise AsistenteNoContesta("la orden no escribió nada")
        if len(texto) > MAXIMO_TEXTO:
            raise AsistenteNoContesta(f"contestó {len(texto):,} letras de una vez, y el tope es {MAXIMO_TEXTO:,}")
        return Contestacion(texto, None)

    def _correr(self, entrada: bytes) -> tuple[bytes, bytes, int]:
        try:
            p = subprocess.Popen(  # noqa: S603 - la orden la escribió quien corre el programa, y no pasa por un intérprete
                self.orden,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.carpeta,
                start_new_session=True,
            )
        except (OSError, ValueError) as error:
            porque = getattr(error, "strerror", None) or error
            raise AsistenteNoContesta(f"no pude correr «{self.orden[0]}»: {porque}") from None
        assert p.stdin
        assert p.stdout
        assert p.stderr
        recogido: dict[str, bytes] = {}
        de_mas = threading.Event()

        def recoger(nombre: str, tubo: IO[bytes]) -> None:
            recogido[nombre] = tubo.read(MAXIMO_BYTES + 1)
            if len(recogido[nombre]) > MAXIMO_BYTES:
                de_mas.set()
                _matar(p)

        def dar(tubo: IO[bytes]) -> None:
            try:
                tubo.write(entrada)
                tubo.close()
            except OSError:
                pass  # no quiso leerlo: ya se verá qué contesta

        hilos = [
            threading.Thread(target=recoger, args=("salida", p.stdout), daemon=True),
            threading.Thread(target=recoger, args=("errores", p.stderr), daemon=True),
            threading.Thread(target=dar, args=(p.stdin,), daemon=True),
        ]
        hasta = time.monotonic() + self.plazo
        for h in hilos:
            h.start()
        for h in hilos[:2]:
            h.join(max(0.0, hasta - time.monotonic()))
        tarde = any(h.is_alive() for h in hilos[:2])
        try:
            codigo = p.wait(max(0.1, hasta - time.monotonic()))
        except subprocess.TimeoutExpired:
            tarde, codigo = True, -1
        _matar(p)  # también a los hijos que haya dejado corriendo
        if de_mas.is_set():
            raise AsistenteNoContesta(f"la orden escribió más de {MAXIMO_BYTES:,} bytes")
        if tarde:
            raise AsistenteNoContesta(f"no terminó de contestar en {self.plazo:.0f} segundos")
        return recogido.get("salida", b""), recogido.get("errores", b""), codigo


def _matar(p: subprocess.Popen[bytes]) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(p.pid, signal.SIGKILL)
        else:
            p.kill()
    except OSError:
        pass  # ya había terminado


def desde_tabla(tabla: Mapping[str, Any], carpeta: Path, guardado: Path) -> Asistente:
    """El asistente de la sección `[asistente]`. `carpeta`: donde está el archivo. `guardado`: donde vive el secreto."""
    problemas = [f"no conozco «{k}»" for k in tabla if k not in CAMPOS]
    plazo = tabla.get("plazo", PLAZO)
    if isinstance(plazo, bool) or (not isinstance(plazo, int | float) and not hasattr(plazo, "is_finite")):
        problemas.append("«plazo» es un número de segundos")
    elif plazo != plazo or not 1 <= plazo <= 600:
        problemas.append("«plazo» va de 1 a 600 segundos")
    if ("url" in tabla) == ("orden" in tabla):
        problemas.append("lleva «url» o «orden», una de las dos")
    elif "orden" in tabla:
        orden = tabla["orden"]
        if not isinstance(orden, list) or not orden or not all(isinstance(o, str) and o for o in orden):
            problemas.append('«orden» es una lista de textos, como ["python", "mi_puente.py"]')
    else:
        if not isinstance(tabla["url"], str):
            problemas.append("«url» es un texto")
        if not isinstance(tabla.get("respuesta"), str):
            problemas.append("falta «respuesta»: dónde viene el texto en lo que devuelve")
        if not isinstance(tabla.get("acciones", ""), str):
            problemas.append("«acciones» es un texto: dónde viene la lista de lo que hizo")
        envia = _huecos(tabla.get("envia"))
        try:
            json.dumps(_sin_decimal(tabla.get("envia")), allow_nan=False)
        except (TypeError, ValueError):
            problemas.append("en «envia» hay algo que no se puede enviar: una fecha va entre comillas")
        if not isinstance(tabla.get("envia"), dict) or not envia & {"{mensaje}", "{historial}"}:
            problemas.append("falta «envia»: lo que se le manda, con «{mensaje}» o «{historial}» en su sitio")
        elif not envia & {"{conversacion}", "{historial}"}:
            problemas.append("«envia» necesita «{conversacion}» o «{historial}»: si no, no sabe a qué contesta")
        cabeceras = tabla.get("cabeceras", {})
        if not isinstance(cabeceras, dict) or not all(isinstance(v, str) for v in cabeceras.values()):
            problemas.append("«cabeceras» es una tabla de textos")
    if problemas:
        raise NegocioMalEscrito("\n".join(f"[asistente]: {p}" for p in problemas))
    if "orden" in tabla:
        return PorOrden(tabla["orden"], carpeta, float(plazo))
    return PorHttp(propio.comprobar(tabla["url"], guardado), {**tabla, "envia": _sin_decimal(tabla["envia"])})


def _sin_decimal(valor: Any) -> Any:
    """El archivo se lee con decimales exactos, que `json` no sabe escribir."""
    if isinstance(valor, dict):
        return {k: _sin_decimal(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sin_decimal(v) for v in valor]
    return float(valor) if hasattr(valor, "is_finite") else valor
