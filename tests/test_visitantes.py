import pytest

from aurora.dominio.modelos import EntradaInvalida, Situacao, Visitante


def autorizar(condominio, apartamento="101", nome="Joana Ribeiro", data="2030-04-21", chamada="c1"):
    return condominio.autorizar_visitante(
        apartamento, nome, data, sessao_id="s1", chamada_id=chamada
    )


def test_autoriza_visitante_so_para_o_proprio_apartamento(condominio):
    assert autorizar(condominio) == Situacao.AUTORIZADO

    assert condominio.listar_visitantes("101") == [Visitante("Joana Ribeiro", "2030-04-21")]
    assert Visitante("Joana Ribeiro", "2030-04-21") not in condominio.listar_visitantes("302")


def test_visitante_duplicado_ignora_caixa_e_espacos(condominio):
    autorizar(condominio, chamada="c1")

    assert autorizar(condominio, nome="  joana   RIBEIRO ", chamada="c2") == Situacao.JA_AUTORIZADO
    assert len(condominio.listar_visitantes("101")) == 1
    assert (
        condominio.situacao_do_visitante("101", "JOANA ribeiro", "2030-04-21")
        == Situacao.JA_AUTORIZADO
    )


def test_visitante_ja_cadastrado_nos_dados_iniciais(condominio):
    situacao = autorizar(condominio, "302", "Marina Duarte", "2030-03-16")

    assert situacao == Situacao.JA_AUTORIZADO


def test_mesma_chamada_grava_uma_vez(condominio):
    autorizar(condominio, chamada="c1")

    assert autorizar(condominio, chamada="c1") == Situacao.AUTORIZADO
    assert len(condominio.listar_visitantes("101")) == 1


@pytest.mark.parametrize(("nome", "data"), [("   ", "2030-04-21"), ("Joana", "amanhã")])
def test_recusa_entrada_invalida(condominio, nome, data):
    with pytest.raises(EntradaInvalida):
        autorizar(condominio, nome=nome, data=data)


@pytest.mark.parametrize(("nome", "data"), [(123, "2030-04-21"), ("Joana", 20300421)])
def test_recusa_tipos_errados(condominio, nome, data):
    with pytest.raises(EntradaInvalida):
        autorizar(condominio, nome=nome, data=data)


def test_mesma_chamada_com_outro_visitante_e_recusada(condominio):
    autorizar(condominio, chamada="c1")

    with pytest.raises(EntradaInvalida):
        autorizar(condominio, nome="Carlos Lima", chamada="c1")

    assert len(condominio.listar_visitantes("101")) == 1
