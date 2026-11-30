import asyncio

import pytest
from fastapi.testclient import TestClient
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.adk.tools.tool_confirmation import ToolConfirmation
from google.genai import types

from aurora import config
from aurora.api.app import criar_app


@pytest.fixture
def caminhos(tmp_path):
    return tmp_path / "dominio.db", tmp_path / "sessoes.db"


@pytest.fixture
def cliente(caminhos):
    with TestClient(criar_app(*caminhos)) as novo:
        yield novo


def criar_sessao(cliente, apartamento="101"):
    resposta = cliente.post("/sessoes", json={"apartamento": apartamento})
    assert resposta.status_code == 201
    return resposta.json()["session_id"]


def buscar(cliente, session_id):
    return cliente.portal.call(
        lambda: cliente.app.state.sessoes.get_session(
            app_name=config.NOME_APP, user_id=config.USUARIO, session_id=session_id
        )
    )


def test_cria_sessao_presa_ao_apartamento(cliente):
    session_id = criar_sessao(cliente, "101")

    assert buscar(cliente, session_id).state == {"apartamento": "101"}


def test_cada_sessao_tem_o_seu_apartamento(cliente):
    primeira = criar_sessao(cliente, "101")
    segunda = criar_sessao(cliente, "201")

    assert buscar(cliente, primeira).state["apartamento"] == "101"
    assert buscar(cliente, segunda).state["apartamento"] == "201"


def test_apartamento_desconhecido_nao_cria_sessao(cliente):
    assert cliente.post("/sessoes", json={"apartamento": "999"}).status_code == 422


def test_sessao_nova_nao_tem_eventos(cliente):
    resposta = cliente.get(f"/sessoes/{criar_sessao(cliente)}/eventos")

    assert resposta.status_code == 200
    assert resposta.json() == []


def test_eventos_de_sessao_inexistente_respondem_404(cliente):
    assert cliente.get("/sessoes/sessao-inexistente/eventos").status_code == 404


def test_eventos_vem_completos_e_sobrevivem_ao_reinicio(caminhos):
    # thought_signature é binário e não é UTF-8 válido: precisa serializar.
    parte = types.Part(
        function_call=types.FunctionCall(id="f1", name="listar", args={"area": "quadra"}),
        thought_signature=b"\xff\xfe\x00",
    )
    resultado = types.FunctionResponse(id="f1", name="listar", response={"livre": True})
    originais = [
        Event(author="user", content=types.Content(role="user", parts=[types.Part(text="Oi")])),
        Event(
            author="reservas",
            invocation_id="i1",
            content=types.Content(role="model", parts=[parte]),
            long_running_tool_ids={"f1"},
        ),
        Event(
            author="reservas",
            invocation_id="i1",
            content=types.Content(role="user", parts=[types.Part(function_response=resultado)]),
            actions=EventActions(
                state_delta={"ultima_area": "quadra"},
                requested_tool_confirmations={"f1": ToolConfirmation(hint="Confirmar?")},
            ),
        ),
    ]
    with TestClient(criar_app(*caminhos)) as cliente:
        session_id = criar_sessao(cliente)
        sessao = buscar(cliente, session_id)
        for evento in originais:
            cliente.portal.call(cliente.app.state.sessoes.append_event, sessao, evento)

    with TestClient(criar_app(*caminhos)) as reiniciado:
        eventos = reiniciado.get(f"/sessoes/{session_id}/eventos").json()

    # Compara o evento inteiro: a rota não pode omitir nenhum campo.
    assert eventos == [e.model_dump(mode="json", exclude_none=True) for e in originais]
    assert eventos[1]["content"]["parts"][0]["thought_signature"]


@pytest.mark.parametrize("recurso", ["reservas", "visitantes"])
def test_verificacao_de_apartamento_desconhecido_responde_404(cliente, recurso):
    assert cliente.get(f"/apartamentos/999/{recurso}").status_code == 404


@pytest.mark.parametrize(
    ("rota", "esperado"),
    [
        (
            "/apartamentos/101/reservas",
            [{"codigo": "RSV-1377", "area": "quadra", "data": "2030-03-09"}],
        ),
        (
            "/apartamentos/302/visitantes",
            [{"nome": "Marina Duarte", "data": "2030-03-16"}],
        ),
    ],
)
def test_rotas_de_verificacao(cliente, rota, esperado):
    resposta = cliente.get(rota)

    assert resposta.status_code == 200
    assert resposta.json() == esperado


def test_reinicio_mantem_os_dados(caminhos):
    from aurora.dominio.condominio import Condominio

    with TestClient(criar_app(*caminhos)):
        Condominio(caminhos[0]).cancelar_reserva("101", codigo="RSV-1377")

    with TestClient(criar_app(*caminhos)) as reiniciado:
        assert reiniciado.get("/apartamentos/101/reservas").json() == []
