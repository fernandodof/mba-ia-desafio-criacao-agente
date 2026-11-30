"""Conexão, esquema e carga inicial do banco do condomínio."""

import json
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

VERSAO_ESQUEMA = 1

ESQUEMA = (
    """
    CREATE TABLE apartamentos (
        numero  TEXT PRIMARY KEY,
        morador TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE areas (
        id   TEXT PRIMARY KEY,
        nome TEXT NOT NULL,
        taxa REAL NOT NULL
    )
    """,
    # Cancelar preenche cancelada_em: a linha fica, e o código nunca volta a ser usado.
    """
    CREATE TABLE reservas (
        codigo       TEXT PRIMARY KEY,
        apartamento  TEXT NOT NULL REFERENCES apartamentos (numero),
        area         TEXT NOT NULL REFERENCES areas (id),
        data         TEXT NOT NULL,
        cancelada_em TEXT,
        sessao_id    TEXT,
        chamada_id   TEXT
    )
    """,
    # Uma única reserva ativa por área e data, garantida no instante da gravação.
    """
    CREATE UNIQUE INDEX reserva_ativa_por_area_e_data
        ON reservas (area, data) WHERE cancelada_em IS NULL
    """,
    # A mesma chamada de tool nunca grava duas vezes.
    """
    CREATE UNIQUE INDEX reserva_por_chamada
        ON reservas (sessao_id, chamada_id)
    """,
    """
    CREATE TABLE visitantes (
        apartamento TEXT NOT NULL REFERENCES apartamentos (numero),
        nome        TEXT NOT NULL,
        nome_chave  TEXT NOT NULL,
        data        TEXT NOT NULL,
        sessao_id   TEXT,
        chamada_id  TEXT,
        UNIQUE (apartamento, nome_chave, data),
        UNIQUE (sessao_id, chamada_id)
    )
    """,
)


def chave_do_nome(nome: str) -> str:
    """Ignora caixa, espaços repetidos e forma Unicode ao comparar nomes."""
    return unicodedata.normalize("NFC", " ".join(nome.split())).casefold()


@contextmanager
def conectar(caminho: Path) -> Iterator[sqlite3.Connection]:
    conexao = sqlite3.connect(caminho, timeout=30, isolation_level=None)
    try:
        conexao.row_factory = sqlite3.Row
        conexao.execute("PRAGMA foreign_keys = ON")
        yield conexao
    finally:
        conexao.close()


@contextmanager
def transacao(caminho: Path) -> Iterator[sqlite3.Connection]:
    """Transação de escrita: o bloqueio é obtido já no início."""
    with conectar(caminho) as conexao:
        conexao.execute("BEGIN IMMEDIATE")
        try:
            yield conexao
        except BaseException:
            conexao.execute("ROLLBACK")
            raise
        conexao.execute("COMMIT")


def inicializar(caminho: Path, dir_dados: Path) -> bool:
    """Cria e carrega o banco se ele ainda não existe. Nunca sobrescreve.

    Devolve True quando fez a carga.
    """
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with transacao(caminho) as conexao:
        if conexao.execute("PRAGMA user_version").fetchone()[0] == VERSAO_ESQUEMA:
            return False
        for comando in ESQUEMA:
            conexao.execute(comando)
        _carregar(conexao, dir_dados)
        conexao.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")
    return True


def apagar(caminho: Path) -> None:
    """Remove um banco SQLite e os arquivos auxiliares dele."""
    for sufixo in ("", "-journal", "-wal", "-shm"):
        caminho.with_name(caminho.name + sufixo).unlink(missing_ok=True)


def _carregar(conexao: sqlite3.Connection, dir_dados: Path) -> None:
    def ler(arquivo: str) -> list[dict]:
        return json.loads((dir_dados / arquivo).read_text(encoding="utf-8"))

    conexao.executemany(
        "INSERT INTO apartamentos (numero, morador) VALUES (:numero, :morador)",
        ler("apartamentos.json"),
    )
    conexao.executemany(
        "INSERT INTO areas (id, nome, taxa) VALUES (:id, :nome, :taxa)",
        ler("areas.json"),
    )
    conexao.executemany(
        "INSERT INTO reservas (codigo, apartamento, area, data) "
        "VALUES (:codigo, :apartamento, :area, :data)",
        ler("reservas.json"),
    )
    conexao.executemany(
        "INSERT INTO visitantes (apartamento, nome, nome_chave, data) "
        "VALUES (:apartamento, :nome, :nome_chave, :data)",
        [v | {"nome_chave": chave_do_nome(v["nome"])} for v in ler("visitantes.json")],
    )
