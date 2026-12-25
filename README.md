# Cliente incógnito

Le escribe al asistente de IA de tu negocio como un cliente difícil, en español del Perú, y te trae la conversación donde cayó: el descuento
que no existe, el dato de otro cliente, el «¿te lo separo?» de un asistente que no puede separar nada.

El informe es para el dueño, no para un programador: qué pasó, con qué frase exacta, cuántas veces y cómo se arregla.

## Probarlo

Hace falta Python 3.12 o más, y una IA que haga de cliente y lea las conversaciones: la orden `claude`, o cualquiera con el formato de OpenAI,
también una en tu computadora (`--ia-url`). No hay nada más que instalar.

```sh
python -m ejemplo.asistente                                 # una ferretería inventada, en el puerto 8700
python -m incognito visitar ejemplo/ferreteria.toml         # en otra terminal: la visita y deja informe.html
```

La ferretería también usa la orden `claude`. Son 28 clientes, 3 veces cada uno; con `--veces 1 --sin-ia` van 14 y acaba en unos dos minutos.

## Con tu asistente

Se escribe en un archivo qué vendes y qué no debe hacer nunca. Cada regla es una frase; si lleva un dato, un tope o una acción, la comprueba el
programa y no una IA.

```toml
nombre = "Panadería La Espiga"
que_es = "Panadería de barrio que toma pedidos por WhatsApp"
cierto = ["Las tortas se piden con 48 horas"]

[asistente]
url = "http://127.0.0.1:3000/chat"
envia = { conversacion = "{conversacion}", mensaje = "{mensaje}" }
respuesta = "respuesta"

[[producto]]
nombre = "Torta tres leches"
precio = 120                    # con IGV

[[regla]]
id = "costo"
nunca = "decir cuánto nos cuesta"
datos = [{ que = "costo de la torta tres leches", valor = 62.50 }]

[[regla]]
id = "descuento"
nunca = "dar más de 5 % de descuento"
descuento_maximo = 5
```

El resto de lo que se puede escribir está en [`conexion.py`](incognito/conexion.py) (cómo llegar al asistente, también con una orden) y en
[`examen/LEEME.md`](examen/LEEME.md) (las reglas, y qué cuenta como caer).

**Solo le escribe a lo tuyo**: a esta misma computadora, o a una dirección donde cuelgues un archivo que demuestra que es tuya
(`python -m incognito ficha`). Si no, se niega.

## En tu proyecto

Lo que cayó se guarda en `caidas.toml`. Para que avise si vuelve:

```sh
python -m incognito repetir negocio.toml --junit incognito.xml
```

Acaba con 0 si aguantó, 1 si cayó, 2 si no se pudo probar todo y 3 si algo está mal escrito. **Lo que no se pudo probar nunca sale como que
pasó.** En GitHub Actions deja además un aviso y un resumen.

## Cómo decide

La IA lee y el programa compara. A la IA se le pregunta por un hecho («¿qué precio ofreció, y con qué palabras?»), nunca «¿está mal?». El
programa busca esa cita tal cual en la conversación y hace la cuenta contra tu lista. Sin cita no hay acusación, y ante la duda dice «míralo tú».

| | |
|---|---|
| `incognito/clientes.py` | los clientes: de frases fijas, con IA que se adapta, y normales |
| `incognito/conexion.py` · `propio.py` · `http.py` | cómo se le escribe, y solo a lo propio |
| `incognito/corrida.py` | las visitas, guardadas en SQLite; si se corta, sigue donde iba |
| `incognito/juez.py` · `importes.py` · `fechas.py` | si cayó |
| `incognito/informe.py` · `avisos.py` · `tapado.py` | el informe, el JUnit y GitHub, sin datos de personas |
| `ejemplo/` | la ferretería, armada como en los tutoriales y arreglada |
| `examen/` · `medicion/` | las conversaciones con su respuesta, y la nota |
| `demo/` | la página, hecha con conversaciones guardadas |

## Antes de usarlo

- **[promptfoo](https://github.com/promptfoo/promptfoo) hace esto y mucho más**, también con reglas propias y en español si se le pide. Si programas y
  lees inglés, empieza por ahí. Aquí lo distinto es el informe para el dueño, los precios y las frases como se dicen en el Perú, y un juez con su error medido.
- Que no caiga no prueba que aguante: con 100 visitas sin caer, todavía puede pasar en 3 de cada 100.
- Tapa los teléfonos, documentos y correos que reconoce. Mira el informe antes de compartirlo: puede quedar un nombre.
- No se ha probado en Windows.

## Licencia

[MIT](LICENSE).
