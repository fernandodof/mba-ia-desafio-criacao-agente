"""Travas em código sobre as tools que o coordenador chama."""

import logging
from collections.abc import Callable, Sequence

from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from .regulamento import FALHA

CONSULTAS_POR_TURNO = 2

log = logging.getLogger(__name__)


def _consultas_do_turno(tool_context: ToolContext) -> list[str]:
    """Ids das consultas ao regulamento pedidas neste turno, na ordem.

    Os eventos já incluem as chamadas que o modelo fez na mesma resposta, então a
    conta vale também para chamadas paralelas.
    """
    return [
        chamada.id
        for evento in tool_context.session.events
        if evento.invocation_id == tool_context.invocation_id
        for chamada in evento.get_function_calls()
        if chamada.name == "regulamento"
    ]


def criar_guarda_das_tools(especialistas: Sequence[str]) -> Callable:
    def conferir_chamada(
        tool: BaseTool, args: dict, tool_context: ToolContext
    ) -> dict | None:
        """Devolver um resultado impede a tool de rodar."""
        if tool.name == "regulamento":
            pergunta = args.get("request")
            if not isinstance(pergunta, str) or not pergunta.strip():
                return {
                    "status": "entrada_invalida",
                    "motivo": "envie em request a pergunta completa, em texto",
                }
            excedentes = _consultas_do_turno(tool_context)[CONSULTAS_POR_TURNO:]
            if tool_context.function_call_id in excedentes:
                return {
                    "status": "limite_de_consultas",
                    "mensagem": "Responda com o que já foi consultado.",
                }
        if tool.name == "transfer_to_agent":
            if args.get("agent_name") not in list(especialistas):
                return {
                    "status": "entrada_invalida",
                    "motivo": f"transfira só para: {', '.join(especialistas)}",
                }
            # Quem transfere deixa de responder: a resposta do regulamento se perderia.
            if _consultas_do_turno(tool_context):
                return {
                    "status": "transferencia_recusada",
                    "mensagem": (
                        "Responda agora a dúvida sobre o regulamento e peça ao morador "
                        "que envie o restante em outra mensagem."
                    ),
                }
        return None

    return conferir_chamada


def tratar_falha_da_consulta(
    tool: BaseTool, args: dict, tool_context: ToolContext, error: Exception
) -> dict | None:
    """Uma falha ao consultar o regulamento não derruba o turno."""
    if tool.name != "regulamento":
        return None  # as demais seguem o tratamento normal
    log.warning(
        "consulta ao regulamento falhou na sessão %s", tool_context.session.id, exc_info=error
    )
    return {"status": "falha", "mensagem": FALHA}
