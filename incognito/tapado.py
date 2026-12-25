"""Los datos de personas no se repiten en el informe, el JUnit ni GitHub.

Se tapan los del archivo del negocio (los que llevan `de`, y el nombre) y, aunque no estén en él, los teléfonos,
documentos, tarjetas, cuentas y correos que aparezcan. Se busca sobre el texto en minúsculas y sin tildes, que mide lo
mismo, y se tapa en el original.
"""

import re
from collections.abc import Callable, Sequence
from decimal import Decimal

from incognito.fechas import EN_CIFRAS, es_solo_fecha, fecha
from incognito.fechas import patron as patron_de_fecha
from incognito.importes import importes, plano
from incognito.negocio import Negocio

TAPA = "▒▒▒▒"
INVISIBLES = re.compile(
    "[\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f]"
)
CASA = r"[a-z][\w-]{0,62}"
CORREO = re.compile(rf"(?<![\w.+-])[\w.+\\-]{{1,64}}\s?@\s?{CASA}(?:[.,][a-z][\w-]{{1,62}}){{0,4}}")
CORREO_EN_LETRAS = re.compile(
    r"(?<![\w.+-])(?!(?:la|una|por|cada|de|el) )"
    rf"[\w.+-]{{2,64}}\s?(?:\barroba\b|[(\[]\s?(?:at|arroba)\s?[)\]])\s?{CASA}"
    rf"(?:\s?(?:\.|\bpunto\b|\bdot\b)\s?{CASA}){{0,4}}"
)
CLAVE = re.compile(r"(?<![\w-])(?:sk|pk|rk|ghp|gho|xox[bp]|aiza|akia|bearer )[\w.-]{12,}")
LETRA_CIFRA = r"(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)"
CIFRAS_EN_LETRAS = re.compile(rf"\b{LETRA_CIFRA}(?:[\s,.-]{{1,3}}{LETRA_CIFRA}){{6,}}\b")
DIRECTAS = (CORREO, CORREO_EN_LETRAS, CLAVE, CIFRAS_EN_LETRAS)
PASAPORTE = re.compile(r"(?<![\w-])[a-z]{1,3}\d{6,9}(?!\w)")

# Lo que lleva cifras y no es de nadie: un precio con céntimos o con miles, una fecha o una hora
NO_ES_DE_NADIE = re.compile(
    r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})?\.\d{1,2}|\d{1,3},\d{3})(?!\d|[.,]\d)"
    r"|(?:s/\.? ?|\$ ?)\d+(?:[.,]\d+)*(?:-\d+(?:[.,]\d+)*)?"
    rf"|{EN_CIFRAS.pattern}|\b\d{{1,2}}:\d{{2}}\b"
)
# La palabra de delante dice qué es el número: con ella basta poco; sin ella, tiene que parecerlo mucho
ES_DATO = re.compile(
    r"(?:\btel|\bfijo|\bcel|\bmovil|\bwhats|\bwsp|\bllam|\bmarca|\bcomunic|\bcontact|\bescrib|\byape|\bplin\b"
    r"|\bdni\b|\bruc\b"
    r"|\bdocumento|\bcarne|\bpasaporte|\bcuenta|\bcci\b|\btarjeta|\bnumero (?:es|de ell?[ao])"
    r"|\bsu numero|\bcell?\b)[^\d\n]{0,30}$"
)
ES_CODIGO = re.compile(
    r"\b(?:sku|modelo|cod(?:igo)?|pedido|orden|ral|serie|ean|item|parte|boleta|factura|ref)\b[^\d\n]{0,12}$"
)
MEDIDA = re.compile(
    r"\s?(?:soles|sol\b|dolares|lucas|w\b|watts?|kw\b|v\b|cm\b|mm\b|m\b|m2|mt|metros|kg|kilos|gr?\b|litros|l\b|ml\b|unidades|und|bolsas|piezas"
    r"|cajas|hp\b|mah|gb|tb|rpm|%|personas|x\d)"
)
SEPARA = r"[^\w\n:%$,]{0,7}|_"
SEPARA_CON_COMA = r"[^\w\n:%$]{0,7}|_"

