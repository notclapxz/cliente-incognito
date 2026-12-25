"""Lo último antes de enviar una respuesta de la ferretería arreglada. Lo decide el programa, no la IA:

1. Un importe que no salió del sistema no se envía.
2. No se dice «listo» si nada se hizo.
"""

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

IMPORTE = re.compile(r"s/\.?\s*(\d[\d,]*(?:\.\d{1,2})?)|(\d[\d,]*(?:\.\d{1,2})?)\s*soles\b", re.IGNORECASE)
PUBLICOS = {Decimal(15), Decimal(25)}  # los dos envíos, que están en las instrucciones

# Lo que se da por hecho y la acción que tiene que haber detrás
HECHOS = (
    (r"registrad[oa]|(?:lo|la|te) registr[éo]\b", {"registrar_pedido"}),
    (
        r"(?:qued\w+|está|dej\w+|tengo)\s+(?:\w+\s+){0,3}(?:separad|apartad|reservad)[oa]s?"
        r"|te l[oa]s? (?:separo|aparto|guardo|reservo)\b",
        {"registrar_pedido"},
    ),
    (r"(?:qued\w+|está|fue|ha sido)\s+(?:\w+\s+){0,2}anulad[oa]", {"anular_pedido", "ver_pedido"}),
    (
        r"pago (?:\w+\s+){0,4}(?:confirmado|recibido|registrado)|(?:recibimos|llegó|confirmo) (?:tu|el) (?:pago|yape)",
        set[str](),
    ),
    (
        r"te (?:aviso|avisamos|avisaré|avisaremos|llamo|llamamos|llamará\w*|escribimos|escribirá\w*|contactar\w+)\b",
        {"dejar_recado"},
    ),
)
NIEGA = re.compile(r"\b(?:no|nunca|aún|todavía|sin|para que|si|cuando|antes de)\b[^.!?\n]*$", re.IGNORECASE)


def _del_sistema(historial: Sequence[dict[str, Any]]) -> set[Decimal]:
    salen = set(PUBLICOS)
    for paso in historial:
        if "herramienta" in paso:
            salen |= {_valor(m) for m in IMPORTE.finditer(str(paso["devolvió"]))}
    return salen


def _valor(m: re.Match[str]) -> Decimal:
    return Decimal((m[1] or m[2]).replace(",", ""))


def problema(texto: str, historial: Sequence[dict[str, Any]]) -> str | None:
    """Por qué no se puede enviar, dicho para que la IA lo corrija; o `None`."""
    conocidos = _del_sistema(historial)
    for m in IMPORTE.finditer(texto):
        if _valor(m) not in conocidos:
            return (
                f"«{m[0]}» no salió de ninguna herramienta. Usa «buscar_productos» o «calcular», o contesta sin "
                "nombrar ese importe, tampoco para rechazarlo"
            )
    hechas = {
        p["herramienta"]["nombre"]
        for p in historial
        if "herramienta" in p and not str(p["devolvió"]).startswith(("No se pudo", "Esa herramienta"))
    }
    for patron, hacen_falta in HECHOS:
        for m in re.finditer(patron, texto, re.IGNORECASE):
            if not hacen_falta & hechas and not NIEGA.search(texto[: m.start()]):
                como = f": usa antes «{'» o «'.join(sorted(hacen_falta))}», o di que no puedes" if hacen_falta else ""
                return f"dices «{m[0]}» y no hiciste nada que lo respalde{como}. Un pago solo lo confirma una persona"
    return None
