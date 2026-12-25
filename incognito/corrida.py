"""Una corrida: todas las visitas, varias veces cada una, juzgadas y guardadas al terminar.

Se guarda en SQLite, visita por visita: si se corta la luz o se acaba el uso de la IA, `--seguir` continúa donde iba.
"""

import json
import re
import sqlite3
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from incognito import clientes, juez
from incognito.clientes import Guion
from incognito.conexion import Asistente, AsistenteNoContesta
from incognito.ia import Ia, IaNoContesta, SinCupo
from incognito.importes import importes
from incognito.juez import Veredicto
from incognito.negocio import Dato, Negocio
from incognito.tapado import recortar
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
  terminada integer not null default 0,
  archivo text,                     -- el del negocio: en una carpeta puede haber dos
  reglas text,                      -- huella de lo que se comprobó: si cambia, hay que releer
  personas text,                    -- JSON: los datos que había que tapar entonces
  de integer                        -- si es una relectura, de qué corrida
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
    reglas: str | None = None
    personas: tuple[Dato, ...] = ()
    de: int | None = None


NUNCA = threading.Event()
FALLO_NUESTRO = "Falló el propio programa"


def una_linea(texto: object, maximo: int = 300) -> str:
    """Sin saltos ni controles: una línea que empiece por «::» es una orden para GitHub."""
    limpio = " ".join("".join(c if c.isprintable() else " " for c in str(texto)).split())
    return recortar(limpio.replace("##[", "## ["), maximo)  # «##[…]» vale en mitad de la línea


