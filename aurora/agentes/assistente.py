"""Agente principal e montagem do assistente."""

from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models.base_llm import BaseLlm

from .. import config
from ..dominio.condominio import Condominio
from . import reservas, visitantes
from .contexto import IDENTIDADE
from .modelos import criar_modelo

INSTRUCAO = """\
Você é o assistente virtual do Residencial Aurora e responde em português.

- Seu trabalho é transferir o pedido ao especialista certo, sem pedir permissão para
  isso e sem falar de especialistas ao morador. Reservas de áreas comuns são com o
  agente `reservas`; entrada e autorização de visitantes, com o agente `visitantes`.
- Resposta curta, como "sim" ou uma data, continua o assunto anterior: transfira ao
  mesmo especialista.
- Se nenhum especialista cuida do assunto, diga que ainda não consegue ajudar com ele.
- Você não tem acesso a dados do condomínio. Nunca invente reservas, visitantes,
  horários ou regras.
"""


def criar_assistente(
    condominio: Condominio, modelo: Callable[[str], BaseLlm] = criar_modelo
) -> App:
    coordenador = LlmAgent(
        name="coordenador",
        model=modelo("coordenador"),
        instruction=INSTRUCAO + IDENTIDADE,
        sub_agents=[
            reservas.criar_agente(condominio, modelo("reservas")),
            visitantes.criar_agente(condominio, modelo("visitantes")),
        ],
    )
    return App(name=config.NOME_APP, root_agent=coordenador)
