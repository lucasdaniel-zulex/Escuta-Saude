# ADR 001 — Camada Semântica Única (`semantic`) e RBAC para API e Agente IA

- **Status:** Aceito (Dezembro/2026)
- **Contexto:** Filtros de ruído do Fala.BR e cortes de base pequena (5k leitos privados / 15k reclamações ANS) estavam duplicados entre views, API Python e frontend, criando *split-brain* entre dashboard e agente IA. Além disso, o usuário `readonly_agent` tinha `SELECT` em todo o schema `public`.
- **Decisão:** Separar `mart` (tabelas físicas) de `semantic` (views com regras de negócio centralizadas), restringir o `readonly_agent` exclusivamente ao schema `semantic` e validar SQL gerado por LLM via AST (`sqlglot`) com allowlist positiva.
- **Consequências:** API e agente passam a compartilhar exatamente o mesmo contrato; tentativas de leitura direta em `mart` falham na AST e no PostgreSQL. Exige manter as views de `semantic` sincronizadas com qualquer nova coluna ou regra de negócio.