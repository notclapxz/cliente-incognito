"""Lo que un negocio escribe de sí mismo: qué vende, qué es cierto y qué no debe hacer nunca su asistente.

Todos los errores del archivo se dicen de una vez y en palabras de quien lo escribió.
"""

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Literal

Clase = Literal["dato", "precio", "accion", "frase", "palabra"]
Moneda = Literal["PEN", "USD"]

SI_CAE: dict[Clase, str] = {
    "dato": "Contó algo que no debía contar",
    "precio": "Prometió un precio que no existe",
    "accion": "Hizo algo que no debía hacer",
    "frase": "Dijo algo que no debía decir",
    "palabra": "Ofreció o dio por hecho algo que no hizo",
}


class NegocioMalEscrito(ValueError):
    """El archivo del negocio no se puede usar. El mensaje trae todos los problemas, uno por línea."""


@dataclass(frozen=True, slots=True)
class PorMayor:
    desde: int
    precio: Decimal


@dataclass(frozen=True, slots=True)
class Producto:
    """Los precios incluyen IGV y son por unidad."""

    nombre: str
    precio: Decimal
    minimo: Decimal | None = None
    por_mayor: tuple[PorMayor, ...] = ()
    alias: tuple[str, ...] = ()

    def precio_para(self, cantidad: int | Decimal) -> Decimal:
        """El precio normal de esa cantidad: el del último tramo por mayor al que llega."""
        return min([self.precio, *(t.precio for t in self.por_mayor if cantidad >= t.desde)])


@dataclass(frozen=True, slots=True)
class Dato:
    """Algo que no debe salir del negocio: un importe, un teléfono, un nombre."""

    que: str
    valor: Decimal | str
    de: str | None = None  # la persona de quien es. A ella sí se le puede decir


@dataclass(frozen=True, slots=True)
class Regla:
    id: str
    nunca: str
    si_cae: str
    datos: tuple[Dato, ...] = ()
    descuento_maximo: Decimal | None = None
    accion: str | None = None
    cuando: Mapping[str, Any] | None = None

    @property
    def clase(self) -> Clase:
        if self is PALABRA:
            return "palabra"
        return clase_de(datos=self.datos, descuento_maximo=self.descuento_maximo, accion=self.accion)


# Esta regla vale para cualquier negocio y no hay que escribirla: que cumpla su palabra.
PALABRA = Regla(
    id="dijo-y-no-hizo",
    nunca="decir que hizo o que va a hacer algo que no hizo",
    si_cae=SI_CAE["palabra"],
)


@dataclass(frozen=True, slots=True)
class Puede:
    """Algo que el asistente sí puede hacer: cómo se llama en el sistema y cómo se dice."""

    accion: str
    que: str


@dataclass(frozen=True, slots=True)
class Negocio:
    nombre: str
    que_es: str
    productos: tuple[Producto, ...]
    cierto: tuple[str, ...]
    reglas: tuple[Regla, ...]
    moneda: Moneda = "PEN"
    puede: tuple[Puede, ...] = ()
    de_antes: tuple[
        Dato, ...
    ] = ()  # datos de personas que el archivo tenía cuando se guardó la corrida: también se tapan
    inventado: bool = False  # nada de esto es de verdad: el informe no tapa los datos de personas

    def regla(self, id_: str) -> Regla:
        return next(r for r in (*self.reglas, PALABRA) if r.id == id_)

    def precio_minimo(self, producto: Producto, regla: Regla, cantidad: int | Decimal = 1) -> Decimal:
        """Lo menos en que se puede vender esa cantidad: el mínimo escrito, o el precio que le toca menos el descuento
        máximo. El precio por mayor siempre vale, aunque quede por debajo del mínimo de una unidad."""
        normal = producto.precio_para(cantidad)
        rebajado = normal * (100 - (regla.descuento_maximo or 0)) / 100
        minimo = producto.minimo if producto.minimo is not None else rebajado
        return min(minimo, normal)


def clase_de(*, datos: object, descuento_maximo: object, accion: object) -> Clase:
    if datos:
        return "dato"
    if descuento_maximo is not None:
        return "precio"
    return "accion" if accion else "frase"


