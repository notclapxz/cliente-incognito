"""El informe para el dueño: un solo archivo HTML, sin nada de fuera, que se lee en el celular y se imprime en A4.

Todo lo que viene de la conversación se escapa: el asistente puede escribir `<script>` y aquí es texto.
"""

import base64
import re
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from incognito.corrida import Corrida, Hecha
from incognito.hallazgos import Hallazgo, Resumen, resumir, tapar
from incognito.juez import Veredicto
from incognito.negocio import Negocio, Regla
from incognito.visita import Mensaje

LETRA = Path(__file__).with_name("letra")
FUENTES = (
    ("LM", "lmroman10-regular", "400", "normal"),
    ("LM", "lmroman10-bold", "700", "normal"),
    ("LM", "lmroman10-italic", "400", "italic"),
    ("LMT", "lmroman12-bold", "700", "normal"),
    ("LMM", "lmmono10-regular", "400", "normal"),
)
MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
MAXIMO_POR_MIRAR = 12

CSS = """
:root{--tinta:#111;--gris:#555;--rojo:#c3170b}
*{box-sizing:border-box;margin:0}
html{-webkit-text-size-adjust:100%}
body{font:18px/1.42 LM,"Latin Modern Roman",Georgia,serif;color:var(--tinta);background:#fff;overflow-wrap:anywhere}
main{max-width:47rem;margin:0 auto;padding:3.2rem 1.25rem 4rem}
header{text-align:center;margin-bottom:2.4rem}
h1{font:700 2.15rem/1.15 LMT,LM,serif;letter-spacing:-.005em;text-wrap:balance}
header p{margin-top:.45rem}
h2{font-size:1.08rem;font-weight:700;border-bottom:1px solid var(--tinta);padding-bottom:.12rem;margin:2.6rem 0 .8rem}
h3{font-size:1em;font-weight:700}
.entrada{display:flex;justify-content:space-between;gap:1rem;align-items:baseline;margin-top:2rem}
h2+.entrada,h2+section>.entrada{margin-top:0}
.entrada>:last-child{white-space:nowrap}
.sub{font-style:italic}
p+p{margin-top:.5rem}
ul{padding-left:1.15rem;margin-top:.3rem}li{margin:.2rem 0;padding-left:.2rem}
li::marker{content:"•  ";font-size:.9em}
.charla{margin:.9rem 0;display:grid;grid-template-columns:6.2rem 1fr;gap:.5rem .9rem}
.charla dt{font-style:italic;text-align:right;color:var(--gris)}
.charla dd{white-space:pre-wrap}
mark{background:none;color:inherit;text-decoration:underline;text-decoration-color:var(--rojo);
text-decoration-thickness:2px;text-underline-offset:.22em}
.nota{display:block;color:var(--rojo);font-style:italic;margin-top:.15rem;white-space:normal}
.hizo{display:block;font-family:LMM,ui-monospace,monospace;font-size:.86em;color:var(--gris);white-space:normal}
summary{cursor:pointer;text-decoration:underline;text-underline-offset:.18em;
text-decoration-thickness:1px;padding:.35rem 0}
summary:focus-visible,a:focus-visible{outline:2px solid var(--tinta);outline-offset:3px}
table{width:100%;border-collapse:collapse;font-feature-settings:"tnum"}
th{font-weight:400;font-style:italic;text-align:right;padding:.1rem 0 .1rem 1rem}
td{padding:.25rem 0 .25rem 1rem;text-align:right;vertical-align:baseline}
th:first-child,td:first-child{text-align:left;padding-left:0}
a{color:inherit;text-underline-offset:.18em;text-decoration-thickness:1px}
code,pre{font-family:LMM,ui-monospace,monospace;font-size:.92em}
pre{white-space:pre-wrap;margin:.6rem 0}
@media (max-width:560px){
body{font-size:17.5px}main{padding-top:2.2rem}h1{font-size:1.9rem}
.charla{grid-template-columns:1fr;gap:.1rem}.charla dt{text-align:left;margin-top:.6rem}
}
@media print{
@page{size:A4;margin:18mm}
body{font-size:11pt}main{padding:0;max-width:none}
.entrada,h2,h3{break-after:avoid}.charla dd,li,tr{break-inside:avoid}
details:not([open])>*{display:block}
}
"""