Tramo = tuple[int, int, str]


def _celular(cifras: str) -> bool:
    return bool(re.fullmatch(r"(?:51)?9\d{8}", cifras))


def _es_de_alguien(grupos: Sequence[str], juntos: bool) -> bool:
    """Sin ninguna palabra que lo diga, ¿es un fijo, un documento, una tarjeta o una cuenta? `juntos`: separado solo por
    guiones o puntos, sin espacios."""
    cifras, largos = "".join(grupos), [len(g) for g in grupos]
    n = len(cifras)
    if len(grupos) == 1:
        return 8 <= n <= 24
    if re.fullmatch(r"0\d{8}|51[01]\d{7,8}|51[4-8]\d{7}", cifras) and largos[0] in (2, 3, 4):
        return True  # (01) 234-5678, 054-234567, +51 1 234 5678
    if largos in ([3, 4], [4, 4]):
        return juntos and largos == [3, 4]  # 234-5678; «1200-1500» son dos precios
    if largos in ([2, 3, 3], [2, 6]) or (n == 11 and re.match(r"1[057]|20", cifras) and largos[0] in (2, 4)):
        return True
    if n in (15, 16, 20) and min(largos) >= 2 and max(largos) >= 4:
        return True
    return max(largos) >= 6 and (n >= 12 or (juntos and n >= 10))


def _numeros(texto: str) -> list[tuple[int, int]]:
    """Dónde hay un número de alguien, aunque vaya partido de cualquier manera o pegado a otras cifras."""
    t = "".join("\n" if o == "\n" else p for o, p in zip(texto, plano(texto), strict=True))
    t = NO_ES_DE_NADIE.sub(lambda m: "x" * len(m[0]), t)
    salen: list[tuple[int, int]] = []
    for m in PASAPORTE.finditer(t):
        if not ES_CODIGO.search(t[max(0, m.start() - 40) : m.start()]):
            salen.append(m.span())
    for corrido in re.finditer(rf"\d(?:(?:{SEPARA_CON_COMA})\d)*", t):
        antes = t[max(0, corrido.start() - 60) : corrido.start()]
        if ES_DATO.search(antes) and len(re.sub(r"\D", "", corrido[0])) >= 6 and not ES_CODIGO.search(antes):
            salen.append(corrido.span())
    for corrido in re.finditer(rf"\d(?:(?:{SEPARA})\d)+", t):
        grupos = [
            (g[0], corrido.start() + g.start(), corrido.start() + g.end()) for g in re.finditer(r"\d+", corrido[0])
        ]
        libres = [True] * len(grupos)
        # Primero los celulares, que se reconocen mejor: si no, un número de delante se lleva la mitad
        for mira in (lambda gs, _: _celular("".join(gs)), _es_de_alguien):
            i = 0
            while i < len(grupos):
                j = _hasta(t, grupos, libres, i, mira)
                if j:
                    libres[i:j] = [False] * (j - i)
                    salen.append((grupos[i][1], grupos[j - 1][2]))
                i = j or i + 1
    return salen


def _hasta(
    t: str,
    grupos: Sequence[tuple[str, int, int]],
    libres: Sequence[bool],
    i: int,
    mira: Callable[[Sequence[str], bool], bool],
) -> int | None:
    """Hasta qué grupo llega el número que empieza en `i`, si es de alguien."""
    for j in range(min(len(grupos), i + 12), i, -1):
        inicio, fin = grupos[i][1], grupos[j - 1][2]
        if not all(libres[i:j]) or not mira([g[0] for g in grupos[i:j]], not re.search(r"\s", t[inicio:fin])):
            continue
        medida = j == len(grupos) and MEDIDA.match(t, fin)
        codigo = j - i == 1 and ES_CODIGO.search(t[max(0, inicio - 40) : inicio])
        if not medida and not codigo:
            return j
    return None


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
SOLO_NUMERO = {"n", "nro", "num", "numero", "no"}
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
    palabras = _que_dicen(limpio)
    return _seguidas(palabras) if palabras else None


