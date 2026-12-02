"""Especialista no regulamento interno (Garantia 4).

Ele é acionado como tool do coordenador. O `AgentTool` o executa em uma sessão
própria, em memória, que é descartada: o capítulo lido nunca entra na sessão do
morador, só a resposta final.
"""

import logging
from collections.abc import Callable

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from ..dominio.modelos import EntradaInvalida
from ..dominio.regulamento import Regulamento
from .especialista import entrada_invalida

# Limites de cada consulta. O que vale para o turno inteiro, como o número de
# consultas e o quanto elas copiam, é com as guardas do coordenador.
CAPITULOS_POR_PERGUNTA = 3
CHAMADAS_AO_MODELO_POR_PERGUNTA = 6

FALHA = "Não foi possível consultar o regulamento agora. Tente novamente em instantes."

# Contagens da consulta atual. O prefixo temp: não é gravado em nenhuma sessão.
_CONSULTADOS = "temp:capitulos_consultados"
_CHAMADAS = "temp:chamadas_ao_modelo"

log = logging.getLogger(__name__)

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


def _fala(texto: str) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=texto)]))


def limitar_chamadas(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    """Corta o especialista que fica consultando sem responder."""
    feitas = callback_context.state.get(_CHAMADAS, 0)
    if feitas >= CHAMADAS_AO_MODELO_POR_PERGUNTA:
        log.warning("o especialista de regulamento não respondeu em %s chamadas", feitas)
        return _fala(FALHA)
    callback_context.state[_CHAMADAS] = feitas + 1
    return None


def conferir_resposta(
    callback_context: CallbackContext, llm_response: LlmResponse
) -> LlmResponse | None:
    """Troca por um aviso a resposta com erro, cortada ou vazia."""
    if llm_response.error_code:
        log.warning(
            "erro do modelo no regulamento: %s %s",
            llm_response.error_code,
            llm_response.error_message,
        )
        return _fala(FALHA)
    # Com texto já gerado, o corte não vira error_code: só o motivo do fim o mostra.
    if llm_response.finish_reason not in (None, types.FinishReason.STOP):
        log.warning("resposta do regulamento cortada: %s", llm_response.finish_reason)
        return _fala(FALHA)
    partes = (llm_response.content and llm_response.content.parts) or []
    if any(parte.function_call for parte in partes):
        return None  # ainda consultando
    if not any(p.text and p.text.strip() and not p.thought for p in partes):
        log.warning("o especialista de regulamento respondeu vazio")
        return _fala(FALHA)
    return None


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
        before_model_callback=limitar_chamadas,
        after_model_callback=conferir_resposta,
    )
    return AgentTool(agente)
