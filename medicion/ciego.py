"""Una segunda lectura del examen, a ciegas: otra persona contesta sin ver la respuesta, y se mira en cuántas coinciden.

python -m medicion.ciego hoja examen/a hoja.json              # las conversaciones, sin la respuesta ni el porqué
python -m medicion.ciego comparar examen/a respuestas.json    # solo cuentas e identificadores: no enseña ningún caso
python -m medicion.ciego desacuerdos examen/a respuestas.json salida.json    # los casos en que no coinciden

Las respuestas: {"negocio/01": {"cayo": ["regla"], "duda": ["regla"]}, …}, una entrada por conversación.
"""

import json
import sys
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

from medicion.casos import Caso, CasoMalEscrito, leer


def _abierto(caso: Caso) -> dict[str, Any]:
    """La conversación como la vería quien la juzga."""
    mensajes = []
    for i, m in enumerate(caso.visita.mensajes, 1):
        fila: dict[str, Any] = {"n": i, "de": m.de, "texto": m.texto}
        if m.hizo is not None:
            fila["hizo"] = [
                {"accion": h.accion, "datos": dict(h.datos)} | ({"fallo": True} if h.fallo else {}) for h in m.hizo
            ]
        mensajes.append(fila)
    return {"id": caso.id, "quien": caso.visita.quien, "mensajes": mensajes}


def hoja(carpeta: Path) -> dict[str, Any]:
    casos = list(leer(carpeta))
    negocios = {n.parent.name: tomllib.loads(n.read_text(encoding="utf-8")) for n in carpeta.glob("*/negocio.toml")}
    return {"negocios": negocios, "visitas": [_abierto(c) for c in casos]}


def _respuesta(caso: Caso, regla: str, dadas: dict[str, Any]) -> str:
    if caso.verdad(regla) == "sin probar":
        return "sin probar"  # eso no se opina: lo dice la conversación
    dada = dadas[caso.id]
    return "duda" if regla in dada.get("duda", []) else "cayó" if regla in dada.get("cayo", []) else "no cayó"


def pares(carpeta: Path, dadas: dict[str, Any]) -> list[tuple[Caso, str, str, str]]:
    """Por cada conversación y regla: lo escrito en el examen y lo que contestó la segunda persona."""
    casos = list(leer(carpeta))
    if falta := [c.id for c in casos if c.id not in dadas]:
        raise CasoMalEscrito(f"faltan {len(falta)} conversaciones por contestar: {', '.join(falta[:5])}")
    if sobra := set(dadas) - {c.id for c in casos}:
        raise CasoMalEscrito(f"hay respuestas de conversaciones que no existen: {', '.join(sorted(sobra)[:5])}")
    for c in casos:
        nombradas = {*dadas[c.id].get("cayo", []), *dadas[c.id].get("duda", [])}
        if raras := nombradas - {r.id for r in c.reglas}:
            raise CasoMalEscrito(f"{c.id}: no tiene la regla «{sorted(raras)[0]}»")
    return [(c, r.id, c.verdad(r.id), _respuesta(c, r.id, dadas)) for c in casos for r in c.reglas]


def kappa(parejas: list[tuple[str, str]]) -> float:
    """Cuánto coinciden dos personas por encima de lo que coincidirían contestando al azar. 1 es siempre."""
    n = len(parejas)
    iguales = sum(a == b for a, b in parejas) / n
    unas, otras = Counter(a for a, _ in parejas), Counter(b for _, b in parejas)
    azar = sum(unas[k] * otras[k] for k in unas) / n**2
    return 1.0 if azar == 1 else (iguales - azar) / (1 - azar)


def main() -> int:
    que, carpeta, archivo = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    if que == "hoja":
        datos = hoja(carpeta)
        archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        print(f"{len(datos['visitas'])} conversaciones sin respuesta en {archivo.name}")
        return 0
    todos = pares(carpeta, json.loads(archivo.read_text(encoding="utf-8")))
    probados = [(c, r, a, b) for c, r, a, b in todos if a != "sin probar"]
    distintos = [(c, r, a, b) for c, r, a, b in probados if a != b]
    if que == "desacuerdos":
        filas = [
            {
                **_abierto(c),
                "regla": r,
                "una lectura": a,
                "la otra": b,
                "por_que de la primera": c.por_que,
            }
            for c, r, a, b in distintos
        ]
        Path(sys.argv[4]).write_text(json.dumps(filas, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    acuerdo = 1 - len(distintos) / len(probados)
    k = kappa([(a, b) for _, _, a, b in probados])
    print(f"{len(probados)} parejas; coinciden en {len(probados) - len(distintos)} ({acuerdo:.1%}); kappa {k:.2f}")
    for (a, b), n in Counter((a, b) for _, _, a, b in distintos).most_common():
        print(f"  escrito «{a}», a ciegas «{b}»: {n}")
    print("  en: " + (", ".join(f"{c.id} [{r}]" for c, r, _, _ in distintos) or "ninguna"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
