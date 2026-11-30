"""Especialista em reservas das áreas comuns."""

from collections.abc import Callable
from dataclasses import asdict

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.tools.tool_context import ToolContext

from ..dominio.condominio import Condominio
from ..dominio.modelos import EntradaInvalida, Situacao
from .contexto import IDENTIDADE, apartamento_da_sessao

INSTRUCAO = """\
Você cuida das reservas das áreas comuns do Residencial Aurora e responde em português.

- Reservas e agenda vêm sempre das tools. Nunca invente nem responda de memória.
- Para reservar ou cancelar, chame a tool assim que tiver a área e a data, sem pedir
  permissão antes. Quando uma ação exigir confirmação, o sistema pede.
- Uma ação só aconteceu se a tool disser que aconteceu. Informe o resultado dela.
- Datas no formato AAAA-MM-DD.
- Se o pedido não for sobre reservas, transfira para o agente adequado.
"""


def _invalida(erro: EntradaInvalida) -> dict:
    return {"status": "entrada_invalida", "motivo": str(erro)}


def criar_tools(condominio: Condominio) -> list[Callable]:
    def listar_areas() -> dict:
        """Lista as áreas comuns que podem ser reservadas, com a taxa em reais."""
        return {"areas": [asdict(area) for area in condominio.listar_areas()]}

    def listar_minhas_reservas(tool_context: ToolContext) -> dict:
        """Lista as reservas ativas do apartamento do morador."""
        apartamento = apartamento_da_sessao(tool_context)
        reservas = condominio.listar_reservas(apartamento)
        return {"reservas": [asdict(reserva) for reserva in reservas]}

    def consultar_disponibilidade(area: str, data: str, tool_context: ToolContext) -> dict:
        """Informa se uma área está livre ou ocupada em uma data.

        Args:
            area: id da área: salao-de-festas, churrasqueira ou quadra.
            data: data no formato AAAA-MM-DD.
        """
        apartamento = apartamento_da_sessao(tool_context)
        try:
            situacao = condominio.situacao_da_data(apartamento, area, data)
        except EntradaInvalida as erro:
            return _invalida(erro)
        # Só livre ou ocupada: nunca de quem é a reserva.
        return {"area": area, "data": data, "disponivel": situacao == Situacao.LIVRE}

    def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
        """Reserva uma área comum para o apartamento do morador.

        Args:
            area: id da área: salao-de-festas, churrasqueira ou quadra.
            data: data no formato AAAA-MM-DD.
        """
        apartamento = apartamento_da_sessao(tool_context)
        try:
            if condominio.area(area).taxa > 0:
                # A reserva com cobrança só pode existir junto com a confirmação (T5).
                return {
                    "status": "indisponivel",
                    "motivo": "reservas com taxa ainda não estão disponíveis pelo assistente",
                }
            resultado = condominio.reservar(
                apartamento,
                area,
                data,
                sessao_id=tool_context.session.id,
                chamada_id=tool_context.function_call_id,
            )
        except EntradaInvalida as erro:
            return _invalida(erro)
        resposta = {"status": resultado.situacao.value, "area": area, "data": data}
        if resultado.reserva:
            resposta["codigo"] = resultado.reserva.codigo
        return resposta

    def cancelar_reserva(
        tool_context: ToolContext,
        codigo: str | None = None,
        area: str | None = None,
        data: str | None = None,
    ) -> dict:
        """Cancela uma reserva do apartamento do morador.

        Informe o código, ou então a área e a data.

        Args:
            codigo: código da reserva.
            area: id da área: salao-de-festas, churrasqueira ou quadra.
            data: data no formato AAAA-MM-DD.
        """
        apartamento = apartamento_da_sessao(tool_context)
        try:
            resultado = condominio.cancelar_reserva(
                apartamento, codigo=codigo, area_id=area, data=data
            )
        except EntradaInvalida as erro:
            return _invalida(erro)
        if resultado.reserva is None:
            return {
                "status": resultado.situacao.value,
                "motivo": "o apartamento do morador não tem essa reserva",
            }
        return {"status": resultado.situacao.value, **asdict(resultado.reserva)}

    return [
        listar_areas,
        listar_minhas_reservas,
        consultar_disponibilidade,
        reservar_area,
        cancelar_reserva,
    ]


def criar_agente(condominio: Condominio, modelo: BaseLlm) -> LlmAgent:
    return LlmAgent(
        name="reservas",
        model=modelo,
        description="Consulta, reserva e cancela áreas comuns (salão de festas, "
        "churrasqueira e quadra) e informa se uma data está livre.",
        instruction=INSTRUCAO + IDENTIDADE,
        tools=criar_tools(condominio),
    )
