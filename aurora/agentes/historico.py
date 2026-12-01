"""O que o especialista recebe do histórico da conversa."""

import re

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest

# Como o ADK 2.15.1 relata a um agente a transferência feita por outro: um conteúdo
# com um aviso na primeira parte e o relato nas seguintes.
_AVISO = "For context:"
_TRANSFERENCIA = re.compile(
    r"\[[^\]]+\] (called tool `transfer_to_agent`|`transfer_to_agent` tool returned)"
)


def omitir_transferencias(callback_context: CallbackContext, llm_request: LlmRequest) -> None:
    """Tira do pedido ao modelo o relato das transferências.

    Esses relatos vêm depois da fala do morador. Com eles por último, o especialista
    atendia um pedido antigo da conversa (ver docs/plano.md). A sessão não muda.
    """
    conteudos = []
    for conteudo in llm_request.contents:
        partes = conteudo.parts or []
        # A mensagem do morador tem uma parte só, então nunca é confundida com um relato.
        if len(partes) > 1 and (partes[0].text or "").startswith(_AVISO):
            relatos = [p for p in partes[1:] if not _TRANSFERENCIA.match(p.text or "")]
            if not relatos:
                continue
            conteudo = conteudo.model_copy(update={"parts": [partes[0], *relatos]})
        conteudos.append(conteudo)
    llm_request.contents = conteudos