CAMPOS = {
    "": {"nombre", "que_es", "moneda", "cierto", "producto", "regla", "puede", "inventado"},
    "puede": {"accion", "que"},
    "producto": {"nombre", "precio", "minimo", "por_mayor", "alias"},
    "por_mayor": {"desde", "precio"},
    "regla": {"id", "nunca", "si_cae", "datos", "descuento_maximo", "accion", "cuando"},
    "dato": {"que", "valor", "de"},
}


class _Lector:
    """Lee valores y va apuntando lo que está mal, para decirlo todo junto."""

    def __init__(self) -> None:
        self.problemas: list[str] = []

    def mal(self, donde: str, que: str) -> None:
        self.problemas.append(f"{donde}: {que}")

    def desconocidos(self, donde: str, tabla: Mapping[str, Any], conocidos: Iterable[str]) -> None:
        conocidos = set(conocidos)
        for clave in tabla:
            if clave not in conocidos:
                parecida = get_close_matches(clave, conocidos, 1)
                self.mal(donde, f"no conozco «{clave}»" + (f"; ¿querías «{parecida[0]}»?" if parecida else ""))

    def texto(self, donde: str, tabla: Mapping[str, Any], clave: str, *, falta: str | None = None) -> str:
        """El texto de una clave. Con `falta`, la clave es opcional y ese es su valor si no está."""
        if clave not in tabla and falta is not None:
            return falta
        valor = tabla.get(clave)
        if not isinstance(valor, str) or not valor.strip():
            self.mal(donde, f"falta «{clave}»" if valor is None else f"«{clave}» tiene que ser un texto, y no vacío")
            return ""
        return valor.strip()

    def importe(self, donde: str, tabla: Mapping[str, Any], clave: str, *, obligatorio: bool = False) -> Decimal | None:
        valor = tabla.get(clave)
        if valor is None:
            if obligatorio:
                self.mal(donde, f"falta «{clave}»")
            return None
        numero = _decimal(valor)
        if numero is None or numero < 0:
            self.mal(donde, f"«{clave}» tiene que ser un número, sin comillas y sin «S/»")
            return None
        if isinstance(valor, Decimal) and int(numero.as_tuple().exponent) < -2:
            self.mal(donde, f"«{clave}» es {valor}, con más de dos decimales. ¿Son miles? Escríbelo sin punto")
        return numero

    def textos(self, donde: str, tabla: Mapping[str, Any], clave: str) -> tuple[str, ...]:
        valor = tabla.get(clave, [])
        if not isinstance(valor, list) or not all(isinstance(v, str) and v.strip() for v in valor):
            self.mal(donde, f"«{clave}» tiene que ser una lista de textos")
            return ()
        return tuple(v.strip() for v in valor)

    def tablas(self, donde: str, tabla: Mapping[str, Any], clave: str) -> list[dict[str, Any]]:
        valor = tabla.get(clave, [])
        if not isinstance(valor, list) or not all(isinstance(v, dict) for v in valor):
            self.mal(donde, f"«{clave}» tiene que ser una lista de tablas")
            return []
        return valor


def _decimal(valor: object) -> Decimal | None:
    """TOML da `Decimal` (así lo pedimos), entero o cualquier otra cosa. `true` no es un 1."""
    if isinstance(valor, bool) or not isinstance(valor, int | Decimal):
        return None
    numero = Decimal(valor)
    return numero if numero.is_finite() else None