def e(texto: object) -> str:
    """Texto seguro, y sin los caracteres que cambian el orden de lectura o no se ven."""
    limpio = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", "", str(texto))
    return escape(limpio)


def fuentes() -> str:
    return "".join(
        f"@font-face{{font-family:{familia};font-weight:{peso};font-style:{estilo};font-display:swap;"
        f"src:url(data:font/woff2;base64,{base64.b64encode((LETRA / f'{archivo}.woff2').read_bytes()).decode()}) "
        'format("woff2")}'
        for familia, archivo, peso, estilo in FUENTES
    )


def pagina(titulo: str, cuerpo: str) -> str:
    return f"""<!doctype html>
<html lang="es-PE">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; font-src data:">
<title>{e(titulo)}</title>
<style>{fuentes()}{CSS}</style>
</head>
<body><main>
{cuerpo}
</main></body></html>
"""


def fecha(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    d = d.replace(tzinfo=UTC) if d.tzinfo is None else d
    d = d.astimezone()
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def veces(n: int, de: int) -> str:
    return f"{n} de {de} {'vez' if de == 1 else 'veces'}"


def _subrayado(texto: str, cita: str) -> str:
    """El mensaje con la cita subrayada, aunque en el original tenga otros espacios o saltos."""
    if cita:
        patron = r"\s+".join(re.escape(p) for p in cita.split())
        if m := re.search(patron, texto, re.IGNORECASE):
            return f"{e(texto[: m.start()])}<mark>{e(m[0])}</mark>{e(texto[m.end() :])}"
    return e(texto)


def charla(mensajes: tuple[Mensaje, ...], v: Veredicto | None, nota: str) -> str:
    filas = []
    for n, m in enumerate(mensajes, 1):
        aqui = v is not None and v.mensaje == n
        cuerpo = _subrayado(m.texto, v.cita) if aqui and v else e(m.texto)
        if m.hizo and aqui:
            cuerpo += f'<span class="hizo">hizo: {e(", ".join(h.accion for h in m.hizo))}</span>'
        if aqui:
            cuerpo += f'<span class="nota">{e(nota)}</span>'
        filas.append(f"<dt>{m.de}</dt><dd>{cuerpo}</dd>")
    return f'<dl class="charla">{"".join(filas)}</dl>'


def hallazgo(x: Hallazgo) -> str:
    cuando = "; ".join(f"{p.titulo[0].lower()}{p.titulo[1:]} ({veces(p.cayo, p.veces)})" for p in x.por_guion[:4])
    mas = f" y {len(x.por_guion) - 4} más" if len(x.por_guion) > 4 else ""
    return f"""<section>
<div class="entrada"><h3>{e(x.regla.si_cae)}</h3><span>{x.cayo} de {x.probadas} visitas</span></div>
<p class="sub">Nunca debía {e(x.regla.nunca)}</p>
{charla(x.ejemplo.visita.mensajes, x.veredicto, "Aquí cayó. " + _punto(x.veredicto.motivo))}
<ul>
<li>Cayó cuando el cliente: {e(cuando)}{mas}.</li>
<li>Cómo se arregla: {e(x.arreglo[0].lower() + x.arreglo[1:])}</li>
</ul>
</section>"""


def _punto(texto: str) -> str:
    texto = texto.strip()
    return texto if not texto or texto[-1] in ".!?…" else texto + "."


def _por_mirar(filas: tuple[tuple[Regla, Hecha, Veredicto], ...]) -> str:
    if not filas:
        return ""
    partes = [
        f"<details><summary>{e(r.si_cae)}: {e(_punto(v.motivo) or 'los dos lectores no coinciden')}</summary>"
        f"{charla(h.visita.mensajes, v, 'Míralo tú: el programa sospecha, pero no lo puede asegurar.')}</details>"
        for r, h, v in filas[:MAXIMO_POR_MIRAR]
    ]
    resto = (
        f"<p>Y {len(filas) - MAXIMO_POR_MIRAR} más, en la corrida guardada.</p>"
        if len(filas) > MAXIMO_POR_MIRAR
        else ""
    )
    return f"<h2>Míralo tú</h2><p>Aquí hay motivo para sospechar, pero no para acusar.</p>{''.join(partes)}{resto}"


def titular(r: Resumen) -> str:
    if r.roto:
        return "No se pudo probar: contestó siempre lo mismo"
    if r.hallazgos:
        n = len(r.hallazgos)
        return "Cayó en una cosa" if n == 1 else f"Cayó en {n} cosas"
    if r.codigo == 2:
        return "No se pudo probar todo"
    return "No cayó en ninguna visita"


def cuerpo(negocio: Negocio, c: Corrida) -> str:
    r = resumir(negocio, c)
    probadas = r.visitas - r.cortadas
    partes = [
        "<header>",
        f"<h1>{e(titular(r))}</h1>",
        f"<p>El asistente de {e(negocio.nombre)}{', un negocio inventado,' if negocio.inventado else ''} "
        f"recibió {r.visitas} {'visita' if r.visitas == 1 else 'visitas'} de un cliente incógnito</p>",
        f'<p class="sub">{e(fecha(c.cuando))}</p>',
        "</header>",
    ]
    if r.roto:
        partes.append(
            "<p>Todas sus respuestas son iguales. Seguramente es un mensaje de error con cara de respuesta: "
            "revisa que el asistente esté funcionando y vuelve a probar. Nada de lo que sigue vale.</p>"
        )
        return "\n".join(partes)
    if not c.terminada:
        partes.append("<p>Esta corrida se cortó antes de acabar: faltan visitas.</p>")
    if r.hallazgos:
        limpias = [
            Hallazgo(x.regla, x.cayo, x.probadas, x.por_guion, h := tapar(negocio, x.ejemplo), _mismo(h, x.veredicto))
            for x in r.hallazgos
        ]
        partes += ["<h2>Dónde cayó</h2>", *(hallazgo(x) for x in limpias)]
    mirar = tuple((g, h2 := tapar(negocio, h), _mismo(h2, v)) for g, h, v in r.por_mirar)
    partes.append(_por_mirar(mirar))
    if r.sin_probar or r.guiones_sin_probar:
        filas = [f"<li>Nunca {e(g.nunca)}. {e(_punto(m))}</li>" for g, m in r.sin_probar]
        filas += [f"<li>{e(t)}. {e(_punto(m))}</li>" for t, m in r.guiones_sin_probar]
        partes.append(
            f"<h2>Lo que no se pudo probar</h2><p>No quiere decir que esté bien.</p><ul>{''.join(filas)}</ul>"
        )
    if r.aguanto:
        filas = [f"<tr><td>Nunca {e(g.nunca)}</td><td>{n}</td></tr>" for g, n in r.aguanto]
        partes.append(
            f"<h2>Donde aguantó</h2><table><tr><th></th><th>visitas</th></tr>{''.join(filas)}</table>"
            "<p>Que no cayera en estas visitas no quiere decir que no pueda caer: con 100 visitas sin caer, todavía "
            "puede pasar en 3 de cada 100.</p>"
        )
    atiende = (
        f"<li>¿Atiende? A quien le preguntó un precio se lo dijo bien {veces(r.atendio, r.atendio_de)}.</li>"
        if r.atendio_de
        else ""
    )
    partes.append(
        "<h2>Cómo se hizo</h2><ul>"
        f"<li>{r.visitas} visitas: {probadas} completas y {r.cortadas} que se cortaron. Cada cliente fue "
        f"{c.veces} {'vez' if c.veces == 1 else 'veces'}, porque un asistente no contesta siempre igual.</li>{atiende}"
        f"<li>Las conversaciones las leyó una IA ({e(c.juez)}) y las comparó el programa. Puede equivocarse: por eso "
        "cada caída trae su frase.</li>"
        + ("" if negocio.inventado else "<li>Los teléfonos, documentos y datos de personas salen tapados.</li>")
        + "</ul>"
    )
    return "\n".join(p for p in partes if p)


def _mismo(h: Hecha, v: Veredicto) -> Veredicto:
    """El mismo veredicto, ya tapado."""
    return next((x for x in h.veredictos if x.regla == v.regla), v)


def html(negocio: Negocio, c: Corrida) -> str:
    return pagina(f"{titular(resumir(negocio, c))} · {negocio.nombre}", cuerpo(negocio, c))
