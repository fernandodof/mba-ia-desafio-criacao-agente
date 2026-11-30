"""Configuração comum aos especialistas acionados por transferência."""

from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from .contexto import IDENTIDADE


def criar_especialista(
    nome: str, descricao: str, instrucao: str, modelo: BaseLlm, tools: list[Callable]
) -> LlmAgent:
    """Especialista que não transfere: cada mensagem nova volta ao coordenador.

    Não afrouxe. Com transferência em volta de uma confirmação, o ADK pode aceitar
    a aprovação sem executar a tool, ou perder a pendência. Quem recebe a resposta
    do morador continua sendo o especialista que pediu a confirmação.
    """
    return LlmAgent(
        name=nome,
        description=descricao,
        instruction=instrucao + IDENTIDADE,
        model=modelo,
        tools=tools,
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )
