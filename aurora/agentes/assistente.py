"""Agente principal e montagem do assistente."""

from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models.base_llm import BaseLlm

from .. import config
from ..dominio.condominio import Condominio
from ..dominio.regulamento import Regulamento
from . import regulamento, reservas, visitantes
from .contexto import IDENTIDADE
from .guardas import (
    criar_conferencia_da_copia,
    criar_guarda_das_tools,
    tratar_falha_da_consulta,
)
from .modelos import criar_modelo

INSTRUCAO = """\
Você é o assistente virtual do Residencial Aurora e responde em português.

- Seu trabalho é transferir o pedido ao especialista certo, sem pedir permissão para
  isso e sem falar de especialistas ao morador. Reservas de áreas comuns são com o
  agente `reservas`; entrada e autorização de visitantes, com o agente `visitantes`.
- Dúvidas sobre regras do condomínio, como horários de funcionamento, uso das áreas
  comuns, animais, mudanças ou obras: chame a tool `regulamento` com a pergunta
  completa e responda ao morador com o que ela devolver, sem acrescentar regras. Se
  a mesma mensagem pedir também uma reserva ou um visitante, termine avisando que
  esse pedido precisa ser enviado em outra mensagem.
- Resposta curta, como "sim" ou uma data, continua o assunto anterior: use o mesmo
  especialista ou a mesma tool.
- Se o assunto não for nenhum desses, diga que não consegue ajudar com ele.
- Você não tem acesso a dados do condomínio nem ao regulamento. Nunca invente
  reservas, visitantes, horários ou regras.
"""


def criar_assistente(
    condominio: Condominio, modelo: Callable[[str], BaseLlm] = criar_modelo
) -> App:
    texto = Regulamento(config.DIR_DADOS / "regulamento.md")
    especialistas = [
        reservas.criar_agente(condominio, modelo("reservas")),
        visitantes.criar_agente(condominio, modelo("visitantes")),
    ]
    coordenador = LlmAgent(
        name="coordenador",
        model=modelo("coordenador"),
        instruction=INSTRUCAO + IDENTIDADE,
        # O regulamento fica atrás de uma tool: nem o texto nem o capítulo lido chegam
        # ao coordenador ou à sessão.
        tools=[regulamento.criar_tool(texto, modelo("regulamento"))],
        sub_agents=especialistas,
        before_tool_callback=criar_guarda_das_tools([e.name for e in especialistas]),
        after_tool_callback=criar_conferencia_da_copia(texto),
        on_tool_error_callback=tratar_falha_da_consulta,
    )
    return App(name=config.NOME_APP, root_agent=coordenador)
