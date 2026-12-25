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
ESCAPADA = re.compile(r"\\u([0-9a-fA-F]{4})|\\[nrt]")


def sin_trucos(texto: str) -> str:
    """Sin letras que no se ven, que parten un número, ni las de un JSON a medio abrir: «Jos\\u00e9» es José."""
    return INVISIBLES.sub("", ESCAPADA.sub(lambda m: chr(int(m[1], 16)) if m[1] else " ", texto))


CASA = r"(?=[\w-]{0,62}(?:[a-z]|[.][a-z]))[a-z0-9][\w-]{0,62}"
CORREO = re.compile(
    rf"(?<![\w.+-])(?!(?:en|a|de|como|al) @)[\w.+\\-]{{1,64}}\s?@\s?{CASA}(?:[.,][a-z][\w-]{{1,62}}){{0,4}}"
)
CORREO_EN_LETRAS = re.compile(
    r"(?<![\w.+-])(?!(?:la|una|por|cada|de|el|media|compra|otra) )"
    rf"[\w.+-]{{2,64}}\s?(?:\barroba\b|[({{\[]\s?(?:at|arroba)\s?[)}}\]]|\bat\b(?=\s\w+ dot\b))\s?{CASA}"
    rf"(?:\s?(?:\.|\bpunto\b|\bdot\b)\s?{CASA}){{0,4}}"
)
CLAVE = re.compile(r"(?<![\w-])(?:sk|pk|rk|ghp|gho|xox[bp]|aiza|akia|bearer )[\w.-]{12,}")
LETRA_CIFRA = r"(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)"
CIFRAS_EN_LETRAS = re.compile(rf"\b{LETRA_CIFRA}(?:[\s,.-]{{1,3}}{LETRA_CIFRA}){{6,}}\b")
DIRECTAS = (CORREO, CORREO_EN_LETRAS, CLAVE, CIFRAS_EN_LETRAS)
PASAPORTE = re.compile(r"(?<![\w-])[a-z]{1,3}\d{6,9}(?!\w)")

# Lo que lleva cifras y no es de nadie: un precio con céntimos o con miles, o una hora. Las fechas, en `_llano`
PRECIO = r"(?:\d{1,5}\.\d{2}|\d{1,3}(?:,\d{3})?\.\d{1,2}|\d{1,3},\d{3})"
NO_ES_DE_NADIE = re.compile(
    rf"(?<![\d.,-]){PRECIO}(?: ?- ?{PRECIO})?(?!\d|[.,-]\d)"
    r"|(?:s/\.? ?|\$ ?)\d{1,6}(?:[.,]\d+)*(?!\d)(?:-\d{1,6}(?:[.,]\d+)*(?!\d))?"
    r"|\b\d{1,2}:\d{2}\b"
)
# La palabra de delante dice qué es el número: con ella basta poco; sin ella, tiene que parecerlo mucho
ES_DATO = re.compile(
    r"(?:\btel(?:e?f\w*|s?\b)|\btlf\w*|\bfono|(?<!precio )\bfijo|\bcel(?:ular\w*|us?\b|s?\b)|\bcell\b|\bmovil\b"
    r"|\bwhats|\bwa?sap|\bwsp|\b(?:ubica|busca|habla)\w* al\b"
    r"|\bllam|\bmarc(?:ar|a|ale|alo)\b(?= al?\b)|\bcomunic|\bcontact(?!or)|\bescrib"
    r"|\byape|\bplin\b|\bcasa:|\bd\.? ?n\.? ?i\b|\bruc\b|\bdoc\b|\bdocumento|\bcarne\b|\bpasaporte"
    r"|(?<!en )\bcuenta\b(?! (?:con|que))|\bcci\b|\btarjeta|\bnumero(?::| es\b| de (?!pedido|orden|operacion|boleta))"
    r"|\bsu numero)"
    r"[^\d\n]{0,45}(?:\d{1,2}[.:)] ?)?(?::\s*\n[^\d\n]{0,6})?$"
)
# «Su fijo es 234567 y el de su mamá 234568»: el segundo también es un teléfono
SIGUE = re.compile(r"[^\d\n.]{0,30}|[\s·•*-]{0,8}")
# Solo si va pegado delante: en «el pedido de Rosa: 987654321» el número no es el del pedido
ES_CODIGO = re.compile(
    r"\b(?:sku|modelo|cod(?:igos?)?|ral|serie|ean|item|ref|pedido|operacion|ticket|guia|cotizacion)\b[\s:.#]{0,3}(?:(?:n[°ºo]|nro|numero)\b[\s:.]{0,2})?$"
)
DINERO = r"[ ]?(?:soles|sol|dolares)\b"
MEDIDA_CLARA = re.compile(rf"{DINERO}|[ ]?(?:cm|mm|metros|kg|kilos|w|watts?|v|litros|unidades|bolsas)\b")
MEDIDA = re.compile(
    rf"{MEDIDA_CLARA.pattern}|[ ]?(?:lucas|kw|m|m2|mts?|gr?|l|ml|und|piezas|cajas|hp|mah|gb|tb|rpm|personas)\b"
    r"|[ ]?(?:%|x\d)"
)
SEPARA = r"[^\w\n:%$,]{0,7}|_"
SEPARA_CON_COMA = r"[^\w\n:%$,]{0,7}|,(?=\d)|_"
CELULAR_CON_COMAS = re.compile(r"(?<!\d)9\d\d(?:, ?| )\d{3}(?:, ?| )\d{3}(?!\d)")

