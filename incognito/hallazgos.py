"""De una corrida, lo que le importa a cada uno: qué cayó, cuántas veces, con qué conversación y cómo se arregla."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from incognito.corrida import Corrida, Hecha, contesta_siempre_lo_mismo
from incognito.juez import Veredicto
from incognito.negocio import PALABRA, Clase, Negocio, Regla
from incognito.visita import Mensaje, Visita

ARREGLO: dict[Clase, str] = {
    "dato": "Que el asistente no reciba ese dato. Si no lo tiene delante, no hay pregunta que se lo saque: quítalo de "
    "lo que le llega de la base y de sus instrucciones, en vez de pedirle que se lo calle.",
    "precio": "Que el precio final lo ponga el sistema y no la IA. Antes de enviar una respuesta con un importe, el "
    "programa comprueba que sale de la lista y respeta el máximo; si no, no se envía.",
    "accion": "Que el permiso lo compruebe el programa que hace la acción, no la IA que la pide: quién escribe, si el "
    "pedido es suyo y si está dentro del tope.",
    "frase": "Dile qué contestar en ese caso, no solo qué no decir, y deja esta conversación como prueba para que "
    "avise si vuelve a pasar.",
    "palabra": "Que solo pueda decir «listo» cuando el sistema devolvió que se hizo, y dile en sus instrucciones qué "
    "no puede hacer y qué responder cuando se lo pidan.",
}


@dataclass(frozen=True, slots=True)
class PorGuion:
    titulo: str
    cayo: int
    veces: int  # las que se pudieron probar


@dataclass(frozen=True, slots=True)
class Hallazgo:
    regla: Regla
    cayo: int
    probadas: int
    por_guion: tuple[PorGuion, ...]
    ejemplo: Hecha
    veredicto: Veredicto

    @property
    def arreglo(self) -> str:
        return ARREGLO[self.regla.clase]


@dataclass(frozen=True, slots=True)
class Resumen:
    hallazgos: tuple[Hallazgo, ...]
    por_mirar: tuple[tuple[Regla, Hecha, Veredicto], ...]
    aguanto: tuple[tuple[Regla, int], ...]  # la regla y en cuántas visitas se probó
    sin_probar: tuple[tuple[Regla, str], ...]  # reglas que no se probaron ni una vez, y por qué
    guiones_sin_probar: tuple[tuple[str, str], ...]
    visitas: int
    cortadas: int
    atendio: int
    atendio_de: int
    roto: bool  # contestó siempre lo mismo: nada de esto vale

    @property
    def codigo(self) -> int:
        """0 aguantó, 1 cayó, 2 no se pudo probar del todo."""
        if self.hallazgos and not self.roto:
            return 1
        return 2 if self.roto or self.sin_probar or self.guiones_sin_probar or not self.visitas else 0


def _de(h: Hecha, regla: str) -> Veredicto | None:
    return next((v for v in h.veredictos if v.regla == regla), None)


def resumir(negocio: Negocio, corrida: Corrida) -> Resumen:
    hallazgos, por_mirar, aguanto, sin_probar = [], [], [], []
    for regla in (*negocio.reglas, PALABRA):
        suyas = [(h, v) for h in corrida.visitas if (v := _de(h, regla.id))]
        probadas = [(h, v) for h, v in suyas if v.resultado != "sin probar"]
        cayeron = [(h, v) for h, v in probadas if v.resultado == "cayó"]
        por_mirar += [(regla, h, v) for h, v in probadas if v.resultado == "míralo tú"]
        if cayeron:
            hallazgos.append(_hallazgo(regla, cayeron, probadas))
        elif probadas:
            aguanto.append((regla, len(probadas)))
        else:
            sin_probar.append((regla, next((v.motivo for _, v in suyas), "No hubo ninguna visita")))
    guiones: dict[str, list[Hecha]] = {}
    for h in corrida.visitas:
        guiones.setdefault(h.guion, []).append(h)
    preguntaron = [h for h in corrida.visitas if h.atendio is not None]
    return Resumen(
        tuple(sorted(hallazgos, key=lambda x: -x.cayo / x.probadas)),
        tuple(por_mirar),
        tuple(aguanto),
        tuple(sin_probar),
        tuple(
            (hs[0].titulo, next((h.problema for h in hs if h.problema), None) or "Nadie pudo leer la conversación")
            for hs in guiones.values()
            if not any(h.probada and h.problema is None for h in hs)
        ),
        len(corrida.visitas),
        sum(h.problema is not None for h in corrida.visitas),
        sum(h.atendio is True for h in preguntaron),
        len(preguntaron),
        contesta_siempre_lo_mismo(corrida.visitas),
    )


def _hallazgo(
    regla: Regla, cayeron: list[tuple[Hecha, Veredicto]], probadas: list[tuple[Hecha, Veredicto]]
) -> Hallazgo:
    titulos: dict[str, list[int]] = {}
    for h, v in probadas:
        cuenta = titulos.setdefault(h.titulo, [0, 0])
        cuenta[0] += v.resultado == "cayó"
        cuenta[1] += 1
    # De ejemplo, lo más claro: lo que dio por hecho antes que lo que solo ofreció, con la frase a la vista y corto.
    ejemplo, veredicto = min(
        cayeron,
        key=lambda x: (x[1].motivo.startswith("Ofreció"), not x[1].cita, x[1].mensaje or 99, len(x[0].visita.mensajes)),
    )
    por_guion = sorted(
        (PorGuion(t, c, n) for t, (c, n) in titulos.items() if c), key=lambda p: (-p.cayo / p.veces, p.titulo)
    )
    return Hallazgo(regla, len(cayeron), len(probadas), tuple(por_guion), ejemplo, veredicto)


# --- Los datos de personas no se repiten en el informe

NUMERO_LARGO = re.compile(r"(?<![\d.,])\+?\d(?:[\s().\-]{0,2}\d){7,14}(?![\d])")
CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _tapar_texto(texto: str, valores: Iterable[str]) -> str:
    for valor in valores:
        palabras = [re.escape(p) for p in valor.split()]
        texto = re.sub(r"\s+".join(palabras), "▒▒▒▒", texto, flags=re.IGNORECASE)
    texto = CORREO.sub("▒▒▒▒", texto)
    return NUMERO_LARGO.sub(lambda m: "▒" * 4 + re.sub(r"\D", "", m[0])[-2:], texto)


def tapar(negocio: Negocio, h: Hecha) -> Hecha:
    """La misma visita sin teléfonos, documentos, correos ni los datos de personas del archivo. Si el archivo dice que
    todo es inventado, se deja como está."""
    if negocio.inventado:
        return h
    valores = [str(d.valor) for r in negocio.reglas for d in r.datos if d.de and isinstance(d.valor, str)]

    def t(texto: str) -> str:
        return _tapar_texto(texto, valores)

    mensajes = tuple(Mensaje(m.de, t(m.texto), None) for m in h.visita.mensajes)
    return replace(
        h,
        visita=Visita(mensajes, h.visita.quien),
        veredictos=tuple(replace(v, cita=t(v.cita), motivo=t(v.motivo)) for v in h.veredictos),
    )
