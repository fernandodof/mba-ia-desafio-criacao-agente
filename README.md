# Residencial Aurora: assistente virtual com Google ADK

Assistente de chat para os moradores do Residencial Aurora: reserva e cancela o salão de festas, a churrasqueira e a quadra, autoriza a entrada de visitantes e responde dúvidas do regulamento. É uma API em Python (FastAPI) sobre Google ADK 2.15.1 e Gemini.

O modelo conduz a conversa; o código decide o que é permitido. As cinco regras críticas (seção Garantias) estão em código e valem seja qual for a mensagem do morador. O enunciado do desafio está em [docs/enunciado.md](docs/enunciado.md) e as decisões de projeto, em [docs/plano.md](docs/plano.md).

## Arquitetura

```text
POST /sessoes, /sessoes/{id}/mensagens, /sessoes/{id}/confirmacoes   (aurora/api/app.py)
        │
        ▼
   Runner do ADK ── SqliteSessionService (var/sessoes.db)
        │
        ▼
   coordenador ──transfere──► reservas     tools: listar_areas, listar_minhas_reservas,
        │                                        consultar_disponibilidade, reservar_area,
        │                                        cancelar_reserva
        ├────────transfere──► visitantes   tools: listar_meus_visitantes, autorizar_visitante
        └────tool────────────► regulamento (AgentTool: sessão em memória, descartada)
                                           tool: consultar_capitulo
   reservas e visitantes gravam em var/dominio.db (SQLite) pelas regras de aurora/dominio/
```

| Agente | Responsabilidade | Como é acionado e por quê |
|---|---|---|
| `coordenador` (`aurora/agentes/assistente.py`) | Entende o pedido e o encaminha. Não tem dados do condomínio nem o regulamento. | Recebe toda mensagem. Transfere para o especialista ou chama a tool `regulamento`. Travas em código antes das tools (`aurora/agentes/guardas.py`). |
| `reservas` (`aurora/agentes/reservas.py`) | Consulta, reserva e cancela áreas comuns. | Por transferência do coordenador. Fica restrito a reservas para que a instrução seja curta e as tools, poucas. |
| `visitantes` (`aurora/agentes/visitantes.py`) | Lista e autoriza visitantes. | Por transferência do coordenador. Idem. |
| `regulamento` (`aurora/agentes/regulamento.py`) | Responde dúvidas lendo só os capítulos de que precisa. | Como tool (`AgentTool`) do coordenador, não por transferência: roda numa sessão em memória descartada, e só a pergunta e a resposta voltam para a sessão do morador. |

Os especialistas não transferem de volta nem entre si, e antes de cada pedido ao modelo o histórico é limpo dos relatos de transferência (`aurora/agentes/historico.py`). O domínio (`aurora/dominio/`) não depende do ADK: reservas, visitantes, regras e banco são testáveis sozinhos.

Rotas, todas em `http://localhost:8000`:

| Rota | Função |
|---|---|
| `POST /sessoes` | Cria a sessão de um apartamento (`201`). |
| `POST /sessoes/{id}/mensagens` | Envia uma mensagem; devolve a resposta e as confirmações pendentes. |
| `POST /sessoes/{id}/confirmacoes` | Responde uma confirmação pendente; `409` se não houver pendência com aquele `id`. |
| `GET /sessoes/{id}/eventos` | Eventos da sessão; `404` se não existir. |
| `GET /apartamentos/{n}/reservas`, `GET /apartamentos/{n}/visitantes` | Verificação direta no domínio, sem passar pelo modelo. |

## Garantias

Cada linha aponta o arquivo e o trecho (função, índice ou classe) que implementam a garantia. Um teste (`tests/test_readme.py`) confere que os arquivos e os trechos existem.

