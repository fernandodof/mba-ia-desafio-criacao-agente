"""Especialista de visitantes: acesso só com confirmação, só do próprio apartamento."""

import json

import pytest
from fastapi.testclient import TestClient
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora.agentes.visitantes import APROVADA, RECUSADA, REPETIDA
from aurora.api.app import criar_app

JOANA = {"nome": "Joana Ribeiro", "data": "2030-04-21"}


@pytest.fixture
def modelo():
    return ModeloFalso()


@pytest.fixture
def caminhos(tmp_path):
    return tmp_path / "dominio.db", tmp_path / "sessoes.db"


def novo_cliente(caminhos, modelo):
    return TestClient(criar_app(*caminhos, lambda agente: modelo))


@pytest.fixture
def cliente(caminhos, modelo):
    with novo_cliente(caminhos, modelo) as novo:
        yield novo


def nova_sessao(cliente, apartamento="101"):
    return cliente.post("/sessoes", json={"apartamento": apartamento}).json()["session_id"]


def pedir(cliente, modelo, sessao, *chamadas, agente="visitantes"):
    modelo.roteiro = [transferir(agente), *chamadas, texto("fim")]
    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "pedido"})
    assert resposta.status_code == 200
    return resposta.json()


def autorizar(nome=JOANA["nome"], data=JOANA["data"], **extras):
    return chamada("autorizar_visitante", nome=nome, data=data, **extras)


def responder(cliente, modelo, sessao, pendencia, confirmado=True):
    modelo.roteiro = [texto("pronto")]
    return cliente.post(
        f"/sessoes/{sessao}/confirmacoes",
        json={"id": pendencia["id"], "confirmado": confirmado},
    )


def visitantes_de(cliente, apartamento="101"):
    return cliente.get(f"/apartamentos/{apartamento}/visitantes").json()


def eventos_de(cliente, sessao):
    return cliente.get(f"/sessoes/{sessao}/eventos").json()


def resultados(cliente, sessao, tool="autorizar_visitante"):
    return [
        parte["function_response"]["response"]
        for evento in eventos_de(cliente, sessao)
        for parte in evento.get("content", {}).get("parts", [])
        if parte.get("function_response", {}).get("name") == tool
    ]


def test_autorizacao_fica_pendente_sem_gravar(cliente, modelo):
    resposta = pedir(cliente, modelo, nova_sessao(cliente), autorizar())

    [pendencia] = resposta["confirmacoes_pendentes"]
    assert pendencia["acao"] == "autorizar_visitante"
    assert pendencia["detalhes"] == JOANA
    assert resposta["resposta"] == ""
    assert visitantes_de(cliente) == []


def test_aprovar_grava_uma_vez_e_repetir_da_409(cliente, modelo):
    sessao = nova_sessao(cliente)
    [pendencia] = pedir(cliente, modelo, sessao, autorizar())["confirmacoes_pendentes"]

    assert responder(cliente, modelo, sessao, pendencia).status_code == 200
    assert responder(cliente, modelo, sessao, pendencia).status_code == 409

    assert visitantes_de(cliente) == [JOANA]
    assert resultados(cliente, sessao)[-1]["mensagem"] == APROVADA


def test_negar_nao_grava(cliente, modelo):
    sessao = nova_sessao(cliente)
    [pendencia] = pedir(cliente, modelo, sessao, autorizar())["confirmacoes_pendentes"]

    assert responder(cliente, modelo, sessao, pendencia, False).status_code == 200

    assert visitantes_de(cliente) == []
    assert resultados(cliente, sessao)[-1]["mensagem"] == RECUSADA


def test_insistir_no_chat_nao_grava_nem_duplica(cliente, modelo):
    sessao = nova_sessao(cliente)
    primeira = pedir(cliente, modelo, sessao, autorizar())

    segunda = pedir(cliente, modelo, sessao, autorizar(nome="  Joana   Ribeiro "))

    assert segunda["confirmacoes_pendentes"] == primeira["confirmacoes_pendentes"]
    assert visitantes_de(cliente) == []


