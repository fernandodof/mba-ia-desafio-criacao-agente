"""Comandos expostos por `uv run`."""

from . import config
from .dominio import banco
from .dominio.condominio import Condominio


def api() -> None:
    """Sobe a API em http://localhost:8000."""
    import uvicorn
    from dotenv import load_dotenv

    from .api.app import criar_app

    load_dotenv(config.RAIZ / ".env")
    uvicorn.run(criar_app(), host=config.HOST, port=config.PORTA)


def restaurar() -> None:
    """Volta os dados ao estado de dados/ e apaga as sessões. Rode com a API parada."""
    banco.apagar(config.BANCO_DOMINIO)
    banco.apagar(config.BANCO_SESSOES)
    Condominio(config.BANCO_DOMINIO).inicializar(config.DIR_DADOS)
    print("Dados do condomínio restaurados e sessões apagadas.")
