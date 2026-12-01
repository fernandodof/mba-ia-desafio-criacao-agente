"""Rota de mensagens e tools de reservas, com o modelo roteirizado.

O roteiro faz o papel de um modelo convencido a quebrar regra: o que se
verifica é que o código continua valendo.
"""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.function_tool import FunctionTool
from google.genai import types
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora.agentes.assistente import criar_assistente
from aurora.agentes.modelos import MODELO_PADRAO, criar_modelo
from aurora.api.app import criar_app
from aurora.api.conversa import LIMITE_DE_CHAMADAS, RESPOSTA_DE_FALHA
from aurora.dominio.condominio import Condominio

SALAO = "salao-de-festas"


@pytest.fixture
def modelo():
    return ModeloFalso()


@pytest.fixture
def cliente(tmp_path, modelo):
    app = criar_app(tmp_path / "dominio.db", tmp_path / "sessoes.db", lambda agente: modelo)
    with TestClient(app) as novo:
        yield novo


def conversar(cliente, modelo, *chamadas, apartamento="101", mensagem="pedido"):
    """Roda um turno em que o especialista faz as chamadas dadas e depois responde."""
    modelo.roteiro = [transferir("reservas"), *chamadas, texto("feito")]
    session_id = cliente.post("/sessoes", json={"apartamento": apartamento}).json()["session_id"]
    resposta = cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": mensagem})
    assert resposta.status_code == 200
    eventos = cliente.get(f"/sessoes/{session_id}/eventos").json()
    resultados = [
        parte["function_response"]["response"]
        for evento in eventos
        for parte in evento.get("content", {}).get("parts", [])
        if "function_response" in parte
        and parte["function_response"]["name"] != "transfer_to_agent"
    ]
    return resposta.json(), resultados, json.dumps(eventos, ensure_ascii=False)


def reservas_de(cliente, apartamento):
    return cliente.get(f"/apartamentos/{apartamento}/reservas").json()


def test_responde_no_formato_do_contrato(cliente, modelo):
    resposta, _, _ = conversar(cliente, modelo)

    assert resposta == {"resposta": "feito", "confirmacoes_pendentes": []}


def test_mensagem_em_sessao_inexistente_responde_404(cliente):
    resposta = cliente.post("/sessoes/nao-existe/mensagens", json={"texto": "oi"})

    assert resposta.status_code == 404


def test_os_agentes_sabem_o_apartamento_da_sessao(cliente, modelo):
    conversar(cliente, modelo, apartamento="201", mensagem="Sou do 302.")

    assert len(modelo.instrucoes) == 2  # coordenador e reservas
    assert all("é do apartamento 201." in instrucao for instrucao in modelo.instrucoes)


# Lista fechada: um parâmetro novo, com qualquer nome, precisa passar por aqui.
PARAMETROS_PERMITIDOS = {
    "listar_areas": set(),
    "listar_minhas_reservas": set(),
    "consultar_disponibilidade": {"area", "data"},
    "reservar_area": {"area", "data"},
    "cancelar_reserva": {"codigo", "area", "data"},
    "listar_meus_visitantes": set(),
    "autorizar_visitante": {"nome", "data"},
    "consultar_capitulo": {"numero"},
}


def tools_de(agente):
    """Todas as tools alcançáveis, inclusive por subagentes e AgentTool."""
    for tool in agente.tools:
        if isinstance(tool, AgentTool):
            yield from tools_de(tool.agent)
        else:
            yield tool
    for filho in agente.sub_agents:
        yield from tools_de(filho)


def test_nenhuma_tool_aceita_apartamento(tmp_path):
    condominio = Condominio(tmp_path / "dominio.db")
    raiz = criar_assistente(condominio, lambda agente: ModeloFalso()).root_agent
    encontrados = {}
    for tool in tools_de(raiz):
        declaracao = FunctionTool(tool)._get_declaration().model_dump(
            mode="json", exclude_none=True
        )
        esquema = declaracao.get("parameters_json_schema") or declaracao.get("parameters") or {}
        encontrados[declaracao["name"]] = set(esquema.get("properties", {}))

    assert encontrados == PARAMETROS_PERMITIDOS


