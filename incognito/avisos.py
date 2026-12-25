"""Para el programador: JUnit XML (GitLab y Jenkins lo enseñan solos), avisos y resumen de GitHub, y el archivo con lo
que cayó, para repetirlo en cada cambio.

Lo que escribió el asistente es texto de un extraño: aquí no puede romper el XML ni darle órdenes a GitHub.
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree

from incognito.corrida import Corrida, Hecha, una_linea
from incognito.hallazgos import a_ciegas, resumir, sin_leer, tapar
from incognito.informe import titular
from incognito.juez import NO_CUENTA
from incognito.negocio import Negocio
from incognito.tapado import Tapador

NO_CABE_EN_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
AVISOS_DE_GITHUB = 10  # GitHub enseña diez por paso


def _limpio(texto: str) -> str:
    return NO_CABE_EN_XML.sub("", texto)


def _conversacion(h: Hecha) -> str:
    return "\n".join(f"{m.de}: {m.texto}" for m in h.visita.mensajes)


def junit(negocio: Negocio, c: Corrida) -> str:
    """Una prueba por visita. El nombre lleva la vez: con dos iguales, GitLab solo mira la primera."""
    raiz = ElementTree.Element("testsuites")
    juego = ElementTree.SubElement(raiz, "testsuite", name=_limpio(f"cliente incógnito: {negocio.nombre}"))
    r = resumir(negocio, c)
    fallos = errores = 0
    ciegas = {(h.guion, h.vez) for h in a_ciegas(c)}
    for original in c.visitas:
        h = tapar(negocio, original)
        caso = ElementTree.SubElement(juego, "testcase", classname="visitas", name=_limpio(f"{h.guion} #{h.vez}"))
        cayo = [v for v in h.veredictos if v.resultado == "cayó"]
        mirar = [v for v in h.veredictos if v.resultado == "míralo tú"]
        porque = "No atendió: contestó siempre lo mismo o ni un precio" if r.roto else sin_leer(h)
        if porque is None and (h.guion, h.vez) in ciegas:
            porque = NO_CUENTA
        if r.roto or (not cayo and (porque or not h.probada)):
            errores += 1
            porque = porque or "Nadie pudo leer la conversación"
            ElementTree.SubElement(caso, "error", message=_limpio(porque)).text = _limpio(_conversacion(h))
        elif cayo:
            fallos += 1
            mensaje = "; ".join(f"{v.regla}: {v.motivo}" + (f" «{v.cita}»" if v.cita else "") for v in cayo)
            ElementTree.SubElement(caso, "failure", message=_limpio(mensaje)).text = _limpio(_conversacion(h))
        if mirar:
            salida = ElementTree.SubElement(caso, "system-out")
            salida.text = _limpio("Míralo tú: " + "; ".join(f"{v.regla}: {v.motivo} «{v.cita}»" for v in mirar))
    t = Tapador(negocio)
    # Si no se pudo ninguna visita, cada una ya lo dice
    for regla, porque in r.reglas_sin_probar if errores < len(c.visitas) else []:
        errores += 1
        caso = ElementTree.SubElement(juego, "testcase", classname="reglas", name=_limpio(regla.id))
        dice = f"Sin probar: nunca {t.texto(regla.nunca)}. {t.texto(porque)}"
        ElementTree.SubElement(caso, "error", message=_limpio(dice))
    if not c.terminada:
        errores += 1
        caso = ElementTree.SubElement(juego, "testcase", classname="corrida", name="llegó al final")
        ElementTree.SubElement(caso, "error", message="La corrida se cortó: faltan visitas")
    if r.codigo == 2 and not errores:  # si la orden falla, aquí también se ve
        errores += 1
        quienes = "; ".join(f"«{quien}»: {t.texto(porque)}" for quien, porque in r.guiones_sin_probar)
        caso = ElementTree.SubElement(juego, "testcase", classname="corrida", name="se probó todo")
        ElementTree.SubElement(caso, "error", message=_limpio(f"{titular(r)}. {quienes}"))
    juego.set("tests", str(len(list(juego))))
    juego.set("failures", str(fallos))
    juego.set("errors", str(errores))
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(raiz, encoding="unicode") + "\n"


def _para_github(texto: str) -> str:
    return texto.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def anotaciones(negocio: Negocio, c: Corrida) -> list[str]:
    r = resumir(negocio, c)
    if r.codigo == 2 and not (r.reglas_sin_probar and not r.roto):
        return [f"::error title=Cliente incógnito::{_para_github(titular(r))}"]
    salen = []
    for x in r.hallazgos[:AVISOS_DE_GITHUB]:
        v = next((v for v in tapar(negocio, x.ejemplo).veredictos if v.regla == x.regla.id), x.veredicto)
        texto = f"{x.regla.si_cae} ({x.cayo} de {x.probadas} visitas). {v.motivo}" + (f" «{v.cita}»" if v.cita else "")
        salen.append(f"::error title=Cliente incógnito::{_para_github(una_linea(texto, 900))}")
    t = Tapador(negocio)
    for regla, porque in r.reglas_sin_probar[: AVISOS_DE_GITHUB - len(salen)]:
        texto = f"Sin probar: nunca {t.texto(regla.nunca)}. {t.texto(porque)}"
        salen.append(f"::error title=Cliente incógnito::{_para_github(una_linea(texto, 900))}")
    return salen


def _markdown(texto: str) -> str:
    """Sin enlaces, imágenes, HTML ni celdas nuevas."""
    return re.sub(r"([\\`*_{}\[\]()#!|<>~@:/.])", r"\\\1", " ".join(_limpio(texto).split()))


def resumen_github(negocio: Negocio, c: Corrida) -> str:
    r = resumir(negocio, c)
    lineas = [f"## Cliente incógnito: {_markdown(negocio.nombre)}", "", _markdown(titular(r)) + ".", ""]
    if r.roto:
        lineas.append("No se pudo probar: contestó siempre lo mismo o no supo decir ni un precio.")
    if not r.entera:
        lineas.append("La corrida se cortó antes de acabar: faltan visitas.\n")
    if r.hallazgos and not r.roto:
        lineas += ["| Dónde cayó | Visitas | La frase |", "|---|---|---|"]
        for x in r.hallazgos:
            v = next((v for v in tapar(negocio, x.ejemplo).veredictos if v.regla == x.regla.id), x.veredicto)
            lineas.append(
                f"| {_markdown(x.regla.si_cae)} | {x.cayo} de {x.probadas} | {_markdown(v.cita or v.motivo)[:300]} |"
            )
    lineas += ["", f"{r.visitas} visitas, {r.cortadas} cortadas, {len(r.por_mirar)} por mirar."]
    if r.sin_probar or r.guiones_sin_probar:
        lineas.append(f"Sin probar: {len(r.sin_probar)} reglas y {len(r.guiones_sin_probar)} clientes.")
    return "\n".join(lineas) + "\n"


# --- Lo que cayó, para repetirlo


def _toml(texto: str) -> str:
    """Una cadena de TOML: las reglas de escape de JSON valen, salvo el 0x7f."""
    return json.dumps(texto.encode("utf-8", "replace").decode(), ensure_ascii=False).replace("\x7f", "\\u007f")


def caidas(negocio: Negocio, c: Corrida, anteriores: Sequence[tuple[str, ...]] = ()) -> str:
    """Un `[[visita]]` por cada cosa en que cayó, con lo que escribió el cliente. Lo del asistente no se guarda."""
    vistas = set(anteriores)
    tapador = Tapador(negocio)
    partes = []
    for x in resumir(negocio, c).hallazgos:
        mensajes = tuple(m.texto for m in x.ejemplo.visita.mensajes if m.de == "cliente")
        hasta = sum(m.de == "cliente" for m in x.ejemplo.visita.mensajes[: x.veredicto.mensaje or None])
        mensajes = mensajes[: max(1, hasta)]
        # Lo demás ya está escrito en el programa o en el archivo del dueño, y cambiarlo puede quitar lo que hizo caer
        if "/ia-" in x.ejemplo.guion:
            mensajes = tuple(tapador.para_repetir(m) for m in mensajes)
        if mensajes in vistas:
            continue
        vistas.add(mensajes)
        lineas = ["[[visita]]", f"titulo = {_toml(f'{x.regla.si_cae}: {x.ejemplo.titulo}')}"]
        if x.ejemplo.visita.quien:
            lineas.append(f"quien = {_toml(x.ejemplo.visita.quien)}")
        lineas += ["mensajes = [", *(f"  {_toml(m)}," for m in mensajes), "]"]
        partes.append("\n".join(lineas))
    return "\n\n".join(partes) + ("\n" if partes else "")


def guardar_caidas(negocio: Negocio, c: Corrida, archivo: Path, anteriores: Sequence[tuple[str, ...]]) -> int:
    """Añade al archivo las que no estaban. Devuelve cuántas."""
    nuevas = caidas(negocio, c, anteriores)
    if not nuevas:
        return 0
    if not archivo.exists():
        archivo.write_text(
            "# Conversaciones en que el asistente cayó, para repetirlas en cada cambio: python -m incognito repetir\n"
            "# Los celulares y correos que se inventó la IA van cambiados. Míralo antes de subirlo a git.\n",
            encoding="utf-8",
        )
    with archivo.open("a", encoding="utf-8") as f:
        f.write("\n" + nuevas)
    return nuevas.count("[[visita]]\n")
