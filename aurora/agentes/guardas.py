"""Travas em código sobre as tools que o coordenador chama."""

import logging
from collections.abc import Callable, Sequence

from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from ..dominio.regulamento import Regulamento
from .regulamento import FALHA

CONSULTAS_POR_TURNO = 2
# Acima disto, só passa a cópia que vem toda de um mesmo artigo. Nenhum capítulo
# cabe no limite, e o maior artigo tem pouco mais que isto.
PALAVRAS_COPIADAS_POR_TURNO = 130
EXTENSA = (
    "A resposta copiaria um trecho longo demais do regulamento. Faça uma pergunta "
    "mais específica."
)

# Respostas do regulamento já aceitas no turno. O prefixo temp: não é gravado.
_ACEITAS = "temp:respostas_do_regulamento"

log = logging.getLogger(__name__)


def _pergunta_valida(args: dict | None) -> bool:
    pergunta = (args or {}).get("request")
    return isinstance(pergunta, str) and bool(pergunta.strip())


def _consultas_do_turno(tool_context: ToolContext) -> list[str]:
    """Ids das consultas válidas ao regulamento pedidas neste turno, na ordem.

    Os eventos já incluem as chamadas que o modelo fez na mesma resposta, então a
    conta vale também para chamadas paralelas.
    """
    return [
        chamada.id
        for evento in tool_context.session.events
        if evento.invocation_id == tool_context.invocation_id
        for chamada in evento.get_function_calls()
        if chamada.name == "regulamento" and _pergunta_valida(chamada.args)
    ]


def criar_guarda_das_tools(especialistas: Sequence[str]) -> Callable:
    def conferir_chamada(
        tool: BaseTool, args: dict, tool_context: ToolContext
    ) -> dict | None:
        """Devolver um resultado impede a tool de rodar."""
        if tool.name == "regulamento":
            if not _pergunta_valida(args):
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
                        "Não transfira neste turno. Diga ao morador o resultado da "
                        "consulta ao regulamento e peça que envie o restante em outra "
                        "mensagem."
                    ),
                }
        return None

    return conferir_chamada


def criar_conferencia_da_copia(regulamento: Regulamento) -> Callable:
    def conferir_copia(
        tool: BaseTool, args: dict, tool_context: ToolContext, tool_response: object
    ) -> str | None:
        """Garantia 4: as consultas não servem para despejar o regulamento na sessão.

        A conta soma as respostas do turno, antes de cada uma ser gravada.
        """
        if tool.name != "regulamento" or not isinstance(tool_response, str):
            return None  # outras tools e avisos das guardas
        aceitas = tool_context.state.get(_ACEITAS, [])
        no_turno = "\n".join([*aceitas, tool_response])
        copiadas = regulamento.palavras_copiadas(no_turno)
        if copiadas > PALAVRAS_COPIADAS_POR_TURNO and not (
            regulamento.copia_de_um_so_artigo(no_turno)
        ):
            log.warning("resposta do regulamento recusada: %s palavras copiadas", copiadas)
            return EXTENSA
        tool_context.state[_ACEITAS] = [*aceitas, tool_response]
        return None

    return conferir_copia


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
