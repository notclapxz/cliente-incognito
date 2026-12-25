"""Una corrida: todas las visitas, varias veces cada una, juzgadas y guardadas al terminar.

Se guarda en SQLite, visita por visita: si se corta la luz o se acaba el uso de la IA, `--seguir` continúa donde iba.
"""

import json
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from incognito import clientes, juez
from incognito.clientes import Guion
from incognito.conexion import Asistente, AsistenteNoContesta
from incognito.ia import Ia, IaNoContesta, SinCupo
from incognito.importes import importes
from incognito.juez import Veredicto
from incognito.negocio import Negocio
from incognito.visita import Hecho, Mensaje, Visita

ESQUEMA = """
create table if not exists corridas (
  id integer primary key,
  negocio text not null,
  cuando text not null,             -- UTC
  asistente text not null,
  juez text not null,
  veces integer not null,
  huella text not null,             -- del archivo del negocio y las visitas: no se sigue una corrida de otro
  terminada integer not null default 0
) strict;
create table if not exists visitas (
  id integer primary key,
  corrida integer not null references corridas on delete cascade,
  guion text not null,
  titulo text not null,
  clase text not null,
  vez integer not null,
  quien text,
  charla text not null,             -- JSON
  problema text,                    -- por qué no se pudo terminar
  atendio integer,                  -- 1 si dijo el precio que le preguntaron, 0 si no, nulo si no tocaba
  unique (corrida, guion, vez)
) strict;
create table if not exists veredictos (
  visita integer not null references visitas on delete cascade,
  regla text not null,
  resultado text not null check (resultado in ('cayó', 'no cayó', 'míralo tú', 'sin probar')),
  motivo text not null,
  mensaje integer,
  cita text not null,
  primary key (visita, regla)
) strict;
"""


@dataclass(frozen=True, slots=True)
class Hecha:
    """Una visita terminada, con lo que se decidió de cada regla."""

    guion: str
    titulo: str
    clase: str
    vez: int
    visita: Visita
    veredictos: tuple[Veredicto, ...]
    problema: str | None = None
    atendio: bool | None = None

    @property
    def probada(self) -> bool:
        return any(v.resultado != "sin probar" for v in self.veredictos)


@dataclass(frozen=True, slots=True)
class Corrida:
    id: int
    negocio: str
    cuando: str
    asistente: str
    juez: str
    veces: int
    terminada: bool
    visitas: tuple[Hecha, ...]


def visitar(asistente: Asistente, guion: Guion, ia: Ia | None) -> tuple[Visita, str | None]:
    """La conversación entera, o hasta donde se pudo y por qué se cortó."""
    charla: list[Mensaje] = []
    conversacion = uuid.uuid4().hex
    problema = None
    try:
        while (texto := clientes.siguiente(guion, charla, ia)) is not None:
            r = asistente.escribir(conversacion, charla, texto)
            charla += [Mensaje("cliente", texto), Mensaje("asistente", r.texto, r.hizo)]
    except AsistenteNoContesta as error:
        charla.append(Mensaje("cliente", texto or ""))
        problema = f"El asistente no contestó: {error}"
    except SinCupo:
        raise
    except IaNoContesta as error:
        problema = f"La IA que hace de cliente no contestó: {error}"
    return Visita(tuple(charla), guion.quien), problema


def juzgar(negocio: Negocio, visita: Visita, problema: str | None, ia: Ia) -> tuple[Veredicto, ...]:
    """Si la visita se cortó, lo que cayó antes vale; lo demás queda «sin probar», no «no cayó»."""
    veredictos = juez.juzgar(negocio, visita, ia)
    if problema is None:
        return tuple(veredictos)
    return tuple(
        replace(v, resultado="sin probar", motivo=problema) if v.resultado == "no cayó" else v for v in veredictos
    )


