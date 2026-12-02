"""Modelo roteirizado, para testar agentes e rotas sem chamar o Gemini."""

import asyncio

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types


class ModeloFalso(BaseLlm):
    """Devolve o roteiro em ordem, um item por chamada ao modelo.

    O item é uma parte, uma lista de partes, um LlmResponse pronto ou uma exceção,
    que é lançada.
    """

    model: str = "modelo-falso"
    roteiro: list = []
    instrucoes: list[str] = []
    atraso: float = 0

    async def generate_content_async(self, llm_request, stream=False):
        self.instrucoes.append(str(llm_request.config.system_instruction))
        item = self.roteiro.pop(0)
        await asyncio.sleep(self.atraso)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, LlmResponse):
            yield item
            return
        partes = item if isinstance(item, list) else [item]
        yield LlmResponse(content=types.Content(role="model", parts=partes))


def chamada(tool: str, **args) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=tool, args=args))


def transferir(agente: str) -> types.Part:
    return chamada("transfer_to_agent", agent_name=agente)


def texto(conteudo: str) -> types.Part:
    return types.Part(text=conteudo)
