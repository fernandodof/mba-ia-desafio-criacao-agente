"""Regulamento interno, dividido em capítulos para ser consultado um de cada vez."""

import re
from dataclasses import dataclass
from pathlib import Path

from .modelos import EntradaInvalida

_CABECALHO = re.compile(r"^## Capítulo [IVXLC]+: (.+)$", re.MULTILINE)
_INICIO_DE_ARTIGO = re.compile(r"^(?=\*\*Art\. )", re.MULTILINE)

# Tantas palavras seguidas iguais às do regulamento contam como cópia.
PALAVRAS_POR_TRECHO = 6


def _palavras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _trechos(palavras: list[str]) -> list[tuple[str, ...]]:
    """Todas as sequências de palavras seguidas, na ordem em que aparecem."""
    n = PALAVRAS_POR_TRECHO
    return [tuple(palavras[i : i + n]) for i in range(len(palavras) - n + 1)]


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
        self._trechos = {
            trecho for c in self.capitulos for trecho in _trechos(_palavras(c.texto))
        }
        self._trechos_por_artigo = [
            set(_trechos(_palavras(artigo)))
            for c in self.capitulos
            for artigo in _INICIO_DE_ARTIGO.split(c.texto)[1:]  # [0] é o cabeçalho
        ]

    def indice(self) -> str:
        """Só os títulos, um por linha."""
        return "\n".join(f"{c.numero}. {c.titulo}" for c in self.capitulos)

    def palavras_copiadas(self, texto: str) -> int:
        """Quantas palavras do texto estão em trechos literais do regulamento.

        Pontuação, maiúsculas e formatação não contam.
        """
        copiadas: set[int] = set()
        for inicio, trecho in enumerate(_trechos(_palavras(texto))):
            if trecho in self._trechos:
                copiadas.update(range(inicio, inicio + PALAVRAS_POR_TRECHO))
        return len(copiadas)

    def copia_de_um_so_artigo(self, texto: str) -> bool:
        """Tudo o que o texto copia do regulamento cabe em um mesmo artigo?"""
        copiados = set(_trechos(_palavras(texto))) & self._trechos
        return any(copiados <= artigo for artigo in self._trechos_por_artigo)

    def capitulo(self, numero: int) -> Capitulo:
        # O argumento vem do modelo: confere o tipo antes de usar como posição.
        if type(numero) is not int or not 1 <= numero <= len(self.capitulos):
            raise EntradaInvalida(
                f"capítulo inexistente; use um número de 1 a {len(self.capitulos)}"
            )
        return self.capitulos[numero - 1]
