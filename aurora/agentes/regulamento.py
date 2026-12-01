"""Especialista no regulamento interno (Garantia 4).

Ele é acionado como tool do coordenador. O `AgentTool` o executa em uma sessão
própria, em memória, que é descartada: o capítulo lido nunca entra na sessão do
morador, só a resposta final.
"""

from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.tool_context import ToolContext

from ..dominio.modelos import EntradaInvalida
from ..dominio.regulamento import Regulamento
from .especialista import entrada_invalida

# Impede que uma pergunta ampla faça o regulamento inteiro ser lido.
CAPITULOS_POR_PERGUNTA = 3

# Contagem da pergunta atual. O prefixo temp: não é gravado em nenhuma sessão.
_CONSULTADOS = "temp:capitulos_consultados"

INSTRUCAO = """\
Você tira dúvidas sobre o regulamento interno do Residencial Aurora e responde em
português.

- Antes de responder, leia o capítulo certo com a tool `consultar_capitulo`,
  escolhido pelo índice abaixo. Se ele não responder a pergunta, consulte outro.
- Responda somente com o que está no texto consultado. Se não houver resposta, diga
  que não encontrou a regra. Nunca responda de memória.
- Responda só o que foi perguntado, em poucas frases, citando o artigo. Não copie
  nem resuma o restante do capítulo, e não fale de outros assuntos.
- Escreva os horários como no texto, por exemplo "das 8h às 20h".

Índice de capítulos:
{indice}
"""


def criar_tool_de_consulta(regulamento: Regulamento) -> Callable:
    def consultar_capitulo(numero: int, tool_context: ToolContext) -> dict:
        """Devolve o texto de um capítulo do regulamento interno.

        Args:
            numero: número do capítulo no índice.
        """
        consultados = tool_context.state.get(_CONSULTADOS, [])
        if numero not in consultados and len(consultados) >= CAPITULOS_POR_PERGUNTA:
            return {
                "status": "limite_de_consultas",
                "mensagem": "Responda com os capítulos já consultados.",
            }
        try:
            capitulo = regulamento.capitulo(numero)
        except EntradaInvalida as erro:
            return entrada_invalida(erro)
        if numero not in consultados:
            tool_context.state[_CONSULTADOS] = [*consultados, numero]
        return {"capitulo": capitulo.numero, "texto": capitulo.texto}

    return consultar_capitulo


def criar_tool(regulamento: Regulamento, modelo: BaseLlm) -> AgentTool:
    agente = LlmAgent(
        name="regulamento",
        description=(
            "Responde dúvidas sobre as regras do condomínio, consultando o regulamento "
            "interno. Recebe a pergunta completa, com o assunto explícito."
        ),
        instruction=INSTRUCAO.format(indice=regulamento.indice()),
        model=modelo,
        tools=[criar_tool_de_consulta(regulamento)],
    )
    return AgentTool(agente)
