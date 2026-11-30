"""Aplicação web do assistente do Residencial Aurora."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from google.adk.sessions.session import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from pydantic import BaseModel

from .. import config
from ..dominio.condominio import Condominio


class NovaSessao(BaseModel):
    apartamento: str


class SessaoCriada(BaseModel):
    session_id: str


def criar_app(
    banco_dominio: Path | None = None, banco_sessoes: Path | None = None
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
