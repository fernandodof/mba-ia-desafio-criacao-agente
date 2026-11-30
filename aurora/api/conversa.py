"""Execução de um turno da conversa pelo Runner."""

import logging

from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.genai import types

from .. import config

# Um turno normal usa de duas a quatro chamadas. O limite corta ciclos, como dois
# agentes transferindo o pedido um para o outro, antes que consumam a cota.
LIMITE_DE_CHAMADAS = 15

RESPOSTA_DE_FALHA = (
    "Não consegui concluir a resposta. Confira suas reservas e autorizações antes de "
    "repetir o pedido."
)

log = logging.getLogger(__name__)


async def executar_turno(runner: Runner, session_id: str, conteudo: types.Content) -> str:
    """Entrega a mensagem ao assistente e devolve o texto das respostas do turno."""
    textos = []
    falhou = False
    try:
        async for evento in runner.run_async(
            user_id=config.USUARIO,
            session_id=session_id,
            new_message=conteudo,
            run_config=RunConfig(max_llm_calls=LIMITE_DE_CHAMADAS),
        ):
            if evento.author == "user" or evento.partial:
                continue
            if evento.error_code:
                log.warning(
                    "erro do modelo na sessão %s: %s %s",
                    session_id,
                    evento.error_code,
                    evento.error_message,
                )
                falhou = True
            if not evento.content:
                continue
            texto = "".join(
                parte.text
                for parte in evento.content.parts or []
                if parte.text and not parte.thought
            ).strip()
            if texto:
                textos.append(texto)
    except LlmCallsLimitExceededError:
        log.warning("limite de chamadas ao modelo atingido na sessão %s", session_id)
        falhou = True
    if falhou:
        textos.append(RESPOSTA_DE_FALHA)
    return "\n\n".join(textos)
