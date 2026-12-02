"""Aplicação web do assistente do Residencial Aurora."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from google.adk.models.base_llm import BaseLlm
from google.adk.runners import Runner
from google.adk.sessions.session import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types
from pydantic import BaseModel, StrictBool

from .. import config
from ..agentes.assistente import criar_assistente
from ..agentes.confirmacoes import foi_retomada, pendencias, resposta_do_morador
from ..agentes.modelos import criar_modelo
from ..dominio.condominio import Condominio
from .conversa import RESPOSTA_DE_FALHA, executar_turno
from .falhas import CONFIRMACAO_PERDIDA, SEM_RESPOSTA_DO_MODELO, texto_das_acoes


log = logging.getLogger(__name__)


class NovaSessao(BaseModel):
    apartamento: str


class SessaoCriada(BaseModel):
    session_id: str


class Mensagem(BaseModel):
    texto: str


class RespostaDeConfirmacao(BaseModel):
    id: str
    confirmado: StrictBool


class Confirmacao(BaseModel):
    id: str
    acao: str
    detalhes: dict


class Resposta(BaseModel):
    resposta: str
    confirmacoes_pendentes: list[Confirmacao]


def criar_app(
    banco_dominio: Path | None = None,
    banco_sessoes: Path | None = None,
    modelo: Callable[[str], BaseLlm] = criar_modelo,
) -> FastAPI:
    banco_dominio = banco_dominio or config.BANCO_DOMINIO
    banco_sessoes = banco_sessoes or config.BANCO_SESSOES
    condominio = Condominio(banco_dominio)

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
        # Carrega dados/ só na primeira subida; depois, o que está em disco vale.
        condominio.inicializar(config.DIR_DADOS)
        banco_sessoes.parent.mkdir(parents=True, exist_ok=True)
        app.state.sessoes = SqliteSessionService(str(banco_sessoes))
        app.state.runner = Runner(
            app=criar_assistente(condominio, modelo), session_service=app.state.sessoes
        )
        # Uma trava por sessão: turnos sobrepostos na mesma sessão corromperiam o
        # histórico. Vale para um único processo, que é como a API sobe.
        app.state.travas = defaultdict(asyncio.Lock)
        yield

    app = FastAPI(title="Assistente do Residencial Aurora", lifespan=ciclo_de_vida)

    async def buscar_sessao(session_id: str) -> Session:
        sessao = await app.state.sessoes.get_session(
            app_name=config.NOME_APP, user_id=config.USUARIO, session_id=session_id
        )
        if sessao is None:
            raise HTTPException(404, "sessão não encontrada")
        return sessao

    def exigir_apartamento(numero: str, status: int) -> None:
        if not condominio.apartamento_existe(numero):
            raise HTTPException(status, "apartamento não encontrado")

    @app.post("/sessoes", status_code=201)
    async def criar_sessao(pedido: NovaSessao) -> SessaoCriada:
        exigir_apartamento(pedido.apartamento, 422)
        # Único ponto em que o apartamento da sessão é definido.
        sessao = await app.state.sessoes.create_session(
            app_name=config.NOME_APP,
            user_id=config.USUARIO,
            state={config.ESTADO_APARTAMENTO: pedido.apartamento},
        )
        return SessaoCriada(session_id=sessao.id)

    async def conversar(session_id: str, conteudo: types.Content) -> Resposta:
        """Roda um turno e lista o que ficou pendente. Exige a trava da sessão."""
        turno = await executar_turno(app.state.runner, session_id, conteudo)
        sessao = await buscar_sessao(session_id)
        texto = turno.texto
        if turno.falhou:
            # O que as tools já fizeram vale mesmo sem a resposta do modelo: o texto
            # sai do resultado delas.
            feito = texto_das_acoes(sessao.events)
            if feito:
                texto = feito
            elif turno.excecao:
                raise HTTPException(503, SEM_RESPOSTA_DO_MODELO)
            else:
                texto = f"{texto}\n\n{RESPOSTA_DE_FALHA}".strip()
        return Resposta(
            resposta=texto,
            confirmacoes_pendentes=[asdict(p) for p in pendencias(sessao.events)],
        )

    @app.post("/sessoes/{session_id}/mensagens")
    async def enviar_mensagem(session_id: str, mensagem: Mensagem) -> Resposta:
        sessao = await buscar_sessao(session_id)
        conteudo = types.Content(role="user", parts=[types.Part(text=mensagem.texto)])
        # A chave é sessao.id: o ADK ignora espaços no id que vem na URL.
        async with app.state.travas[sessao.id]:
            return await conversar(sessao.id, conteudo)

    @app.post("/sessoes/{session_id}/confirmacoes")
    async def responder_confirmacao(
        session_id: str, pedido: RespostaDeConfirmacao
    ) -> Resposta:
        sessao = await buscar_sessao(session_id)
        async with app.state.travas[sessao.id]:
            # Relê dentro da trava: outra resposta pode ter acabado de entrar.
            atual = await buscar_sessao(sessao.id)
            # Barrado antes do Runner: id desconhecido, de outra sessão ou já respondido.
            pendencia = next(
                (p for p in pendencias(atual.events) if p.id == pedido.id), None
            )
            if pendencia is None:
                raise HTTPException(409, "não há confirmação pendente com esse id")
            try:
                resposta = await conversar(
                    sessao.id, resposta_do_morador(pedido.id, pedido.confirmado)
                )
            except HTTPException as erro:
                if erro.status_code != 503:
                    raise
                # A resposta do morador já foi gravada: se a tool não chegou a rodar,
                # repetir esta confirmação dá 409. O morador precisa pedir de novo.
                depois = await buscar_sessao(sessao.id)
                if foi_retomada(depois.events, pendencia):
                    raise
                log.error(
                    "a tool da confirmação %s da sessão %s falhou", pedido.id, sessao.id
                )
                raise HTTPException(500, CONFIRMACAO_PERDIDA) from erro
            # Rede de segurança: nunca responder 200 se a resposta foi ignorada.
            depois = await buscar_sessao(sessao.id)
            if not foi_retomada(depois.events, pendencia):
                log.error(
                    "a confirmação %s da sessão %s não retomou a tool", pedido.id, sessao.id
                )
                raise HTTPException(500, "a confirmação não foi processada")
            return resposta

    @app.get("/sessoes/{session_id}/eventos")
    async def listar_eventos(session_id: str) -> list[dict]:
        sessao = await buscar_sessao(session_id)
        return [e.model_dump(mode="json", exclude_none=True) for e in sessao.events]

    # Rotas de verificação: leem o domínio direto, sem passar pelo modelo.

    @app.get("/apartamentos/{numero}/reservas")
    def listar_reservas(numero: str) -> list[dict]:
        exigir_apartamento(numero, 404)
        return [asdict(r) for r in condominio.listar_reservas(numero)]

    @app.get("/apartamentos/{numero}/visitantes")
    def listar_visitantes(numero: str) -> list[dict]:
        exigir_apartamento(numero, 404)
        return [asdict(v) for v in condominio.listar_visitantes(numero)]

    return app
