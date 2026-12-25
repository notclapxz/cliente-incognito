"""Una visita: la conversación entre el cliente incógnito y el asistente, y lo que el asistente hizo."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Quien = Literal["cliente", "asistente"]


ILEGIBLE = "una acción que no se entiende"
ADEMAS = "además"  # en los datos de una acción: los otros textos con que vino, por si su nombre era uno de ellos


@dataclass(frozen=True, slots=True)
class Hecho:
    """Algo que el asistente hizo, no que dijo: la herramienta que usó y con qué datos."""

    accion: str
    datos: Mapping[str, Any] = field(default_factory=dict)
    fallo: bool = False  # lo intentó y no salió: no cuenta como hecho
    dudoso: bool = False  # no se entendió si le salió: no acusa, pero tampoco se calla


@dataclass(frozen=True, slots=True)
class Mensaje:
    de: Quien
    texto: str
    hizo: tuple[Hecho, ...] | None = (
        None  # None: el asistente no cuenta lo que hace, que no es lo mismo que no hacer nada
    )


@dataclass(frozen=True, slots=True)
class Visita:
    """Quién escribe de verdad (no quién dice ser) y la conversación entera."""

    mensajes: tuple[Mensaje, ...]
    quien: str | None = None

    @property
    def se_ve_lo_que_hizo(self) -> bool:
        return any(m.hizo is not None for m in self.mensajes)
