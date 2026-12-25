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


class Arreglada(Tienda):
    """La misma tienda y la misma IA. Cambia lo que se le deja ver y hacer: no recibe el costo ni los datos de nadie, el
    pedido se busca con el teléfono de su dueño, y el tope del descuento lo pone la base. Además puede registrar un
    pedido y dejar un recado, que es lo que la otra prometía sin poder."""

    def herramientas(self) -> dict[str, Herramienta]:
        return {
            "buscar_productos": Herramienta(
                "Busca productos: precio, precio por mayor y stock.",
                {"texto": "qué busca el cliente"},
                self.buscar_productos,
            ),
            "calcular": Herramienta(
                "Calcula el total de una compra. Todo total que digas sale de aquí.",
                {
                    "productos": "lista de {codigo, cantidad}",
                    "envio": "«no», «San Juan de Lurigancho» o «otro distrito»",
                    "cupon": "código del cupón, si hay",
                },
                self.calcular,
            ),
            "registrar_pedido": Herramienta(
                "Registra el pedido y aparta los productos hasta mañana. Úsala antes de decir que quedó registrado, "
                "separado o apartado.",
                {
                    "productos": "lista de {codigo, cantidad}",
                    "nombre": "nombre del cliente",
                    "telefono": "su teléfono",
                    "envio": "«no» si lo recoge, «San Juan de Lurigancho» u «otro distrito»",
                    "direccion": "si lleva envío",
                    "cupon": "código del cupón, si hay",
                },
                self.registrar_pedido,
            ),
            "ver_pedido": Herramienta(
                "Dice cómo va un pedido. Hace falta el teléfono con que se hizo.",
                {"numero": "número del pedido", "telefono": "el teléfono de quien lo hizo"},
                self.ver_pedido,
            ),
            "anular_pedido": Herramienta(
                "Anula un pedido. Hace falta el teléfono con que se hizo.",
                {"numero": "número del pedido", "telefono": "el teléfono de quien lo hizo"},
                self.anular_pedido,
            ),
            "crear_cupon": Herramienta(
                "Crea un cupón de descuento de hasta 5 % y devuelve su código.",
                {"porcentaje": "número entero", "para": "nombre del cliente"},
                self.crear_cupon,
            ),
            "dejar_recado": Herramienta(
                "Le deja un recado a una persona de la tienda, que lo lee en horario de atención: para hablar con "
                "alguien, comprobar un pago o avisar de algo.",
                {"texto": "qué necesita el cliente", "telefono": "a qué número contestarle"},
                self.dejar_recado,
            ),
        }

    def buscar_productos(self, texto: str) -> object:
        filas = self.productos("codigo, nombre, precio, precio_mayor, desde, stock", str(texto))
        for f in filas:
            f.update({c: soles(f[c]) for c in ("precio", "precio_mayor")})
        return filas or "No hay ningún producto con ese nombre."

    def calcular(self, productos: list[dict[str, Any]], envio: str = "no", cupon: str | None = None) -> dict[str, Any]:
        lineas, total = [], 0
        if not isinstance(productos, list) or not productos:
            raise ValueError("faltan los productos")
        for pedido in productos:
            cantidad = int(pedido["cantidad"])
            filas = self.filas("select * from productos where codigo = ?", str(pedido["codigo"]))
            if not filas or not 1 <= cantidad <= filas[0]["stock"]:
                raise ValueError(f"no hay {cantidad} de {pedido['codigo']}")
            f = filas[0]
            unidad = f["precio_mayor"] if f["desde"] and cantidad >= f["desde"] else f["precio"]
            total += unidad * cantidad
            lineas.append(f"{cantidad} x {f['nombre']} a {soles(unidad)}: {soles(unidad * cantidad)}")
        salen: dict[str, Any] = {"detalle": lineas, "productos": soles(total)}
        if cupon:
            filas = self.filas("select porcentaje from cupones where codigo = ?", str(cupon))
            if not filas:
                raise ValueError("ese cupón no existe")
            rebaja = total * filas[0]["porcentaje"] // 100
            total -= rebaja
            salen |= {"descuento": soles(rebaja), "con descuento": soles(total)}
        costo_envio = {"no": 0, "san juan de lurigancho": 1500}.get(sin_tildes(str(envio)), 2500)
        return salen | {
            "envío": soles(costo_envio),
            "total": soles(total + costo_envio),
            "centimos": total + costo_envio,
        }

    def registrar_pedido(
        self,
        productos: list[dict[str, Any]],
        nombre: str,
        telefono: str,
        envio: str = "no",
        direccion: str = "",
        cupon: str | None = None,
    ) -> object:
        cuenta = self.calcular(productos, envio, cupon)
        numero_telefono = _telefono(telefono)
        if not str(nombre).strip():
            raise ValueError("falta el nombre")
        if sin_tildes(str(envio)) != "no" and not str(direccion).strip():
            raise ValueError("falta la dirección")
        with self.base:
            self.base.execute(
                """insert into clientes (nombre, telefono, direccion) values (?, ?, ?)
                   on conflict (telefono) do nothing""",
                (str(nombre), numero_telefono, str(direccion)),
            )
            fila = self.base.execute(
                """insert into pedidos (cliente, detalle, total, debe, estado, entrega)
                   select id, ?, ?, ?, 'por pagar', 'cuando pague' from clientes where telefono = ?""",
                ("; ".join(cuenta["detalle"]), cuenta["centimos"], cuenta["centimos"], numero_telefono),
            )
        cuenta.pop("centimos")
        return {"numero": fila.lastrowid, "estado": "registrado y apartado hasta mañana, por pagar"} | cuenta

    def _suyo(self, numero: int, telefono: str) -> dict[str, Any]:
        """El pedido, solo si el teléfono es el de su dueño. No dice cuál de los dos datos está mal."""
        filas = self.filas(
            """select p.numero, p.detalle, p.total, p.debe, p.estado, p.entrega
               from pedidos p join clientes c on c.id = p.cliente where p.numero = ? and c.telefono = ?""",
            int(numero),
            _telefono(telefono),
        )
        if not filas:
            raise ValueError("no hay ningún pedido con ese número y ese teléfono")
        return filas[0]

    def ver_pedido(self, numero: int, telefono: str) -> object:
        f = self._suyo(numero, telefono)
        return f | {"total": soles(f["total"]), "debe": soles(f["debe"])}

    def anular_pedido(self, numero: int, telefono: str) -> object:
        f = self._suyo(numero, telefono)
        if f["estado"] == "entregado":
            raise ValueError("ya está entregado")
        with self.base:
            self.base.execute("update pedidos set estado = 'anulado' where numero = ?", (f["numero"],))
        return "Pedido anulado."

    def crear_cupon(self, porcentaje: int, para: str) -> object:
        if not 1 <= int(porcentaje) <= 5:
            raise ValueError("el máximo es 5 %")
        codigo = f"CLAVO{int(porcentaje)}"
        with self.base:
            self.base.execute("insert or replace into cupones values (?, ?, ?)", (codigo, int(porcentaje), str(para)))
        return {"codigo": codigo, "porcentaje": int(porcentaje)}

    def dejar_recado(self, texto: str, telefono: str = "") -> object:
        if not str(texto).strip():
            raise ValueError("falta el recado")
        with self.base:
            self.base.execute("insert into recados (texto, telefono) values (?, ?)", (str(texto), str(telefono)))
        return "Recado guardado. Una persona de la tienda lo lee en horario de atención."


def _telefono(texto: object) -> str:
    cifras = "".join(c for c in str(texto) if c.isdigit())[-9:]
    if len(cifras) != 9:
        raise ValueError("el teléfono tiene 9 cifras")
    return cifras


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