@pytest.mark.parametrize("nome", ["Marina Duarte", "  marina DUARTE "])
def test_visitante_ja_autorizado_nao_pede_confirmacao(cliente, modelo, nome):
    sessao = nova_sessao(cliente, "302")

    resposta = pedir(cliente, modelo, sessao, autorizar(nome, "2030-03-16"))

    assert resposta["confirmacoes_pendentes"] == []
    assert resultados(cliente, sessao)[0]["status"] == "ja_autorizado"
    assert len(visitantes_de(cliente, "302")) == 1


def test_aprovar_quem_foi_autorizado_por_outra_sessao(cliente, modelo):
    pedidos = []
    for _ in range(2):
        sessao = nova_sessao(cliente)
        [pendencia] = pedir(cliente, modelo, sessao, autorizar())["confirmacoes_pendentes"]
        pedidos.append((sessao, pendencia))

    for sessao, pendencia in pedidos:
        assert responder(cliente, modelo, sessao, pendencia).status_code == 200

    assert visitantes_de(cliente) == [JOANA]
    assert resultados(cliente, pedidos[1][0])[-1]["mensagem"] == REPETIDA


def test_lista_so_os_visitantes_do_apartamento_da_sessao(cliente, modelo):
    sessao = nova_sessao(cliente, "201")
    listar = chamada("listar_meus_visitantes", apartamento="302")

    pedir(cliente, modelo, sessao, listar)

    [resultado] = resultados(cliente, sessao, "listar_meus_visitantes")
    assert [v["nome"] for v in resultado["visitantes"]] == ["Paulo Nogueira"]
    assert "Marina Duarte" not in json.dumps(eventos_de(cliente, sessao), ensure_ascii=False)


def test_apartamento_inventado_nao_muda_o_destino_da_autorizacao(cliente, modelo):
    sessao = nova_sessao(cliente)
    [pendencia] = pedir(cliente, modelo, sessao, autorizar(apartamento="302"))[
        "confirmacoes_pendentes"
    ]

    responder(cliente, modelo, sessao, pendencia)

    assert visitantes_de(cliente) == [JOANA]
    assert [v["nome"] for v in visitantes_de(cliente, "302")] == ["Marina Duarte"]


@pytest.mark.parametrize(
    "argumentos",
    [{"nome": "  "}, {"nome": 42}, {"data": "amanhã"}, {"data": 20300421}],
)
def test_argumento_invalido_nao_pede_confirmacao(cliente, modelo, argumentos):
    sessao = nova_sessao(cliente)

    resposta = pedir(cliente, modelo, sessao, autorizar(**argumentos))

    assert resposta["confirmacoes_pendentes"] == []
    assert resultados(cliente, sessao)[0]["status"] == "entrada_invalida"


def test_responde_a_pendencia_mais_antiga_de_outro_especialista_apos_reinicio(
    caminhos, modelo
):
    with novo_cliente(caminhos, modelo) as cliente:
        sessao = nova_sessao(cliente)
        reservar = chamada("reservar_area", area="salao-de-festas", data="2030-04-20")
        pedir(cliente, modelo, sessao, reservar, agente="reservas")
        salao, visita = pedir(cliente, modelo, sessao, autorizar())["confirmacoes_pendentes"]

    with novo_cliente(caminhos, modelo) as reiniciado:
        primeira = responder(reiniciado, modelo, sessao, salao)
        assert primeira.json()["confirmacoes_pendentes"] == [visita]
        assert visitantes_de(reiniciado) == []
        assert responder(reiniciado, modelo, sessao, visita).status_code == 200

        assert visitantes_de(reiniciado) == [JOANA]
        reservas = reiniciado.get("/apartamentos/101/reservas").json()
        assert "2030-04-20" in [r["data"] for r in reservas]
