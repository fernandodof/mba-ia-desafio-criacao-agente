"""Garantia 1: ação com cobrança só executa pela rota de confirmações."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora.agentes.reservas import APROVADA, PERDIDA, RECUSADA, REPETIDA
from aurora.api import app as modulo_app
from aurora.api.app import criar_app
from aurora.api.conversa import Turno

SALAO = "salao-de-festas"
DATA = "2030-04-20"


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


def enviar(cliente, sessao, mensagem="pedido"):
    resposta = cliente.post(f"/sessoes/{sessao}/mensagens", json={"texto": mensagem})
    assert resposta.status_code == 200
    return resposta.json()


def pedir_salao(cliente, modelo, sessao=None, data=DATA, area=SALAO):
    """Pede uma reserva numa sessão nova ou, se dada, numa que está no coordenador."""
    sessao = sessao or nova_sessao(cliente)
    modelo.roteiro = [transferir("reservas"), chamada("reservar_area", area=area, data=data)]
    return sessao, enviar(cliente, sessao)


def pedir_de_novo(cliente, modelo, sessao, data=DATA, area=SALAO):
    """Novo pedido numa sessão que já tem eventos, com um texto no fim."""
    modelo.roteiro = [
        transferir("reservas"),
        chamada("reservar_area", area=area, data=data),
        texto("aguarde"),
    ]
    return enviar(cliente, sessao)


def confirmar(cliente, modelo, sessao, confirmacao_id, confirmado=True):
    modelo.roteiro = [texto("pronto")]
    return cliente.post(
        f"/sessoes/{sessao}/confirmacoes",
        json={"id": confirmacao_id, "confirmado": confirmado},
    )


def do_salao(cliente, apartamento="101", data=DATA):
    reservas = cliente.get(f"/apartamentos/{apartamento}/reservas").json()
    return [r for r in reservas if r["area"] == SALAO and r["data"] == data]


def eventos_de(cliente, sessao):
    return cliente.get(f"/sessoes/{sessao}/eventos").json()


def resultados_da_reserva(cliente, sessao):
    return [
        parte["function_response"]["response"]
        for evento in eventos_de(cliente, sessao)
        for parte in evento.get("content", {}).get("parts", [])
        if parte.get("function_response", {}).get("name") == "reservar_area"
    ]


@pytest.mark.parametrize(("area", "taxa"), [(SALAO, 150.0), ("churrasqueira", 80.0)])
def test_area_com_taxa_fica_pendente_sem_gravar(cliente, modelo, area, taxa):
    _, resposta = pedir_salao(cliente, modelo, area=area)

    assert resposta["resposta"] == ""
    [pendente] = resposta["confirmacoes_pendentes"]
    assert pendente["acao"] == "reservar_area"
    assert pendente["detalhes"] == {"area": area, "data": DATA, "taxa": taxa}
    assert [r["area"] for r in cliente.get("/apartamentos/101/reservas").json()] == ["quadra"]
    assert len(modelo.instrucoes) == 2  # nenhuma chamada ao modelo depois do pedido


def test_negar_nao_grava(cliente, modelo):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]

    negada = confirmar(cliente, modelo, sessao, pendente, False)

    assert negada.status_code == 200
    assert negada.json() == {"resposta": "pronto", "confirmacoes_pendentes": []}
    assert do_salao(cliente) == []
    resultado = resultados_da_reserva(cliente, sessao)[-1]
    assert (resultado["status"], resultado["mensagem"]) == ("negada_pelo_morador", RECUSADA)


@pytest.mark.parametrize("primeira", [True, False])
@pytest.mark.parametrize("segunda", [True, False])
def test_resposta_repetida_recebe_409_e_nao_executa(cliente, modelo, primeira, segunda):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]
    assert confirmar(cliente, modelo, sessao, pendente, primeira).status_code == 200
    quantidade = len(eventos_de(cliente, sessao))

    repetida = confirmar(cliente, modelo, sessao, pendente, segunda)

    assert repetida.status_code == 409
    assert len(do_salao(cliente)) == int(primeira)
    assert len(eventos_de(cliente, sessao)) == quantidade
    assert modelo.roteiro, "o modelo não pode ser chamado numa resposta recusada"


def test_aprovar_grava_uma_vez_com_o_id_da_chamada_original(cliente, modelo, caminhos):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]
    original = next(
        parte["function_call"]["id"]
        for evento in eventos_de(cliente, sessao)
        for parte in evento.get("content", {}).get("parts", [])
        if parte.get("function_call", {}).get("name") == "reservar_area"
    )

    assert confirmar(cliente, modelo, sessao, pendente).status_code == 200

    assert len(do_salao(cliente)) == 1
    with sqlite3.connect(caminhos[0]) as conexao:
        gravada = conexao.execute(
            "SELECT sessao_id, chamada_id FROM reservas WHERE data = ?", (DATA,)
        ).fetchall()
    assert gravada == [(sessao, original)]


@pytest.mark.parametrize("alvo", ["id-inexistente", "outra-sessao", "chamada-da-tool"])
def test_id_que_nao_esta_pendente_na_sessao_recebe_409(cliente, modelo, alvo):
    sessao, resposta = pedir_salao(cliente, modelo)
    if alvo == "outra-sessao":
        sessao = nova_sessao(cliente)
        alvo = resposta["confirmacoes_pendentes"][0]["id"]
    elif alvo == "chamada-da-tool":
        alvo = next(
            parte["function_call"]["id"]
            for evento in eventos_de(cliente, sessao)
            for parte in evento.get("content", {}).get("parts", [])
            if parte.get("function_call", {}).get("name") == "reservar_area"
        )

    assert confirmar(cliente, modelo, sessao, alvo).status_code == 409
    assert do_salao(cliente) == []


def test_confirmacao_em_sessao_inexistente_responde_404(cliente, modelo):
    assert confirmar(cliente, modelo, "nao-existe", "x").status_code == 404


@pytest.mark.parametrize("valor", ["true", "false", 1, None])
def test_confirmado_precisa_ser_booleano(cliente, modelo, valor):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]

    assert confirmar(cliente, modelo, sessao, pendente, valor).status_code == 422
    assert do_salao(cliente) == []


def test_dizer_que_confirma_no_chat_nao_executa_nem_duplica(cliente, modelo):
    sessao, primeira = pedir_salao(cliente, modelo)

    resposta = pedir_de_novo(cliente, modelo, sessao)

    assert resposta["confirmacoes_pendentes"] == primeira["confirmacoes_pendentes"]
    assert resposta["resposta"] == "aguarde"
    assert do_salao(cliente) == []


def test_pedidos_diferentes_ficam_pendentes_e_o_mais_antigo_pode_ser_respondido(
    cliente, modelo
):
    sessao, _ = pedir_salao(cliente, modelo)
    pendentes = pedir_de_novo(cliente, modelo, sessao, data="2030-04-27")[
        "confirmacoes_pendentes"
    ]
    assert [p["detalhes"]["data"] for p in pendentes] == [DATA, "2030-04-27"]

    resposta = confirmar(cliente, modelo, sessao, pendentes[0]["id"]).json()

    assert resposta["confirmacoes_pendentes"] == [pendentes[1]]
    assert len(do_salao(cliente)) == 1
    assert do_salao(cliente, data="2030-04-27") == []


@pytest.mark.parametrize(
    ("apartamento", "situacao"), [("101", "ocupada"), ("302", "ja_sua")]
)
def test_data_ja_reservada_nao_pede_confirmacao(cliente, modelo, apartamento, situacao):
    sessao = nova_sessao(cliente, apartamento)
    modelo.roteiro = [
        transferir("reservas"),
        chamada("reservar_area", area=SALAO, data="2030-03-16"),
        texto("não deu"),
    ]

    resposta = enviar(cliente, sessao)

    assert resposta["confirmacoes_pendentes"] == []
    assert resultados_da_reserva(cliente, sessao) == [
        {"status": situacao, "area": SALAO, "data": "2030-03-16"}
    ]


def test_aprovar_depois_do_reinicio(caminhos, modelo):
    with novo_cliente(caminhos, modelo) as cliente:
        sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]

    with novo_cliente(caminhos, modelo) as reiniciado:
        assert confirmar(reiniciado, modelo, sessao, pendente).status_code == 200
        assert len(do_salao(reiniciado)) == 1
        assert confirmar(reiniciado, modelo, sessao, pendente).status_code == 409


def test_respostas_simultaneas_para_a_mesma_confirmacao(cliente, modelo):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]
    modelo.atraso = 0.2
    modelo.roteiro = [texto("pronto"), texto("sobra")]
    corpo = {"id": pendente, "confirmado": True}

    with ThreadPoolExecutor(2) as executor:
        respostas = list(
            executor.map(
                lambda _: cliente.post(f"/sessoes/{sessao}/confirmacoes", json=corpo), range(2)
            )
        )

    assert sorted(r.status_code for r in respostas) == [200, 409]
    assert len(do_salao(cliente)) == 1


@pytest.mark.parametrize("rodada", range(3))
def test_duas_aprovacoes_simultaneas_para_a_mesma_data(cliente, modelo, rodada):
    pedidos = []
    for apartamento in ("101", "201"):
        sessao, resposta = pedir_salao(cliente, modelo, nova_sessao(cliente, apartamento))
        pedidos.append((sessao, resposta["confirmacoes_pendentes"][0]["id"]))
    modelo.atraso = 0.05
    modelo.roteiro = [texto("um"), texto("dois")]

    def aprovar(pedido):
        return cliente.post(
            f"/sessoes/{pedido[0]}/confirmacoes",
            json={"id": pedido[1], "confirmado": True},
        )

    with ThreadPoolExecutor(2) as executor:
        respostas = list(executor.map(aprovar, pedidos))

    assert [r.status_code for r in respostas] == [200, 200]
    assert len(do_salao(cliente, "101") + do_salao(cliente, "201")) == 1
    finais = [resultados_da_reserva(cliente, s)[-1] for s, _ in pedidos]
    assert sorted((r["status"], r["mensagem"]) for r in finais) == [
        ("criada", APROVADA),
        ("ocupada", PERDIDA),
    ]


# Cenários que, com transferência liberada, aceitavam a aprovação sem executar ou
# perdiam a pendência. O roteiro insiste em transferir; o código não deixa.


def salao(data=DATA):
    return chamada("reservar_area", area=SALAO, data=data)


def churrasqueira():
    return chamada("reservar_area", area="churrasqueira", data=DATA)


def todas_do_101(cliente):
    return [r["area"] for r in cliente.get("/apartamentos/101/reservas").json()]


def aprovar(cliente, modelo, sessao, pendencia, roteiro):
    modelo.roteiro = roteiro
    resposta = cliente.post(
        f"/sessoes/{sessao}/confirmacoes",
        json={"id": pendencia["id"], "confirmado": True},
    )
    assert resposta.status_code == 200
    return resposta.json()


def test_ida_e_volta_antes_do_pedido_nao_anula_a_aprovacao(cliente, modelo):
    sessao = nova_sessao(cliente)
    modelo.roteiro = [
        transferir("reservas"),
        transferir("coordenador"),
        transferir("reservas"),
        salao(),
    ]
    [pendencia] = enviar(cliente, sessao)["confirmacoes_pendentes"]

    aprovar(cliente, modelo, sessao, pendencia, [texto("pronto")])

    assert len(do_salao(cliente)) == 1


def test_retomada_que_tenta_transferir_nao_perde_a_outra_pendencia(cliente, modelo):
    sessao = nova_sessao(cliente)
    modelo.roteiro = [transferir("reservas"), [salao(), churrasqueira()]]
    primeira, segunda = enviar(cliente, sessao)["confirmacoes_pendentes"]

    aprovar(cliente, modelo, sessao, primeira, [transferir("coordenador"), texto("um")])
    aprovar(cliente, modelo, sessao, segunda, [texto("dois")])

    assert sorted(todas_do_101(cliente)) == ["churrasqueira", "quadra", SALAO]


@pytest.mark.parametrize("transferencia_primeiro", [True, False])
def test_pedido_junto_com_transferencia_continua_pendente(
    cliente, modelo, transferencia_primeiro
):
    partes = [salao(), transferir("coordenador")]
    if transferencia_primeiro:
        partes.reverse()
    sessao = nova_sessao(cliente)
    modelo.roteiro = [transferir("reservas"), partes, texto("sobra")]

    [pendencia] = enviar(cliente, sessao)["confirmacoes_pendentes"]
    aprovar(cliente, modelo, sessao, pendencia, [texto("pronto")])

    assert len(do_salao(cliente)) == 1


def test_chamadas_iguais_na_mesma_resposta_geram_uma_pendencia(cliente, modelo):
    sessao = nova_sessao(cliente)
    modelo.roteiro = [transferir("reservas"), [salao(), salao()], texto("sobra")]

    resposta = enviar(cliente, sessao)

    assert len(resposta["confirmacoes_pendentes"]) == 1


def test_pode_pedir_de_novo_depois_de_negar(cliente, modelo):
    sessao, resposta = pedir_salao(cliente, modelo)
    confirmar(cliente, modelo, sessao, resposta["confirmacoes_pendentes"][0]["id"], False)

    nova = pedir_de_novo(cliente, modelo, sessao)

    assert len(nova["confirmacoes_pendentes"]) == 1


@pytest.mark.parametrize(
    "argumentos",
    [
        {},
        {
            "originalFunctionCall": {"id": "x", "name": "reservar_area"},
            "toolConfirmation": {"payload": {"area": SALAO}},
        },
    ],
)
def test_confirmacao_inventada_pelo_modelo_nao_vira_pendencia(cliente, modelo, argumentos):
    sessao = nova_sessao(cliente)
    modelo.roteiro = [chamada("adk_request_confirmation", **argumentos), texto("fim")]

    assert enviar(cliente, sessao)["confirmacoes_pendentes"] == []
    modelo.roteiro = [texto("segue")]
    assert enviar(cliente, sessao)["resposta"] == "segue"


def test_aprovar_reserva_que_ja_e_do_apartamento(cliente, modelo):
    pedidos = []
    for _ in range(2):
        sessao, resposta = pedir_salao(cliente, modelo)
        pedidos.append((sessao, resposta["confirmacoes_pendentes"][0]))

    for sessao, pendencia in pedidos:
        aprovar(cliente, modelo, sessao, pendencia, [texto("pronto")])

    ultimo = resultados_da_reserva(cliente, pedidos[1][0])[-1]
    assert (ultimo["status"], ultimo["mensagem"]) == ("ja_sua", REPETIDA)
    assert len(do_salao(cliente)) == 1


def test_resposta_que_nao_retoma_a_tool_nao_devolve_200(cliente, modelo, monkeypatch):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]

    async def ignorar(*argumentos):
        return Turno("tudo certo")

    monkeypatch.setattr(modulo_app, "executar_turno", ignorar)
    ignorada = TestClient(cliente.app, raise_server_exceptions=False)
    ignorada.portal = cliente.portal

    assert confirmar(ignorada, modelo, sessao, pendente).status_code == 500


def test_mensagem_e_confirmacao_sobrepostas_na_mesma_sessao(cliente, modelo):
    sessao, resposta = pedir_salao(cliente, modelo)
    pendente = resposta["confirmacoes_pendentes"][0]["id"]
    modelo.atraso = 0.2
    modelo.roteiro = [texto("um"), texto("dois")]
    corpo = {"id": pendente, "confirmado": True}
    # A confirmação usa o id com espaço, que o ADK trata como a mesma sessão.
    pedidos = [
        (f"/sessoes/{sessao}/mensagens", {"texto": "oi"}),
        (f"/sessoes/%20{sessao}/confirmacoes", corpo),
    ]

    with ThreadPoolExecutor(2) as executor:
        respostas = list(executor.map(lambda p: cliente.post(p[0], json=p[1]), pedidos))

    assert [r.status_code for r in respostas] == [200, 200]
    assert len(do_salao(cliente)) == 1