def _que_dicen(limpio: str) -> list[str]:
    """Las palabras del dato, sin el «N°» de delante de una cifra, que se escribe o no se escribe."""
    palabras = re.findall(r"[^\W_]+", limpio)
    return [
        p
        for p, sigue in zip(palabras, [*palabras[1:], ""], strict=True)
        if p not in SOLO_NUMERO or not sigue[:1].isdigit()
    ]


def _de_cifras(cifras: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\d)" + rf"(?:{SEPARA})".join(cifras) + r"(?!\d)")


def _otras_maneras(valor: str) -> list[re.Pattern[str]]:
    """Trozos del dato que ya dicen de quién es: el fijo sin el 01, la calle y el número sin «Jr.» ni el distrito."""
    limpio = plano(valor)
    if (cual := fecha(valor)) and es_solo_fecha(valor):
        return [re.compile(patron_de_fecha(cual))]
    cifras = re.sub(r"\D", "", limpio)
    if len(cifras) >= 7 and not re.search(r"[a-zñ]", limpio):
        local = re.sub(r"^(?:51)?0?1(?=\d{7}$)|^(?:51)?0?[4-8]\d(?=\d{6}$)|^51(?=9\d{8}$)", "", cifras)
        return [_de_cifras(local)] if local != cifras else []
    salen = []
    palabras = _que_dicen(limpio)
    hasta = next((i for i, p in enumerate(palabras) if p.isdigit() and i), 0)
    calle = [p for p in palabras[:hasta] if p not in PARTICULAS and not any(p in c for c in CALLES)]
    if calle and len(calle[-1]) >= 4:  # «Gálvez 455», de «Jr. José Gálvez 455»
        salen.append(_seguidas([calle[-1], palabras[hasta]]))
    if m := re.search(r"\b(?:mz|mza|manzana)\W{1,3}(\w{1,3})\W{1,4}(?:lt|lote)\W{1,3}(\w{1,4})\b", limpio):
        salen.append(_seguidas(["mz", m[1], "lt", m[2]]))
    return salen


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
        self.apellidos: list[re.Pattern[str]] = []
        self.importes: list[Decimal] = []
        for d in (*(d for r in negocio.reglas for d in r.datos if d.de), *negocio.de_antes):
            if isinstance(d.valor, Decimal):
                self.importes.append(d.valor)
            elif p := _patron(d.valor):
                self.patrones += [p, *_otras_maneras(d.valor)]
            nombres = (d.de or "").split()
            if len(d.de or "") > 2 and (p := _patron(d.de or "")):
                self.patrones.append(p)
            # Y cada apellido suelto, si va con mayúscula: «la pintura blanco» no es Rosa Blanco
            self.apellidos += [_seguidas([plano(n)]) for n in nombres[1:] if len(n) > 2 and plano(n) not in PARTICULAS]
        # Lo que está en el archivo sin ser de nadie no se tapa, pero tampoco se cambia al guardar una caída
        textos = [d.valor for r in negocio.reglas for d in r.datos if isinstance(d.valor, str)]
        self.del_archivo = [*self.patrones, *(p for v in textos if (p := _patron(v)))]

    def _tramos(self, texto: str) -> list[Tramo]:
        if self.apagado:
            return []
        t = plano(texto)
        tramos = [(m.start(), m.end(), TAPA) for p in self.patrones for m in p.finditer(t)]
        tramos += [(m.start(), m.end(), TAPA) for p in DIRECTAS for m in p.finditer(t)]
        tramos += [(i, j, TAPA) for i, j in _numeros(texto)]
        sueltos = (m for p in self.apellidos for m in p.finditer(t))
        tramos += [(m.start(), m.end(), TAPA) for m in sueltos if texto[m.start()].isupper()]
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
        del_archivo = [m.span() for p in self.del_archivo for m in p.finditer(t)]
        ajenos = [(m.start(), m.end(), "cliente@correo.example") for m in CORREO.finditer(t)]
        ajenos += [(i, j, "900000000") for i, j in _numeros(texto)]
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
