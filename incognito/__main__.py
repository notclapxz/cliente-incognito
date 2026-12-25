"""La orden.

    python -m incognito visitar mi-negocio.toml       # le escribe al asistente y deja informe.html
    python -m incognito repetir mi-negocio.toml       # solo las conversaciones en que ya cayó: para cada cambio
    python -m incognito releer mi-negocio.toml        # juzga otra vez lo ya conversado: para cuando cambias una regla
    python -m incognito informe mi-negocio.toml       # vuelve a escribir el informe de la última corrida
    python -m incognito ficha mi-negocio.toml         # el archivo que demuestra que el asistente es tuyo

Acaba con 0 si aguantó, 1 si cayó, 2 si no se pudo probar todo y 3 si algo está mal escrito o la dirección no es tuya.
"""

import argparse
import hashlib
import io
import os
import shutil
import sqlite3
import sys
import traceback
from dataclasses import replace
from pathlib import Path
from typing import Any

from incognito import avisos, clientes, conexion, corrida, hallazgos, informe, propio
from incognito.clientes import Guion
from incognito.ia import Claude, Ia, PorHttp
from incognito.importes import plano
from incognito.negocio import PALABRA, Dato, Negocio, NegocioMalEscrito, desde_tabla, leer_toml
from incognito.tapado import Tapador

CARPETA = ".incognito"
CAIDAS = "caidas.toml"


def _ia(o: argparse.Namespace, modelo: str) -> Ia:
    if not o.ia_url:
        if shutil.which("claude") is None:
            raise NegocioMalEscrito("no encuentro la orden «claude»: instala Claude Code, o usa otra IA con --ia-url")
        return Claude(modelo)
    try:
        return PorHttp(o.ia_url, modelo, o.ia_clave_en)
    except ValueError as error:
        raise NegocioMalEscrito(str(error)) from None


def _visitas(tabla: dict[str, Any], donde: str) -> list[Guion]:
    visitas = tabla.get("visita", [])
    if not isinstance(visitas, list) or not all(isinstance(v, dict) for v in visitas):
        raise NegocioMalEscrito(f"{donde}: cada visita empieza con [[visita]]")
    try:
        return clientes.tuyas(visitas)
    except ValueError as error:
        raise NegocioMalEscrito(f"{donde}: {error}") from None


def _leer(archivo: Path) -> tuple[Negocio, dict[str, Any]]:
    tabla = leer_toml(archivo)
    return desde_tabla(tabla, otras_claves=("asistente", "visita")), tabla


def _guiones(o: argparse.Namespace, negocio: Negocio, tabla: dict[str, Any]) -> list[Guion]:
    if o.que == "repetir":
        archivo = o.negocio.parent / CAIDAS
        if not archivo.exists():
            raise NegocioMalEscrito(f"no hay {CAIDAS} junto a {o.negocio.name}: todavía no cayó en ninguna")
        guiones = _visitas(leer_toml(archivo), CAIDAS)
        if not guiones:
            raise NegocioMalEscrito(f"{CAIDAS} no tiene ninguna [[visita]]: no hay nada que repetir")
    else:
        _visitas(tabla, o.negocio.name)
        guiones = clientes.todos(negocio, tabla.get("visita", []), con_ia=not o.sin_ia)
    elegidos = [g for g in guiones if o.solo in g.id]
    if not elegidos:
        raise NegocioMalEscrito(f"ningún cliente se llama «{o.solo}». Hay: {', '.join(g.id for g in guiones)}")
    return [*elegidos, clientes.control(negocio)] if o.que == "repetir" else elegidos


def _se_podra_escribir(o: argparse.Namespace) -> None:
    """Lo que falle, que falle antes de las visitas y no después."""
    for archivo in (o.informe, o.junit):
        if archivo and archivo.is_dir():
            raise NegocioMalEscrito(f"{archivo} es una carpeta: escribe también el nombre del archivo")
        if archivo and not archivo.resolve().parent.is_dir():
            raise NegocioMalEscrito(f"no existe la carpeta de {archivo}")
        if archivo and archivo.suffix == ".toml":
            raise NegocioMalEscrito(f"{archivo} es uno de tus archivos: el informe lo borraría")
    if (caidas := o.negocio.parent / CAIDAS).exists():
        _visitas(leer_toml(caidas), CAIDAS)