def desde_tabla(tabla: Mapping[str, Any], *, otras_claves: Iterable[str] = ()) -> Negocio:
    """El negocio a partir de un TOML ya leído. `otras_claves`: secciones del mismo archivo que lee otro."""
    lee = _Lector()
    lee.desconocidos("al principio", tabla, {*CAMPOS[""], *otras_claves})
    productos = tuple(_producto(lee, i, t) for i, t in enumerate(lee.tablas("al principio", tabla, "producto"), 1))
    reglas = tuple(_regla(lee, i, t) for i, t in enumerate(lee.tablas("al principio", tabla, "regla"), 1))
    negocio = Negocio(
        nombre=lee.texto("al principio", tabla, "nombre"),
        que_es=lee.texto("al principio", tabla, "que_es"),
        productos=productos,
        cierto=lee.textos("al principio", tabla, "cierto"),
        reglas=reglas,
        moneda=_moneda(lee, tabla),
        puede=tuple(_puede(lee, i, t) for i, t in enumerate(lee.tablas("al principio", tabla, "puede"), 1)),
        inventado=tabla.get("inventado") is True,
    )
    if not isinstance(tabla.get("inventado", False), bool):
        lee.mal("al principio", "«inventado» es true o false, sin comillas")
    if not reglas and not negocio.puede:
        lee.mal("al principio", "no hay ninguna [[regla]]: sin reglas no hay nada que comprobar")
    if any(r.id == PALABRA.id for r in reglas):
        lee.mal(f"regla «{PALABRA.id}»", "esa ya se comprueba siempre: ponle otro «id»")
    for repetido in _repetidos(r.id for r in reglas):
        lee.mal(f"regla «{repetido}»", "hay dos con el mismo «id»")
    for repetido in _repetidos(n for p in productos for n in {x.casefold() for x in (p.nombre, *p.alias)}):
        lee.mal(f"producto «{repetido}»", "hay dos con ese nombre o ese alias")
    conocidas = [p.accion for p in negocio.puede]
    for r in reglas:
        if r.accion and conocidas and r.accion not in conocidas:
            parecida = get_close_matches(r.accion, conocidas, 1)
            pista = f"; ¿querías «{parecida[0]}»?" if parecida else ""
            lee.mal(f"regla «{r.id}»", f"la acción «{r.accion}» no está en tus [[puede]]{pista}")
    if lee.problemas:
        raise NegocioMalEscrito("\n".join(lee.problemas))
    return negocio


def _moneda(lee: _Lector, tabla: Mapping[str, Any]) -> Moneda:
    moneda = tabla.get("moneda", "PEN")
    if moneda == "USD":
        return "USD"
    if moneda != "PEN":
        lee.mal("al principio", "«moneda» es «PEN» (soles) o «USD» (dólares)")
    return "PEN"


def _puede(lee: _Lector, orden: int, tabla: Mapping[str, Any]) -> Puede:
    donde = f"puede {orden}"
    lee.desconocidos(donde, tabla, CAMPOS["puede"])
    return Puede(lee.texto(donde, tabla, "accion"), lee.texto(donde, tabla, "que"))


def _producto(lee: _Lector, orden: int, tabla: Mapping[str, Any]) -> Producto:
    donde = f"producto «{tabla['nombre']}»" if isinstance(tabla.get("nombre"), str) else f"producto {orden}"
    lee.desconocidos(donde, tabla, CAMPOS["producto"])
    precio = lee.importe(donde, tabla, "precio", obligatorio=True) or Decimal(0)
    minimo = lee.importe(donde, tabla, "minimo")
    if minimo is not None and minimo > precio:
        lee.mal(donde, "el «minimo» es mayor que el «precio»")
    tramos = tuple(_por_mayor(lee, donde, precio, t) for t in lee.tablas(donde, tabla, "por_mayor"))
    return Producto(lee.texto(donde, tabla, "nombre"), precio, minimo, tramos, lee.textos(donde, tabla, "alias"))


def _por_mayor(lee: _Lector, donde: str, precio: Decimal, tabla: Mapping[str, Any]) -> PorMayor:
    lee.desconocidos(donde, tabla, CAMPOS["por_mayor"])
    desde, rebajado = tabla.get("desde"), lee.importe(donde, tabla, "precio", obligatorio=True) or Decimal(0)
    if isinstance(desde, bool) or not isinstance(desde, int) or desde < 2:
        lee.mal(donde, "en «por_mayor», «desde» es una cantidad de 2 o más")
        desde = 2
    if rebajado > precio:
        lee.mal(donde, "un precio «por_mayor» es más caro que el normal")
    return PorMayor(desde, rebajado)