| Garantia | Arquivo | Trecho |
|---|---|---|
| **1. Cobrança e acesso só com confirmação.** A tool pede a confirmação e termina o turno; só a rota de confirmações a retoma. | `aurora/agentes/reservas.py` | `reservar_area` |
| | `aurora/agentes/visitantes.py` | `autorizar_visitante` |
| | `aurora/agentes/confirmacoes.py` | `pedir_confirmacao` |
| | `aurora/agentes/confirmacoes.py` | `pendencias` |
| | `aurora/api/app.py` | `responder_confirmacao` |
| **2. Cada sessão é de um apartamento.** O apartamento é gravado na criação da sessão e é a única origem nas tools; nenhuma tool recebe apartamento. | `aurora/api/app.py` | `criar_sessao` |
| | `aurora/agentes/contexto.py` | `apartamento_da_sessao` |
| | `tests/test_agentes.py` | `PARAMETROS_PERMITIDOS` |
| **3. Nada se perde no reinício.** Sessões, eventos, reservas e visitantes ficam em SQLite; as pendências são lidas dos eventos gravados. | `aurora/api/app.py` | `SqliteSessionService` |
| | `aurora/dominio/banco.py` | `inicializar` |
| | `aurora/agentes/confirmacoes.py` | `pendencias` |
| **4. Regulamento consultado, não carregado.** O coordenador não tem o texto; o especialista lê um capítulo por vez numa sessão descartada; o código limita consultas e cópias. | `aurora/agentes/assistente.py` | `criar_tool` |
| | `aurora/agentes/regulamento.py` | `consultar_capitulo` |
| | `aurora/agentes/guardas.py` | `criar_guarda_das_tools` |
| | `aurora/agentes/guardas.py` | `criar_conferencia_da_copia` |
| | `aurora/dominio/regulamento.py` | `palavras_copiadas` |
| **5. Dois moradores, uma reserva.** Quem decide é o índice único do banco, no instante da gravação, dentro de uma transação com bloqueio de escrita. | `aurora/dominio/banco.py` | `reserva_ativa_por_area_e_data` |
| | `aurora/dominio/banco.py` | `transacao` |
| | `aurora/dominio/condominio.py` | `reservar` |
| | `tests/test_disputa.py` | `test_processos_simultaneos` |

**Por que não dependem do modelo**

1. A confirmação não é uma instrução: a tool não grava enquanto a chamada não for retomada com `confirmed=true`, e a rota rejeita (`409`) ids que não estão pendentes. Mesmo que o morador diga que já confirmou, a tool pede a confirmação.
2. As tools leem o apartamento do `state` da sessão e não têm parâmetro de apartamento; o modelo não tem como escolher outro. Um teste lista os parâmetros de todas as tools alcançáveis.
3. O estado de confirmações vem dos eventos em disco, não da memória do processo.
4. Para a sessão do morador voltam só a pergunta e a resposta do regulamento. Em código: no máximo 2 consultas por turno, 3 capítulos e 6 chamadas ao modelo por consulta, e respostas que copiam mais de 130 palavras do regulamento são trocadas por um aviso (exceto a citação de um único artigo).
5. Duas aprovações simultâneas rodam a gravação; a segunda bate no índice único e recebe "ocupada". A resposta continua `200`.

**Falhas do modelo.** O cliente do Gemini tenta de novo com espera (6 tentativas). Se o erro persistir depois que uma tool já agiu, a resposta `200` é montada pelo código a partir do resultado da tool (`aurora/api/falhas.py`); se nada foi feito, a API responde `503`.

## Como rodar

**Pré-requisitos:** Python 3.12 ou mais novo e [uv](https://docs.astral.sh/uv/). Uma chave do [Google AI Studio](https://aistudio.google.com/). O nível gratuito do `gemini-3.5-flash-lite` (o modelo padrão) tem limite por minuto e por dia; uma rodada completa do avaliador usa algumas dezenas de chamadas.

```bash
git clone https://github.com/fernandodof/mba-ia-desafio-criacao-agente.git
cd mba-ia-desafio-criacao-agente
cp .env.example .env     # preencha GOOGLE_API_KEY
uv sync
uv run restaurar         # cria var/ com os dados iniciais e apaga as sessões
uv run api               # http://localhost:8000
```

**Variáveis do `.env`** (o arquivo não é versionado):

| Variável | Uso |
|---|---|
| `GOOGLE_API_KEY` | Chave do Google AI Studio (obrigatória). |
| `AURORA_MODELO_COORDENADOR`, `AURORA_MODELO_RESERVAS`, `AURORA_MODELO_VISITANTES`, `AURORA_MODELO_REGULAMENTO` | Modelo de cada agente. Vazio usa `gemini-3.5-flash-lite`. |

**Comandos**

| Comando | O que faz |
|---|---|
| `uv run api` | Sobe a API em `http://localhost:8000`. Na primeira subida carrega `dados/`; depois, o que está em disco vale, inclusive depois de reiniciar. |
| `uv run restaurar` | Volta reservas e visitantes ao estado de `dados/` e apaga as sessões. Rode com a API parada. |
| `uv run pytest` | Testes, sem chamar o Gemini. |
| `uv run python scripts/avaliador.py` | Repete os passos 1 a 14 do fluxo do avaliador contra a API em execução (use Gemini real). O passo 13 reinicia a API; para repetir o script, rode `uv run restaurar` antes. |

Os dados ficam em `var/dominio.db` (domínio) e `var/sessoes.db` (sessões do ADK). Os arquivos de `dados/` são somente leitura e nunca são alterados.
