"""Resposta montada pelo código quando o modelo falha depois de uma ação executada."""

from collections.abc import Iterable

from google.adk.events.event import Event

CONFIRMACAO_PERDIDA = (
    "Não consegui executar a ação que você confirmou, e a confirmação não vale mais. "
    "Confira suas reservas e autorizações e envie o pedido de novo."
)
SEM_RESPOSTA_DO_MODELO = (
    "O assistente está indisponível agora e nada foi feito. Tente novamente em instantes."
)


def _resultados_do_turno(eventos: Iterable[Event]) -> list[dict]:
    """Resultados das tools depois da última mensagem do morador."""
    turno: list[Event] = []
    for evento in eventos:
        if evento.author == "user":
            turno = []
        else:
            turno.append(evento)
    return [
        resposta.response or {}
        for evento in turno
        for resposta in evento.get_function_responses()
    ]


def _texto(r: dict) -> str | None:
    status = r.get("status")
    codigo = f" (código {r['codigo']})" if r.get("codigo") else ""
    if status == "criada":
        return f"A reserva de {r['area']} para {r['data']} foi feita{codigo}."
    if status == "ja_sua":
        return f"O apartamento já tinha a reserva de {r['area']} para {r['data']}."
    if status == "cancelada":
        return f"A reserva de {r['area']} para {r['data']} foi cancelada ({r['codigo']})."
    if status == "autorizado":
        return f"A entrada de {r['nome']} em {r['data']} foi autorizada."
    if status == "ja_autorizado":
        return f"A entrada de {r['nome']} em {r['data']} já estava autorizada."
    if status == "ocupada":
        return f"A data {r['data']} já estava ocupada; a reserva não foi feita."
    if status == "nao_encontrada":
        return "O apartamento não tem essa reserva; nada foi cancelado."
    if status == "negada_pelo_morador":
        return "Você recusou o pedido. Nada foi feito nem cobrado."
    return None


def texto_das_acoes(eventos: Iterable[Event]) -> str:
    """O que as tools do turno já fizeram, em texto. Vazio se não fizeram nada."""
    return "\n".join(
        t for r in _resultados_do_turno(eventos) if (t := _texto(r)) is not None
    )
