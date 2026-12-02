"""A seção Garantias do README aponta arquivos e trechos que existem."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
README = (RAIZ / "README.md").read_text(encoding="utf-8")
LINHA = re.compile(r"\|[^|]*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|")


def garantias() -> str:
    return README.split("\n## Garantias\n")[1].split("\n## ")[0]


def test_cada_trecho_da_tabela_existe_no_arquivo():
    linhas = LINHA.findall(garantias())

    assert len(linhas) >= 15
    for arquivo, trecho in linhas:
        caminho = RAIZ / arquivo
        assert caminho.is_file(), arquivo
        assert trecho in caminho.read_text(encoding="utf-8"), f"{trecho} em {arquivo}"


def test_as_cinco_garantias_aparecem():
    for numero in range(1, 6):
        assert f"**{numero}. " in garantias()


def test_o_readme_tem_as_tres_secoes():
    for secao in ("## Arquitetura", "## Garantias", "## Como rodar"):
        assert f"\n{secao}\n" in README


def test_todo_arquivo_citado_no_readme_existe():
    caminhos = re.findall(r"`((?:aurora|tests|scripts|docs|dados)/[\w./-]+)`", README)

    assert caminhos
    for caminho in caminhos:
        assert (RAIZ / caminho).exists(), caminho
