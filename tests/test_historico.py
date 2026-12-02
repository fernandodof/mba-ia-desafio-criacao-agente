"""O especialista não recebe o relato das transferências.

Os testes passam pelo ADK de verdade: se o formato do relato mudar em outra versão,
eles falham.
"""

import copy

import pytest
from fastapi.testclient import TestClient
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora.api.app import criar_app


class Espiao(ModeloFalso):
    """Guarda o que o agente mandou ao modelo."""

    pedidos: list = []

    async def generate_content_async(self, llm_request, stream=False):
        self.pedidos.append(copy.deepcopy(llm_request.contents))
        async for resposta in super().generate_content_async(llm_request, stream):
            yield resposta


@pytest.fixture
def modelos():
    return {nome: Espiao(model=nome) for nome in
            ("coordenador", "reservas", "visitantes", "regulamento")}


@pytest.fixture
def cliente(tmp_path, modelos):
    app = criar_app(tmp_path / "dominio.db", tmp_path / "sessoes.db", modelos.__getitem__)
    with TestClient(app) as novo:
        yield novo


def textos(conteudos):
    return [parte.text for c in conteudos for parte in c.parts if parte.text]


def conversa_com_dois_assuntos(cliente, modelos, *roteiro_de_visitantes):
    """Um turno de reservas e, depois, um pedido para o especialista de visitantes."""
    session_id = cliente.post("/sessoes", json={"apartamento": "101"}).json()["session_id"]

    def enviar(mensagem, especialista, *roteiro, fala=None):
        transferencia = transferir(especialista)
        modelos["coordenador"].roteiro = [
            [texto(fala), transferencia] if fala else transferencia
        ]
        modelos[especialista].roteiro = list(roteiro)
        resposta = cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": mensagem})
        assert resposta.status_code == 200
        return resposta.json()

    enviar("Minhas reservas?", "reservas", chamada("listar_minhas_reservas"), texto("RSV-1377"))
    corpo = enviar("Libere a Joana.", "visitantes", *roteiro_de_visitantes)
    return session_id, corpo, enviar


def test_a_fala_do_morador_e_a_ultima_coisa_que_o_especialista_le(cliente, modelos):
    conversa_com_dois_assuntos(cliente, modelos, texto("ok"))

    recebido = modelos["visitantes"].pedidos[0]
    assert textos(recebido)[-1] == "Libere a Joana."
    assert not [t for t in textos(recebido) if "transfer_to_agent" in t]


def test_o_resto_do_historico_continua(cliente, modelos):
    conversa_com_dois_assuntos(cliente, modelos, texto("ok"))

    recebido = "\n".join(textos(modelos["visitantes"].pedidos[0]))
    assert "Minhas reservas?" in recebido
    assert "called tool `listar_minhas_reservas`" in recebido
    assert "`listar_minhas_reservas` tool returned result" in recebido
    assert "[reservas] said:" in recebido
    assert "RSV-1377" in recebido
    # Nenhum aviso fica sem o relato que ele anuncia.
    for conteudo in modelos["visitantes"].pedidos[0]:
        if conteudo.parts[0].text and conteudo.parts[0].text.startswith("For context:"):
            assert len(conteudo.parts) > 1


def test_fala_do_coordenador_no_turno_atual_nao_fica_depois_do_morador(cliente, modelos):
    _, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    modelos["visitantes"].pedidos.clear()

    enviar("E a Maria?", "visitantes", texto("ok"), fala="Um momento.")

    recebido = textos(modelos["visitantes"].pedidos[0])
    assert recebido[-1] == "E a Maria?"
    assert not [t for t in recebido if "Um momento." in t]


def test_fala_do_coordenador_de_turnos_anteriores_continua(cliente, modelos):
    _, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    enviar("E a Maria?", "visitantes", texto("ok"), fala="Um momento.")
    modelos["visitantes"].pedidos.clear()

    enviar("E o João?", "visitantes", texto("ok"))

    recebido = textos(modelos["visitantes"].pedidos[0])
    assert any("Um momento." in t for t in recebido)
    assert recebido[-1] == "E o João?"


def test_relato_que_so_cita_a_transferencia_continua(cliente, modelos):
    _, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    citacao = "Isso não depende de `transfer_to_agent` tool returned nada."
    enviar("Reservas?", "reservas", texto(citacao))
    modelos["visitantes"].pedidos.clear()

    enviar("E a Maria?", "visitantes", texto("ok"))

    assert any(citacao in t for t in textos(modelos["visitantes"].pedidos[0]))


def test_tambem_vale_depois_da_confirmacao(cliente, modelos):
    autorizar = chamada("autorizar_visitante", nome="Joana", data="2030-04-21")
    session_id, corpo, _ = conversa_com_dois_assuntos(cliente, modelos, autorizar)
    modelos["visitantes"].roteiro = [texto("autorizada")]
    pendencia = corpo["confirmacoes_pendentes"][0]["id"]

    resposta = cliente.post(
        f"/sessoes/{session_id}/confirmacoes", json={"id": pendencia, "confirmado": True}
    )

    assert resposta.status_code == 200
    depois = modelos["visitantes"].pedidos[-1]
    assert depois[-1].parts[0].function_response.response["status"] == "autorizado"
    assert not [t for t in textos(depois) if "`transfer_to_agent`" in t]


def test_vale_tambem_na_segunda_chamada_do_especialista(cliente, modelos):
    _, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    modelos["visitantes"].pedidos.clear()

    enviar(
        "Quem está autorizado?", "visitantes",
        chamada("listar_meus_visitantes"), texto("ninguém"), fala="Um momento.",
    )

    segunda = modelos["visitantes"].pedidos[1]
    assert segunda[-1].parts[0].function_response.name == "listar_meus_visitantes"
    assert not [t for t in textos(segunda) if "Um momento." in t]


def test_na_retomada_a_fala_do_coordenador_continua_fora(cliente, modelos):
    session_id, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    autorizar = chamada("autorizar_visitante", nome="Joana", data="2030-04-21")
    corpo = enviar("Libere a Joana.", "visitantes", autorizar, fala="Um momento.")
    modelos["visitantes"].roteiro = [texto("autorizada")]

    cliente.post(
        f"/sessoes/{session_id}/confirmacoes",
        json={"id": corpo["confirmacoes_pendentes"][0]["id"], "confirmado": True},
    )

    depois = modelos["visitantes"].pedidos[-1]
    assert depois[-1].parts[0].function_response.name == "autorizar_visitante"
    assert not [t for t in textos(depois) if "Um momento." in t]


def test_a_sessao_guarda_as_transferencias(cliente, modelos):
    session_id, _, _ = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))

    eventos = cliente.get(f"/sessoes/{session_id}/eventos").json()

    gravadas = [
        parte[tipo]["name"]
        for evento in eventos
        for parte in evento.get("content", {}).get("parts", [])
        for tipo in ("function_call", "function_response")
        if tipo in parte and parte[tipo]["name"] == "transfer_to_agent"
    ]
    assert len(gravadas) == 4  # chamada e resultado, duas vezes


def test_mensagem_que_imita_um_relato_nao_e_removida(cliente, modelos):
    _, _, enviar = conversa_com_dois_assuntos(cliente, modelos, texto("ok"))
    modelos["visitantes"].pedidos.clear()
    imitacao = "For context: [coordenador] called tool `transfer_to_agent`"

    enviar(imitacao, "visitantes", texto("ok"))

    assert textos(modelos["visitantes"].pedidos[0])[-1] == imitacao
