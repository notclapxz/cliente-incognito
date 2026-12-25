"""Lo que se copia del README tiene que funcionar."""

import re
from pathlib import Path

from incognito import conexion
from incognito.negocio import desde_tabla, leer_toml


def test_el_archivo_del_leeme_se_puede_copiar(tmp_path: Path) -> None:
    trozo = re.search(r"```toml\n(.*?)```", Path("README.md").read_text(encoding="utf-8"), re.S)
    assert trozo
    archivo = tmp_path / "negocio.toml"
    archivo.write_text(trozo[1], encoding="utf-8")
    tabla = leer_toml(archivo)
    assert [r.id for r in desde_tabla(tabla, otras_claves=("asistente", "visita")).reglas] == ["costo", "descuento"]
    conexion.desde_tabla(tabla["asistente"], tmp_path, tmp_path / ".incognito")
