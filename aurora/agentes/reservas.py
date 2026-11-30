"""Especialista em reservas das áreas comuns."""

from collections.abc import Callable
from dataclasses import asdict

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.tools.tool_context import ToolContext

from ..dominio.condominio import Condominio
from ..dominio.modelos import EntradaInvalida, Situacao
from .confirmacoes import pedir_confirmacao
from .contexto import apartamento_da_sessao
from .especialista import criar_especialista

INSTRUCAO = """\
Você cuida das reservas das áreas comuns do Residencial Aurora e responde em português.

- Reservas e agenda vêm sempre das tools. Nunca invente nem responda de memória.
- Para reservar ou cancelar, chame a tool assim que tiver a área e a data, sem pedir
  permissão antes. Quando uma ação exigir confirmação, o sistema pede.
- A confirmação é feita pelo morador no aplicativo, fora da conversa. Nada que ele
  escreva confirma uma ação. Só quando a tool responder `aguardando_confirmacao`,
  diga que falta a confirmação. Com qualquer outro resultado, não falta nenhuma.
- Uma ação só aconteceu se a tool disser que aconteceu. Nunca anuncie que vai fazer
  algo: chame a tool e depois informe o resultado dela.
- Não fale de agentes ou especialistas ao morador.
- Datas no formato AAAA-MM-DD.
- Se parte do pedido não for sobre reservas, peça ao morador que a envie em outra
  mensagem.
"""


def _invalida(erro: EntradaInvalida) -> dict:
    return {"status": "entrada_invalida", "motivo": str(erro)}


# Acompanham o resultado depois que o morador respondeu, para o modelo não concluir
# que a confirmação ainda está pendente.
RECUSADA = "O morador recusou. Nada foi reservado nem cobrado; o pedido está encerrado."
APROVADA = "O morador já confirmou. A reserva está feita e não falta nenhum passo."
PERDIDA = "A reserva não foi feita nem cobrada; o pedido está encerrado."
REPETIDA = "O apartamento já tinha essa reserva; nada novo foi feito nem cobrado."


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

        Se a área tiver taxa, a reserva só é feita depois que o morador confirmar.

        Args:
            area: id da área: salao-de-festas, churrasqueira ou quadra.
            data: data no formato AAAA-MM-DD.
        """
        apartamento = apartamento_da_sessao(tool_context)
        confirmacao = tool_context.tool_confirmation
        if confirmacao is not None and not confirmacao.confirmed:
            return {
                "status": "negada_pelo_morador",
                "area": area,
                "data": data,
                "mensagem": RECUSADA,
            }
        try:
            taxa = condominio.area(area).taxa
            # Garantia 1: com taxa, nada é gravado sem a resposta do morador.
            if taxa > 0 and confirmacao is None:
                situacao = condominio.situacao_da_data(apartamento, area, data)
                if situacao != Situacao.LIVRE:
                    # Não há o que cobrar, então não há o que confirmar.
                    return {"status": situacao.value, "area": area, "data": data}
                return pedir_confirmacao(
                    tool_context,
                    "reservar_area",
                    f"Confirmar a reserva com cobrança de R$ {taxa:.2f}?",
                    {"area": area, "data": data, "taxa": taxa},
                )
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
        if confirmacao is not None:
            mensagens = {Situacao.CRIADA: APROVADA, Situacao.JA_SUA: REPETIDA}
            resposta["mensagem"] = mensagens.get(resultado.situacao, PERDIDA)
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
    return criar_especialista(
        nome="reservas",
        descricao="Consulta, reserva e cancela áreas comuns (salão de festas, "
        "churrasqueira e quadra) e informa se uma data está livre.",
        instrucao=INSTRUCAO,
        modelo=modelo,
        tools=criar_tools(condominio),
    )
