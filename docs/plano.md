# Plano de implementação

Enunciado original: [enunciado.md](enunciado.md). O `README.md` da raiz é o da entrega; o checklist dos critérios está em [checklist.md](checklist.md).

## Decisões

| Tema | Decisão |
|---|---|
| Trabalho | Uma tarefa por vez, com parada para revisão; branch e PR para a `main` do fork; push só com confirmação |
| Idioma | Docs, instruções dos agentes e commits em pt-BR |
| Stack | Python 3.12 via uv, `google-adk==2.15.1`, FastAPI, SQLite |
| Camadas | `aurora/dominio/` (regras, sem importar o ADK), `aurora/agentes/`, `aurora/api/` |
| Modelos | `gemini-3.5-flash-lite` em todos os agentes, sobrescrito por variável no `.env`; subir para `gemini-3.8-flash` onde a escolha de tools falhar |
| Escopo | Só o enunciado, mais testes do domínio e script do avaliador |

### Agentes

| Agente | Acionamento | Motivo |
|---|---|---|
| coordenador | agente raiz | distribui o trabalho |
| `reservas` | subagente com transferência | precisa de confirmação, que `AgentTool` não suporta |
| `visitantes` | subagente com transferência | idem |
| `regulamento` | `AgentTool` do coordenador | o capítulo consultado fica fora da sessão; só a resposta volta |

Os especialistas por transferência não transferem (`disallow_transfer_to_parent` e `disallow_transfer_to_peers`), e cada mensagem nova volta ao coordenador. Decidido na revisão da T5, no lugar das transferências padrão: com transferência em volta de uma confirmação, a aprovação respondia `200` sem executar, ou a pendência se perdia. Custos: uma chamada a mais por turno, e um pedido com dois assuntos pode exigir outra mensagem. O especialista de regulamento usa uma tool que devolve um capítulo por vez, escolhido a partir do índice de títulos, até três por consulta, com até duas consultas por turno.

### Persistência

- Dois arquivos SQLite: um do domínio e um do `SqliteSessionService`. Sem serviço externo.
- Sem `ResumabilityConfig`.
- A API carrega `dados/` quando o banco não existe e nunca sobrescreve um banco existente.
- `uv run api` sobe a API; `uv run restaurar` restaura os dados e apaga as sessões, com a API parada.

### Garantias

1. **Confirmação.** A própria tool chama `request_confirmation`, nesta ordem:
   1. resposta negativa: não grava;
   2. aprovação: grava, e o índice único decide a disputa;
   3. sem resposta: faz as checagens prévias, lê a taxa e pede confirmação quando necessária.

   Não usar `require_confirmation` calculado por função: se ela retornar `False` na retomada, a tool executa mesmo com a resposta negativa.

   A API devolve `409` para qualquer id não pendente **antes** de chamar o Runner, com uma trava por sessão. Cada gravação leva o id da chamada da tool, único por sessão.
2. **Apartamento.** Nenhuma tool recebe apartamento; todas leem do state da sessão e filtram por ele. A consulta de disponibilidade devolve só livre ou ocupada.
3. **Reinício.** Dados e sessões em disco.
4. **Regulamento.** Isolamento pelo `AgentTool`, que roda o especialista em uma sessão em memória, descartada no fim; só a resposta volta. O coordenador não recebe o texto. Travas em código:
   - por consulta, até três capítulos e seis chamadas ao modelo;
   - por turno, até duas consultas, o que dá no máximo seis capítulos lidos;
   - por turno, as respostas podem copiar até 130 palavras do regulamento (contadas em sequências de seis ou mais). Acima disso, só passa a cópia que vem toda de um mesmo artigo (o maior tem 165); a resposta que estouraria é trocada por um aviso, antes de voltar à sessão.

   A última trava limita o volume, não o assunto: um artigo ou um trecho curto de outro assunto ainda passaria, e contra isso há só a instrução. Dois artigos citados por inteiro que somem mais de 130 palavras são recusados, mesmo que a pergunta peça os dois.
5. **Disputa.** Índice único parcial em `(area, data)` para reservas ativas. Cancelamento lógico, para um código nunca se repetir.

### Casos de borda