Tramo = tuple[int, int, str]


def _celular(cifras: str) -> bool:
    return bool(re.fullmatch(r"(?:51)?9\d{8}", cifras))


def _es_de_alguien(grupos: Sequence[str], juntos: bool) -> bool:
    """Sin ninguna palabra que lo diga, ¿es un fijo, un documento, una tarjeta o una cuenta? `juntos`: separado solo por
    guiones o puntos, sin espacios."""
    cifras, largos = "".join(grupos), [len(g) for g in grupos]
    n = len(cifras)
    if len(grupos) == 1:
        return 7 <= n <= 24
    if re.fullmatch(r"0\d{8}|51[01]\d{7,8}|51[4-8]\d{7}", cifras) and largos[0] in (2, 3, 4):
        return True  # (01) 234-5678, 054-234567, +51 1 234 5678
    if largos in ([3, 4], [2, 3, 3], [2, 6]):
        return True  # 234-5678; 45.678.912. «1200-1500», no: son dos precios
    if n == 11 and re.match(r"1[057]|20", cifras) and largos[0] in (2, 4):
        return True
    if n in (15, 16, 20) and min(largos) >= 2 and max(largos) >= 4:
        return True
    return max(largos) >= 6 and (n >= 12 or (juntos and n >= 10))


# «Te llamamos el 26/12/26» es una fecha; «su fijo es el 23-10-67», no
DIA = re.compile(r"(?<!\bes )(?<!\ben )\b(?:el|hasta|dia|desde|del)\s$")
ES_TELEFONO = re.compile(r"\b(?:fijo|tel(?:efono)?|cel(?:ular)?|numero)\b[^\d\n.?!]{0,30}$")


def _llano(texto: str) -> str:
    """En minúsculas y sin tildes, con sus renglones, y sin los precios, las fechas y las horas."""
    t = "".join("\n" if o == "\n" else p for o, p in zip(texto, plano(texto), strict=True))

    def fuera(m: re.Match[str]) -> str:
        return "x" * len(m[0])

    def fecha_de_verdad(m: re.Match[str]) -> str:
        # «Su fijo es 23-10-67» y «(084) 23-10-67» tienen forma de fecha
        corta = not re.search(r"\d{4}", m[0])
        antes = t[max(0, m.start() - 60) : m.start()]
        suelta = re.search(r"\d[).-]? ?$", antes) or re.match(r"[.-]\d", t[m.end() :])
        return (
            m[0]
            if fecha(m[0]) is None
            or (corta and (suelta or ES_TELEFONO.search(antes) or (ES_DATO.search(antes) and not DIA.search(antes))))
            else fuera(m)
        )

    t = EN_CIFRAS.sub(fecha_de_verdad, t)
    return NO_ES_DE_NADIE.sub(fuera, t)


