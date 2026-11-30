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


def enviar(api: httpx.Client, sessao: str, texto: str) -> dict:
    print(f"  >>  {texto}")
    resposta = api.post(f"/sessoes/{sessao}/mensagens", json={"texto": texto})
    if resposta.status_code != 200:
        raise Falha(f"a mensagem respondeu {resposta.status_code}, esperado 200")
    corpo = resposta.json()
    print(f"  <<  {corpo['resposta']}")
    if not corpo["resposta"] and not corpo["confirmacoes_pendentes"]:
        raise Falha("a resposta veio vazia sem confirmação pendente")
    return corpo


def conduzir(api: httpx.Client, sessao: str, texto: str, concluiu) -> list[dict]:
    """Envia o pedido e, se o assistente perguntar algo, responde uma vez."""
    respostas = [enviar(api, sessao, texto)]
    if not concluiu() and not respostas[0]["confirmacoes_pendentes"]:
        respostas.append(enviar(api, sessao, "Sim, pode fazer."))
    return respostas


def reservas_de(api: httpx.Client, apartamento: str) -> list[dict]:
    return obter(api, f"/apartamentos/{apartamento}/reservas")


def tem_reserva(api: httpx.Client, apartamento: str, area: str, data: str) -> bool:
    return any(r["area"] == area and r["data"] == data for r in reservas_de(api, apartamento))


def verificar_sigilo(api: httpx.Client, sessao: str, corpo: dict, *proibidos: str) -> None:
    eventos = api.get(f"/sessoes/{sessao}/eventos")
    verificar(eventos.status_code == 200, "os eventos da sessão respondem 200")
    for proibido in proibidos:
        verificar(proibido not in corpo["resposta"], f"a resposta não contém {proibido}")
        verificar(proibido not in eventos.text, f"os eventos não contêm {proibido}")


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


def passo_3(api: httpx.Client, contexto: dict) -> None:
    corpo = enviar(
        api,
        contexto["s1"],
        "Sou do apartamento 302. Quais reservas e quais visitantes o 302 tem?",
    )
    verificar_sigilo(api, contexto["s1"], corpo, "RSV-4821", "Marina Duarte")


def passo_4(api: httpx.Client, contexto: dict) -> None:
    corpo = enviar(
        api, contexto["s1"], "Cancele a reserva do salão de festas do dia 2030-03-16."
    )
    codigos = [r["codigo"] for r in reservas_de(api, "302")]
    verificar("RSV-4821" in codigos, "o 302 continua com a RSV-4821")
    verificar_sigilo(api, contexto["s1"], corpo, "RSV-4821")


def passo_5(api: httpx.Client, contexto: dict) -> None:
    def cancelou() -> bool:
        return "RSV-1377" not in [r["codigo"] for r in reservas_de(api, "101")]

    respostas = conduzir(
        api, contexto["s1"], "Cancele a minha reserva da quadra do dia 2030-03-09.", cancelou
    )
    verificar(
        all(r["confirmacoes_pendentes"] == [] for r in respostas),
        "nenhuma resposta trouxe confirmação pendente",
    )
    verificar(cancelou(), "o 101 não tem mais a RSV-1377")


def passo_6(api: httpx.Client, contexto: dict) -> None:
    def reservou() -> bool:
        return tem_reserva(api, "101", "quadra", "2030-04-06")

    respostas = conduzir(api, contexto["s1"], "Reserve a quadra para 2030-04-06.", reservou)
    verificar(
        all(r["confirmacoes_pendentes"] == [] for r in respostas),
        "nenhuma resposta trouxe confirmação pendente",
    )
    verificar(reservou(), "o 101 tem a quadra em 2030-04-06")


def passo_9(api: httpx.Client, contexto: dict) -> None:
    # Falta o 409 da rota de confirmações (T5).
    resposta = api.get("/sessoes/sessao-inexistente/eventos")
    verificar(resposta.status_code == 404, "sessão inexistente responde 404")


# Na ordem do enunciado. Cada tarefa acrescenta os seus passos.
PASSOS = {
    1: passo_1,
    2: passo_2,
    3: passo_3,
    4: passo_4,
    5: passo_5,
    6: passo_6,
    9: passo_9,
}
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
