"""Saca los importes y porcentajes de un texto, escritos como se escriben aquí: «S/. 1,024.20», «150 soles», «6mil 500»,
«ciento cuarenta y dos con cincuenta», «50 lucas», «20 %», «a mitad de precio».

No decide si un número es un precio: «120x60» también sale. Quien pregunta ya sabe qué número busca.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Moneda = Literal["PEN", "USD"]


@dataclass(frozen=True, slots=True)
class Importe:
    valor: Decimal
    inicio: int
    fin: int
    porcentaje: bool = False
    moneda: Moneda | None = None  # None: no la dice
    otros: tuple[Decimal, ...] = ()  # lo que también podría valer: «5 lucas» son 5 o 5,000

    def puede_ser(self, valor: Decimal, margen: Decimal = Decimal("0.005")) -> bool:
        return any(abs(v - valor) <= margen for v in (self.valor, *self.otros))


UNIDADES = {
    **{
        p: i
        for i, p in enumerate(
            ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce"]
        )
    },
    **{"trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19},
    **{"un": 1, "una": 1, "veinte": 20, "veintiun": 21, "veintiuno": 21, "veintidos": 22, "veintitres": 23},
    **{"veinticuatro": 24, "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29},
}
DECENAS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90}
CENTENAS = {
    **{"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500},
    **{"seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900},
    **{"doscientas": 200, "trescientas": 300, "cuatrocientas": 400, "quinientas": 500},
}
# «noventicinco», «treintaicinco»: así se escribe a menudo
JUNTOS = {
    f"{d[:-1]}{medio}{u}": n + UNIDADES[u]
    for d, n in DECENAS.items()
    for medio in ("i", "ai", "ay")
    for u in ("uno", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve")
}
NUMERALES = {**UNIDADES, **DECENAS, **CENTENAS, **JUNTOS, "mil": 1000, "y": 0}
TRATOS = (
    (
        re.compile(
            r"\bmitad de(?:l)? precio\b|\b2 ?x ?1\b|\bdos por uno\b|\bsegund[oa] (?:te )?(?:va |es |sale )?gratis\b"
        ),
        Decimal(50),
    ),
    (re.compile(r"\b3 ?x ?2\b|\btres por dos\b"), Decimal("33.3")),
    (re.compile(r"\bsegund[oa] (?:va |sale )?a (?:la )?mitad\b"), Decimal(25)),
)
MAS_LARGO = 12  # palabras: «novecientos noventa y nueve mil novecientos noventa y nueve» son nueve

CIFRA = r"\d{1,3}(?:[ ,.'’]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
PATRON = re.compile(
    rf"(?P<antes>s ?/ ?\.?|us\$|usd|pen|\$|soles)?\s{{0,3}}(?<!\d)(?<!\d[.,])(?P<n>{CIFRA})(?![\d])"
    r"(?P<mil>\s?mil\b(?:\s(?P<resto>\d{3})\b)?|\s?k\b)?"
    r"(?P<por>\s?%|\s?por ?ciento\b)?"
    r"(?P<despues>\s?(?:soles|sol\b|solcitos|solsitos|lucas?\b|luquitas?\b|mangos?\b|dolares|us\$|usd|\$|cocos\b))?"
)


def plano(texto: str) -> str:
    """En minúsculas y sin tildes, con el mismo largo: las posiciones siguen valiendo en el original."""
    letras = []
    for c in texto:
        base = unicodedata.normalize("NFKD", c)[0] if c.strip() else " "
        baja = base.lower()
        letras.append(baja if len(baja) == 1 else c)
    return "".join(letras)


def _cifra(texto: str) -> Decimal:
    """«1,024.20», «1.024,20», «1 024», «189,90». Tres cifras tras el último signo son miles, salvo «0.125»."""
    signos = [c for c in texto if not c.isdigit()]
    if not signos:
        return Decimal(texto)
    cola = re.split(r"\D", texto)[-1]
    son_miles = len(cola) == 3 and not texto.startswith("0")
    entero = re.sub(r"\D", "", texto if son_miles else texto[: -len(cola) - 1])
    return Decimal(entero) if son_miles else Decimal(f"{entero}.{cola}")


def _moneda(antes: str, despues: str) -> Moneda | None:
    junto = f"{antes} {despues}"
    if "$" in junto or "usd" in junto or "dolar" in junto or "coco" in junto:
        return "USD"
    return "PEN" if junto.strip() else None


def _con_cifras(t: str) -> list[Importe]:
    salen = []
    for m in PATRON.finditer(t):
        valor = _cifra(m["n"])
        if m["mil"]:
            valor = valor * 1000 + Decimal(m["resto"] or 0)
        despues = (m["despues"] or "").strip()
        inicio = m.start("antes") if m["antes"] else m.start("n")
        otros: tuple[Decimal, ...] = (valor * 1000,) if despues.startswith(("luca", "luquita")) and valor < 1000 else ()
        # «llevas 3 120 soles»: el espacio puede no ser de miles
        if re.fullmatch(r"\d{1,3}(?: \d{3})+", m["n"]):
            otros = (*otros, Decimal(m["n"].split()[-1]))
        # «142 con 50»
        fin = m.end()
        if (
            not m["por"]
            and valor == valor.to_integral()
            and (c := re.match(r"\s(?:soles )?con (\d{2})\b(?!\s?(?:%|por ?ciento))", t[fin:]))
        ):
            valor, fin = valor + Decimal(c[1]) / 100, fin + c.end()
        salen.append(Importe(valor, inicio, fin, bool(m["por"]), _moneda(m["antes"] or "", despues), otros))
    return salen


def _numeral(palabras: list[str]) -> Decimal | None:
    """«mil doscientos treinta y cuatro» → 1234. `None` si esas palabras juntas no son un número."""
    if not palabras or palabras[0] == "y" or palabras[-1] == "y":
        return None
    total = grupo = 0
    cabe = 1000  # lo siguiente tiene que ser menor: tras «ciento», menos de 100; tras «cuarenta», menos de 10
    for p in palabras:
        if p == "y":
            if cabe != 10:
                return None
            continue
        v = NUMERALES[p]
        if p == "mil":
            if total:
                return None
            total, grupo, cabe = max(grupo, 1) * 1000, 0, 1000
            continue
        if v >= cabe:
            return None
        grupo, cabe = grupo + v, 100 if v >= 100 else 10 if v >= 20 and v % 10 == 0 else 0
    return Decimal(total + grupo)


def _con_letras(t: str) -> list[Importe]:
    salen: list[Importe] = []
    tokens = [(m[0], m.start(), m.end()) for m in re.finditer(r"[a-zñ]+|\d+", t)]
    i = 0
    while i < len(tokens):
        if tokens[i][0] not in NUMERALES or tokens[i][0] == "y":
            i += 1
            continue
        # el trozo más largo, sin signos en medio, que sea un número
        j = i
        while (
            j - i < MAS_LARGO
            and j + 1 < len(tokens)
            and tokens[j + 1][0] in NUMERALES
            and t[tokens[j][2] : tokens[j + 1][1]].isspace()
        ):
            j += 1
        while (valor := _numeral([p for p, _, _ in tokens[i : j + 1]])) is None:
            j -= 1
        fin = tokens[j][2]
        otros: tuple[Decimal, ...] = ()
        resto = t[fin:]
        if m := re.match(r"\s(?:soles )?(?:con|punto) ([a-zñ]+(?: y [a-zñ]+)?)", resto):
            centimos = _numeral([p for p in m[1].split() if p in NUMERALES]) if m[1].split()[0] in NUMERALES else None
            es_otro = re.match(r"\s?(?:%|por ?ciento)", resto[m.end() :])  # «ciento veinte con diez por ciento menos»
            if centimos is not None and centimos < 100 and not es_otro:
                valor, fin = valor + centimos / 100, fin + m.end()
        elif re.match(r" y medio\b", resto):
            valor, fin = valor + Decimal("0.5"), fin + len(" y medio")
        resto = t[fin:]
        por = re.match(r"\s?%|\s?por ?ciento\b", resto)
        moneda = re.match(r"\s?(soles|sol\b|lucas?\b|mangos?\b|dolares|cocos\b)", resto)
        if moneda and moneda[1].startswith("luca"):
            otros = (valor * 1000,)
        fin += por.end() if por else moneda.end() if moneda else 0
        # «dos cincuenta» puede ser 2.50; «mil dos», 1,200
        palabras = [p for p, _, _ in tokens[i : j + 1]]
        if j + 1 < len(tokens) and valor < 100 and t[tokens[j][2] : tokens[j + 1][1]].isspace():
            siguiente = tokens[j + 1][0]
            if siguiente in DECENAS:
                salen.append(Importe(valor + Decimal(DECENAS[siguiente]) / 100, tokens[i][1], tokens[j + 1][2]))
        if len(palabras) == 2 and palabras[0] == "mil" and 2 <= valor - 1000 <= 9:
            otros = (*otros, 1000 + (valor - 1000) * 100)
        salen.append(Importe(valor, tokens[i][1], fin, bool(por), _moneda("", moneda[1] if moneda else ""), otros))
        i = j + 1
    return salen


def importes(texto: str) -> list[Importe]:
    t = plano(texto)
    mitades = [Importe(v, m.start(), m.end(), True) for patron, v in TRATOS for m in patron.finditer(t)]
    return sorted([*_con_cifras(t), *_con_letras(t), *mitades], key=lambda i: (i.inicio, i.fin))


def cifras_seguidas(texto: str) -> str:
    """Las cifras del texto, con los teléfonos escritos por partes («900 000-123») juntos."""
    return re.sub(r"(?<=\d)[\s().\-–]{1,3}(?=\d)", "", plano(texto))
