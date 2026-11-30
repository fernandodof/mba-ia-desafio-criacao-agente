"""Tipos devolvidos pelo domínio."""

from dataclasses import dataclass
from enum import StrEnum


class EntradaInvalida(ValueError):
    """Área, data ou nome que o domínio não aceita."""


class Situacao(StrEnum):
    LIVRE = "livre"
    CRIADA = "criada"
    JA_SUA = "ja_sua"
    OCUPADA = "ocupada"
    CANCELADA = "cancelada"
    NAO_ENCONTRADA = "nao_encontrada"
    AUTORIZADO = "autorizado"
    JA_AUTORIZADO = "ja_autorizado"


@dataclass(frozen=True)
class Area:
    id: str
    nome: str
    taxa: float


@dataclass(frozen=True)
class Reserva:
    codigo: str
    area: str
    data: str


@dataclass(frozen=True)
class Visitante:
    nome: str
    data: str


@dataclass(frozen=True)
class ResultadoReserva:
    situacao: Situacao
    # Preenchida somente quando a reserva é do apartamento que pediu.
    reserva: Reserva | None = None
