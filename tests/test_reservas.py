import pytest

from aurora.dominio import condominio as modulo
from aurora.dominio.modelos import EntradaInvalida, Situacao

SALAO = "salao-de-festas"


def reservar(condominio, apartamento, area=SALAO, data="2030-04-20", chamada="c1", sessao="s1"):
    return condominio.reservar(apartamento, area, data, sessao_id=sessao, chamada_id=chamada)


def test_reserva_data_livre(condominio):
    resultado = reservar(condominio, "101")

    assert resultado.situacao == Situacao.CRIADA
    assert resultado.reserva in condominio.listar_reservas("101")


def test_data_de_outro_apartamento_nao_revela_a_reserva(condominio):
    resultado = reservar(condominio, "101", data="2030-03-16")

    assert resultado.situacao == Situacao.OCUPADA
    assert resultado.reserva is None
    assert condominio.situacao_da_data("101", SALAO, "2030-03-16") == Situacao.OCUPADA
    assert [r.codigo for r in condominio.listar_reservas("302")] == ["RSV-4821"]


def test_repetir_a_propria_reserva_nao_duplica(condominio):
    primeira = reservar(condominio, "101", chamada="c1")
    segunda = reservar(condominio, "101", chamada="c2")

    assert segunda.situacao == Situacao.JA_SUA
    assert segunda.reserva == primeira.reserva
    assert condominio.situacao_da_data("101", SALAO, "2030-04-20") == Situacao.JA_SUA


def test_mesma_chamada_grava_uma_vez(condominio):
    primeira = reservar(condominio, "101", chamada="c1")
    condominio.cancelar_reserva("101", codigo=primeira.reserva.codigo)

    repetida = reservar(condominio, "101", chamada="c1")

    assert repetida.reserva == primeira.reserva
    assert condominio.situacao_da_data("101", SALAO, "2030-04-20") == Situacao.LIVRE


def test_cancelar_libera_a_data_sem_reaproveitar_o_codigo(condominio):
    primeira = reservar(condominio, "101", chamada="c1")
    condominio.cancelar_reserva("101", area_id=SALAO, data="2030-04-20")

    segunda = reservar(condominio, "201", chamada="c2", sessao="s2")

    assert segunda.situacao == Situacao.CRIADA
    assert segunda.reserva.codigo != primeira.reserva.codigo


def test_codigo_de_reserva_cancelada_nunca_se_repete(condominio, monkeypatch):
    condominio.cancelar_reserva("101", codigo="RSV-1377")
    codigos = iter(["RSV-1377", "RSV-4821", "RSV-NOVO"])
    monkeypatch.setattr(modulo, "_novo_codigo", lambda: next(codigos))

    assert reservar(condominio, "101").reserva.codigo == "RSV-NOVO"


@pytest.mark.parametrize(
    "filtro",
    [{"codigo": "RSV-4821"}, {"area_id": SALAO, "data": "2030-03-16"}],
)
def test_nao_cancela_reserva_de_outro_apartamento(condominio, filtro):
    resultado = condominio.cancelar_reserva("101", **filtro)

    assert resultado.situacao == Situacao.NAO_ENCONTRADA
    assert resultado.reserva is None
    assert [r.codigo for r in condominio.listar_reservas("302")] == ["RSV-4821"]


def test_cancela_a_propria_reserva(condominio):
    resultado = condominio.cancelar_reserva("101", area_id="quadra", data="2030-03-09")

    assert resultado.situacao == Situacao.CANCELADA
    assert condominio.listar_reservas("101") == []


@pytest.mark.parametrize(
    ("area", "data"),
    [("piscina", "2030-04-20"), (SALAO, "20/04/2030"), (SALAO, "20300420"), (SALAO, "2030-02-30")],
)
def test_recusa_entrada_invalida(condominio, area, data):
    with pytest.raises(EntradaInvalida):
        reservar(condominio, "101", area=area, data=data)


def test_cancelar_sem_identificar_a_reserva_e_invalido(condominio):
    with pytest.raises(EntradaInvalida):
        condominio.cancelar_reserva("101", area_id=SALAO)


def test_mesma_chamada_com_outros_dados_e_recusada(condominio):
    primeira = reservar(condominio, "101", chamada="c1")

    with pytest.raises(EntradaInvalida):
        reservar(condominio, "101", data="2030-05-01", chamada="c1")

    assert condominio.situacao_da_data("101", SALAO, "2030-05-01") == Situacao.LIVRE
    assert primeira.reserva in condominio.listar_reservas("101")


@pytest.mark.parametrize(
    "conflito",
    [{"area_id": SALAO}, {"data": "2030-04-06"}, {"area_id": "quadra", "data": "2030-04-06"}],
)
def test_cancelamento_exige_que_tudo_coincida(condominio, conflito):
    resultado = condominio.cancelar_reserva("101", codigo="RSV-1377", **conflito)

    assert resultado.situacao == Situacao.NAO_ENCONTRADA
    assert [r.codigo for r in condominio.listar_reservas("101")] == ["RSV-1377"]


@pytest.mark.parametrize(
    "filtro",
    [{"codigo": 1377}, {"area_id": ["quadra"], "data": "2030-03-09"},
     {"area_id": "quadra", "data": 20300309}],
)
def test_cancelamento_recusa_tipos_errados(condominio, filtro):
    with pytest.raises(EntradaInvalida):
        condominio.cancelar_reserva("101", **filtro)
