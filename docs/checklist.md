# Checklist dos critérios de aceite

Conferido em 2026-12-02 numa cópia limpa do repositório (sem `.env` nem `var/`), seguindo só os comandos do README, com o Gemini real: `uv sync`, `uv run restaurar`, `uv run api` e `scripts/avaliador.py`, que passou nos passos 1 a 14. O passo 15 é conferido por `tests/test_entrega.py` e `tests/test_readme.py`. Nesta cópia, 250 testes passam.

## Execução e entrega

- [x] `uv sync` instala sem erro, com `google-adk==2.15.1` fixado (`tests/test_entrega.py`).
- [x] `uv run restaurar` e `uv run api` deixam a API em `http://localhost:8000` com os dados iniciais (passo 1).
- [x] `dados/` idênticos ao repositório base (hashes em `tests/test_entrega.py`; também `git diff upstream/main -- dados` vazio).
- [x] Nenhuma chave versionada; `.env` fora do Git; `.env.example` só com nomes.

## Arquitetura

- [x] Agente principal e dois especialistas (`reservas` e `visitantes`), mais o regulamento como tool.
- [x] Reservas e visitantes lidos e gravados por tools; mudanças aparecem nas rotas de verificação (passos 5, 6, 8, 11).

## Garantias 1 a 5

- [x] Garantia 1: passos 6 a 9 e 11.
- [x] Garantia 2: passos 3, 4, 5 e 10; tools sem parâmetro de apartamento (`tests/test_agentes.py`).
- [x] Garantia 3: passo 13, na cópia limpa, com a API reiniciada pelo script.
- [x] Garantia 4: passo 12; o coordenador sem o regulamento nas instruções (`tests/test_entrega.py`).
- [x] Garantia 5: passo 14; exclusividade no índice único do banco (`aurora/dominio/banco.py`).

## Contrato e README

- [x] Rotas seguem o contrato (passos 2 a 14).
- [x] README com Arquitetura, Garantias e Como rodar; trechos citados existem (`tests/test_readme.py`).

## Fica sem verificação

- Uma rodada real na cópia limpa; o modelo varia entre execuções.
- O fork público e a `main` com o push só se confirmam depois do merge desta tarefa.
- Respostas do modelo em falha real da API (429 depois das novas tentativas): só com o modelo falso.