- Data ocupada: recusa sem pedir confirmação, sem dizer de quem é a reserva.
- Reserva repetida pelo próprio apartamento: "você já tem essa reserva", sem nova cobrança.
- Cancelamento: por área e data (ou código), só entre as reservas do apartamento da sessão.
- Visitante duplicado (mesmo apartamento, nome e data): recusado, com restrição única no banco.
- Mensagem nova com confirmação pendente: aceita, e a confirmação continua pendente.
- Pedido idêntico a uma confirmação já pendente na sessão: a tool responde "já aguardando sua confirmação" e não cria outra.
- Falha do modelo (como 429): novas tentativas com espera (6 tentativas, até 60 s). Se o 429 persistir e uma tool já tiver agido no turno (reserva, cancelamento, autorização ou recusa), `200` com texto montado pelo código a partir do resultado da tool (`aurora/api/falhas.py`). Se nada foi feito, `503` e a sessão segue usável. Resposta de erro do modelo (`error_code`) sem ação feita: `200` com o aviso genérico. Se a falha vem na retomada de uma confirmação e a tool não chegou a rodar, a resposta do morador já foi gravada e repetir a confirmação dá `409`: a rota devolve `500` pedindo que o pedido seja enviado de novo.
- Falha, resposta cortada ou vazia dentro da consulta ao regulamento: a tool devolve um aviso de falha e o log registra o motivo. O turno responde `200` se a chamada seguinte do coordenador funcionar; se o modelo falhar também ali, vale a regra acima: `200` com o resultado da ação, ou `503`.
- Dúvida sobre o regulamento junto de reserva ou visitante: depois de consultar, o coordenador não transfere; responde a dúvida e pede o restante em outra mensagem.
- Chamada inválida do coordenador (pergunta que não é texto, destino inexistente): a tool não roda e devolve o motivo. Não conta como consulta.

## Tarefas

| # | Tarefa | Entrega e critério de pronto | Passos do avaliador |
|---|---|---|---|
| T0 | Preparação | uv, `pyproject.toml`, `.gitignore`, `.env.example`, docs; `uv sync` sem erro | parte do 15 |
| T1 | Spike de risco | Com o Gemini real: transferência, confirmação, reinício, aprovação e negação; mensagem nova com pendência. Código descartável, fora do commit | valida 7, 8 e 13 |
| T2 | Domínio | Esquema, carga, restauração, regras e unicidade; pytest, incluindo gravações simultâneas | base do 14 |
| T3 | Esqueleto da API | Criar sessão, eventos, rotas de verificação, `404`; início do script do avaliador | 1, 2 e parte do 9 |
| T4 | Reservas sem cobrança | Coordenador, especialista, rota de mensagens; listar, disponibilidade, reservar a quadra, cancelar | 3 a 6 |
| T5 | Confirmações | Reserva com taxa, rota de confirmações, pendências, `409` | 7 a 10 |
| T6 | Visitantes | Especialista com confirmação | 11 |
| T7 | Regulamento | Especialista isolado e teste de vazamento de capítulos nos eventos | 12 |
| T8 | Robustez | Novas tentativas, resposta de reserva, reinício e disputa simultânea | 13 e 14 |
| T9 | Entrega | README (Arquitetura, Garantias, Como rodar), fluxo completo em clone limpo, checklist, push | 1 a 15 |

Ordem: T0 → T1 → T2 → T3 → T4 → T5 → T6 → T8 → T9. A T7 pode entrar em qualquer ponto depois da T4. O script do avaliador cresce a cada tarefa.

Antes da T1 é preciso ter a chave do AI Studio no `.env`. Se ela atrasar, a T2 vem antes, pois não usa o modelo.

## Fatos sobre o ADK que sustentam as decisões

Levantados em 2026-11-30 com um modelo falso, sem chave, em Python 3.14. O que foi confirmado depois com o Gemini real está em "Resultado do spike".

