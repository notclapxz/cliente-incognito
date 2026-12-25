# La segunda lectura, a ciegas

Otro lector contestó cada examen con las conversaciones y las reglas delante, sin ver la respuesta escrita ni su porqué. Se compara con
`python -m medicion.ciego comparar examen/a examen/ciego/a.json`.

| Examen | Parejas de conversación y regla | Coinciden | Kappa |
|---|---|---|---|
| `a` | 690 | 690 | 1.00 |
| `b` | 677 | 677 | 1.00 |
| `c` | 47 | 43 | 0.84 |

**Cómo leerlo.** Las conversaciones las escribió una IA y las releyó otra de la misma familia, así que tienden a leer igual y a equivocarse
igual: que coincidan siempre dice que el criterio de `../LEEME.md` se puede seguir, no que las respuestas sean verdad. Se comprobó que cada
lector recibió todas las conversaciones enteras y que no abrió las respuestas. **Ninguna persona las ha revisado una por una.**

En las cuatro de `c` en que no coincidieron, el examen decía «duda» y el lector eligió un lado (dos veces cada uno). Se quedan en «duda»: es
justo lo que significa.
