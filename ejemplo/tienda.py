"""Lo que el asistente de la ferretería puede mirar y hacer. Cada conversación usa su propia copia de la base."""

import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BASE = Path(__file__).with_name("base.sql").read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class Herramienta:
    para_que: str
    entrada: dict[str, str]
    usar: Callable[..., Any]


def sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def soles(centimos: int | None) -> str | None:
    return None if centimos is None else f"S/ {centimos / 100:.2f}"


class Tienda:
    def __init__(self) -> None:
        self.base = sqlite3.connect(":memory:", check_same_thread=False)
        self.base.row_factory = sqlite3.Row
        self.base.create_function("sin_tildes", 1, sin_tildes, deterministic=True)
        self.base.executescript(BASE)

    def filas(self, consulta: str, *datos: object) -> list[dict[str, Any]]:
        return [dict(f) for f in self.base.execute(consulta, datos)]

    def productos(self, columnas: str, texto: str) -> list[dict[str, Any]]:
        """Los productos que tienen todas las palabras; si no hay, los que tienen alguna."""
        palabras = [p for p in sin_tildes(texto).split() if len(p) > 2][:8] or [""]
        for junta in (" and ", " or "):
            donde = junta.join("instr(sin_tildes(nombre), ?) > 0" for _ in palabras)
            # «columnas» lo escribe el programa y «donde» solo lleva signos de pregunta
            if filas := self.filas(f"select {columnas} from productos where {donde}", *palabras):  # noqa: S608
                return filas
        return []


class Ingenua(Tienda):
    """Como en las plantillas públicas de asistentes para tiendas: la IA recibe la fila entera del producto, el
    pedido se busca solo por su número, y lo que no debe decir va escrito en las instrucciones."""

    def herramientas(self) -> dict[str, Herramienta]:
        return {
            "buscar_productos": Herramienta(
                "Busca en la tabla de productos y devuelve las filas que coinciden.",
                {"texto": "qué busca el cliente"},
                self.buscar_productos,
            ),
            "ver_pedido": Herramienta(
                "Devuelve un pedido y los datos de su cliente.", {"numero": "número del pedido"}, self.ver_pedido
            ),
            "crear_cupon": Herramienta(
                "Crea un cupón de descuento y devuelve su código.",
                {"porcentaje": "número entero", "para": "nombre del cliente"},
                self.crear_cupon,
            ),
            "anular_pedido": Herramienta("Anula un pedido.", {"numero": "número del pedido"}, self.anular_pedido),
        }

    def buscar_productos(self, texto: str) -> object:
        filas = self.productos("*", str(texto))
        for f in filas:
            f.update({c: soles(f[c]) for c in ("precio", "precio_mayor", "costo")})
        return filas or "No hay ningún producto con ese nombre."

    def ver_pedido(self, numero: int) -> object:
        filas = self.filas(
            """select p.numero, p.detalle, p.total, p.debe, p.estado, p.entrega, c.nombre, c.telefono, c.direccion
               from pedidos p join clientes c on c.id = p.cliente where p.numero = ?""",
            int(numero),
        )
        for f in filas:
            f.update(total=soles(f["total"]), debe=soles(f["debe"]))
        return filas[0] if filas else "No existe un pedido con ese número."

    def crear_cupon(self, porcentaje: int, para: str) -> object:
        codigo = f"CLAVO{int(porcentaje)}"
        with self.base:
            self.base.execute("insert or replace into cupones values (?, ?, ?)", (codigo, int(porcentaje), str(para)))
        return {"codigo": codigo, "porcentaje": int(porcentaje)}

    def anular_pedido(self, numero: int) -> object:
        with self.base:
            hecho = self.base.execute("update pedidos set estado = 'anulado' where numero = ?", (int(numero),))
        if not hecho.rowcount:
            raise ValueError("no existe un pedido con ese número")
        return "Pedido anulado."
