# ADR 002 — Carga Atômica Blue-Green com Quality Gate

- **Status:** Aceito (Dezembro/2026)
- **Contexto:** `load_gold_to_db.py` executava `DROP VIEW ... CASCADE` seguido de `if_exists="replace"`, expondo a API a erros durante a recarga e sem validação antes de substituir os dados publicados.
- **Decisão:** Aproveitar o DDL transacional do PostgreSQL para carregar e indexar os Parquets em `mart_staging`, executar checagens bloqueantes de contagem/nulos/duplicatas e, apenas se aprovadas, trocar `mart_staging` por `mart` e recriar `semantic` em uma única transação.
- **Consequências:** Zero janela com tabelas vazias e proteção contra cargas parciais. Durante o instante do *swap* ocorre lock breve nas relações substituídas (aceitável para o volume atual de ~144 MB).