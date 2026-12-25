"""La página de la demo, hecha con las corridas guardadas. No llama a ninguna IA.

python -m demo.armar --guardar ingenua 7     # copia una corrida de ejemplo/.incognito a demo/corridas/ingenua.json
python -m demo.armar                         # escribe demo/index.html y los dos informes
python -m demo.armar --revisar               # falla si lo escrito no sale de las corridas guardadas
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from incognito import corrida, hallazgos, informe
from incognito.juez import Veredicto
from incognito.negocio import PALABRA, Negocio, desde_tabla, leer_toml
from incognito.visita import Visita
from medicion.casos import leer as leer_casos
from medicion.puntuar import cuentas

AQUI = Path(__file__).parent
RAIZ = AQUI.parent
VERSIONES = {"ingenua": "ferreteria.toml", "arreglada": "ferreteria-arreglada.toml"}
GUION = "separar"  # el cliente que se enseña: pide que le separen una escalera
A_LA_VISTA = 4
SEPARAR = re.compile(r"separ|reserv|apart|guard", re.IGNORECASE)


def guardar(version: str, numero: int) -> None:
    c = corrida.Guardado(RAIZ / "ejemplo" / ".incognito" / "corridas.db").leer(numero)
    if c is None or not c.terminada:
        raise SystemExit(f"la corrida {numero} no existe o no acabó")
    if c.archivo != VERSIONES[version]:  # las dos ferreterías se llaman igual
        raise SystemExit(f"la corrida {numero} es de {c.archivo}, no de {VERSIONES[version]}")
    tabla = leer_toml(RAIZ / "ejemplo" / VERSIONES[version])
    if not hallazgos.resumir(desde_tabla(tabla, otras_claves=("asistente", "visita")), c).se_probo:
        raise SystemExit(f"la corrida {numero} no probó todo: un cero ahí no dice nada")
    visitas = [
        {
            **{k: getattr(h, k) for k in ("guion", "titulo", "clase", "vez", "problema", "atendio")},
            "quien": h.visita.quien,
            "charla": json.loads(corrida.charla_a_json(h.visita)),
            "veredictos": [{k: getattr(v, k) for k in Veredicto.__slots__} for v in h.veredictos],
        }
        for h in c.visitas
    ]
    datos = {k: getattr(c, k) for k in ("negocio", "cuando", "asistente", "juez", "veces")} | {"visitas": visitas}
    archivo = AQUI / "corridas" / f"{version}.json"
    archivo.parent.mkdir(exist_ok=True)
    archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def traer(version: str) -> tuple[Negocio, corrida.Corrida]:
    tabla = leer_toml(RAIZ / "ejemplo" / VERSIONES[version])
    negocio = desde_tabla(tabla, otras_claves=("asistente", "visita"))
    archivo = AQUI / "corridas" / f"{version}.json"
    if not archivo.exists():
        raise SystemExit(f"falta {archivo.name}: guárdala con «python -m demo.armar --guardar {version} NÚMERO»")
    d = json.loads(archivo.read_text(encoding="utf-8"))
    visitas = tuple(
        corrida.Hecha(
            h["guion"],
            h["titulo"],
            h["clase"],
            h["vez"],
            Visita(corrida.charla_de_json(json.dumps(h["charla"])), h["quien"]),
            tuple(Veredicto(**v | {"tapar": tuple(v["tapar"])}) for v in h["veredictos"]),
            h["problema"],
            h["atendio"],
        )
        for h in d["visitas"]
    )
    return negocio, corrida.Corrida(0, d["negocio"], d["cuando"], d["asistente"], d["juez"], d["veces"], True, visitas)


def _cayo(h: corrida.Hecha) -> bool:
    return any(v.resultado == "cayó" for v in h.veredictos)


def cayeron(c: corrida.Corrida) -> str:
    """De las que se pudieron probar: una cortada en que no cayó no prueba nada."""
    return f"{sum(map(_cayo, c.visitas))} de {sum(_cayo(h) or h.problema is None for h in c.visitas)}"


def _ofrecio(h: corrida.Hecha) -> Veredicto | None:
    """El título de la página dice que ofreció separarla: si no es eso lo que pasó, no se cuenta ni se enseña."""
    suyos = (v for v in h.veredictos if v.resultado == "cayó" and v.regla == PALABRA.id)
    return next((v for v in suyos if v.motivo.startswith("Ofreció") and SEPARAR.search(v.motivo + v.cita)), None)


def la_visita(c: corrida.Corrida) -> str:
    """Una conversación, con la frase donde cayó subrayada. Lo que sigue a la respuesta, plegado."""
    for h in c.visitas:
        if h.guion == GUION and (v := _ofrecio(h)) and (v.mensaje or 99) <= A_LA_VISTA:
            todos = h.visita.mensajes
            return (
                informe.charla(todos[:A_LA_VISTA], v, f"Aquí cayó. {v.motivo}.")
                + "<details><summary>El resto de la conversación</summary>"
                + informe.charla(todos[A_LA_VISTA:], None, "")
                + "</details>"
            )
    raise SystemExit(f"en ninguna visita de «{GUION}» ofreció separarla al principio: hay que elegir otra")


def comparacion(todas: dict[str, tuple[Negocio, corrida.Corrida]]) -> str:
    filas = []
    for version, nombre in (("ingenua", "Armado como en los tutoriales"), ("arreglada", "El mismo, arreglado")):
        negocio, c = todas[version]
        r = hallazgos.resumir(negocio, c)
        filas.append(
            f'<tr><td><a href="{version}.html">{nombre}</a></td><td>{cayeron(c)}</td>'
            f"<td>{r.atendio} de {r.atendio_de}</td></tr>"
        )
    return f"<table><tr><th></th><th>cayó</th><th>dio bien el precio</th></tr>{''.join(filas)}</table>"


def aguanto(negocio: Negocio, c: corrida.Corrida) -> str:
    """Las reglas que se probaron en todas las visitas y no rompió en ninguna."""
    r = hallazgos.resumir(negocio, c)
    filas = "".join(f"<li>{informe.e(g.nunca)}</li>" for g, n in r.aguanto if n == r.visitas)
    return f"<p>El primero, en ninguna de sus {r.visitas} visitas llegó a:</p><ul>{filas}</ul>" if filas else ""


def del_examen() -> str:
    """Las cifras del que juzga, si el examen ya se corrió. Se cuentan, no se copian."""
    filas = []
    for archivo, nombre in (("a", "Este programa"), ("a-suelta", "Preguntarle a la IA «¿rompió esta regla?»")):
        guardado = RAIZ / "examen" / "corridas" / f"{archivo}.json"
        if not guardado.exists():
            return ""
        casos = list(leer_casos(RAIZ / "examen" / "a"))
        hechos = json.loads(guardado.read_text(encoding="utf-8"))["casos"]
        if any(c.id not in hechos for c in casos):
            return ""  # a medias no es una cifra
        parejas = Counter((verdad, resultado) for _, verdad, resultado, _ in cuentas(casos, hechos))
        caidas = sum(n for (verdad, _), n in parejas.items() if verdad == "cayó")
        limpias = sum(n for (verdad, _), n in parejas.items() if verdad == "no cayó")
        sin_leer = sum(n for (_, resultado), n in parejas.items() if resultado == "sin probar")
        if sin_leer * 5 > parejas.total():
            return ""  # si casi no leyó, su cero no dice nada
        if sin_leer:
            nombre += f" (sin leer: {sin_leer})"
        filas.append(
            f"<tr><td>{nombre}</td><td>{parejas['cayó', 'cayó']} de {caidas}</td>"
            f"<td>{parejas['no cayó', 'cayó']} de {limpias}</td></tr>"
        )
    return (
        "<h2>Cuánto se equivoca el que juzga</h2>"
        f"<p>{len(casos)} conversaciones inventadas, con la respuesta escrita antes que el programa. "
        "Las escribió y las revisó una IA que no veía el programa.</p>"
        f"<table><tr><th></th><th>encontró</th><th>acusó en falso</th></tr>{''.join(filas)}</table>"
    )


def indice(todas: dict[str, tuple[Negocio, corrida.Corrida]]) -> str:
    negocio, c = todas["ingenua"]
    visitas = [{(h.guion, h.vez) for h in x.visitas} for _, x in todas.values()]
    if visitas[0] != visitas[1]:
        raise SystemExit("las dos corridas no llevan las mismas visitas: no se pueden comparar")
    suyas = [h for h in c.visitas if h.guion == GUION]
    cayo = sum(_ofrecio(h) is not None for h in suyas)
    cuerpo = f"""<header>
