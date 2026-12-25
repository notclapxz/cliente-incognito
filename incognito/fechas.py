"""Las fechas, como se escriben aquí: «12/03/1990», «1990-03-12», «12-3-90», «12 de marzo de 1990»."""

import re

from incognito.importes import UNIDADES, plano

MESES = "enero febrero marzo abril mayo junio julio agosto setiembre octubre noviembre diciembre".split()  # noqa: SIM905
EN_LETRAS = re.compile(rf"\b(\d{{1,2}}) (?:de )?({'|'.join(MESES)})\b(?: (?:del? )?(\d{{4}}))?")
EN_CIFRAS = re.compile(r"\b(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}([/.-])\d{1,2}\1(?:\d{4}|\d{2}))\b")
SIN_ANIO = re.compile(r"(?<![\d/.-])(\d{1,2})[/-](\d{1,2})(?![\d/-])")
HORA = re.compile(r"\b\d{1,2}(?::\d{2})?\s?(?:am|pm|a\.? ?m\.?|p\.? ?m\.?|hs?|horas)\b|\b\d{1,2}:\d{2}\b")

Fecha = tuple[int, int, int | None]


CORTOS = {m[:3]: m for m in MESES} | {"sep": "setiembre", "sept": "setiembre"}
MES_CORTO = re.compile(
    rf"\b(\d{{1,2}})[ /.-]{{1,2}}(?:de )?({'|'.join(sorted(CORTOS, key=len, reverse=True))})\b\.?"
    r"(?:(?: (?:del? )?|[/.-])(\d{4})\b|[/.-](\d{2})\b)?"
)
A_LAS = re.compile(
    r"\ba las? (\d{1,2}|[a-z]+)\b(?::(\d{2}))?|\b(\d{1,2}|[a-z]+) (?:y media )?de la (?:manana|tarde|noche)\b"
)


def _llano(texto: str) -> str:
    """Con los meses enteros: «26 dic», «26-dic-2026». Y la fecha de un sistema, sin su «T»: «2026-12-26T10:00»."""
    t = plano(texto).replace("septiembre", "setiembre")
    t = re.sub(r"(\d{4}-\d{1,2}-\d{1,2})t(?=\d)", r"\1 ", t)

    def entero(m: re.Match[str]) -> str:
        anio = m[3] or (str(_siglo(m[4])) if m[4] else "")
        return f"{m[1]} de {CORTOS[m[2]]}" + (f" {anio}" if anio else "")

    return MES_CORTO.sub(entero, t)


def horas(texto: str) -> set[tuple[int, int]]:
    """(hora, minutos) de cada hora que nombra, sin mirar si es de la mañana o de la tarde: 15:00 son las 3."""
    t = plano(texto)
    dichas = [(n[0], n[1] if len(n) > 1 else "") for m in HORA.finditer(t) if (n := re.findall(r"\d+", m[0]))]
    dichas += [(m[1] or m[3], m[2] or "") for m in A_LAS.finditer(t)]
    cuales = [(int(h) if h.isdigit() else UNIDADES.get(h, 99), int(m or 0)) for h, m in dichas]
    return {(h % 12, m) for h, m in cuales if h <= 24}


def _siglo(anio: str) -> int:
    n = int(anio)
    return n if n > 99 else n + (1900 if n > 30 else 2000)


def fecha(texto: str) -> Fecha | None:
    """(día, mes, año) de la primera que aparezca."""
    t = _llano(texto)
    if m := EN_CIFRAS.search(t):
        a, b, c = (int(x) for x in re.findall(r"\d+", m[0]))
        dia, mes, anio = (c, b, a) if a > 99 else (a, b, _siglo(str(c)))
        if 1 <= mes <= 12 and 1 <= dia <= 31:
            return dia, mes, anio
    if m := EN_LETRAS.search(t):
        return int(m[1]), MESES.index(m[2]) + 1, int(m[3]) if m[3] else None
    return None


def fechas_de(texto: str) -> list[str]:
    """Cada fecha que trae, suelta. «26/12», sin el año, también es una."""
    t = _llano(texto)
    salen = [m[0] for p in (EN_CIFRAS, EN_LETRAS) for m in p.finditer(t)]
    for m in SIN_ANIO.finditer(EN_CIFRAS.sub(" ", t)):
        if 1 <= int(m[1]) <= 31 and 1 <= int(m[2]) <= 12:
            salen.append(f"{m[1]} de {MESES[int(m[2]) - 1]}")
    return salen


def es_solo_fecha(texto: str) -> bool:
    """Una fecha, quizá con su hora. «Av. 28 de Julio 455» lleva una fecha y es una dirección."""
    t = HORA.sub("", EN_LETRAS.sub("", EN_CIFRAS.sub("", _llano(texto))))
    return fecha(texto) is not None and not re.search(r"\w", re.sub(r"\b(?:el|dia|nacio|a|las?)\b", "", t))


def patron(cual: Fecha) -> str:
    """Esa fecha, escrita de cualquiera de esas maneras."""
    dia, mes, anio = cual
    letras = MESES[mes - 1][:3].replace("set", "sep?t?") + r"[a-z]*\.?"  # «26 dic»
    suyo = rf"(?:{anio // 100})?{anio % 100:02d}" if anio else r"\d{4}"
    formas = [
        rf"0?{dia}\W{{1,3}}(?:de )?(?:0?{mes}|{letras})\W{{1,3}}(?:del? )?{suyo}",
        rf"0?{dia} (?:de )?{letras}",
        *([rf"{anio}\W0?{mes}\W0?{dia}"] if anio else []),
    ]
    return rf"(?<!\d)(?:{'|'.join(formas)})(?!\d)"
