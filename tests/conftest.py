import pytest

from aurora import config
from aurora.dominio.condominio import Condominio


@pytest.fixture
def banco_teste(tmp_path):
    return tmp_path / "dominio.db"


@pytest.fixture
def condominio(banco_teste):
    novo = Condominio(banco_teste)
    novo.inicializar(config.DIR_DADOS)
    return novo
