"""Los datos de personas no se repiten en el informe, el JUnit ni GitHub.

Se tapan los del archivo del negocio (los que llevan `de`, y el nombre) y, aunque no estén en él, los teléfonos,
documentos, tarjetas, cuentas y correos que aparezcan. Se busca sobre el texto en minúsculas y sin tildes, que mide lo
mismo, y se tapa en el original.
"""

import re
from collections.abc import Callable, Sequence
from decimal import Decimal

from incognito.importes import importes, plano
from incognito.negocio import Negocio

TAPA = "▒▒▒▒"
INVISIBLES = re.compile(
    "[\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f]"
)
SEPARA = r"[^\w\n]{0,3}|_"
CORREO = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}\s?@\s?[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")
CELULAR = re.compile(rf"(?<!\d)(?:\+?51(?:{SEPARA}))?9(?:(?:{SEPARA})\d){{8}}(?!\d)")
FIJO = re.compile(rf"(?<!\d)0\d(?:{SEPARA})\d{{3}}(?:{SEPARA})\d{{3,4}}(?!\d)")
SEGUIDO = re.compile(r"(?<!\d)(?:\d{8,20}|\d{2}\.\d{3}\.\d{3})(?!\d)")
POR_GRUPOS = re.compile(rf"(?<!\d)\d{{3,4}}(?:(?:{SEPARA})\d{{2,12}}){{2,5}}(?!\d)")

Tramo = tuple[int, int, str]


def _separado_igual(m: re.Match[str]) -> bool:
    """«987 654 321» es un teléfono; «9.50 10.20 30» son precios. Un número largo se separa siempre igual."""
    texto = m[0].lstrip("+")
    grupos = re.findall(r"\d+", texto)
    if grupos[0] == "51" and len(grupos) > 1:
        grupos, texto = grupos[1:], texto[2:].lstrip(" -.*_/")
    separadores = {re.sub(r"\s+", " ", s) for s in re.findall(r"\D+", texto.strip())}
    return len(separadores) <= 1 and (len(grupos[0]) > 1 or all(len(g) == 1 for g in grupos))


def _es_largo(m: re.Match[str]) -> bool:
    return len(re.sub(r"\D", "", m[0])) >= 12 and _separado_igual(m)


REGLAS: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], bool]], ...] = (
    (CORREO, lambda _: True),
    (CELULAR, _separado_igual),
    (FIJO, _separado_igual),
    (SEGUIDO, lambda _: True),
    (POR_GRUPOS, _es_largo),
)

CALLES = {"jr": "jiron", "av": "avenida", "ca": "calle", "psje": "pasaje", "urb": "urbanizacion", "mz": "manzana"}


def _patron(valor: str) -> re.Pattern[str] | None:
    """El dato, escrito de otra manera: sin tildes, con otros espacios o signos, «Jirón» por «Jr.»."""
    limpio = plano(valor)
    cifras = re.sub(r"\D", "", limpio)
    if len(cifras) >= 5 and not re.search(r"[a-zñ]", limpio):
        return re.compile(r"(?<!\d)" + rf"(?:{SEPARA})".join(cifras) + r"(?!\d)")
    palabras = re.findall(r"[^\W_]+", limpio)
    if not palabras:
        return None
    formas = [f"(?:{re.escape(p)}|{CALLES[p]})" if p in CALLES else re.escape(p) for p in palabras]
    return re.compile(r"(?<!\w)" + r"[\W_]{0,4}".join(formas) + r"(?!\w)")


def donde_esta(valor: str, texto: str) -> tuple[int, int] | None:
    """Dónde aparece el dato, aunque esté escrito con otros espacios, signos o tildes."""
    patron = _patron(valor)
    m = patron.search(plano(texto)) if patron else None
    return m.span() if m else None


def escondido(valor: str, texto: str) -> str:
    while lugar := donde_esta(valor, texto):
        texto = texto[: lugar[0]] + "…" + texto[lugar[1] :]
    return texto


class Tapador:
    def __init__(self, negocio: Negocio) -> None:
        self.apagado = negocio.inventado
        self.patrones: list[re.Pattern[str]] = []
        self.importes: list[Decimal] = []
        for d in (d for r in negocio.reglas for d in r.datos if d.de):
            if isinstance(d.valor, Decimal):
                self.importes.append(d.valor)
            elif p := _patron(d.valor):
                self.patrones.append(p)
            # El nombre entero y también cada apellido suelto
            for nombre in (d.de or "", *(d.de or "").split()[1:]):
                if len(nombre) > 2 and (p := _patron(nombre)):
                    self.patrones.append(p)

    def _tramos(self, texto: str) -> list[Tramo]:
        if self.apagado:
            return []
        t = plano(texto)
        tramos = [(m.start(), m.end(), TAPA) for p in self.patrones for m in p.finditer(t)]
        tramos += [(m.start(), m.end(), TAPA) for p, vale in REGLAS for m in p.finditer(t) if vale(m)]
        if self.importes:
            tramos += [(i.inicio, i.fin, TAPA) for i in importes(texto) if any(i.puede_ser(v) for v in self.importes)]
        return _unidos(tramos)

    def texto(self, texto: str) -> str:
        """El texto sin los datos y sin caracteres que no se ven, que sirven para partir un número."""
        if self.apagado:
            return texto
        texto = INVISIBLES.sub("", texto)
        return _poner(texto, self._tramos(texto), 0, len(texto))

    def cita(self, cita: str, texto: str) -> str:
        """La cita como queda en el texto tapado. Si corta un teléfono por la mitad, se lleva la tapa entera."""
        if self.apagado:
            return cita
        texto = INVISIBLES.sub("", texto)
        partes = [re.escape(p) for p in INVISIBLES.sub("", cita).split()]
        m = re.search(r"\s+".join(partes), texto, re.IGNORECASE) if partes else None
        if m is None:
            return self.texto(cita)
        tramos = self._tramos(texto)
        tocan = [(i, j) for i, j, _ in tramos if i < m.end() and j > m.start()]
        inicio = min([m.start(), *(i for i, _ in tocan)])
        fin = max([m.end(), *(j for _, j in tocan)])
        return " ".join(_poner(texto, tramos, inicio, fin).split())

    def para_repetir(self, texto: str) -> str:
        """Lo que escribió el cliente, para guardarlo: con otros números y correos, que la prueba no cambia. Lo del
        archivo del negocio se deja, porque ya está escrito al lado."""
        if self.apagado:
            return texto

        def otro(m: re.Match[str]) -> str:
            return "cliente@correo.example" if "@" in m[0] else "900000000"

        for patron, vale in REGLAS:
            texto = patron.sub(lambda m, vale=vale: otro(m) if vale(m) else m[0], texto)  # type: ignore[misc]
        return texto


def _unidos(tramos: Sequence[Tramo]) -> list[Tramo]:
    salen: list[Tramo] = []
    for i, j, tapa in sorted(tramos):
        if salen and i < salen[-1][1]:
            salen[-1] = (salen[-1][0], max(j, salen[-1][1]), tapa)
        else:
            salen.append((i, j, tapa))
    return salen


def _poner(texto: str, tramos: Sequence[Tramo], inicio: int, fin: int) -> str:
    partes, aqui = [], inicio
    for i, j, tapa in tramos:
        if i >= inicio and j <= fin:
            partes += [texto[aqui:i], tapa]
            aqui = j
    return "".join(partes) + texto[aqui:fin]
