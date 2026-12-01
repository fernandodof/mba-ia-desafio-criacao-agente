"""Regras de negócio do condomínio. Não depende do ADK.

Toda consulta ou alteração de reservas e visitantes recebe o apartamento e
filtra por ele. A exceção é a agenda de uma área, que só revela se a data
está livre ou ocupada.
"""

import re
import secrets
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from . import banco
from .modelos import (
    Area,
    EntradaInvalida,
    Reserva,
    ResultadoReserva,
    Situacao,
    Visitante,
)

_FORMATO_DATA = re.compile(r"\d{4}-\d{2}-\d{2}")
_CHAMADA_REUTILIZADA = "esta chamada já gravou outro pedido; faça o pedido novamente"


# Os valores chegam do modelo sem checagem de tipo.
def _validar_data(data: str) -> str:
    if isinstance(data, str) and _FORMATO_DATA.fullmatch(data):
        try:
            date.fromisoformat(data)
            return data
        except ValueError:
            pass
    raise EntradaInvalida(f"data inválida: {data!r}; use o formato AAAA-MM-DD")


def _validar_nome(nome: str) -> str:
    limpo = " ".join(nome.split()) if isinstance(nome, str) else ""
    if not limpo:
        raise EntradaInvalida("o nome do visitante é obrigatório")
    return limpo


def _novo_codigo() -> str:
    return f"RSV-{secrets.token_hex(4).upper()}"


