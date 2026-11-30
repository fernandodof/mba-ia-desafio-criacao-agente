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


def obter(api: httpx.Client, rota: str):
    resposta = api.get(rota)
    if resposta.status_code != 200:
        raise Falha(f"GET {rota} respondeu {resposta.status_code}, esperado 200")
    return resposta.json()


def passo_1(api: httpx.Client, contexto: dict) -> None:
    reservas = obter(api, "/apartamentos/101/reservas")
    verificar("RSV-1377" in [r["codigo"] for r in reservas], "101 tem a RSV-1377")
    visitantes = obter(api, "/apartamentos/302/visitantes")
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
# Passos que o script ainda não cobre por inteiro.
PARCIAIS = {9}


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
            except httpx.HTTPError as erro:
                print(f"  FALHOU  erro na requisição: {type(erro).__name__} {erro}")
                return 1
    nomes = [f"{n} (parcial)" if n in PARCIAIS else str(n) for n in PASSOS]
    print(f"Passos verificados: {', '.join(nomes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
