"""Comandos expostos por `uv run`."""

from . import config
from .dominio import banco
from .dominio.condominio import Condominio


def restaurar() -> None:
    """Volta os dados ao estado de dados/ e apaga as sessões. Rode com a API parada."""
    banco.apagar(config.BANCO_DOMINIO)
    banco.apagar(config.BANCO_SESSOES)
    Condominio(config.BANCO_DOMINIO).inicializar(config.DIR_DADOS)
    print("Dados do condomínio restaurados e sessões apagadas.")
