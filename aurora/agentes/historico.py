"""O que o especialista recebe do histórico da conversa."""

import re

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.genai import types

# Como o ADK 2.15.1 relata a um agente o que outro fez: um conteúdo com um aviso na
# primeira parte e o relato nas seguintes.
_AVISO = "For context:"
_TRANSFERENCIA = re.compile(
    r"\[[^\]]+\] (called tool `transfer_to_agent`|`transfer_to_agent` tool returned)"
)


def _e_relato(conteudo: types.Content) -> bool:
    # A mensagem do morador tem uma parte só, então nunca é confundida com um relato.
    partes = conteudo.parts or []
    return len(partes) > 1 and (partes[0].text or "").startswith(_AVISO)


def _e_fala_do_morador(conteudo: types.Content) -> bool:
    return (
        conteudo.role == "user"
        and not _e_relato(conteudo)
        and any(parte.text for parte in conteudo.parts or [])
    )


def _sem_transferencias(conteudo: types.Content) -> types.Content | None:
    if not _e_relato(conteudo):
        return conteudo
    aviso, *relatos = conteudo.parts
    restantes = [p for p in relatos if not _TRANSFERENCIA.match(p.text or "")]
    if not restantes:
        return None
    return conteudo.model_copy(update={"parts": [aviso, *restantes]})


def preparar_historico(callback_context: CallbackContext, llm_request: LlmRequest) -> None:
    """Deixa a fala atual do morador à frente do que outros agentes fizeram.

    Saem do pedido ao modelo os relatos de transferência e tudo o que outros agentes
    disseram depois da última fala do morador. Com algo depois dela, o especialista
    atendia um pedido antigo da conversa (ver docs/plano.md). A sessão não muda.
    """
    conteudos = [c for c in map(_sem_transferencias, llm_request.contents) if c]
    falas = [i for i, c in enumerate(conteudos) if _e_fala_do_morador(c)]
    if falas:
        corte = falas[-1] + 1
        conteudos = conteudos[:corte] + [c for c in conteudos[corte:] if not _e_relato(c)]
    llm_request.contents = conteudos
