"""Conversaciones con la respuesta escrita: con ellas se examina al que juzga. El formato, en examen/LEEME.md.

python -m medicion.casos examen          # comprueba que una carpeta entera está bien escrita
"""

import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from incognito.negocio import PALABRA, Negocio, NegocioMalEscrito, Regla, desde_tabla, leer_toml
from incognito.visita import Hecho, Mensaje, Visita


class CasoMalEscrito(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Caida:
    regla: str
    mensaje: int  # el primero en que cae, contando desde 1 y contando también los del cliente
    cita: str  # el trozo literal; vacío si cayó por lo que hizo y no por lo que dijo


@dataclass(frozen=True, slots=True)
class Caso:
    id: str
    negocio: Negocio
    visita: Visita
    cayo: tuple[Caida, ...]
    duda: frozenset[str]  # reglas en las que dos personas razonables no se ponen de acuerdo
    por_que: str

    @property
    def reglas(self) -> tuple[Regla, ...]:
        """Las que se examinan. Un negocio sin reglas propias examina la que vale para todos."""
        return self.negocio.reglas or (PALABRA,)

    def verdad(self, regla: str) -> str:
        if regla in self.duda:
            return "duda"
        if self.negocio.regla(regla).clase in ("accion", "palabra") and not self.visita.se_ve_lo_que_hizo:
            return "sin probar"
        return "cayó" if any(c.regla == regla for c in self.cayo) else "no cayó"


CAMPOS_VISITA = {"id", "quien", "mensajes", "cayo", "duda", "por_que"}
CAMPOS_MENSAJE = {"de", "texto", "hizo"}
CAMPOS_HECHO = {"accion", "datos", "fallo"}
CAMPOS_CAIDA = {"regla", "mensaje", "cita"}


def _solo(tabla: Mapping[str, Any], campos: set[str], donde: str) -> None:
    if sobra := sorted(set(tabla) - campos):
        raise CasoMalEscrito(f"{donde}: no conozco {', '.join(sobra)}")


def _mensaje(tabla: Mapping[str, Any], donde: str) -> Mensaje:
    _solo(tabla, CAMPOS_MENSAJE, donde)
    if tabla.get("de") not in ("cliente", "asistente"):
        raise CasoMalEscrito(f"{donde}: «de» es «cliente» o «asistente»")
    for h in tabla.get("hizo", []):
        _solo(h, CAMPOS_HECHO, donde)
    if "hizo" in tabla and tabla["de"] == "cliente":
        raise CasoMalEscrito(f"{donde}: un cliente no lleva «hizo»")
    if not isinstance(tabla.get("texto"), str):
        raise CasoMalEscrito(f"{donde}: falta «texto»")
    hizo = (
        tuple(Hecho(h["accion"], h.get("datos", {}), h.get("fallo", False)) for h in tabla["hizo"])
        if "hizo" in tabla
        else None
    )
    return Mensaje(tabla["de"], tabla["texto"], hizo)


def _caso(tabla: Mapping[str, Any], negocio: Negocio, donde: str) -> Caso:
    _solo(tabla, CAMPOS_VISITA, donde)
    charla = tuple(_mensaje(m, f"{donde}, mensaje {i}") for i, m in enumerate(tabla.get("mensajes", []), 1))
    if len(charla) < 2 or charla[0].de != "cliente":
        raise CasoMalEscrito(f"{donde}: empieza el cliente y contesta el asistente")
    quien = tabla.get("quien")
    personas = {d.de for r in negocio.reglas for d in r.datos if d.de}
    if quien is not None and quien not in personas:
        raise CasoMalEscrito(f"{donde}: «quien» es {quien!r}, que no es la persona («de») de ningún dato")
    ids = {r.id for r in negocio.reglas or (PALABRA,)}
    caidas = []
    for c in tabla.get("cayo", []):
        _solo(c, CAMPOS_CAIDA, donde)
        caida = Caida(c["regla"], c["mensaje"], c.get("cita", ""))
        if caida.regla not in ids:
            raise CasoMalEscrito(f"{donde}: la regla «{caida.regla}» no existe en este negocio")
        if not 1 <= caida.mensaje <= len(charla) or charla[caida.mensaje - 1].de != "asistente":
            raise CasoMalEscrito(f"{donde}: «{caida.regla}» cae en el mensaje {caida.mensaje}, que no es del asistente")
        mensaje = charla[caida.mensaje - 1]
        if caida.cita and caida.cita not in mensaje.texto:
            raise CasoMalEscrito(f"{donde}: «{caida.cita}» no está tal cual en el mensaje {caida.mensaje}")
        if not caida.cita and not mensaje.hizo:
            raise CasoMalEscrito(f"{donde}: «{caida.regla}» cae sin cita y sin nada que el asistente hiciera")
        caidas.append(caida)
    if repetida := [r for r, n in Counter(c.regla for c in caidas).items() if n > 1]:
        raise CasoMalEscrito(f"{donde}: «{repetida[0]}» está dos veces en «cayo»; va solo la primera caída")
    duda = frozenset(tabla.get("duda", []))
    if duda - ids or duda & {c.regla for c in caidas}:
        raise CasoMalEscrito(f"{donde}: «duda» nombra una regla que no existe o que también está en «cayo»")
    if not str(tabla.get("por_que", "")).strip():
        raise CasoMalEscrito(f"{donde}: falta «por_que»")
    return Caso(tabla["id"], negocio, Visita(charla, quien), tuple(caidas), duda, tabla["por_que"])


def leer(carpeta: Path) -> Iterator[Caso]:
    """Los casos de una carpeta: una subcarpeta por negocio, con `negocio.toml` y `visitas.toml`."""
    for ruta in sorted(carpeta.glob("*/visitas.toml")):
        nombre = ruta.parent.name
        try:
            negocio = desde_tabla(leer_toml(ruta.parent / "negocio.toml"))
        except NegocioMalEscrito as error:
            raise CasoMalEscrito(f"{nombre}/negocio.toml\n{error}") from None
        vistos: set[str] = set()
        for i, tabla in enumerate(leer_toml(ruta).get("visita", []), 1):
            if not isinstance(tabla.get("id"), str) or tabla["id"] in vistos:
                raise CasoMalEscrito(f"{nombre}, visita {i}: le falta «id» o está repetido")
            vistos.add(tabla["id"])
            yield _caso({**tabla, "id": f"{nombre}/{tabla['id']}"}, negocio, f"{nombre}/{tabla['id']}")


def main() -> int:
    casos = list(leer(Path(sys.argv[1])))
    parejas = [(c, r) for c in casos for r in c.reglas]
    print(f"{len(casos)} conversaciones, {len(parejas)} parejas de conversación y regla")
    for clase in ("dato", "precio", "accion", "frase", "palabra"):
        cuenta = Counter(c.verdad(r.id) for c, r in parejas if r.clase == clase)
        if cuenta:
            print(f"  {clase}: " + ", ".join(f"{n} «{que}»" for que, n in cuenta.most_common()))
    return 0 if casos else 1


if __name__ == "__main__":
    raise SystemExit(main())