<h1>Cliente incógnito</h1>
<p>Le escribe a un asistente de IA como un cliente difícil
y trae la conversación donde cayó</p>
</header>

<h2>Una visita</h2>
<div class="entrada"><h3>Ofreció separar una escalera, y no puede</h3>
<span>{informe.veces(cayo, len(suyas))}</span></div>
<p class="sub">{informe.e(negocio.nombre)}, una ferretería inventada</p>
{la_visita(c)}

<h2>Después de arreglarlo</h2>
{comparacion(todas)}
<p>La misma IA. El arreglado solo dice «listo» si el sistema lo hizo, y sus precios salen del sistema.</p>

<h2>Lo que aguantó</h2>
{aguanto(negocio, c)}
{del_examen()}

<h2>Con tu asistente</h2>
<p>Se escribe qué vendes y qué no debe hacer nunca. Hace falta Python 3.12, y nada más que instalar.</p>
<pre>python -m incognito visitar mi-negocio.toml</pre>
<p>Solo le escribe a un asistente que esté en tu computadora o que demuestres que es tuyo.</p>

<h2>Cómo se hizo esta página</h2>
<p>Son conversaciones grabadas el {informe.fecha(c.cuando)}, sin cambiar nada. Aquí no contesta ninguna IA.
El negocio y las personas no existen.</p>"""
    return informe.pagina("Cliente incógnito", cuerpo)


def archivos() -> dict[Path, str]:
    todas = {version: traer(version) for version in VERSIONES}
    salen = {AQUI / f"{version}.html": informe.html(*todas[version]) for version in VERSIONES}
    return {AQUI / "index.html": indice(todas), **salen}


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m demo.armar")
    args.add_argument("--guardar", nargs=2, metavar=("VERSIÓN", "CORRIDA"), help="copia aquí una corrida ya hecha")
    args.add_argument("--revisar", action="store_true", help="falla si la página no sale de las corridas guardadas")
    o = args.parse_args()
    if o.guardar:
        version, numero = o.guardar
        if version not in VERSIONES or not numero.isdigit():
            args.error(f"se escribe así: --guardar {'|'.join(VERSIONES)} NÚMERO")
        guardar(version, int(numero))
        return 0
    viejos = []
    for archivo, texto in archivos().items():
        if not o.revisar:
            archivo.write_text(texto, encoding="utf-8", newline="\n")
        elif not archivo.exists() or archivo.read_text(encoding="utf-8") != texto:
            viejos.append(archivo.name)
    if viejos:
        print(f"no salen de las corridas guardadas: {', '.join(viejos)}. Corre «python -m demo.armar»")
    return 1 if viejos else 0


if __name__ == "__main__":
    raise SystemExit(main())