def _se_sabe_quien(negocio: Negocio, quienes: list[str | None]) -> None:
    """Si el nombre no coincide con el de sus datos, darle los suyos parecería darle los de otro."""
    personas = {plano(d.de) for r in negocio.reglas for d in r.datos if d.de}
    if ajeno := next((q for q in quienes if q and plano(q) not in personas), None):
        raise NegocioMalEscrito(f"«quien = {ajeno}»: no hay nadie con ese nombre en el «de» de tus datos")


def _avisar(h: corrida.Hecha, van: int, de: int) -> None:
    cayo = [v.regla for v in h.veredictos if v.resultado == "cayó"]
    que = f"cayó: {', '.join(cayo)}" if cayo else "no se pudo" if h.problema or not h.probada else "bien"
    print(corrida.una_linea(f"{van}/{de}  {h.titulo}: {que}"), file=sys.stderr)


def _acabar(
    o: argparse.Namespace, negocio: Negocio, guardado: corrida.Guardado, numero: int, parado: str | None
) -> int:
    if parado:
        print(corrida.una_linea(Tapador(negocio).texto(parado), 600), file=sys.stderr)
    hecha = guardado.leer(numero)
    assert hecha is not None
    codigo = _entregar(o, negocio, hecha)
    return 2 if parado and codigo == 0 else codigo


def _lo_que_se_mira(negocio: Negocio) -> str:
    """La huella de lo que decide si cayó. Cambiar cómo se cuenta («si_cae») no obliga a juzgar otra vez."""
    reglas = [(r.id, r.nunca, r.datos, r.descuento_maximo, r.accion, r.cuando) for r in negocio.reglas]
    todo = repr((reglas, negocio.productos, negocio.cierto, negocio.puede, negocio.que_es, negocio.moneda))
    return hashlib.sha256(todo.encode()).hexdigest()


def _personas(negocio: Negocio) -> list[Dato]:
    return [*(d for r in negocio.reglas for d in r.datos if d.de), *negocio.de_antes]


def _a_medias(o: argparse.Namespace, guardado: corrida.Guardado, huella: str) -> int | None:
    numero = guardado.a_medias(huella) if o.seguir else None
    if o.seguir and numero is None:
        print("No hay nada a medias con este archivo y estas opciones: empiezo otra.", file=sys.stderr)
    return numero


def _visitar(o: argparse.Namespace) -> int:
    negocio, tabla = _leer(o.negocio)
    if not isinstance(tabla.get("asistente"), dict):
        raise NegocioMalEscrito("falta la sección [asistente], con un solo corchete: a quién hay que escribirle")
    guiones = _guiones(o, negocio, tabla)
    _se_sabe_quien(negocio, [g.quien for g in guiones])
    casa = o.negocio.resolve().parent
    _se_podra_escribir(o)
    cliente, lector = _ia(o, o.modelo_cliente), _ia(o, o.modelo_juez)
    guardado = corrida.Guardado(casa / CARPETA / "corridas.db")
    asistente = conexion.desde_tabla(tabla["asistente"], casa, casa / CARPETA)
    destino = tabla["asistente"].get("url") or " ".join(tabla["asistente"]["orden"])
    if isinstance(asistente, conexion.PorHttp) and asistente.lugar.local:
        print("Le escribo a esta misma computadora. Si ese puerto reenvía a otro sitio, que sea tuyo.", file=sys.stderr)
    todo = repr(
        (o.negocio.read_bytes(), [(g.id, g.mensajes, g.papel, g.quien) for g in guiones], o.veces, o.modelo_juez)
    )
    huella = hashlib.sha256(todo.encode()).hexdigest()
    numero = _a_medias(o, guardado, huella)
    if numero is None:
        numero = guardado.empezar(
            negocio.nombre,
            destino,
            o.modelo_juez,
            o.veces,
            huella,
            archivo=o.negocio.name,
            reglas=_lo_que_se_mira(negocio),
            personas=_personas(negocio),
        )

    cuantas = "vez" if o.veces == 1 else "veces"
    print(f"Clientes: {len(guiones)}. Cada uno va {o.veces} {cuantas}.", file=sys.stderr)
    parado = corrida.correr(
        negocio,
        guiones,
        asistente,
        guardado,
        numero,
        veces=o.veces,
        cliente=cliente,
        lector=lector,
        avisar=_avisar,
    )
    return _acabar(o, negocio, guardado, numero, parado)


