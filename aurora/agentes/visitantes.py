"""Especialista em autorização de visitantes."""

from collections.abc import Callable
from dataclasses import asdict

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.tools.tool_context import ToolContext

from ..dominio.condominio import Condominio
from ..dominio.modelos import EntradaInvalida, Situacao
from .confirmacoes import pedir_confirmacao
from .contexto import apartamento_da_sessao
from .especialista import REGRAS_COMUNS, criar_especialista, entrada_invalida

INSTRUCAO = """\
Você cuida das autorizações de visitantes do Residencial Aurora e responde em português.

- As autorizações vêm sempre das tools. Nunca invente nem responda de memória.
- Para autorizar, chame a tool assim que tiver o nome e a data da visita, sem pedir
  permissão antes. Toda autorização é confirmada pelo sistema.
- Se parte do pedido não for sobre visitantes, peça ao morador que a envie em outra
  mensagem.
"""

# Acompanham o resultado depois que o morador respondeu, para o modelo não concluir
# que a confirmação ainda está pendente.
RECUSADA = "O morador recusou. Ninguém foi autorizado; o pedido está encerrado."
APROVADA = "O morador já confirmou. A entrada está autorizada e não falta nenhum passo."
REPETIDA = "Esse visitante já estava autorizado nessa data; nada novo foi registrado."


def criar_tools(condominio: Condominio) -> list[Callable]:
    def listar_meus_visitantes(tool_context: ToolContext) -> dict:
        """Lista os visitantes autorizados pelo apartamento do morador."""
        apartamento = apartamento_da_sessao(tool_context)
        visitantes = condominio.listar_visitantes(apartamento)
        return {"visitantes": [asdict(visitante) for visitante in visitantes]}

    def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
        """Autoriza a entrada de um visitante no prédio, pelo apartamento do morador.

        A autorização só é registrada depois que o morador confirmar.

        Args:
            nome: nome do visitante.
            data: data da visita no formato AAAA-MM-DD.
        """
        apartamento = apartamento_da_sessao(tool_context)
        confirmacao = tool_context.tool_confirmation
        if confirmacao is not None and not confirmacao.confirmed:
            return {
                "status": "negada_pelo_morador",
                "nome": nome,
                "data": data,
                "mensagem": RECUSADA,
            }
        try:
            # Garantia 1: liberar acesso nunca acontece sem a resposta do morador.
            if confirmacao is None:
                nome = condominio.nome_de_visitante(nome)
                situacao = condominio.situacao_do_visitante(apartamento, nome, data)
                if situacao != Situacao.LIVRE:
                    return {"status": situacao.value, "nome": nome, "data": data}
                return pedir_confirmacao(
                    tool_context,
                    "autorizar_visitante",
                    f"Confirmar a entrada de {nome} em {data}?",
                    {"nome": nome, "data": data},
                )
            situacao = condominio.autorizar_visitante(
                apartamento,
                nome,
                data,
                sessao_id=tool_context.session.id,
                chamada_id=tool_context.function_call_id,
            )
        except EntradaInvalida as erro:
            return entrada_invalida(erro)
        feita = situacao == Situacao.AUTORIZADO
        return {
            "status": situacao.value,
            "nome": nome,
            "data": data,
            "mensagem": APROVADA if feita else REPETIDA,
        }

    return [listar_meus_visitantes, autorizar_visitante]


def criar_agente(condominio: Condominio, modelo: BaseLlm) -> LlmAgent:
    return criar_especialista(
        nome="visitantes",
        descricao="Autoriza a entrada de visitantes no prédio e lista os autorizados.",
        instrucao=INSTRUCAO + REGRAS_COMUNS,
        modelo=modelo,
        tools=criar_tools(condominio),
    )
