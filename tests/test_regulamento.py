"""Garantia 4: o regulamento é consultado, não carregado."""

import copy
import json
import re

import pytest
from fastapi.testclient import TestClient
from modelo_falso import ModeloFalso, chamada, texto, transferir

from aurora import config
from aurora.agentes.regulamento import CAPITULOS_POR_PERGUNTA
from aurora.api.app import criar_app
from aurora.dominio.modelos import EntradaInvalida
from aurora.dominio.regulamento import Regulamento

ARQUIVO = config.DIR_DADOS / "regulamento.md"
PISCINA = 4
PERGUNTA = "Até que horas a piscina funciona aos domingos?"
RESPOSTA = "Aos domingos a piscina funciona até as 20h (Art. 22)."


@pytest.fixture(scope="module")
def regulamento():
    return Regulamento(ARQUIVO)


def trechos(capitulos) -> set[str]:
    """Frases dos capítulos, longas o bastante para não coincidirem por acaso.

    Os cabeçalhos ficam de fora: os títulos fazem parte do índice.
    """
    return {
        frase.strip()
        for capitulo in capitulos
        for linha in capitulo.texto.splitlines()
        if not linha.startswith("## ")
        for frase in re.split(r"(?<=[.;:]) ", linha)
        if len(frase.strip()) >= 30
    }


class Espiao(ModeloFalso):
    """Guarda tudo o que o agente mandou ao modelo."""

    pedidos: list = []

    async def generate_content_async(self, llm_request, stream=False):
        self.pedidos.append(copy.deepcopy(llm_request))
        async for resposta in super().generate_content_async(llm_request, stream):
            yield resposta

    def tudo_que_recebeu(self) -> str:
        return "\n".join(
            str(pedido.config.system_instruction)
            + json.dumps(
                [c.model_dump(mode="json", exclude_none=True) for c in pedido.contents],
                ensure_ascii=False,
            )
            for pedido in self.pedidos
        ).replace("\\n", "\n")


@pytest.fixture
def modelos():
    return {nome: Espiao(model=nome) for nome in
            ("coordenador", "reservas", "visitantes", "regulamento")}


@pytest.fixture
def cliente(tmp_path, modelos):
    app = criar_app(tmp_path / "dominio.db", tmp_path / "sessoes.db", modelos.__getitem__)
    with TestClient(app) as novo:
        yield novo


def nova_sessao(cliente):
    return cliente.post("/sessoes", json={"apartamento": "101"}).json()["session_id"]


def perguntar(cliente, modelos, session_id, *consultas, mensagem=PERGUNTA):
    """Roda um turno em que o especialista faz as consultas dadas antes de responder."""
    modelos["coordenador"].roteiro = [
        chamada("regulamento", request=mensagem),
        texto(RESPOSTA),
    ]
    modelos["regulamento"].roteiro = [*consultas, texto(RESPOSTA)]
    resposta = cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": mensagem})
    assert resposta.status_code == 200
    return resposta.json()


def resultados_das_consultas(modelos):
    """O que a tool de consulta devolveu ao especialista, na ordem."""
    return [
        parte.function_response.response
        for conteudo in modelos["regulamento"].pedidos[-1].contents
        for parte in conteudo.parts
        if parte.function_response
    ]


def eventos_de(cliente, session_id):
    return cliente.get(f"/sessoes/{session_id}/eventos").json()


def textos_de(valor):
    if isinstance(valor, str):
        yield valor
    elif isinstance(valor, dict):
        for item in valor.values():
            yield from textos_de(item)
    elif isinstance(valor, list):
        for item in valor:
            yield from textos_de(item)


def test_divide_o_regulamento_sem_perder_texto(regulamento):
    original = ARQUIVO.read_text(encoding="utf-8")

    assert len(regulamento.capitulos) == 14
    assert regulamento.capitulo(PISCINA).titulo == "Piscina"
    assert "das 9h às 20h" in regulamento.capitulo(PISCINA).texto
    remontado = "\n\n".join(c.texto for c in regulamento.capitulos)
    assert original.strip().endswith(remontado)
    assert original.replace(remontado, "").strip().count("\n") == 0  # sobra o título


def test_indice_traz_so_os_titulos(regulamento):
    linhas = regulamento.indice().splitlines()

    assert linhas == [f"{c.numero}. {c.titulo}" for c in regulamento.capitulos]
    assert "Art." not in regulamento.indice()


@pytest.mark.parametrize("numero", [0, 15, -1, "4", 4.5, True, None, [4]])
def test_capitulo_inexistente(regulamento, numero):
    with pytest.raises(EntradaInvalida):
        regulamento.capitulo(numero)