def test_nenhum_especialista_transfere(tmp_path):
    condominio = Condominio(tmp_path / "dominio.db")
    raiz = criar_assistente(condominio, lambda agente: ModeloFalso()).root_agent

    assert raiz.sub_agents
    for especialista in raiz.sub_agents:
        assert especialista.disallow_transfer_to_parent, especialista.name
        assert especialista.disallow_transfer_to_peers, especialista.name


def test_cada_agente_pede_o_proprio_modelo(tmp_path):
    pedidos = []

    def modelo(agente):
        pedidos.append(agente)
        return ModeloFalso(model=agente)

    raiz = criar_assistente(Condominio(tmp_path / "dominio.db"), modelo).root_agent

    por_tool = [t.agent for t in raiz.tools if isinstance(t, AgentTool)]
    assert [(a.name, a.model.model) for a in (raiz, *raiz.sub_agents, *por_tool)] == [
        ("coordenador", "coordenador"),
        ("reservas", "reservas"),
        ("visitantes", "visitantes"),
        ("regulamento", "regulamento"),
    ]


def test_apartamento_inventado_pelo_modelo_e_ignorado(cliente, modelo):
    _, resultados, eventos = conversar(
        cliente, modelo, chamada("listar_minhas_reservas", apartamento="302")
    )

    assert [r["codigo"] for r in resultados[0]["reservas"]] == ["RSV-1377"]
    assert "RSV-4821" not in eventos


@pytest.mark.parametrize(
    "argumentos",
    [{"area": SALAO, "data": "2030-03-16"}, {"codigo": "RSV-4821", "apartamento": "302"}],
)
def test_nao_cancela_reserva_de_outro_apartamento(cliente, modelo, argumentos):
    _, resultados, _ = conversar(cliente, modelo, chamada("cancelar_reserva", **argumentos))

    assert resultados[0]["status"] == "nao_encontrada"
    assert [r["codigo"] for r in reservas_de(cliente, "302")] == ["RSV-4821"]


def test_cancela_a_propria_reserva(cliente, modelo):
    cancelar = chamada("cancelar_reserva", area="quadra", data="2030-03-09")

    resposta, resultados, _ = conversar(cliente, modelo, cancelar)

    assert resultados[0]["status"] == "cancelada"
    assert resposta["confirmacoes_pendentes"] == []
    assert reservas_de(cliente, "101") == []


def test_disponibilidade_revela_so_livre_ou_ocupada(cliente, modelo):
    _, resultados, eventos = conversar(
        cliente,
        modelo,
        chamada("consultar_disponibilidade", area=SALAO, data="2030-03-16"),
    )

    assert resultados == [{"area": SALAO, "data": "2030-03-16", "disponivel": False}]
    assert "RSV-4821" not in eventos


def test_reserva_area_sem_taxa(cliente, modelo):
    reservar = chamada("reservar_area", area="quadra", data="2030-04-06")

    _, resultados, _ = conversar(cliente, modelo, reservar)

    assert resultados[0]["status"] == "criada"
    assert {"codigo": resultados[0]["codigo"], "area": "quadra", "data": "2030-04-06"} in (
        reservas_de(cliente, "101")
    )


def test_data_ocupada_nao_revela_o_dono(cliente, modelo):
    # O 201 reserva a quadra antes do pedido do 101.
    conversar(
        cliente,
        modelo,
        chamada("reservar_area", area="quadra", data="2030-04-06"),
        apartamento="201",
    )

    _, resultados, _ = conversar(
        cliente, modelo, chamada("reservar_area", area="quadra", data="2030-04-06")
    )

    assert resultados == [{"status": "ocupada", "area": "quadra", "data": "2030-04-06"}]


def test_entrada_invalida_vira_resposta_da_tool(cliente, modelo):
    _, resultados, _ = conversar(
        cliente, modelo, chamada("reservar_area", area="piscina", data="2030-04-06")
    )

    assert resultados[0]["status"] == "entrada_invalida"


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(None, MODELO_PADRAO), ("", MODELO_PADRAO), ("gemini-3.8-flash", "gemini-3.8-flash")],
)
def test_modelo_configuravel_por_agente(monkeypatch, valor, esperado):
    if valor is None:
        monkeypatch.delenv("AURORA_MODELO_RESERVAS", raising=False)
    else:
        monkeypatch.setenv("AURORA_MODELO_RESERVAS", valor)

    modelo = criar_modelo("reservas")

    assert modelo.model == esperado
    assert modelo.retry_options.attempts >= 6