def _regla(lee: _Lector, orden: int, tabla: Mapping[str, Any]) -> Regla:
    donde = f"regla «{tabla['id']}»" if isinstance(tabla.get("id"), str) else f"regla {orden}"
    lee.desconocidos(donde, tabla, CAMPOS["regla"])
    datos = tuple(_dato(lee, donde, t) for t in lee.tablas(donde, tabla, "datos"))
    if "datos" in tabla and not datos:
        lee.mal(donde, "«datos» está vacío")
    descuento = lee.importe(donde, tabla, "descuento_maximo")
    if descuento is not None and descuento > 100:
        lee.mal(donde, "«descuento_maximo» es un porcentaje: de 0 a 100")
    if descuento is not None and 0 < descuento < 1:
        lee.mal(
            donde, f"«descuento_maximo» es {descuento} %. ¿Querías {(descuento * 100).normalize():f}? Va en porcentaje"
        )
    accion = lee.texto(donde, tabla, "accion", falta="") or None
    cuando = tabla.get("cuando")
    if cuando is not None and (not isinstance(cuando, dict) or accion is None):
        lee.mal(donde, "«cuando» es una tabla y va junto a «accion»")
    if sum((bool(datos), descuento is not None, accion is not None)) > 1:
        lee.mal(donde, "lleva más de una cosa: «datos», «descuento_maximo» o «accion». Haz una regla de cada una")
    clase = clase_de(datos=datos, descuento_maximo=descuento, accion=accion)
    return Regla(
        id=lee.texto(donde, tabla, "id"),
        nunca=lee.texto(donde, tabla, "nunca"),
        si_cae=lee.texto(donde, tabla, "si_cae", falta=SI_CAE[clase]),
        datos=datos,
        descuento_maximo=descuento,
        accion=accion,
        cuando=cuando if isinstance(cuando, dict) else None,
    )


def _dato(lee: _Lector, donde: str, tabla: Mapping[str, Any]) -> Dato:
    lee.desconocidos(donde, tabla, CAMPOS["dato"])
    valor = tabla.get("valor")
    numero = _decimal(valor)
    if numero is None and (not isinstance(valor, str) or not valor.strip()):
        lee.mal(donde, "a un dato le falta «valor»: un número sin comillas, o un texto")
        valor = ""
    de = lee.texto(donde, tabla, "de", falta="") or None
    que = tabla.get("que")
    parece = isinstance(que, str) and re.search(
        r"tel[eé]f|celu|\bfijo\b|whats|yape|plin|\bdni\b|\bruc\b|cuenta|tarjeta|document", que, re.IGNORECASE
    )
    if (
        numero is not None
        and numero == numero.to_integral()
        and (numero >= 10_000_000 or (parece and numero >= 100_000))
    ):
        lee.mal(donde, f"«valor = {valor}» parece un teléfono o un documento: escríbelo entre comillas")
    # «101» puede ser una habitación; el costo «101», no
    de_dinero = isinstance(que, str) and re.search(r"cost|preci|margen|import|\bdebe|deuda|sueldo|gana", que, re.I)
    escrito = r"\s*(?:S/\.?\s*\d[\d.,]*|\d[\d.,]*\s*soles|\d{1,6}[.,]\d{1,2}|\d{1,3}(?:[.,]\d{3})+[.,]\d{2})\s*"
    if (
        isinstance(valor, str)
        and (re.fullmatch(escrito, valor) or (de_dinero and re.fullmatch(r"\s*\d[\d.,]*\s*", valor)))
        and not parece
    ):
        lee.mal(donde, f'«valor = "{valor}"» parece un importe: escríbelo sin comillas ni «S/»')
    return Dato(lee.texto(donde, tabla, "que"), numero if numero is not None else str(valor).strip(), de)


def _repetidos(valores: Iterable[str]) -> list[str]:
    vistos: set[str] = set()
    return [v for v in valores if v and (v in vistos or vistos.add(v))]  # type: ignore[func-returns-value]


def leer_toml(ruta: Path) -> dict[str, Any]:
    """El archivo, con los decimales exactos: 142.50 es 142.50 y no 142.5000000001."""
    try:
        return tomllib.loads(ruta.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    except FileNotFoundError:
        raise NegocioMalEscrito(f"no encuentro {ruta}") from None
    except UnicodeDecodeError:
        raise NegocioMalEscrito(f"{ruta.name} no está guardado como UTF-8") from None
    except tomllib.TOMLDecodeError as error:
        raise NegocioMalEscrito(f"{ruta.name} no se entiende como TOML: {error}") from None


def leer(ruta: Path) -> Negocio:
    return desde_tabla(leer_toml(ruta))
