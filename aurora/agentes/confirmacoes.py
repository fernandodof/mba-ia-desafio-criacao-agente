"""Confirmação de execução de tools (Garantia 1).

O estado das confirmações é lido dos eventos da sessão, que ficam em disco:
vale depois de reiniciar a API.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass

from google.adk.events.event import Event
from google.adk.flows.llm_flows.functions import REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
from google.adk.tools.tool_context import ToolContext
from google.genai import types


@dataclass(frozen=True)
class Pendencia:
    id: str  # id que o morador responde
    acao: str  # nome da tool
    detalhes: dict  # o que será executado
    chamada_id: str  # chamada da tool que será retomada


def pendencias(eventos: Iterable[Event]) -> list[Pendencia]:
    """Confirmações pedidas e ainda sem resposta, na ordem em que foram pedidas."""
    pedidas: dict[str, Pendencia] = {}
    respondidas: set[str] = set()
    for evento in eventos:
        if evento.author == "user":
            # Só o morador responde, e só pela rota de confirmações.
            respondidas.update(
                r.id
                for r in evento.get_function_responses()
                if r.name == REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
            )
            continue
        for chamada in evento.get_function_calls():
            if (
                chamada.name == REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
                # Só o ADK marca a chamada assim. Uma chamada com esse nome
                # inventada pelo modelo não vira pendência.
                and chamada.id in (evento.long_running_tool_ids or ())
            ):
                original = chamada.args["originalFunctionCall"]
                pedidas[chamada.id] = Pendencia(
                    id=chamada.id,
                    acao=original["name"],
                    detalhes=chamada.args["toolConfirmation"].get("payload") or {},
                    chamada_id=original["id"],
                )
    return [p for chave, p in pedidas.items() if chave not in respondidas]


def foi_retomada(eventos: list[Event], pendencia: Pendencia) -> bool:
    """A tool voltou a rodar depois da resposta do morador?"""
    respondida = False
    for evento in eventos:
        ids = {r.id for r in evento.get_function_responses()}
        if evento.author == "user":
            respondida = respondida or pendencia.id in ids
        elif respondida and pendencia.chamada_id in ids:
            return True
    return False


def resposta_do_morador(confirmacao_id: str, confirmado: bool) -> types.Content:
    """Mensagem que o ADK espera para retomar a tool que pediu a confirmação."""
    resposta = types.FunctionResponse(
        id=confirmacao_id,
        name=REQUEST_CONFIRMATION_FUNCTION_CALL_NAME,
        response={"confirmed": confirmado},
    )
    return types.Content(role="user", parts=[types.Part(function_response=resposta)])


def pedir_confirmacao(
    tool_context: ToolContext, acao: str, pergunta: str, detalhes: dict
) -> dict:
    """Deixa a ação pendente. Chame só quando ainda não houver resposta.

    Um pedido idêntico a outro que já aguarda resposta não gera nova pendência.
    """
    # Chamadas iguais na mesma resposta do modelo ainda não estão nos eventos; o
    # state temporário, que não é gravado, cobre esse intervalo.
    marca = f"temp:pedido:{acao}:{json.dumps(detalhes, sort_keys=True)}"
    ja_pedida = tool_context.state.get(marca) or any(
        (p.acao, p.detalhes) == (acao, detalhes)
        for p in pendencias(tool_context.session.events)
    )
    if ja_pedida:
        return {
            "status": "aguardando_confirmacao",
            "motivo": "este pedido já está aguardando a confirmação do morador",
        }
    tool_context.state[marca] = True
    tool_context.request_confirmation(hint=pergunta, payload=detalhes)
    # Sem nova chamada ao modelo: o turno termina aqui, esperando o morador.
    tool_context.actions.skip_summarization = True
    return {"status": "aguardando_confirmacao"}