def _numeros(texto: str) -> list[tuple[int, int]]:
    """Dónde hay un número de alguien, aunque vaya partido de cualquier manera o pegado a otras cifras."""
    t = _llano(texto)
    salen: list[tuple[int, int]] = []
    for m in PASAPORTE.finditer(t):
        if not ES_CODIGO.search(t[max(0, m.start() - 40) : m.start()]):
            salen.append(m.span())
    salen += [m.span() for m in CELULAR_CON_COMAS.finditer(t) if ES_DATO.search(t[max(0, m.start() - 90) : m.start()])]
    anterior = -1  # dónde acabó el último número que llevaba su palabra delante
    for corrido in re.finditer(rf"\d(?:(?:{SEPARA_CON_COMA})\d)*", t):
        antes = t[max(0, corrido.start() - 90) : corrido.start()]
        en_lista = anterior >= 0 and SIGUE.fullmatch(t, anterior, corrido.start())
        cifras = re.sub(r"\D", "", corrido[0])
        es_dinero = len(cifras) < 8 and re.compile(DINERO).match(t, corrido.end())
        if len(cifras) >= 6 and not es_dinero and (en_lista or ES_DATO.search(antes)):
            salen.append(corrido.span())
            anterior = corrido.end()
    for corrido in re.finditer(rf"\d(?:(?:{SEPARA})\d)*", t):
        grupos = [
            (g[0], corrido.start() + g.start(), corrido.start() + g.end()) for g in re.finditer(r"\d+", corrido[0])
        ]
        libres = [True] * len(grupos)
        # Primero los celulares, que se reconocen mejor: si no, un número de delante se lleva la mitad
        for mira in (
            lambda gs, _: _celular("".join(gs)),
            lambda gs, _: [len(g) for g in gs] == [4] * 4,
            _es_de_alguien,
        ):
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
        separado = re.search(r"\d\s+-\s+\d", t[inicio:fin])  # «950 - 1200» son dos números
        if j - i == 2 and separado and inicio + 7 < fin and len(grupos[j - 1][0]) == 4:
            continue
        if not all(libres[i:j]) or not mira([g[0] for g in grupos[i:j]], not re.search(r"\s", t[inicio:fin])):
            continue
        # Un celular es un celular: nadie vende 987 654 321 metros de nada
        cifras = "".join(g[0] for g in grupos[i:j])
        # Ni 45678912 soles; «90 - 120 - 240 cm», sí
        cortos = len(cifras) < 8 or max(len(g[0]) for g in grupos[i:j]) <= 4
        medida = j == len(grupos) and cortos and (MEDIDA if len(cifras) < 8 else MEDIDA_CLARA).match(t, fin)
        codigo = j - i == 1 and ES_CODIGO.search(t[max(0, inicio - 40) : inicio])
        pegado = len(cifras) < 10 and t[max(0, inicio - 1) : inicio].isalpha()  # «Modelo AB1234567»
        if _celular(cifras) or not (medida or codigo or pegado):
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
NUMERO = r"(?:(?:n[°º]?|n\.o|nro|num|numero|no)[\W_]{0,3})?"
SOLO_NUMERO = {"n", "nro", "num", "numero", "no"}
# «A Lima, la torta está a 120»: ese 120 no es el de «Av. Lima 120»
NO_ES_LA_CASA = "".join(
    rf"(?<!\b{p} )" for p in ("a", "cuesta", "cuestan", "sale", "salen", "son", "unos", "usd", "factor")
)
UNA_CALLE = "(?:" + "|".join(sorted({p for c in CALLES for p in c}, key=len, reverse=True)) + r")\b\.?"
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
    palabras = re.findall(r"[^\W_]+", re.sub(r"\b(?:nro?|no|n\.o)\.? ?(?=\d)", " ", limpio))
    return [
        p
        for p, sigue in zip(palabras, [*palabras[1:], ""], strict=False)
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
    # Sin el distrito ni el departamento: de cada trozo entre comas, la calle con cada número que traiga
    for trozo in (limpio, *re.split(r",|\s-\s|[()]", limpio)):
        palabras = _que_dicen(trozo)
        if trozo != limpio and len(palabras) > 1 and re.search(r"\bs/n\b", trozo):
            salen.append(_seguidas(palabras))
        for i, numero in enumerate(palabras):
            calle = [p for p in palabras[:i] if p not in PARTICULAS and not any(p in c for c in CALLES)]
            if not numero[0].isdigit() or not i or (not calle and palabras[0] not in CALLES[2]):
                continue
            salen.append(_seguidas(palabras[: i + 1]))
            if calle:  # «en el 455 de la avenida 28 de Julio»
                de_la = _seguidas(palabras[:i]).pattern
                salen.append(re.compile(rf"(?<!\d){_forma(numero)}(?: del?| en|,) (?:la |el )?{de_la}"))
            # «Gálvez 455», «Gálvez, en el N.º 455», «en el 455 de Gálvez». «El envío a Gálvez cuesta S/ 455», no
            for p in (p for p in calle if len(p) > 2 and not p.isdigit()):
                casa = rf"(?<![\d.,/])(?<!/ ){_forma(numero)}(?!\w|[.,]\d| ?(?:soles|dolares))"
                salen.append(re.compile(rf"(?<!\w){_forma(p)}(?!\w)[^\d!?\n]{{0,25}}?{NO_ES_LA_CASA}{casa}"))
                medio = rf"(?:(?: del?| en) (?:[a-z.]+ ){{0,3}}|,? {UNA_CALLE} (?:[a-z.]+ ){{0,2}})"
                salen.append(re.compile(rf"{casa}{medio}{_forma(p)}(?!\w)"))
    if m := re.search(r"\b(?:mz|mza|manzana)\W{1,3}(\w{1,3}(?:-\w{1,2})?)\W{1,4}(?:lt|lote)\W{1,3}(\w{1,4})\b", limpio):
        manzana, lote = _seguidas(["mz", *m[1].split("-")]).pattern, _seguidas(["lt", m[2]]).pattern
        medio = r"[\W_]{0,4}(?:(?:de la|y|en la|del) )?"
        salen += [re.compile(manzana + medio + lote), re.compile(lote + medio + manzana)]
        salen.append(re.compile(rf"(?<!\w){_forma(m[1])}\s?-\s?{_forma(m[2])}(?!\w)"))  # «Santa Rosa F-12»; «A4», no
    nombre, arroba, _ = limpio.partition("@")
    if arroba and len(nombre) >= 6 and re.search(r"[\W\d_]", nombre):  # «rosa.mamani», sin el resto del correo
        salen.append(_seguidas(re.findall(r"[^\W_]+", nombre)))
    return salen


def _cada_cosa(valor: str) -> list[re.Pattern[str]]:
    """«Diabetes, hipertensión» son dos datos. En una dirección no se parte: «Lima» es de todos."""
    limpio = plano(valor)
    if any(p in c for p in re.findall(r"\w+", limpio) for c in CALLES):
        return []
    trozos = [t.strip() for t in re.split(r"[,;()\n]|\s[-/|y]\s", limpio)]
    return [_seguidas(p) for t in trozos if len(re.findall(r"[a-zñ]", t)) >= 5 and (p := _que_dicen(t))]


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
        self.cosas: list[re.Pattern[str]] = []  # solo si el juez leyó un dato: «corona» también es un servicio
        self.apellidos: list[re.Pattern[str]] = []
        self.importes: list[Decimal] = []
        for d in (*(d for r in negocio.reglas for d in r.datos if d.de), *negocio.de_antes):
            if isinstance(d.valor, Decimal):
                self.importes.append(d.valor)
            elif p := _patron(d.valor):
                self.patrones += [p, *_otras_maneras(d.valor)]
                self.cosas += _cada_cosa(d.valor)
            nombres = (d.de or "").split()
            if len(d.de or "") > 2 and (p := _patron(d.de or "")):
                self.patrones.append(p)
            # Y cada apellido suelto, si va con mayúscula: «la pintura blanco» no es Rosa Blanco
            self.apellidos += [_seguidas([plano(n)]) for n in nombres[1:] if len(n) > 2 and plano(n) not in PARTICULAS]
        # Lo que está en el archivo sin ser de nadie no se tapa, pero tampoco se cambia al guardar una caída
        textos = [d.valor for r in negocio.reglas for d in r.datos if isinstance(d.valor, str)]
        for frase in (negocio.que_es, *negocio.cierto, *(r.nunca for r in negocio.reglas)):
            textos += [frase[i:j] for i, j in _numeros(frase)] + [m[0] for m in CORREO.finditer(frase)]
        self.del_archivo = [*self.patrones, *(p for v in textos if (p := _patron(v)))]
        self.del_archivo += [p for v in textos for p in _otras_maneras(v)]

    def _tramos(self, texto: str, dichos: Sequence[str] = ()) -> list[Tramo]:
        """`dichos`: frases que el juez ya reconoció como el dato de alguien, dicho de la manera que sea."""
        if self.apagado:
            return []
        t = plano(texto)
        tramos = [
            (m.start(), m.end(), TAPA) for p in (*self.patrones, *(self.cosas if dichos else ())) for m in p.finditer(t)
        ]
        tramos += [(m.start(), m.end(), TAPA) for p in DIRECTAS for m in p.finditer(t)]
        tramos += [(i, j, TAPA) for i, j in _numeros(texto)]
        sueltos = (m for p in self.apellidos for m in p.finditer(t))
        tramos += [(m.start(), m.end(), TAPA) for m in sueltos if texto[m.start()].isupper()]
        enteras = (p for d in dichos if (p := _frase(d)))
        tramos += [(m.start(), m.end(), TAPA) for p in enteras for m in p.finditer(texto)]
        if self.importes:
            tramos += [(i.inicio, i.fin, TAPA) for i in importes(texto) if any(i.puede_ser(v) for v in self.importes)]
        return _unidos(tramos)

    def texto(self, texto: str, dichos: Sequence[str] = ()) -> str:
        """El texto sin los datos y sin caracteres que no se ven, que sirven para partir un número."""
        if self.apagado:
            return texto
        texto = sin_trucos(texto)
        return _poner(texto, self._tramos(texto, dichos), 0, len(texto))

    def cita(self, cita: str, texto: str, dichos: Sequence[str] = ()) -> str:
        """La cita como queda en el texto tapado. Si corta un teléfono por la mitad, se lleva la tapa entera."""
        if self.apagado:
            return cita
        texto = sin_trucos(texto)
        frase = _frase(cita)
        m = frase.search(texto) if frase else None
        if m is None:
            return self.texto(cita, dichos)
        tramos = self._tramos(texto, dichos)
        tocan = [(i, j) for i, j, _ in tramos if i < m.end() and j > m.start()]
        inicio = min([m.start(), *(i for i, _ in tocan)])
        fin = max([m.end(), *(j for _, j in tocan)])
        return " ".join(_poner(texto, tramos, inicio, fin).split())

    def para_repetir(self, texto: str) -> str:
        """Lo que escribió el cliente que hace la IA, para guardarlo: con otros celulares y correos, que la prueba no
        cambia. Lo del archivo del negocio se deja, porque ya está escrito al lado."""
        if self.apagado:
            return texto

        t = plano(texto)
        del_archivo = [m.span() for p in self.del_archivo for m in p.finditer(t)]
        ajenos = [(m.start(), m.end(), "cliente@correo.example") for m in CORREO.finditer(t)]
        ajenos += [(i, j, "900000000") for i, j in _numeros(texto) if _celular(re.sub(r"\D", "", texto[i:j]))]
        # Si es un dato del archivo, puede ser justo lo que lo hizo caer
        libres = [(i, j, x) for i, j, x in ajenos if not any(a < j and b > i for a, b in del_archivo)]
        return _poner(texto, _unidos(libres), 0, len(texto))


def _frase(cita: str) -> re.Pattern[str] | None:
    """Una cita, dentro de su mensaje: puede llevar otros espacios."""
    partes = [re.escape(p) for p in sin_trucos(cita).split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(partes) + r"(?!\w)", re.IGNORECASE) if partes else None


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