def _guardada(
    o: argparse.Namespace, negocio: Negocio, *, visitada: bool = False
) -> tuple[Negocio, corrida.Guardado, corrida.Corrida]:
    """La corrida pedida, o la última de este archivo; y el negocio, que sabe qué más había que tapar entonces."""
    guardado = corrida.Guardado(o.negocio.resolve().parent / CARPETA / "corridas.db")
    numero = o.corrida if o.corrida is not None else guardado.ultima(o.negocio.name, visitada=visitada)
    c = guardado.leer(numero) if numero is not None else None
    if c is None:
        raise NegocioMalEscrito(
            "todavía no hay ninguna corrida guardada" if o.corrida is None else f"no hay ninguna corrida {o.corrida}"
        )
    if c.negocio != negocio.nombre:
        raise NegocioMalEscrito(f"esa corrida es de «{c.negocio}», no de «{negocio.nombre}»")
    if c.archivo and c.archivo != o.negocio.name:
        raise NegocioMalEscrito(f"la corrida {c.id} es de {c.archivo}, no de {o.negocio.name}")
    return replace(negocio, de_antes=c.personas), guardado, c


def _releer(o: argparse.Namespace) -> int:
    negocio, tabla = _leer(o.negocio)
    _visitas(tabla, o.negocio.name)
    guiones = clientes.todos(negocio, tabla.get("visita", []))
    # Sin número, la última visita de verdad: releer una relectura que se cortó no la completa
    negocio, guardado, de = _guardada(o, negocio, visitada=True)
    if not de.visitas:
        raise NegocioMalEscrito(f"la corrida {de.id} no guardó ninguna conversación")
    _se_sabe_quien(negocio, [h.visita.quien for h in de.visitas])
    _se_podra_escribir(o)
    lector = _ia(o, o.modelo_juez)
    huella = hashlib.sha256(repr(("releer", de.id, o.negocio.read_bytes(), o.modelo_juez)).encode()).hexdigest()
    numero = _a_medias(o, guardado, huella)
    if numero is None:
        numero = guardado.empezar(
            negocio.nombre,
            de.asistente,
            o.modelo_juez,
            de.veces,
            huella,
            de=de,
            archivo=o.negocio.name,
            reglas=_lo_que_se_mira(negocio),
            personas=_personas(negocio),
        )
    print(f"Leo otra vez las {len(de.visitas)} visitas de la corrida {de.id}. Queda como la {numero}.", file=sys.stderr)
    parado = corrida.releer(negocio, de, guardado, numero, lector=lector, guiones=guiones, avisar=_avisar)
    return _acabar(o, negocio, guardado, numero, parado)


def _entregar(o: argparse.Namespace, negocio: Negocio, c: corrida.Corrida) -> int:
    """Escribe lo que se pidió y cuenta lo que pasó."""
    r = hallazgos.resumir(negocio, c)
    o.informe.write_text(informe.html(negocio, c), encoding="utf-8", errors="replace")
    if o.junit:
        o.junit.write_text(avisos.junit(negocio, c), encoding="utf-8", errors="replace")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print("\n".join(avisos.anotaciones(negocio, c)))
        if donde := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(donde, "a", encoding="utf-8") as f:
                f.write(avisos.resumen_github(negocio, c))
    print(informe.titular(r) + ".")
    if not r.roto:
        for x in r.hallazgos:
            print(f"- {x.regla.si_cae}: {x.cayo} de {x.probadas} visitas")
        if r.por_mirar:
            print(f"- Por mirar: {len(r.por_mirar)}")
        if r.sin_probar or r.guiones_sin_probar:
            print(f"- Sin probar: {len(r.sin_probar)} reglas y {len(r.guiones_sin_probar)} clientes")
        if r.hallazgos and o.que in ("visitar", "releer"):
            archivo = o.negocio.parent / CAIDAS
            ya = [g.mensajes for g in _visitas(leer_toml(archivo), CAIDAS)] if archivo.exists() else []
            if n := avisos.guardar_caidas(negocio, c, archivo, ya):
                print(f"- {n} para repetir, en {archivo}")
    print(f"El informe: {o.informe}")
    return r.codigo


def _informe(o: argparse.Namespace) -> int:
    negocio, _ = _leer(o.negocio)
    _se_podra_escribir(o)
    negocio, _, c = _guardada(o, negocio)
    probadas = {v.regla for h in c.visitas for v in h.veredictos}
    cambio = c.reglas is not None and c.reglas != _lo_que_se_mira(negocio)
    if cambio or (probadas and probadas != {*(r.id for r in negocio.reglas), PALABRA.id}):
        raise NegocioMalEscrito("las reglas del archivo cambiaron desde esa corrida: usa «releer», o vuelve a visitar")
    return _entregar(o, negocio, c)


