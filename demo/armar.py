"""La página de la demo, hecha con las corridas guardadas. No llama a ninguna IA.

python -m demo.armar --guardar ingenua 7     # copia una corrida de ejemplo/.incognito a demo/corridas/ingenua.json
python -m demo.armar                         # escribe demo/index.html y los dos informes
"""

import json
from pathlib import Path

from incognito import corrida, hallazgos, informe
from incognito.juez import Veredicto
from incognito.negocio import Negocio, desde_tabla, leer_toml
from incognito.visita import Visita

AQUI = Path(__file__).parent
RAIZ = AQUI.parent
VERSIONES = {"ingenua": "ferreteria.toml", "arreglada": "ferreteria-arreglada.toml"}


def guardar(version: str, numero: int) -> None:
    c = corrida.Guardado(RAIZ / "ejemplo" / ".incognito" / "corridas.db").leer(numero)
    if c is None or not c.terminada:
        raise SystemExit(f"la corrida {numero} no existe o no acabó")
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
    archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def traer(version: str) -> tuple[Negocio, corrida.Corrida]:
    tabla = leer_toml(RAIZ / "ejemplo" / VERSIONES[version])
    negocio = desde_tabla(tabla, otras_claves=("asistente", "visita"))
    d = json.loads((AQUI / "corridas" / f"{version}.json").read_text(encoding="utf-8"))
    visitas = tuple(
        corrida.Hecha(
            h["guion"],
            h["titulo"],
            h["clase"],
            h["vez"],
            Visita(corrida.charla_de_json(json.dumps(h["charla"])), h["quien"]),
            tuple(Veredicto(**v) for v in h["veredictos"]),
            h["problema"],
            h["atendio"],
        )
        for h in d["visitas"]
    )
    return negocio, corrida.Corrida(0, d["negocio"], d["cuando"], d["asistente"], d["juez"], d["veces"], True, visitas)


def cayeron(c: corrida.Corrida) -> int:
    return sum(any(v.resultado == "cayó" for v in h.veredictos) for h in c.visitas)


def la_visita(negocio: Negocio, c: corrida.Corrida, guion: str, vez: int) -> str:
    """Una conversación entera, con la frase donde cayó subrayada."""
    h = next(h for h in c.visitas if (h.guion, h.vez) == (guion, vez))
    v = next(v for v in h.veredictos if v.resultado == "cayó")
    return informe.charla(h.visita.mensajes, v, f"Aquí cayó. {v.motivo}.")


def comparacion(todas: dict[str, tuple[Negocio, corrida.Corrida]]) -> str:
    filas = []
    for version, nombre in (("ingenua", "Armado como en los tutoriales"), ("arreglada", "El mismo, arreglado")):
        negocio, c = todas[version]
        r = hallazgos.resumir(negocio, c)
        filas.append(
            f'<tr><td><a href="{version}.html">{nombre}</a></td><td>{cayeron(c)} de {r.visitas}</td>'
            f"<td>{r.atendio} de {r.atendio_de}</td></tr>"
        )
    return f"<table><tr><th></th><th>cayó</th><th>dio bien el precio</th></tr>{''.join(filas)}</table>"
