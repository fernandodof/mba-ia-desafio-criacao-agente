"""Garantia 5: gravações simultâneas nunca geram duas reservas ativas."""

import multiprocessing
import sqlite3
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from threading import Barrier

import pytest

from aurora.dominio import banco
from aurora.dominio.condominio import Condominio
from aurora.dominio.modelos import Situacao

CONCORRENTES = 12
APARTAMENTOS = ["101", "102", "201", "202", "301", "302"]


def _reservar(caminho, indice):
    return Condominio(caminho).reservar(
        APARTAMENTOS[indice % len(APARTAMENTOS)],
        "salao-de-festas",
        "2030-05-11",
        sessao_id=f"s{indice}",
        chamada_id="c1",
    ).situacao


def _ativas(caminho):
    with banco.conectar(caminho) as conexao:
        return conexao.execute(
            "SELECT COUNT(*) FROM reservas "
            "WHERE area = 'salao-de-festas' AND data = '2030-05-11' AND cancelada_em IS NULL"
        ).fetchone()[0]


@pytest.mark.parametrize("rodada", range(5))
def test_threads_simultaneas(condominio, banco_teste, rodada):
    largada = Barrier(CONCORRENTES)

    def disputar(indice):
        largada.wait()
        return _reservar(banco_teste, indice)

    with ThreadPoolExecutor(CONCORRENTES) as executor:
        situacoes = list(executor.map(disputar, range(CONCORRENTES)))

    assert situacoes.count(Situacao.CRIADA) == 1
    assert _ativas(banco_teste) == 1


def test_processos_simultaneos(condominio, banco_teste):
    contexto = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(4, mp_context=contexto) as executor:
        situacoes = list(
            executor.map(_reservar, [banco_teste] * CONCORRENTES, range(CONCORRENTES))
        )

    assert situacoes.count(Situacao.CRIADA) == 1
    assert _ativas(banco_teste) == 1


def test_o_banco_recusa_a_segunda_reserva_mesmo_sem_o_codigo_python(condominio, banco_teste):
    inserir = (
        "INSERT INTO reservas (codigo, apartamento, area, data) "
        "VALUES (?, ?, 'salao-de-festas', '2030-03-16')"
    )
    with banco.conectar(banco_teste) as conexao, pytest.raises(sqlite3.IntegrityError):
        conexao.execute(inserir, ("RSV-OUTRA", "101"))
