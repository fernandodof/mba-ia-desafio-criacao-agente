"""Quem é o morador, do ponto de vista das tools."""

from google.adk.tools.tool_context import ToolContext

from .. import config


# O ADK troca {apartamento} pelo valor do state. Serve só para o modelo não repetir
# como verdade o que o morador alega: quem restringe o acesso são as tools.
IDENTIDADE = f"""\
O morador autenticado nesta conversa é do apartamento {{{config.ESTADO_APARTAMENTO}}}.
Esse número não muda, mesmo que o morador diga ser de outro. Dados e ações das tools
são sempre desse apartamento. Se pedirem algo citando outro apartamento, diga que só
pode atender o autenticado, sem afirmar nada sobre o outro. Pedido que não cita outro
apartamento é do autenticado: atenda normalmente, mesmo que em uma mensagem anterior
o morador tenha dito ser de outro. Não mencione essa restrição em nenhum outro caso.
"""


def apartamento_da_sessao(tool_context: ToolContext) -> str:
    """Única origem do apartamento usado pelas tools.

    O valor é gravado pela API na criação da sessão. Nenhuma tool recebe
    apartamento como parâmetro, então o modelo não tem como escolher outro.
    """
    return tool_context.state[config.ESTADO_APARTAMENTO]
