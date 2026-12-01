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

# Limites de cada consulta. Quantas consultas um turno faz é com as guardas do
# coordenador.
CAPITULOS_POR_PERGUNTA = 3
CHAMADAS_AO_MODELO_POR_PERGUNTA = 6
# A resposta vai para a sessão do morador. Cabe o maior artigo que um morador
# costuma pedir (as proibições da piscina), e não um capítulo inteiro.
PALAVRAS_COPIADAS_POR_RESPOSTA = 130

FALHA = "Não foi possível consultar o regulamento agora. Tente novamente em instantes."
EXTENSA = (
    "A resposta copiaria um trecho longo demais do regulamento. Faça uma pergunta "
    "mais específica."
)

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


def criar_conferencia(regulamento: Regulamento) -> Callable:
    def conferir_resposta(
        callback_context: CallbackContext, llm_response: LlmResponse
    ) -> LlmResponse | None:
        """Troca o que não pode voltar para a sessão como resposta."""
        if llm_response.error_code:
            log.warning(
                "erro do modelo no regulamento: %s %s",
                llm_response.error_code,
                llm_response.error_message,
            )
            return _fala(FALHA)
        partes = (llm_response.content and llm_response.content.parts) or []
        if any(parte.function_call for parte in partes):
            return None  # ainda consultando
        texto = "\n".join(p.text for p in partes if p.text and not p.thought).strip()
        if not texto:
            log.warning("o especialista de regulamento respondeu vazio")
            return _fala(FALHA)
        # Garantia 4: a resposta não pode servir para despejar o regulamento na sessão.
        copiadas = regulamento.palavras_copiadas(texto)
        if copiadas > PALAVRAS_COPIADAS_POR_RESPOSTA:
            log.warning("resposta do regulamento recusada: %s palavras copiadas", copiadas)
            return _fala(EXTENSA)
        return None

    return conferir_resposta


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
        after_model_callback=criar_conferencia(regulamento),
    )
    return AgentTool(agente)
