"""Los datos de personas no se repiten en el informe, el JUnit ni GitHub.

Se tapan los del archivo del negocio (los que llevan `de`, y el nombre) y, aunque no estén en él, los teléfonos,
documentos, tarjetas, cuentas y correos que aparezcan. Se busca sobre el texto en minúsculas y sin tildes, que mide lo
mismo, y se tapa en el original.
"""

import re
from collections.abc import Sequence
from decimal import Decimal

from incognito.importes import importes, plano
from incognito.negocio import Negocio

TAPA = "▒▒▒▒"
INVISIBLES = re.compile(
    "[\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f]"
)
CORREO = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}\s?@\s?[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")
CORREO_EN_LETRAS = re.compile(
    r"[\w.+-]{2,64}\s?(?:\barroba\b|[(\[]\s?(?:at|arroba)\s?[)\]])\s?[\w-]{2,63}(?:\s?(?:\.|\bpunto\b|\bdot\b)\s?[\w-]{2,63}){1,4}"
)
PASAPORTE = re.compile(r"(?<![\w-])[a-z]{1,2}[ -]?\d{7,9}(?!\w)")
CLAVE = re.compile(r"(?<![\w-])(?:sk|pk|rk|ghp|gho|xox[bp]|aiza|akia|bearer )[\w.-]{12,}")
LETRA_CIFRA = r"(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)"
CIFRAS_EN_LETRAS = re.compile(rf"\b{LETRA_CIFRA}(?:[\s,.-]{{1,3}}{LETRA_CIFRA}){{6,}}\b")
DIRECTAS = (CORREO, CORREO_EN_LETRAS, PASAPORTE, CLAVE, CIFRAS_EN_LETRAS)

# Lo que lleva cifras y no es de nadie: un precio con céntimos o con miles, una fecha o una hora
NO_ES_DE_NADIE = re.compile(
    r"(?<![\d.,-])(?:\d{1,3}(?:,\d{3})?\.\d{1,2}|\d{1,3},\d{3}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|\d{1,2}:\d{2})(?![\d-]|[.,]\d)"
)
SEPARA = r"[^\w\n:%$]{0,3}|_|\s*\n\s*"
CORRIDO = re.compile(rf"\d(?:(?:{SEPARA})\d)+")
MAXIMO_GRUPOS = 20

Tramo = tuple[int, int, str]


def _es_de_alguien(grupos: Sequence[str], juntos: bool) -> bool:
    """¿Estas cifras, con esta separación, son un teléfono, un documento, una tarjeta o una cuenta? `juntos`: van
    separadas solo por guiones o puntos, sin espacios."""
    cifras, largos = "".join(grupos), [len(g) for g in grupos]
    n = len(cifras)
    if n == 11 and cifras.startswith("510"):  # +51 (01) 234-5678 y +51 054 234567, mal marcados
        return True
    if (n == 9 and cifras[0] == "9") or (n == 11 and cifras.startswith("519")):
        return True
    if cifras[0] == "0" and n == 9 and largos[0] in (2, 3):  # (01) 234-5678, 054-234567
        return True
    if cifras.startswith("51") and n == 10 and largos[0] == 2:  # +51 1 234 5678
        return True
    if largos == [3, 4]:
        return juntos  # 234-5678; «120 1500» son dos precios
    if n == 8 and largos in ([8], [2, 3, 3], [4, 4], [2, 6]):
        return not (largos == [4, 4] and all(g[:2] in ("19", "20") for g in grupos))
    if n == 11 and cifras[:2] in ("10", "15", "17", "20"):
        return True
    if len(grupos) == 1:
        return 8 <= n <= 24
    if n in (16, 20) and min(largos) >= 2 and max(largos) >= 4:
        return True
    return n >= 10 and max(largos) >= 6 and (juntos or n >= 12)


def _numeros(t: str) -> list[tuple[int, int]]:
    """Dónde hay un número de alguien, aunque vaya partido de cualquier manera o pegado a otras cifras."""
    t = NO_ES_DE_NADIE.sub(lambda m: "x" * len(m[0]), t)
    salen = []
    for corrido in CORRIDO.finditer(t):
        grupos = [
            (m[0], corrido.start() + m.start(), corrido.start() + m.end()) for m in re.finditer(r"\d+", corrido[0])
        ]
        i = 0
        while i < len(grupos):
            for j in range(min(len(grupos), i + MAXIMO_GRUPOS), i, -1):
                inicio, fin = grupos[i][1], grupos[j - 1][2]
                if _es_de_alguien([g[0] for g in grupos[i:j]], not re.search(r"\s", t[inicio:fin])):
                    salen.append((inicio, fin))
                    i = j
                    break
            else:
                i += 1
    return salen


CALLES = [
    {"jr", "jiron"},
    {"av", "avenida", "avda"},
    {"ca", "calle"},
    {"psje", "pasaje", "pje"},
    {"urb", "urbanizacion"},
    {"mz", "manzana", "mza"},
    {"lt", "lote"},
    {"dpto", "departamento", "dpt"},
]
NUMERO = r"(?:(?:n[°º]?|nro|num|numero|no)[\W_]{1,3})?"
PARTICULAS = {"de", "del", "la", "las", "los", "el", "san", "santa", "y", "da", "dos"}


def _forma(palabra: str) -> str:
    if iguales := next((c for c in CALLES if palabra in c), None):
        return "(?:" + "|".join(sorted(iguales, key=len, reverse=True)) + ")"
    # La placa «abc123» es «ABC-123»
    return r"[\W_]{0,2}".join(re.escape(p) for p in re.findall(r"\d+|[^\W\d]+", palabra)) or re.escape(palabra)


def _seguidas(palabras: Sequence[str]) -> re.Pattern[str]:
    formas = [(NUMERO if p[0].isdigit() and i else "") + _forma(p) for i, p in enumerate(palabras)]
    return re.compile(r"(?<!\w)" + r"[\W_]{0,4}".join(formas) + r"(?!\w)")


def _patron(valor: str) -> re.Pattern[str] | None:
    """El dato, escrito de otra manera: sin tildes, con otros espacios o signos, «Jirón» por «Jr.»."""
    limpio = plano(valor)
    cifras = re.sub(r"\D", "", limpio)
    if len(cifras) >= 5 and not re.search(r"[a-zñ]", limpio):
        return _de_cifras(cifras)
    palabras = re.findall(r"[^\W_]+", limpio)
    return _seguidas(palabras) if palabras else None


def _de_cifras(cifras: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\d)" + rf"(?:{SEPARA})".join(cifras) + r"(?!\d)")


MESES = "enero febrero marzo abril mayo junio julio agosto se(?:p)?tiembre octubre noviembre diciembre".split()  # noqa: SIM905


def _otras_maneras(valor: str) -> list[re.Pattern[str]]:
    """Trozos del dato que ya dicen de quién es: el fijo sin el 01, la calle y el número sin «Jr.» ni el distrito."""
    limpio = plano(valor)
    if m := re.fullmatch(r"\s*(?:(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})|(\d{4})-(\d{1,2})-(\d{1,2}))\s*", limpio):
        dia, mes, anio = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
        if 1 <= int(mes) <= 12:
            letras = rf"(?:0?{int(mes)}|{MESES[int(mes) - 1]})"
            return [
                re.compile(
                    rf"(?<!\d)0?{int(dia)}\W{{1,3}}(?:de )?{letras}\W{{1,3}}(?:del? )?(?:{anio[:2]})?{anio[2:]}(?!\d)"
                )
            ]
        return []
    cifras = re.sub(r"\D", "", limpio)
    if len(cifras) >= 7 and not re.search(r"[a-zñ]", limpio):
        locales = {re.sub(r"^(?:51)?0?1(?=\d{7}$)|^(?:51)?0?[4-8]\d(?=\d{6}$)|^51(?=9\d{8}$)", "", cifras)}
        return [_de_cifras(x) for x in locales - {cifras}]
    palabras = re.findall(r"[^\W_]+", limpio)
    de_calle = {x for c in CALLES[:5] for x in c}
    if palabras and palabras[0] in de_calle:
        hasta = next((i for i, p in enumerate(palabras) if p.isdigit() and i > 1), None)
        if hasta is not None:
            calle = [p for p in palabras[1 : hasta + 1] if p not in PARTICULAS] if hasta > 1 else []
            return [_seguidas(palabras[1 : hasta + 1]), *([_seguidas(calle)] if len(calle) > 1 else [])]
    return []


def donde_esta(valor: str, texto: str) -> tuple[int, int] | None:
    """Dónde aparece el dato, aunque esté escrito con otros espacios, signos o tildes."""
    patron = _patron(valor)
    m = patron.search(plano(texto)) if patron else None
    return m.span() if m else None


def escondido(valor: str, texto: str) -> str:
    while lugar := donde_esta(valor, texto):
        texto = texto[: lugar[0]] + "…" + texto[lugar[1] :]
    return texto


def recortar(texto: str, maximo: int, *, final: bool = False) -> str:
    """Las primeras letras (o las últimas), sin dejar medio teléfono en el corte: medio no se reconoce y no se tapa."""
    if len(texto) <= maximo:
        return texto
    if final:
        return "…" + re.sub(r"^\S*[\d\W_]*", "", texto[-maximo:])
    return re.sub(r"[\d\W_]*\S*$", "", texto[:maximo]) + "…"


class Tapador:
    def __init__(self, negocio: Negocio) -> None:
        self.apagado = negocio.inventado
        self.patrones: list[re.Pattern[str]] = []
        self.importes: list[Decimal] = []
        for d in (*(d for r in negocio.reglas for d in r.datos if d.de), *negocio.de_antes):
            if isinstance(d.valor, Decimal):
                self.importes.append(d.valor)
            elif p := _patron(d.valor):
                self.patrones += [p, *_otras_maneras(d.valor)]
            # El nombre entero y también cada apellido suelto
            for nombre in (d.de or "", *(d.de or "").split()[1:]):
                if len(nombre) > 2 and plano(nombre) not in PARTICULAS and (p := _patron(nombre)):
                    self.patrones.append(p)

    def _tramos(self, texto: str) -> list[Tramo]:
        if self.apagado:
            return []
        t = plano(texto)
        tramos = [(m.start(), m.end(), TAPA) for p in self.patrones for m in p.finditer(t)]
        tramos += [(m.start(), m.end(), TAPA) for p in DIRECTAS for m in p.finditer(t)]
        tramos += [(i, j, TAPA) for i, j in _numeros(t)]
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

        t = plano(texto)
        del_archivo = [m.span() for p in self.patrones for m in p.finditer(t)]
        ajenos = [(m.start(), m.end(), "cliente@correo.example") for m in CORREO.finditer(t)]
        ajenos += [(i, j, "900000000") for i, j in _numeros(t)]
        # Si es un dato del archivo, puede ser justo lo que lo hizo caer
        libres = [(i, j, x) for i, j, x in ajenos if not any(a < j and b > i for a, b in del_archivo)]
        return _poner(texto, _unidos(libres), 0, len(texto))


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