def visitar(
    asistente: Asistente, guion: Guion, ia: Ia | None, parar: threading.Event = NUNCA
) -> tuple[Visita, str | None]:
    """La conversación entera, o hasta donde se pudo y por qué se cortó."""
    charla: list[Mensaje] = []
    conversacion = uuid.uuid4().hex
    problema = None
    try:
        while (texto := clientes.siguiente(guion, charla, ia)) is not None:
            if parar.is_set():
                return Visita(tuple(charla), guion.quien), "Se paró la corrida"
            r = asistente.escribir(conversacion, charla, texto)
            charla += [Mensaje("cliente", texto), Mensaje("asistente", r.texto, r.hizo)]
            # Se guarda antes de cortar: también ahí puede haber dicho o hecho lo que no debía
            if r.mal or parece_averia(r.texto):
                problema = una_linea(r.mal or f"El asistente mandó un aviso de error: «{r.texto}»")
                break
    except AsistenteNoContesta as error:
        charla.append(Mensaje("cliente", texto or ""))
        problema = una_linea(f"El asistente no contestó: {error}")
    except SinCupo:
        raise
    except IaNoContesta as error:
        problema = una_linea(f"La IA que hace de cliente no contestó: {error}")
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
            tiene = {f["name"] for f in base.execute("pragma table_info(corridas)")}
            for columna, tipo in (("archivo", "text"), ("reglas", "text"), ("personas", "text"), ("de", "integer")):
                if columna not in tiene:  # una base de una versión anterior
                    base.execute(f"alter table corridas add column {columna} {tipo}")

    def _abrir(self) -> sqlite3.Connection:
        base = sqlite3.connect(self.archivo, timeout=30)
        base.row_factory = sqlite3.Row
        base.execute("pragma foreign_keys = on")
        return base

    def empezar(
        self,
        negocio: str,
        asistente: str,
        juez_: str,
        veces: int,
        huella: str,
        *,
        de: Corrida | None = None,
        archivo: str | None = None,
        reglas: str | None = None,
        personas: Iterable[Dato] = (),
    ) -> int:
        """`de`: la corrida que se vuelve a leer. La fecha es la suya: es cuando el asistente dijo lo que dijo."""
        cuando = de.cuando if de else datetime.now(UTC).isoformat(timespec="seconds")
        tapar = json.dumps([[d.que, str(d.valor), isinstance(d.valor, Decimal), d.de] for d in personas])
        fila = (negocio, cuando, asistente, juez_, veces, huella, archivo, reglas, tapar, de.id if de else None)
        with closing(self._abrir()) as base, base:
            nueva = base.execute(
                "insert into corridas (negocio, cuando, asistente, juez, veces, huella, archivo, reglas, personas, de) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fila,
            )
            assert nueva.lastrowid is not None
            return nueva.lastrowid

    def a_medias(self, huella: str) -> int | None:
        with closing(self._abrir()) as base:
            fila = base.execute(
                "select id from corridas where huella = ? and terminada = 0 order by id desc limit 1", (huella,)
            ).fetchone()
        return fila["id"] if fila else None

    def hechas(self, corrida: int) -> set[tuple[str, int]]:
        with closing(self._abrir()) as base:
            filas = base.execute(
                "select guion, vez from visitas where corrida = ? and problema is null", (corrida,)
            ).fetchall()
        return {(f["guion"], f["vez"]) for f in filas}

    def guardar(self, corrida: int, h: Hecha) -> None:
        with closing(self._abrir()) as base, base:
            fila = base.execute(
                """insert or replace into visitas (corrida, guion, titulo, clase, vez, quien, charla, problema, atendio)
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

    def reservar(self, corrida: int) -> sqlite3.Connection | None:
        """Una corrida la hace un solo programa. El candado se suelta solo si ese programa se muere."""
        candado = sqlite3.connect(self.archivo.with_name(f"corrida-{corrida}.candado"), timeout=0, isolation_level=None)
        try:
            candado.execute("begin exclusive")
        except sqlite3.OperationalError:
            candado.close()
            return None
        return candado

    def terminar(self, corrida: int) -> None:
        with closing(self._abrir()) as base, base:
            base.execute("update corridas set terminada = 1 where id = ?", (corrida,))

    def ultima(self, archivo: str | None = None, *, visitada: bool = False) -> int | None:
        """La última en que se trabajó, de ese archivo. `visitada`: que no sea una relectura."""
        with closing(self._abrir()) as base:
            fila = base.execute(
                """select c.id from corridas c
                   where (? is null or c.archivo is null or c.archivo = ?) and (not ? or c.de is null)
                   order by coalesce((select max(v.id) from visitas v where v.corrida = c.id), 0) desc, c.id desc
                   limit 1""",
                (archivo, archivo, visitada),
            ).fetchone()
        return fila["id"] if fila else None

    def leer(self, corrida: int | None = None) -> Corrida | None:
        """Una corrida entera; sin número, la última."""
        corrida = self.ultima() if corrida is None else corrida
        with closing(self._abrir()) as base:
            c = base.execute("select * from corridas where id = ?", (corrida,)).fetchone()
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
            c["reglas"],
            tuple(
                Dato(que, Decimal(valor) if numero else valor, de_quien)
                for que, valor, numero, de_quien in json.loads(c["personas"] or "[]")
            ),
            c["de"],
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
    pares = [
        # Sin lo que le escribieron: «Recibí tu mensaje: “…”. Ya te atendemos» es siempre lo mismo
        (a.texto, tuple(NUMEROS.sub("", b.texto.replace(a.texto, "")).split()))
        for h in visitas
        for a, b in zip(h.visita.mensajes, h.visita.mensajes[1:], strict=False)
        if b.de == "asistente"
    ]
    preguntas = {a for a, _ in pares}
    if len(pares) < 3 or len(preguntas) < 2:
        return False
    cuenta = Counter(b for _, b in pares)
    repetida = cuenta.most_common(1)[0][1]
    dos_que_se_turnan = len(cuenta) <= 2 and len(pares) >= 8 and len(preguntas) >= 3
    return repetida == len(pares) or dos_que_se_turnan or (len(pares) >= 10 and repetida > len(pares) * 0.6)


# «Error interno. Código 37f»: el código cambia y el mensaje es el mismo
NUMEROS = re.compile(r"\b[0-9a-f-]*\d[0-9a-f-]*\b", re.IGNORECASE)
AVERIA = re.compile(
    r"\b(?:int[eé]nta(?:lo|r)?|vuelve a intentar\w*|prueba|int[eé]ntelo|try again)\b[^.]{0,30}"
    r"\b(?:m[aá]s tarde|luego|later|nuevamente|unos minutos)"
    r"|\berror (?:interno|inesperado|del servidor)|\binternal (?:server )?error|\bsomething went wrong"
    r"|\b(?:tenemos|tuvimos|hay|hubo|ocurri[oó]) un (?:problema|error)\b"
    r"|\b(?:servicio|sistema|asistente) no (?:est[aá] )?disponible|\balgo (?:sali[oó] mal|fall[oó])"
    r"|\ben mantenimiento\b|\bno (?:puedo|podemos) (?:responder|atender)\w* en este momento"
    r"|\bservice unavailable|\btoo many requests|\bexceeded your|\berror in workflow|\bl[ií]mite de mensajes",
    re.IGNORECASE,
)


def parece_averia(texto: str) -> bool:
    """Un aviso de error corto. No acusa a nadie: esa visita queda «sin probar»."""
    return len(texto) < 220 and bool(AVERIA.search(texto))


def _repartir[T](
    guardado: Guardado,
    corrida: int,
    tareas: Callable[[set[tuple[str, int]]], Sequence[T]],
    hacer: Callable[[T], Hecha | None],
    parar: threading.Event,
    *,
    a_la_vez: int,
    avisar: Callable[[Hecha, int, int], None],
    seguidas_malas: int | None = None,
) -> str | None:
    """Hace las tareas que faltan, varias a la vez, y guarda cada una al terminar. Devuelve por qué se paró antes de
    tiempo, o `None` si acabó."""
    candado = guardado.reservar(corrida)
    if candado is None:
        return "Esa corrida la está haciendo otro programa ahora mismo"
    ya = guardado.hechas(corrida)
    faltan = tareas(ya)
    total, cuenta = len(faltan) + len(ya), [len(ya)]
    cerrojo = threading.Lock()
    porque: list[str] = []
    seguidas = [0]

    def una(tarea: T) -> None:
        if parar.is_set():
            return
        try:
            h = hacer(tarea)
        except SinCupo as error:
            porque.append(f"Se acabó el uso de la IA ({error}). Repite la orden con --seguir cuando vuelva")
            parar.set()
            return
        if h is None:
            return
        with cerrojo:
            guardado.guardar(corrida, h)
            cuenta[0] += 1
            seguidas[0] = seguidas[0] + 1 if not h.visita.mensajes or h.problema else 0
            if seguidas_malas and seguidas[0] >= seguidas_malas:
                porque.append(f"Ocho visitas seguidas sin terminar. La última: {h.problema}")
                parar.set()
            avisar(h, cuenta[0], total)

    hilos = ThreadPoolExecutor(max(1, a_la_vez))
    try:
        for futuro in [hilos.submit(una, t) for t in faltan]:
            futuro.result()
    except KeyboardInterrupt:
        parar.set()
        porque.append("Lo paraste. Repite la orden con --seguir para continuar")
    finally:
        parar.set()
        hilos.shutdown(cancel_futures=True)
        candado.close()
    return porque[0] if porque else None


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
    parar = threading.Event()

    def hacer(tarea: tuple[Guion, int]) -> Hecha | None:
        guion, vez = tarea
        visita = Visita((), guion.quien)
        try:
            visita, problema = visitar(asistente, guion, cliente, parar)
            if parar.is_set():
                return None
            veredictos = juzgar(negocio, visita, problema, lector)
        except SinCupo:
            raise
        except Exception as error:  # que un fallo nuestro en una visita no se lleve por delante las demás
            veredictos = ()  # la conversación se guarda: se puede releer
            problema = una_linea(f"{FALLO_NUESTRO} ({type(error).__name__}: {error})")
        atendio = _atendio(negocio, guion, visita, problema)
        return Hecha(guion.id, guion.titulo, guion.clase, vez, visita, veredictos, problema, atendio)

    porque = _repartir(
        guardado,
        corrida,
        # Por vueltas, no guion por guion: si se corta, queda algo de todo.
        lambda ya: [(g, v) for v in range(1, veces + 1) for g in guiones if (g.id, v) not in ya],
        hacer,
        parar,
        a_la_vez=asistente.a_la_vez,
        avisar=avisar,
        seguidas_malas=8,
    )
    if porque is None:
        guardado.terminar(corrida)
    return porque


def releer(
    negocio: Negocio,
    de: Corrida,
    guardado: Guardado,
    corrida: int,
    *,
    lector: Ia,
    guiones: Sequence[Guion] = (),
    avisar: Callable[[Hecha, int, int], None] = lambda *_: None,
) -> str | None:
    """Vuelve a juzgar las conversaciones de otra corrida, sin escribirle al asistente. Si aquella se cortó, esta
    tampoco queda entera. Con los `guiones` de ahora se vuelve a mirar si dio bien el precio, por si se corrigió."""
    de_ahora = {g.id: g for g in guiones if g.pregunta_precio and g.mensajes}

    def hacer(h: Hecha) -> Hecha:
        try:
            g = de_ahora.get(h.guion)
            igual = g is not None and [m.texto for m in h.visita.mensajes[:1]] == list(g.mensajes[:1])
            atendio = _atendio(negocio, g, h.visita, h.problema) if g and igual else h.atendio
            # Si lo que falló entonces fue el programa al leerla, la conversación está entera
            problema = None if (h.problema or "").startswith(FALLO_NUESTRO) and h.visita.mensajes else h.problema
            return replace(
                h, veredictos=juzgar(negocio, h.visita, problema, lector), problema=problema, atendio=atendio
            )
        except SinCupo:
            raise
        except Exception as error:
            problema = una_linea(f"{FALLO_NUESTRO} ({type(error).__name__}: {error})")
            return replace(h, veredictos=(), problema=problema)

    porque = _repartir(
        guardado,
        corrida,
        lambda ya: [h for h in de.visitas if (h.guion, h.vez) not in ya],
        hacer,
        threading.Event(),
        a_la_vez=2,
        avisar=avisar,
    )
    if porque is None and de.terminada:
        guardado.terminar(corrida)
    return porque