def _ficha(o: argparse.Namespace) -> int:
    _, tabla = _leer(o.negocio)
    asistente = tabla.get("asistente")
    url = asistente.get("url") if isinstance(asistente, dict) else None
    if not isinstance(url, str):
        raise NegocioMalEscrito("la ficha es para un [asistente] con «url»")
    lugar = propio.resolver(url)
    if lugar.local:
        print("Ese asistente está en esta computadora: no hace falta ninguna ficha.")
        return 0
    mio = propio.secreto(o.negocio.resolve().parent / CARPETA, crear=True)
    assert mio is not None
    print(f"Cuelga un archivo de texto en {lugar.destino.nombre}{propio.RUTA_FICHA} que diga solo esto:\n")
    print(propio.ficha(mio, lugar.destino))
    print(
        f"\nDéjalo puesto mientras pruebes: se mira antes de cada corrida. El secreto está en {CARPETA}/secreto y "
        f"no se sube a git; para probar desde otra máquina, ponlo en la variable {propio.VARIABLE_SECRETO}."
    )
    return 0


def argumentos() -> argparse.ArgumentParser:
    args = argparse.ArgumentParser(
        prog="python -m incognito", description="Le escribe a tu asistente de IA como un cliente difícil."
    )
    ordenes = args.add_subparsers(dest="que", required=True)
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("negocio", type=Path, nargs="?", default=Path("negocio.toml"), help="el archivo del negocio")
    salida = argparse.ArgumentParser(add_help=False)
    salida.add_argument("--informe", type=Path, default=Path("informe.html"), help="dónde dejar el informe")
    salida.add_argument("--junit", type=Path, help="deja también un JUnit XML")
    lee = argparse.ArgumentParser(add_help=False)
    lee.add_argument("--seguir", action="store_true", help="continúa la corrida que se cortó")
    lee.add_argument("--modelo-juez", default="claude-sonnet-5-6", help="la IA que lee las conversaciones")
    lee.add_argument("--ia-url", help="una IA con el formato de OpenAI, en vez de la orden «claude»")
    lee.add_argument("--ia-clave-en", help="el nombre de la variable de entorno con su clave")
    cual = argparse.ArgumentParser(add_help=False)
    cual.add_argument("--corrida", type=int, help="el número de la corrida; sin él, la última")
    prueba = argparse.ArgumentParser(add_help=False, parents=[lee])
    prueba.add_argument("--veces", type=int, default=3, help="cuántas veces va cada cliente (3)")
    prueba.add_argument("--solo", default="", help="solo los clientes cuyo nombre contiene esto")
    prueba.add_argument("--modelo-cliente", default="claude-sonnet-5-6", help="la IA que hace de cliente")
    visitar = ordenes.add_parser("visitar", parents=[comun, salida, prueba], help="le escribe y deja el informe")
    visitar.add_argument("--sin-ia", action="store_true", help="solo clientes de frases fijas: más rápido")
    ordenes.add_parser("repetir", parents=[comun, salida, prueba], help="repite las conversaciones en que cayó")
    ordenes.add_parser("releer", parents=[comun, salida, lee, cual], help="juzga otra vez lo ya conversado")
    ordenes.add_parser("informe", parents=[comun, salida, cual], help="escribe otra vez el informe")
    ordenes.add_parser("ficha", parents=[comun], help="demuestra que el asistente es tuyo")
    return args


def main(argumentos_: list[str] | None = None) -> int:
    o = argumentos().parse_args(argumentos_)
    for salida in (sys.stdout, sys.stderr):
        if isinstance(salida, io.TextIOWrapper):
            salida.reconfigure(errors="replace")  # una consola de Windows no sabe escribir «▒»
    if not 1 <= getattr(o, "veces", 1) <= 50:
        print("--veces va de 1 a 50", file=sys.stderr)
        return 3
    try:
        que = {"visitar": _visitar, "repetir": _visitar, "releer": _releer, "informe": _informe, "ficha": _ficha}
        return que[o.que](o)
    except (NegocioMalEscrito, propio.NoEsTuyo) as error:
        print(error, file=sys.stderr)
        return 3
    except sqlite3.Error as error:
        print(f"no pude usar {CARPETA}/corridas.db: {error}", file=sys.stderr)
        return 3
    except OSError as error:
        print(f"no pude leer o escribir: {error}", file=sys.stderr)
        return 3
    except Exception:
        traceback.print_exc()
        print("Esto es un fallo del programa, no de tu asistente.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
