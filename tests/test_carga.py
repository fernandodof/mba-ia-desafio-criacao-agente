from aurora import comandos, config
from aurora.dominio.condominio import Condominio
from aurora.dominio.modelos import Reserva, Visitante


def test_carrega_o_estado_inicial(condominio):
    assert condominio.listar_reservas("101") == [Reserva("RSV-1377", "quadra", "2030-03-09")]
    assert condominio.listar_visitantes("302") == [Visitante("Marina Duarte", "2030-03-16")]
    assert [(a.id, a.taxa) for a in condominio.listar_areas()] == [
        ("churrasqueira", 80.0),
        ("quadra", 0.0),
        ("salao-de-festas", 150.0),
    ]
    assert condominio.apartamento_existe("101")
    assert not condominio.apartamento_existe("999")


def test_nova_inicializacao_nao_sobrescreve(condominio):
    condominio.cancelar_reserva("101", codigo="RSV-1377")

    assert condominio.inicializar(config.DIR_DADOS) is False
    assert condominio.listar_reservas("101") == []


def test_restaurar_volta_os_dados_e_apaga_as_sessoes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BANCO_DOMINIO", tmp_path / "dominio.db")
    monkeypatch.setattr(config, "BANCO_SESSOES", tmp_path / "sessoes.db")
    condominio = Condominio(config.BANCO_DOMINIO)
    condominio.inicializar(config.DIR_DADOS)
    condominio.cancelar_reserva("101", codigo="RSV-1377")
    config.BANCO_SESSOES.write_bytes(b"sessoes antigas")

    comandos.restaurar()

    assert [r.codigo for r in condominio.listar_reservas("101")] == ["RSV-1377"]
    assert not config.BANCO_SESSOES.exists()
