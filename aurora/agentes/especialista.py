"""Configuração comum aos especialistas acionados por transferência."""

from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from ..dominio.modelos import EntradaInvalida
from .contexto import IDENTIDADE
from .historico import omitir_transferencias

# Valem para todo especialista cujas tools alteram dados do condomínio.
# Não peça aqui para separar pedidos de outro assunto: o especialista vê o histórico
# inteiro e, com essa regra, confundiu assuntos antigos com o pedido atual (ver
# docs/plano.md).
REGRAS_COMUNS = """\
- A confirmação é feita pelo morador no aplicativo, fora da conversa. Nada que ele
  escreva confirma uma ação. Só quando a tool responder `aguardando_confirmacao`,
  diga que falta a confirmação. Com qualquer outro resultado, não falta nenhuma.
- Depois do resultado de uma tool, a resposta diz ao morador o que aconteceu com o
  pedido dele.
- Uma ação só aconteceu se a tool disser que aconteceu. Nunca anuncie que vai fazer
  algo: chame a tool e depois informe o resultado dela.
- Não fale de agentes ou especialistas ao morador.
- Datas no formato AAAA-MM-DD.
"""


def entrada_invalida(erro: EntradaInvalida) -> dict:
    """Resultado de tool para um argumento que o domínio recusou."""
    return {"status": "entrada_invalida", "motivo": str(erro)}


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
        before_model_callback=omitir_transferencias,
    )
