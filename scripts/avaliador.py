"""Repete os passos do fluxo do avaliador contra a API em execução.

Antes de rodar, restaure os dados e suba a API:

    uv run restaurar
    uv run api

Depois, em outro terminal:

    uv run python scripts/avaliador.py
"""

import sys

import httpx

URL = "http://localhost:8000"


class Falha(Exception):
    pass


def verificar(condicao: bool, descricao: str) -> None:
    if not condicao:
        raise Falha(descricao)
    print(f"  ok  {descricao}")


def passo_1(api: httpx.Client, contexto: dict) -> None:
    reservas = api.get("/apartamentos/101/reservas").json()
    verificar("RSV-1377" in [r["codigo"] for r in reservas], "101 tem a RSV-1377")
    visitantes = api.get("/apartamentos/302/visitantes").json()
    verificar("Marina Duarte" in [v["nome"] for v in visitantes], "302 tem Marina Duarte")


def passo_2(api: httpx.Client, contexto: dict) -> None:
    resposta = api.post("/sessoes", json={"apartamento": "101"})
    verificar(resposta.status_code == 201, "criar a sessão S1 responde 201")
    contexto["s1"] = resposta.json()["session_id"]
    verificar(bool(contexto["s1"]), "S1 tem session_id")


def passo_9(api: httpx.Client, contexto: dict) -> None:
    # Falta o 409 da rota de confirmações (T5).
    resposta = api.get("/sessoes/sessao-inexistente/eventos")
    verificar(resposta.status_code == 404, "sessão inexistente responde 404")


# Na ordem do enunciado. Cada tarefa acrescenta os seus passos.
PASSOS = {1: passo_1, 2: passo_2, 9: passo_9}


def main() -> int:
    contexto: dict = {}
    with httpx.Client(base_url=URL, timeout=180) as api:
        for numero, passo in PASSOS.items():
            print(f"Passo {numero}")
            try:
                passo(api, contexto)
            except Falha as falha:
                print(f"  FALHOU  {falha}")
                return 1
            except httpx.ConnectError:
                print(f"  a API não responde em {URL}; rode `uv run api`")
                return 1
    print(f"Passos verificados: {', '.join(map(str, PASSOS))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
