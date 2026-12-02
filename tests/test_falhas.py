"""Falha do modelo no meio do turno: o que já foi feito vale, e o morador é avisado."""

import pytest
from fastapi.testclient import TestClient
from google.genai import errors
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora.api.app import criar_app
from aurora.api.conversa import RESPOSTA_DE_FALHA
from aurora.api.falhas import CONFIRMACAO_PERDIDA, SEM_RESPOSTA_DO_MODELO

SALAO = "salao-de-festas"
DATA = "2030-04-20"


def falha_429():
    return errors.ClientError(429, {"error": {"message": "cota esgotada"}})


@pytest.fixture
def modelo():
    return ModeloFalso()


@pytest.fixture
def cliente(tmp_path, modelo):
    app = criar_app(tmp_path / "dominio.db", tmp_path / "sessoes.db", lambda agente: modelo)
    with TestClient(app, raise_server_exceptions=False) as novo:
        yield novo


def sessao_nova(cliente):
    return cliente.post("/sessoes", json={"apartamento": "101"}).json()["session_id"]


def pedir_salao(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [transferir("reservas"), chamada("reservar_area", area=SALAO, data=DATA)]
    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "reserve"})
    return sessao, resposta.json()["confirmacoes_pendentes"][0]["id"]


def responder(cliente, sessao, pendente, confirmado=True):
    return cliente.post(
        f"/sessoes/{sessao}/confirmacoes", json={"id": pendente, "confirmado": confirmado}
    )


def reservas_do_salao(cliente):
    return [r for r in cliente.get("/apartamentos/101/reservas").json() if r["area"] == SALAO]


def test_falha_do_modelo_depois_da_reserva_responde_200_com_o_resultado(cliente, modelo, caplog):
    sessao, pendente = pedir_salao(cliente, modelo)
    modelo.roteiro = [falha_429()]

    resposta = responder(cliente, sessao, pendente)

    assert resposta.status_code == 200
    codigo = reservas_do_salao(cliente)[0]["codigo"]
    assert resposta.json()["resposta"] == (
        f"A reserva de {SALAO} para {DATA} foi feita (código {codigo})."
    )
    assert resposta.json()["confirmacoes_pendentes"] == []
    assert "cota esgotada" not in resposta.text
    assert "o modelo falhou no turno" in caplog.text


def test_falha_do_modelo_depois_da_autorizacao_responde_200(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("visitantes"),
        chamada("autorizar_visitante", nome="Joana Ribeiro", data=DATA),
    ]
    pendente = cliente.post(
        f"/sessoes/{sessao}/mensagens", json={"texto": "libere"}
    ).json()["confirmacoes_pendentes"][0]["id"]
    modelo.roteiro = [falha_429()]

    resposta = responder(cliente, sessao, pendente)

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == f"A entrada de Joana Ribeiro em {DATA} foi autorizada."
    assert [v["nome"] for v in cliente.get("/apartamentos/101/visitantes").json()
            ].count("Joana Ribeiro") == 1


def test_falha_do_modelo_depois_da_recusa_responde_200(cliente, modelo):
    sessao, pendente = pedir_salao(cliente, modelo)
    modelo.roteiro = [falha_429()]

    resposta = responder(cliente, sessao, pendente, confirmado=False)

    assert resposta.status_code == 200
    assert "recusou" in resposta.json()["resposta"]
    assert reservas_do_salao(cliente) == []


def test_falha_do_modelo_depois_do_cancelamento_responde_200(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("cancelar_reserva", codigo="RSV-1377"),
        falha_429(),
    ]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "cancele"})

    assert resposta.status_code == 200
    assert resposta.json()["resposta"].endswith("foi cancelada (RSV-1377).")
    assert [r["codigo"] for r in cliente.get("/apartamentos/101/reservas").json()
            if r["codigo"] == "RSV-1377"] == []


def test_falha_do_modelo_sem_nada_feito_responde_503(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [falha_429()]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "oi"})

    assert resposta.status_code == 503
    assert resposta.json()["detail"] == SEM_RESPOSTA_DO_MODELO


def test_falha_so_depois_de_uma_consulta_tambem_responde_503(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("listar_minhas_reservas"),
        falha_429(),
    ]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "minhas reservas"})

    assert resposta.status_code == 503


