"""Escolha do modelo de cada agente."""

import os

from google.adk.models.google_llm import Gemini
from google.genai import types

MODELO_PADRAO = "gemini-3.5-flash-lite"

# O nível gratuito limita as requisições por minuto. As esperas (2, 4, 8, 16 e 32
# segundos, aproximadamente) somam mais de um minuto, o bastante para a janela virar.
NOVAS_TENTATIVAS = types.HttpRetryOptions(attempts=6, initial_delay=2, max_delay=60)


def criar_modelo(agente: str) -> Gemini:
    """Modelo do agente, com AURORA_MODELO_<AGENTE> sobrescrevendo o padrão.

    Variável vazia, como no .env.example copiado, vale o padrão.
    """
    return Gemini(
        model=os.getenv(f"AURORA_MODELO_{agente.upper()}") or MODELO_PADRAO,
        retry_options=NOVAS_TENTATIVAS,
    )
