"""Caminhos usados pela aplicação."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# Estado inicial do condomínio, somente leitura.
DIR_DADOS = RAIZ / "dados"

# Tudo o que a aplicação grava fica aqui, fora do Git.
DIR_VAR = RAIZ / "var"
BANCO_DOMINIO = DIR_VAR / "dominio.db"
BANCO_SESSOES = DIR_VAR / "sessoes.db"