def test_a_acao_de_um_turno_anterior_nao_vale_no_turno_que_falhou(cliente, modelo):
    sessao, pendente = pedir_salao(cliente, modelo)
    modelo.roteiro = [texto("pronto")]
    assert responder(cliente, sessao, pendente).status_code == 200
    modelo.roteiro = [falha_429()]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "e agora?"})

    assert resposta.status_code == 503


def test_mensagem_de_erro_do_modelo_com_acao_feita_usa_o_resultado(cliente, modelo):
    from google.adk.models.llm_response import LlmResponse

    sessao, pendente = pedir_salao(cliente, modelo)
    modelo.roteiro = [LlmResponse(error_code="500", error_message="interno")]

    resposta = responder(cliente, sessao, pendente)

    assert resposta.status_code == 200
    assert "foi feita" in resposta.json()["resposta"]
    assert "interno" not in resposta.text


def test_erro_do_modelo_sem_acao_feita_avisa_com_200(cliente, modelo):
    from google.adk.models.llm_response import LlmResponse

    sessao = sessao_nova(cliente)
    modelo.roteiro = [LlmResponse(error_code="500", error_message="interno")]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "oi"})

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == RESPOSTA_DE_FALHA


def test_a_sessao_continua_usavel_depois_da_falha(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [falha_429()]
    assert cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "a"}).status_code == 503
    modelo.roteiro = [texto("olá")]

    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": "b"})

    assert (resposta.status_code, resposta.json()["resposta"]) == (200, "olá")


def mensagem(cliente, sessao, texto_do_morador="pedido"):
    return cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": texto_do_morador})


def test_reserva_que_o_apartamento_ja_tinha_responde_200(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("reservar_area", area="quadra", data="2030-03-09"),
        falha_429(),
    ]

    resposta = mensagem(cliente, sessao)

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == (
        "O apartamento já tinha a reserva de quadra para 2030-03-09."
    )


def test_data_ocupada_por_outro_apartamento_responde_200_sem_dizer_de_quem(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("reservar_area", area=SALAO, data="2030-03-16"),
        falha_429(),
    ]

    resposta = mensagem(cliente, sessao)

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == (
        "A data 2030-03-16 já estava ocupada; a reserva não foi feita."
    )
    assert "302" not in resposta.text and "RSV-4821" not in resposta.text


def test_cancelamento_de_reserva_de_outro_apartamento_responde_200(cliente, modelo):
    sessao = sessao_nova(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("cancelar_reserva", codigo="RSV-4821"),
        falha_429(),
    ]

    resposta = mensagem(cliente, sessao)

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == "O apartamento não tem essa reserva; nada foi cancelado."
    assert "RSV-4821" in [r["codigo"] for r in cliente.get("/apartamentos/302/reservas").json()]


def test_visitante_que_ja_estava_autorizado_responde_200(cliente, modelo):
    sessao = sessao_nova(cliente)
    autorizar = chamada("autorizar_visitante", nome="Joana Ribeiro", data=DATA)
    modelo.roteiro = [transferir("visitantes"), autorizar]
    pendente = mensagem(cliente, sessao).json()["confirmacoes_pendentes"][0]["id"]
    modelo.roteiro = [texto("pronto")]
    assert responder(cliente, sessao, pendente).status_code == 200
    modelo.roteiro = [transferir("visitantes"), autorizar, falha_429()]

    resposta = mensagem(cliente, sessao)

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == (
        f"A entrada de Joana Ribeiro em {DATA} já estava autorizada."
    )


def test_tool_que_falha_na_retomada_avisa_que_a_confirmacao_nao_vale_mais(
    cliente, modelo, monkeypatch, caplog
):
    sessao, pendente = pedir_salao(cliente, modelo)

    def quebrar(*argumentos, **nomeados):
        raise RuntimeError("banco indisponível")

    monkeypatch.setattr("aurora.dominio.condominio.Condominio.reservar", quebrar)
    modelo.roteiro = [texto("pronto")]

    resposta = responder(cliente, sessao, pendente)

    assert resposta.status_code == 500
    assert resposta.json()["detail"] == CONFIRMACAO_PERDIDA
    assert "banco indisponível" not in resposta.text
    assert "falhou" in caplog.text
    assert reservas_do_salao(cliente) == []
    assert responder(cliente, sessao, pendente).status_code == 409
