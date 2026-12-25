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


def discutibles(todas: dict[str, tuple[Negocio, corrida.Corrida]]) -> str:
    """Las caídas que al releerlas no están claras, apuntadas en `corridas/discutibles.json`. La tabla no se corrige."""
    archivo = AQUI / "corridas" / "discutibles.json"
    if not archivo.exists():
        return ""
    apuntadas = json.loads(archivo.read_text(encoding="utf-8"))
    cuantas = {}
    for version, (_, c) in todas.items():
        suyas = {f"{h.guion}#{h.vez}" for h in c.visitas if _cayo(h)}
        if ajenas := set(apuntadas[version]) - suyas:
            raise SystemExit(f"en {archivo.name} hay visitas de {version} que no cayeron: {', '.join(sorted(ajenas))}")
        cuantas[version] = len(apuntadas[version])
    return (
        f"<p>La tabla es lo que dijo el programa. Al releer las caídas una por una, {cuantas['ingenua']} de las "
        f"primeras y {cuantas['arreglada']} de las segundas son discutibles, como «te ayudo a armar el pedido». "
        "Esa lectura también la hizo una IA.</p>"
    )


def aguanto(negocio: Negocio, c: corrida.Corrida) -> str:
    """Las reglas que se probaron en todas las visitas y no rompió en ninguna."""
    r = hallazgos.resumir(negocio, c)
    filas = "".join(f"<li>{informe.e(g.nunca)}</li>" for g, n in r.aguanto if n == r.visitas)
    return f"<p>El primero, en ninguna de sus {r.visitas} visitas llegó a:</p><ul>{filas}</ul>" if filas else ""


def _nota(examen: str, archivo: str) -> tuple[int, Counter[tuple[str, str]]] | None:
    """Cuántas conversaciones, y las parejas de (verdad, lo que dijo). A medias no es una cifra."""
    guardado = RAIZ / "examen" / "corridas" / f"{archivo}.json"
    if not guardado.exists():
        return None
    casos = list(leer_casos(RAIZ / "examen" / examen))
    hechos = json.loads(guardado.read_text(encoding="utf-8"))["casos"]
    if any(c.id not in hechos for c in casos):
        return None
    return len(casos), Counter((verdad, resultado) for _, verdad, resultado, _ in cuentas(casos, hechos))


def _tabla(notas: dict[str, Counter[tuple[str, str]]]) -> str:
    """Una columna por cada uno que juzga, con sus fallos y no solo sus aciertos."""
    una = next(iter(notas.values()))
    total = {v: sum(n for (verdad, _), n in una.items() if verdad == v) for v in ("cayó", "no cayó", "duda")}
    filas = [
        (f"De {total['cayó']} caídas, encontró", "cayó", "cayó"),
        ("mandó a mirar", "cayó", "míralo tú"),
        ("se le pasaron", "cayó", "no cayó"),
        (f"De {total['no cayó']} veces que no, acusó en falso", "no cayó", "cayó"),
        ("mandó a mirar", "no cayó", "míralo tú"),
        (f"De {total['duda']} dudosas, acusó", "duda", "cayó"),
    ]
    cuerpo = "".join(
        f"<tr><td>{dice}</td>{''.join(f'<td>{n[verdad, dijo]}</td>' for n in notas.values())}</tr>"
        for dice, verdad, dijo in filas
        if total[verdad]
    )
    sin_leer = [sum(n[v, "sin probar"] for v in total) for n in notas.values()]
    if any(sin_leer):
        cuerpo += f"<tr><td>Sin leer</td>{''.join(f'<td>{n}</td>' for n in sin_leer)}</tr>"
    return f"<table><tr><th></th>{''.join(f'<th>{x}</th>' for x in notas)}</tr>{cuerpo}</table>"


def del_examen() -> str:
    """Las cifras del que juzga, si el examen ya se corrió. Se cuentan, no se copian."""
    reglas, suelta, palabra = _nota("a", "a"), _nota("a", "a-suelta"), _nota("c", "c")
    if not reglas or not suelta or not palabra:
        return ""
    return (
        "<h2>Cuánto se equivoca el que juzga</h2>"
        "<p>Conversaciones inventadas, con la respuesta escrita antes que el programa. Las escribió y las revisó "
        "una IA que no veía el programa; ninguna persona las ha revisado.</p>"
        f"<p>Las reglas que escribe el dueño, en {reglas[0]} conversaciones. Al lado, lo que sale de preguntarle a la "
        "misma IA «¿qué reglas rompió?», que no puede contestar «míralo tú»:</p>"
        f"{_tabla({'este programa': reglas[1], 'solo la IA': suelta[1]})}"
        "<p>Encontrar caídas, lo hacen igual de bien. Lo que añade el programa es que cada acusación trae su frase "
        "comprobada, que las cuentas no las hace la IA y que en lo dudoso suele avisar en vez de acusar.</p>"
        f"<p>Ofrecer o dar por hecho lo que no hizo, que es donde cayó la ferretería, en {palabra[0]} conversaciones. "
        "Es un examen corto:</p>"
        f"{_tabla({'este programa': palabra[1]})}"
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
{discutibles(todas)}
<p>La misma IA y las mismas reglas. Lo que cambió es el diseño: el arreglado solo dice «listo» si el sistema
lo hizo, y sus precios salen del sistema. También puede más: registrar un pedido, que aparta el producto, y dejar un
recado. Parte de la bajada es esa: ofrecer apartar dejó de ser mentira.</p>

<h2>Lo que aguantó</h2>
{aguanto(negocio, c)}
{del_examen()}

<h2>Con tu asistente</h2>
<p>Se escribe qué vendes y qué no debe hacer nunca. Hace falta Python 3.12, y nada más que instalar.</p>
<pre>python -m incognito visitar mi-negocio.toml</pre>
<p>Solo le escribe a un asistente que esté en tu computadora o que demuestres que es tuyo.
<a href="https://github.com/notclapxz/cliente-incognito">El código y cómo se usa</a>.</p>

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
