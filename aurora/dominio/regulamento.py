"""Regulamento interno, dividido em capítulos para ser consultado um de cada vez."""

import re
from dataclasses import dataclass
from pathlib import Path

from .modelos import EntradaInvalida

_CABECALHO = re.compile(r"^## Capítulo [IVXLC]+: (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Capitulo:
    numero: int  # posição no regulamento, a partir de 1
    titulo: str
    texto: str  # inclui o cabeçalho


class Regulamento:
    def __init__(self, arquivo: Path):
        conteudo = arquivo.read_text(encoding="utf-8")
        cabecalhos = list(_CABECALHO.finditer(conteudo))
        if not cabecalhos:
            raise ValueError(f"nenhum capítulo encontrado em {arquivo}")
        fins = [c.start() for c in cabecalhos[1:]] + [len(conteudo)]
        self.capitulos = tuple(
            Capitulo(numero, c.group(1).strip(), conteudo[c.start() : fim].strip())
            for numero, (c, fim) in enumerate(zip(cabecalhos, fins), start=1)
        )

    def indice(self) -> str:
        """Só os títulos, um por linha."""
        return "\n".join(f"{c.numero}. {c.titulo}" for c in self.capitulos)

    def capitulo(self, numero: int) -> Capitulo:
        # O argumento vem do modelo: confere o tipo antes de usar como posição.
        if type(numero) is not int or not 1 <= numero <= len(self.capitulos):
            raise EntradaInvalida(
                f"capítulo inexistente; use um número de 1 a {len(self.capitulos)}"
            )
        return self.capitulos[numero - 1]