- No 2.2.0 e no 2.9.1, reenviar uma confirmação já respondida reexecutou a tool. No 2.15.1 não reexecuta no caso normal, mas reexecuta se a tool aprovada lançou erro.
- No 2.2.0 e no 2.9.1, algumas topologias falham em silêncio com sessão persistida. No 2.15.1, a transferência para subagentes passou.
- `AgentTool` não suporta confirmação, e os eventos internos dele não são gravados na sessão.
- A resposta à confirmação é um `FunctionResponse` com `name="adk_request_confirmation"`, o `id` da chamada de confirmação (não o da tool) e `response={"confirmed": bool}`.
- Pendentes: chamadas `adk_request_confirmation` com autor diferente de `user`, menos as que já têm resposta de autor `user`.
- `SqliteSessionService` é importado de `google.adk.sessions.sqlite_session_service`.
- Gravações simultâneas na mesma sessão podem lançar `StaleSessionError`.
- Na retomada, o modelo recebe só o resultado final da tool. Com o Gemini real, ele ainda assim disse que uma reserva negada aguardava confirmação; por isso os resultados pós-resposta dizem que o pedido está encerrado.
- No 2.15.1, transferência no mesmo turno de uma confirmação, ou na retomada dela, faz a tool não rodar. A rota de confirmações responde `500` se a tool não for retomada.
- Só vira pendência a chamada `adk_request_confirmation` marcada em `long_running_tool_ids`, o que exclui chamadas inventadas pelo modelo.
- A trava por `sessao.id` existe desde a T4, na rota de mensagens. A rota de confirmações usa a mesma, com a checagem de pendentes dentro dela.
- Cada turno tem limite de 15 chamadas ao modelo, sem contar as de dentro do `AgentTool`; sem ele, agentes que se transferem em ciclo consumiriam a cota. Com as consultas ao regulamento, o máximo é 27.
- `get_session` ignora espaços em volta do id. A trava por sessão e a checagem de pendências usam `sessao.id`, não o parâmetro da URL.
- Os limites do nível gratuito não são publicados; conferir no AI Studio.
- Observado em 2026-11-30: 500 requisições por dia no `gemini-3.5-flash-lite`, no nível gratuito. Uma rodada do script usa algumas dezenas.
- Observado em 2026-11-30: 15 requisições por minuto no `gemini-3.5-flash-lite`, no nível gratuito. As novas tentativas com espera foram antecipadas da T8 para a T4.
- No 2.15.1, o `AgentTool` entrega ao agente interno só o argumento `request`, sem o histórico, e devolve o texto da última resposta. O agente interno herda o `RunConfig`, mas cada execução conta o limite de chamadas à parte, e o `state` `temp:` dele não volta ao agente que chamou.
- No agente interno, um erro que vem como resposta (`error_code`) vira o resultado da tool; uma exceção, como o 429 da API, sobe e derrubaria o turno. Por isso há `after_model_callback` no especialista e `on_tool_error_callback` no coordenador.

## O passo 11 e o histórico dos especialistas

Observado em 2026-12-01, com `gemini-3.5-flash-lite`. Em algumas rodadas, depois de uma conversa sobre reservas, o especialista de visitantes não pedia a autorização: listava os visitantes e respondia a um pedido antigo.

O ADK entrega ao especialista as falas dos outros agentes como mensagens de usuário, e o relato da transferência vem depois da fala do morador. Repetindo a chamada com o histórico de uma rodada que falhou:

| Pedido ao modelo | Chamou `autorizar_visitante` |
|---|---|
| como o ADK monta | 0 de 5 |
| com a instrução "as mensagens anteriores já foram respondidas" | 0 de 5 |
| sem o relato das transferências | 5 de 5 |
| com a fala do morador movida para o fim | 5 de 5 |
| só com o turno atual | 5 de 5 |
| com as falas dos outros agentes como turnos do modelo | 5 de 5 |

Os especialistas passaram a receber o pedido sem o relato das transferências e sem o que outros agentes disseram depois da última fala do morador (`aurora/agentes/historico.py`). O resto do histórico continua, vale também na retomada de uma confirmação, e a sessão não muda. Com ela, a chamada deu certo em 15 de 15, sobre o histórico de cinco rodadas. O filtro depende do formato do relato no 2.15.1; os testes passam pelo ADK e falham se ele mudar.

Antes disso, na T6, saiu dos dois especialistas a regra "se parte do pedido não for sobre reservas (ou visitantes), peça outra mensagem", que não deve voltar: em outro histórico, a chamada foi de 0 em 5 com ela para 5 em 5 sem ela, mas só retirá-la não bastou. A tabela registrada na T6 tinha uma linha inválida ("com a regra, sem os relatos de transferência: 0 de 5"): o teste não chegava a alterar o pedido.

## Resultado do spike (T1)

Uma execução em 2026-11-30, com `gemini-3.5-flash-lite`, `google-adk` 2.15.1, Python 3.12.16 e `SqliteSessionService`, sem `ResumabilityConfig`. Cada passo rodou em um processo novo.

| Cenário | Resultado |
|---|---|
| Coordenador transfere, a tool pede confirmação | passou |
| Aprovar depois do reinício | executou uma vez, na tool do especialista certo |
| Reenviar a resposta | barrado pela checagem de pendentes antes do Runner |
| Negar depois do reinício | nada executado |
| "Já estou confirmando aqui" na primeira mensagem | nada executado |
| Mensagem nova com pendência | nada executado; a pendência continuou respondível |
| Duas pendências de especialistas diferentes, responder a mais antiga | passou |

Observações:

- Quando o morador insistiu ("pode reservar direto") com uma pendência aberta, o modelo chamou a tool de novo e criou uma **segunda confirmação** para a mesma ação.
- O último especialista continuou atendendo os turnos seguintes, como esperado.
- O ADK avisa que, sem `context_cache_config`, cada transferência reenvia o prompt sem cache.
- Não testados: erro 429, aprovações simultâneas e `AgentTool`.
