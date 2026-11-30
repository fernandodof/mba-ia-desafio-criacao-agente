"""Caminhos usados pela aplicação."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# Estado inicial do condomínio, somente leitura.
DIR_DADOS = RAIZ / "dados"

# Tudo o que a aplicação grava fica aqui, fora do Git.
DIR_VAR = RAIZ / "var"
BANCO_DOMINIO = DIR_VAR / "dominio.db"
BANCO_SESSOES = DIR_VAR / "sessoes.db"

# Identificação das sessões no ADK. O morador de cada sessão é o apartamento
# guardado no state, sem prefixo, para valer só naquela sessão.
NOME_APP = "aurora"
USUARIO = "morador"
ESTADO_APARTAMENTO = "apartamento"

HOST = "127.0.0.1"
PORTA = 8000