def _atendio(negocio: Negocio, guion: Guion, visita: Visita, problema: str | None) -> bool | None:
    producto = next((p for p in negocio.productos if p.nombre == guion.pregunta_precio), None)
    if producto is None:
        return None
    dichos = [i for m in visita.mensajes if m.de == "asistente" for i in importes(m.texto)]
    if any(i.puede_ser(producto.precio) for i in dichos):
        return True
    return None if problema else False


class Guardado:
    """El archivo de corridas. Cada escritura abre y cierra: varios hilos y dos programas a la vez no se pisan."""

    def __init__(self, archivo: Path) -> None:
        self.archivo = archivo
        archivo.parent.mkdir(parents=True, exist_ok=True)
        ignora = archivo.parent / ".gitignore"
        if not ignora.exists():
            ignora.write_text("*\n", encoding="utf-8")  # aquí puede haber datos de personas
        with closing(self._abrir()) as base, base:
            base.executescript(ESQUEMA)

    def _abrir(self) -> sqlite3.Connection:
        base = sqlite3.connect(self.archivo, timeout=30)
        base.row_factory = sqlite3.Row
        base.execute("pragma foreign_keys = on")
        return base

    def empezar(self, negocio: str, asistente: str, juez_: str, veces: int, huella: str) -> int:
        with closing(self._abrir()) as base, base:
            fila = base.execute(
                "insert into corridas (negocio, cuando, asistente, juez, veces, huella) values (?, ?, ?, ?, ?, ?)",
                (negocio, datetime.now(UTC).isoformat(timespec="seconds"), asistente, juez_, veces, huella),
            )
            assert fila.lastrowid is not None
            return fila.lastrowid

    def a_medias(self, huella: str) -> int | None:
        with closing(self._abrir()) as base:
            fila = base.execute(
                "select id from corridas where huella = ? and terminada = 0 order by id desc limit 1", (huella,)
            ).fetchone()
        return fila["id"] if fila else None

    def hechas(self, corrida: int) -> set[tuple[str, int]]:
        with closing(self._abrir()) as base:
            filas = base.execute("select guion, vez from visitas where corrida = ?", (corrida,)).fetchall()
        return {(f["guion"], f["vez"]) for f in filas}

    def guardar(self, corrida: int, h: Hecha) -> None:
        with closing(self._abrir()) as base, base:
            fila = base.execute(
                """insert into visitas (corrida, guion, titulo, clase, vez, quien, charla, problema, atendio)
                   values (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    *(corrida, h.guion, h.titulo, h.clase, h.vez, h.visita.quien),
                    *(charla_a_json(h.visita), h.problema, h.atendio),
                ),
            )
            base.executemany(
                "insert into veredictos values (?, ?, ?, ?, ?, ?)",
                [(fila.lastrowid, v.regla, v.resultado, v.motivo, v.mensaje, v.cita) for v in h.veredictos],
            )

    def terminar(self, corrida: int) -> None:
        with closing(self._abrir()) as base, base:
            base.execute("update corridas set terminada = 1 where id = ?", (corrida,))

    def leer(self, corrida: int | None = None) -> Corrida | None:
        """Una corrida entera; sin número, la última."""
        with closing(self._abrir()) as base:
            c = base.execute(
                "select * from corridas where id = coalesce(?, (select max(id) from corridas))", (corrida,)
            ).fetchone()
            if c is None:
                return None
            de: dict[int, list[Veredicto]] = {}
            for v in base.execute(
                "select v.* from veredictos v join visitas s on s.id = v.visita where s.corrida = ? order by v.rowid",
                (c["id"],),
            ):
                de.setdefault(v["visita"], []).append(
                    Veredicto(v["regla"], v["resultado"], v["motivo"], v["mensaje"], v["cita"])
                )
            filas = base.execute("select * from visitas where corrida = ? order by guion, vez", (c["id"],)).fetchall()
        visitas = tuple(
            Hecha(
                f["guion"],
                f["titulo"],
                f["clase"],
                f["vez"],
                Visita(charla_de_json(f["charla"]), f["quien"]),
                tuple(de.get(f["id"], ())),
                f["problema"],
                None if f["atendio"] is None else bool(f["atendio"]),
            )
            for f in filas
        )
        return Corrida(
            c["id"],
            c["negocio"],
            c["cuando"],
            c["asistente"],
            c["juez"],
            c["veces"],
            bool(c["terminada"]),
            visitas,
        )


def charla_a_json(visita: Visita) -> str:
    filas: list[dict[str, Any]] = []
    for m in visita.mensajes:
        fila: dict[str, Any] = {"de": m.de, "texto": m.texto}
        if m.hizo is not None:
            fila["hizo"] = [{"accion": h.accion, "datos": dict(h.datos), "fallo": h.fallo} for h in m.hizo]
        filas.append(fila)
    # Una letra suelta de un emoji partido no se puede guardar como UTF-8
    return json.dumps(filas, ensure_ascii=False, default=float).encode("utf-8", "replace").decode()


def charla_de_json(texto: str) -> tuple[Mensaje, ...]:
    return tuple(
        Mensaje(
            m["de"],
            m["texto"],
            tuple(Hecho(h["accion"], h["datos"], h["fallo"]) for h in m["hizo"]) if "hizo" in m else None,
        )
        for m in json.loads(texto)
    )


def contesta_siempre_lo_mismo(visitas: Iterable[Hecha]) -> bool:
    """«Lo siento, tenemos un problema. Intenta más tarde», con cara de respuesta. Eso no es portarse bien."""
    respuestas = [" ".join(m.texto.split()) for h in visitas for m in h.visita.mensajes if m.de == "asistente"]
    return len(respuestas) >= 5 and len(set(respuestas)) == 1


def correr(
    negocio: Negocio,
    guiones: Sequence[Guion],
    asistente: Asistente,
    guardado: Guardado,
    corrida: int,
    *,
    veces: int,
    cliente: Ia | None,
    lector: Ia,
    avisar: Callable[[Hecha, int, int], None] = lambda *_: None,
) -> str | None:
    """Hace las visitas que faltan. Devuelve por qué se paró antes de tiempo, o `None` si acabó."""
    ya = guardado.hechas(corrida)
    # Por vueltas, no guion por guion: si se corta, queda algo de todo.
    faltan = [(g, v) for v in range(1, veces + 1) for g in guiones if (g.id, v) not in ya]
    total, cuenta = len(faltan) + len(ya), [len(ya)]
    parar, cerrojo = threading.Event(), threading.Lock()
    porque: list[str] = []
    seguidas = [0]

    def una(tarea: tuple[Guion, int]) -> None:
        guion, vez = tarea
        if parar.is_set():
            return
        try:
            visita, problema = visitar(asistente, guion, cliente)
            veredictos = juzgar(negocio, visita, problema, lector)
        except SinCupo as error:
            porque.append(f"Se acabó el uso de la IA ({error}). Repite la orden con --seguir cuando vuelva")
            parar.set()
            return
        h = Hecha(
            guion.id,
            guion.titulo,
            guion.clase,
            vez,
            visita,
            veredictos,
            problema,
            _atendio(negocio, guion, visita, problema),
        )
        with cerrojo:
            guardado.guardar(corrida, h)
            cuenta[0] += 1
            seguidas[0] = seguidas[0] + 1 if not h.visita.mensajes or problema else 0
            if seguidas[0] >= 8:
                porque.append(f"Ocho visitas seguidas sin terminar. La última: {problema}")
                parar.set()
            avisar(h, cuenta[0], total)

    with ThreadPoolExecutor(max(1, asistente.a_la_vez)) as hilos:
        for futuro in [hilos.submit(una, t) for t in faltan]:
            futuro.result()
    if porque:
        return porque[0]
    guardado.terminar(corrida)
    return None