class Condominio:
    def __init__(self, caminho_banco: Path):
        self._banco = caminho_banco

    def inicializar(self, dir_dados: Path) -> bool:
        return banco.inicializar(self._banco, dir_dados)

    # Cadastro

    def apartamento_existe(self, numero: str) -> bool:
        return self._consultar(
            "SELECT 1 FROM apartamentos WHERE numero = ?", (numero,)
        ) != []

    def listar_areas(self) -> list[Area]:
        linhas = self._consultar("SELECT id, nome, taxa FROM areas ORDER BY id")
        return [Area(**linha) for linha in linhas]

    def area(self, area_id: str) -> Area:
        linhas = []
        if isinstance(area_id, str):
            linhas = self._consultar(
                "SELECT id, nome, taxa FROM areas WHERE id = ?", (area_id,)
            )
        if not linhas:
            validas = ", ".join(a.id for a in self.listar_areas())
            raise EntradaInvalida(f"área desconhecida: {area_id!r}; use {validas}")
        return Area(**linhas[0])

    # Reservas

    def listar_reservas(self, apartamento: str) -> list[Reserva]:
        linhas = self._consultar(
            "SELECT codigo, area, data FROM reservas "
            "WHERE apartamento = ? AND cancelada_em IS NULL ORDER BY data, area",
            (apartamento,),
        )
        return [Reserva(**linha) for linha in linhas]

    def situacao_da_data(self, apartamento: str, area_id: str, data: str) -> Situacao:
        """LIVRE, JA_SUA ou OCUPADA. Nunca diz de quem é a reserva alheia."""
        self.area(area_id)
        _validar_data(data)
        with banco.conectar(self._banco) as conexao:
            dona = self._reserva_ativa(conexao, area_id, data)
        if dona is None:
            return Situacao.LIVRE
        return Situacao.JA_SUA if dona["apartamento"] == apartamento else Situacao.OCUPADA

    def reservar(
        self, apartamento: str, area_id: str, data: str, *, sessao_id: str, chamada_id: str
    ) -> ResultadoReserva:
        """Grava a reserva. Quem decide a disputa é o índice único do banco."""
        self.area(area_id)
        _validar_data(data)
        with banco.transacao(self._banco) as conexao:
            repetida = conexao.execute(
                "SELECT codigo, area, data FROM reservas "
                "WHERE sessao_id = ? AND chamada_id = ? AND apartamento = ?",
                (sessao_id, chamada_id, apartamento),
            ).fetchone()
            if repetida:
                if (repetida["area"], repetida["data"]) != (area_id, data):
                    raise EntradaInvalida(_CHAMADA_REUTILIZADA)
                return ResultadoReserva(Situacao.CRIADA, Reserva(**repetida))
            while True:
                reserva = Reserva(_novo_codigo(), area_id, data)
                try:
                    conexao.execute(
                        "INSERT INTO reservas "
                        "(codigo, apartamento, area, data, sessao_id, chamada_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (reserva.codigo, apartamento, area_id, data, sessao_id, chamada_id),
                    )
                except sqlite3.IntegrityError:
                    dona = self._reserva_ativa(conexao, area_id, data)
                    if dona is not None:
                        if dona["apartamento"] != apartamento:
                            return ResultadoReserva(Situacao.OCUPADA)
                        existente = Reserva(dona["codigo"], area_id, data)
                        return ResultadoReserva(Situacao.JA_SUA, existente)
                    if self._codigo_em_uso(conexao, reserva.codigo):
                        continue
                    raise
                return ResultadoReserva(Situacao.CRIADA, reserva)

    def cancelar_reserva(
        self,
        apartamento: str,
        *,
        codigo: str | None = None,
        area_id: str | None = None,
        data: str | None = None,
    ) -> ResultadoReserva:
        """Cancela por código ou por área e data, só dentro do próprio apartamento.

        Tudo o que for informado precisa coincidir com a mesma reserva.
        """
        if codigo is not None and not isinstance(codigo, str):
            raise EntradaInvalida("o código da reserva precisa ser um texto")
        if not codigo and not (area_id and data):
            raise EntradaInvalida("informe o código da reserva ou a área e a data")
        filtros, valores = [], []
        if codigo:
            filtros.append("codigo = ?")
            valores.append(codigo.strip().upper())
        if area_id:
            filtros.append("area = ?")
            valores.append(self.area(area_id).id)
        if data:
            filtros.append("data = ?")
            valores.append(_validar_data(data))
        filtro = " AND ".join(filtros)
        with banco.transacao(self._banco) as conexao:
            linha = conexao.execute(
                "SELECT codigo, area, data FROM reservas "
                f"WHERE apartamento = ? AND cancelada_em IS NULL AND {filtro}",
                (apartamento, *valores),
            ).fetchone()
            if linha is None:
                return ResultadoReserva(Situacao.NAO_ENCONTRADA)
            conexao.execute(
                "UPDATE reservas SET cancelada_em = ? WHERE codigo = ?",
                (datetime.now(timezone.utc).isoformat(), linha["codigo"]),
            )
        return ResultadoReserva(Situacao.CANCELADA, Reserva(**linha))

    # Visitantes

    def nome_de_visitante(self, nome: str) -> str:
        """O nome como será registrado, sem espaços sobrando."""
        return _validar_nome(nome)

    def listar_visitantes(self, apartamento: str) -> list[Visitante]:
        linhas = self._consultar(
            "SELECT nome, data FROM visitantes WHERE apartamento = ? ORDER BY data, nome",
            (apartamento,),
        )
        return [Visitante(**linha) for linha in linhas]

    def situacao_do_visitante(self, apartamento: str, nome: str, data: str) -> Situacao:
        """LIVRE (ainda não autorizado) ou JA_AUTORIZADO."""
        chave = banco.chave_do_nome(_validar_nome(nome))
        linhas = self._consultar(
            "SELECT 1 FROM visitantes WHERE apartamento = ? AND nome_chave = ? AND data = ?",
            (apartamento, chave, _validar_data(data)),
        )
        return Situacao.JA_AUTORIZADO if linhas else Situacao.LIVRE

    def autorizar_visitante(
        self, apartamento: str, nome: str, data: str, *, sessao_id: str, chamada_id: str
    ) -> Situacao:
        nome = _validar_nome(nome)
        chave = banco.chave_do_nome(nome)
        _validar_data(data)
        with banco.transacao(self._banco) as conexao:
            repetida = conexao.execute(
                "SELECT nome_chave, data FROM visitantes "
                "WHERE sessao_id = ? AND chamada_id = ? AND apartamento = ?",
                (sessao_id, chamada_id, apartamento),
            ).fetchone()
            if repetida:
                if (repetida["nome_chave"], repetida["data"]) != (chave, data):
                    raise EntradaInvalida(_CHAMADA_REUTILIZADA)
                return Situacao.AUTORIZADO
            try:
                conexao.execute(
                    "INSERT INTO visitantes "
                    "(apartamento, nome, nome_chave, data, sessao_id, chamada_id) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (apartamento, nome, chave, data, sessao_id, chamada_id),
                )
            except sqlite3.IntegrityError:
                existe = conexao.execute(
                    "SELECT 1 FROM visitantes "
                    "WHERE apartamento = ? AND nome_chave = ? AND data = ?",
                    (apartamento, chave, data),
                ).fetchone()
                if existe:
                    return Situacao.JA_AUTORIZADO
                raise
        return Situacao.AUTORIZADO

    # Apoio

    def _consultar(self, sql: str, valores: tuple = ()) -> list[sqlite3.Row]:
        with banco.conectar(self._banco) as conexao:
            return conexao.execute(sql, valores).fetchall()

    @staticmethod
    def _reserva_ativa(conexao: sqlite3.Connection, area_id: str, data: str):
        return conexao.execute(
            "SELECT codigo, apartamento FROM reservas "
            "WHERE area = ? AND data = ? AND cancelada_em IS NULL",
            (area_id, data),
        ).fetchone()

    @staticmethod
    def _codigo_em_uso(conexao: sqlite3.Connection, codigo: str) -> bool:
        return conexao.execute(
            "SELECT 1 FROM reservas WHERE codigo = ?", (codigo,)
        ).fetchone() is not None