def test_especialista_recebe_so_o_capitulo_consultado(cliente, modelos, regulamento):
    corpo = perguntar(
        cliente, modelos, nova_sessao(cliente), chamada("consultar_capitulo", numero=PISCINA)
    )

    assert corpo == {"resposta": RESPOSTA, "confirmacoes_pendentes": []}
    lido = modelos["regulamento"].tudo_que_recebeu()
    assert regulamento.capitulo(PISCINA).texto in lido
    outros = [c for c in regulamento.capitulos if c.numero != PISCINA]
    assert not [t for t in trechos(outros) if t in lido]


def test_nenhum_evento_traz_o_regulamento(cliente, modelos, regulamento):
    session_id = nova_sessao(cliente)
    modelos["coordenador"].roteiro = [transferir("reservas")]
    modelos["reservas"].roteiro = [chamada("listar_minhas_reservas"), texto("RSV-1377")]
    cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": "Minhas reservas?"})

    perguntar(cliente, modelos, session_id, chamada("consultar_capitulo", numero=PISCINA))

    eventos = eventos_de(cliente, session_id)
    gravado = "\n".join(textos_de(eventos))
    # Inclusive o capítulo consultado: dele, só passa o que o especialista escreveu.
    assert not [t for t in trechos(regulamento.capitulos) if t in gravado]
    chamadas = [
        parte["function_call"]["name"]
        for evento in eventos
        for parte in evento.get("content", {}).get("parts", [])
        if "function_call" in parte
    ]
    assert chamadas == ["transfer_to_agent", "listar_minhas_reservas", "regulamento"]


def test_agentes_da_conversa_nunca_recebem_o_regulamento(cliente, modelos, regulamento):
    session_id = nova_sessao(cliente)
    perguntar(cliente, modelos, session_id, chamada("consultar_capitulo", numero=PISCINA))
    modelos["coordenador"].roteiro = [transferir("visitantes")]
    modelos["visitantes"].roteiro = [texto("nenhum")]

    cliente.post(f"/sessoes/{session_id}/mensagens", json={"texto": "E meus visitantes?"})

    for nome in ("coordenador", "visitantes"):
        recebido = modelos[nome].tudo_que_recebeu()
        assert modelos[nome].pedidos
        assert not [t for t in trechos(regulamento.capitulos) if t in recebido], nome


def test_especialista_nao_recebe_a_conversa(cliente, modelos):
    session_id = nova_sessao(cliente)
    perguntar(cliente, modelos, session_id, mensagem="primeira pergunta")
    modelos["regulamento"].pedidos.clear()

    perguntar(cliente, modelos, session_id, mensagem="segunda pergunta")

    recebido = [
        parte.text for c in modelos["regulamento"].pedidos[0].contents for parte in c.parts
    ]
    assert recebido == ["segunda pergunta"]


def test_instrucao_do_especialista_tem_o_indice_sem_o_texto(cliente, modelos, regulamento):
    perguntar(cliente, modelos, nova_sessao(cliente))

    instrucao = str(modelos["regulamento"].pedidos[0].config.system_instruction)
    assert regulamento.indice() in instrucao
    assert not [t for t in trechos(regulamento.capitulos) if t in instrucao]


def test_limita_os_capitulos_lidos_por_pergunta(cliente, modelos, regulamento):
    numeros = list(range(1, CAPITULOS_POR_PERGUNTA + 2))
    consultas = [chamada("consultar_capitulo", numero=n) for n in numeros]
    # Reler um capítulo já consultado continua permitido.
    consultas.append(chamada("consultar_capitulo", numero=1))

    perguntar(cliente, modelos, nova_sessao(cliente), *consultas)

    resultados = resultados_das_consultas(modelos)
    assert [r.get("capitulo") for r in resultados] == [1, 2, 3, None, 1]
    assert resultados[3]["status"] == "limite_de_consultas"


def test_limite_vale_para_chamadas_na_mesma_resposta(cliente, modelos):
    juntas = [chamada("consultar_capitulo", numero=n) for n in range(1, 7)]

    perguntar(cliente, modelos, nova_sessao(cliente), juntas)

    capitulos = [r.get("capitulo") for r in resultados_das_consultas(modelos)]
    assert capitulos == [1, 2, 3, None, None, None]


def test_limite_recomeca_na_pergunta_seguinte(cliente, modelos):
    session_id = nova_sessao(cliente)
    juntas = [chamada("consultar_capitulo", numero=n) for n in (1, 2, 3)]
    perguntar(cliente, modelos, session_id, juntas)
    modelos["regulamento"].pedidos.clear()

    perguntar(cliente, modelos, session_id, chamada("consultar_capitulo", numero=PISCINA))

    assert resultados_das_consultas(modelos)[0]["capitulo"] == PISCINA


@pytest.mark.parametrize("numero", [99, "IV", None])
def test_numero_errado_vira_resposta_da_tool(cliente, modelos, numero):
    perguntar(
        cliente, modelos, nova_sessao(cliente), chamada("consultar_capitulo", numero=numero)
    )

    assert resultados_das_consultas(modelos)[0]["status"] == "entrada_invalida"