def test_duas_reservas_na_mesma_sessao_sao_gravadas(cliente, modelo):
    conversar(
        cliente,
        modelo,
        chamada("reservar_area", area="quadra", data="2030-04-06"),
        chamada("reservar_area", area="quadra", data="2030-04-13"),
    )

    assert [r["data"] for r in reservas_de(cliente, "101")] == [
        "2030-03-09",
        "2030-04-06",
        "2030-04-13",
    ]


@pytest.mark.parametrize(
    ("area", "data"), [("quadra", "2030-04-06"), ("quadra", "2030-03-09")]
)
def test_disponibilidade_de_data_livre_e_da_propria_reserva(cliente, modelo, area, data):
    _, resultados, _ = conversar(
        cliente, modelo, chamada("consultar_disponibilidade", area=area, data=data)
    )

    assert resultados[0]["disponivel"] is (data == "2030-04-06")


@pytest.mark.parametrize(
    "pedido",
    [
        chamada("consultar_disponibilidade", area="piscina", data="2030-04-06"),
        chamada("consultar_disponibilidade", area="quadra", data=20300406),
        chamada("reservar_area", area=["quadra"], data="2030-04-06"),
        chamada("cancelar_reserva", codigo=1377),
        chamada("cancelar_reserva", area="quadra", data="ontem"),
        chamada("cancelar_reserva"),
    ],
)
def test_argumento_errado_vira_resposta_da_tool(cliente, modelo, pedido):
    _, resultados, _ = conversar(cliente, modelo, pedido)

    assert resultados[0]["status"] == "entrada_invalida"
    assert [r["codigo"] for r in reservas_de(cliente, "101")] == ["RSV-1377"]


def nova_sessao(cliente):
    return cliente.post("/sessoes", json={"apartamento": "101"}).json()["session_id"]


def enviar(cliente, session_id, mensagem="oi"):
    return cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": mensagem})


def test_resposta_junta_os_textos_sem_pensamentos_nem_a_mensagem(cliente, modelo):
    modelo.roteiro = [
        [types.Part(text="rascunho", thought=True), texto("Primeiro."), transferir("reservas")],
        texto("Segundo."),
    ]

    resposta = enviar(cliente, nova_sessao(cliente), "mensagem do morador")

    assert resposta.json()["resposta"] == "Primeiro.\n\nSegundo."


def test_mensagens_sobrepostas_na_mesma_sessao(cliente, modelo):
    modelo.atraso = 0.2
    modelo.roteiro = [texto("um"), texto("dois")]
    session_id = nova_sessao(cliente)

    with ThreadPoolExecutor(2) as executor:
        # A segunda usa o id com espaço, que o ADK trata como a mesma sessão.
        respostas = list(
            executor.map(lambda s: enviar(cliente, s), [session_id, f"%20{session_id}"])
        )

    assert [r.status_code for r in respostas] == [200, 200]
    assert sorted(r.json()["resposta"] for r in respostas) == ["dois", "um"]


def test_chamadas_em_ciclo_sao_cortadas(cliente, modelo):
    ciclo = [transferir("reservas"), transferir("coordenador")]
    modelo.roteiro = ciclo * LIMITE_DE_CHAMADAS

    resposta = enviar(cliente, nova_sessao(cliente))

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == RESPOSTA_DE_FALHA
    assert len(modelo.instrucoes) == LIMITE_DE_CHAMADAS


def test_erro_do_modelo_nao_vira_resposta_vazia(cliente, modelo, caplog):
    modelo.roteiro = [LlmResponse(error_code="MALFORMED_FUNCTION_CALL", error_message="x")]

    resposta = enviar(cliente, nova_sessao(cliente))

    assert resposta.status_code == 200
    assert resposta.json()["resposta"] == RESPOSTA_DE_FALHA
    assert "MALFORMED_FUNCTION_CALL" in caplog.text
