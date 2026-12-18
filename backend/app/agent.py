import os
from typing import Any

import sqlglot
from google import genai
from google.genai import types
from sqlglot import exp

from .database import fetch_all, fetch_one

ALLOWED_SEMANTIC_VIEWS = {
    "vw_painel_municipal",
    "vw_painel_microrregional",
    "vw_painel_uf",
    "vw_causas_por_regiao",
    "vw_perfil_clinico_regional",
    "vw_estabelecimentos",
    "vw_serie_historica_sus",
}

FORBIDDEN_AST_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Into,
    exp.Copy,
    exp.Merge,
    exp.Transaction,
    exp.Set,
)

FORBIDDEN_FUNCTIONS_NORMALIZED = {
    "setconfig",
    "dblink",
    "dblinkexec",
    "dblinkconnect",
    "querytoxml",
    "version",
    "currentsetting",
}

VALID_TOOL_NAMES = (
    "get_municipio, get_microrregiao, get_causas_reclamacao, get_ranking, run_sql"
)

SCHEMA_CONTEXT = """
Você é o Agente Analítico do projeto Escuta-Saúde (Brasil, base temporal consolidada 2026).
Responda sempre em português claro, acessível para quem não conhece bancos de saúde pública, mantendo rigor técnico e citando os números exatos retornados pelas ferramentas.
Nunca invente valores: se um dado não existir ou estiver nulo, informe explicitamente.

REGRAS ESTRITAS DE FORMATAÇÃO (OBRIGATÓRIO):
- NUNCA use cifrões ($...$) ou sintaxe LaTeX (como \\mathbf, \\text, \\%).
- Formate números no padrão brasileiro usando texto simples e negrito Markdown: ex.: **51,17%**, **1.081,75 diárias/mês**, **54,38 por 100 mil**, **R$ 1,2 milhão** (use R$ APENAS para colunas financeiras de gasto/valor AIH).
- Separe claramente o que é dado do **Município**, da **Microrregião** e do **Estado**.

REGRAS DIDÁTICAS — TRADUZA CADA INDICADOR (OBRIGATÓRIO):
Sempre que apresentar um indicador numérico pela primeira vez na resposta, explique em uma frase curta:
1. O que significa em linguagem simples.
2. Se é bom ou ruim comparando com a referência ou média do estado/Brasil.
3. Qual o impacto prático para o paciente ou gestor local.

GUIA DE TRADUÇÃO:
- **Leitos SUS / 1.000 SUS-dependentes:** leitos públicos por mil pessoas sem plano privado (referência: ~2,5 a 3,0). Abaixo disso aumenta risco de fila.
- **Leitos Privados / 1.000 beneficiários:** oferta hospitalar apenas para quem tem plano privado.
- **Taxa de Ocupação Real SUS (%):** parcela dos leitos públicos ocupados ao longo do mês. Acima de **85%** indica alerta de superlotação.
- **Invasão de Polo (%):** percentual das internações atendendo moradores de municípios vizinhos.
- **Ociosidade de Equipamentos (%):** fração dos aparelhos cadastrados no CNES sem uso ativo.
- **Reclamações / 100 mil (SUS ou ANS):** taxa padronizada para comparar regiões de tamanhos diferentes. Use **recl_priv_mensal_100k_ajustada** em rankings ANS.
- **Diárias de UTI e Internações CID-10:** mostram quais especialidades mais pressionam leitos críticos.
- **Índice de Criticidade SUS (0 a 100):** nota resumida de pressão (quanto maior, mais crítico).

USO DE FERRAMENTAS:
- Prefira sempre as ferramentas estruturadas (get_municipio, get_microrregiao, get_causas_reclamacao, get_ranking) antes de usar run_sql.
- NUNCA consulte information_schema ou pg_catalog; use apenas os nomes exatos de views e colunas abaixo.

VIEWS SEMÂNTICAS AUTORIZADAS (SCHEMA semantic):
1. semantic.vw_painel_municipal
   Colunas: cod_ibge_6, cod_ibge_7, uf, municipio, macrorregiao, cod_microrregiao, microrregiao, populacao_ibge, populacao_sus_dependente, beneficiarios_planos_saude, taxa_cobertura_planos_pct, total_leitos_sus, total_leitos_privados, sem_leito_sus_proprio, leitos_sus_por_1k_sus_dep, leitos_privados_por_1k_benef, leitos_priv_por_1k_benef_ajustado, pct_ociosidade_equip, total_equip_existentes, total_equip_ociosos, horas_medicas_por_100k_sus_dep, internacoes_sih_mes, dias_permanencia_mes, taxa_ocupacao_real_sus_pct, pct_invasao_polo, recl_pub_mensal_2026, recl_pub_mensal_100k_sus_dep, mediana_dias_resposta_sus, pct_sla_atrasado_sus, recl_priv_mensal_2026, recl_priv_mensal_100k_benef, recl_priv_mensal_100k_ajustada, indice_criticidade_sus

2. semantic.vw_painel_microrregional
   Colunas: uf, macrorregiao, cod_microrregiao, microrregiao, qtd_municipios, populacao_total, populacao_sus_dependente, beneficiarios_planos, taxa_cobertura_planos_micro_pct, total_leitos_sus, total_leitos_privados, leitos_sus_1k_sus_dep_micro, leitos_priv_1k_benef_micro, leitos_priv_1k_benef_ajustado, internacoes_sih_mes, taxa_ocupacao_sus_micro_pct, recl_pub_mensal, recl_pub_mensal_100k_micro, recl_priv_mensal, recl_priv_mensal_100k_ajustada

3. semantic.vw_painel_uf
   Colunas: uf, macrorregiao, qtd_municipios, municipios_com_leito_sus, populacao_total, populacao_sus_dependente, beneficiarios_planos, taxa_cobertura_planos_pct, total_leitos_sus, total_leitos_privados, leitos_sus_1k_sus_dep, leitos_priv_1k_benef, internacoes_sih_mes, taxa_ocupacao_sus_pct, pct_ociosidade_equip, recl_pub_mensal, recl_pub_mensal_100k, recl_priv_mensal, recl_priv_mensal_100k

4. semantic.vw_causas_por_regiao (filtro de ruído Fala.BR já aplicado)
   Colunas: uf, municipio, cod_microrregiao, microrregiao, cod_ibge_6, setor ('PUBLICO_SUS' ou 'PRIVADO_ANS'), categoria_macro, causa_detalhada, qtd_reclamacoes_2026, media_mensal_2026

5. semantic.vw_perfil_clinico_regional
   Colunas: uf, municipio, cod_microrregiao, microrregiao, cod_ibge_6, capitulo_cid10, internacoes_mensais_cid, diarias_uti_mensais_cid, valor_mensal_aih_cid, pct_invasao_polo_cid, taxa_mortalidade_cid_pct, externas_amostra_cid, internacoes_amostra_cid, obitos_amostra_cid

6. semantic.vw_estabelecimentos
   Colunas: co_cnes, cod_ibge_6, no_fantasia, ds_tipo_unidade, atende_sus, leitos_sus, leitos_privados, equip_existentes, equip_ociosos, horas_medicas_sus, internacoes_sih, taxa_ocupacao_leitos_sus_pct, pct_invasao_polo

7. semantic.vw_serie_historica_sus
   Colunas: ano_mes, uf, tipo_manifestacao, status_sla, qtd_manifestacoes
"""


def _validar_sql_seguro(sql_query: str, max_rows: int = 30) -> str:
    """Valida a query via AST (sqlglot) com allowlist positiva das views de semantic."""
    parsed = sqlglot.parse(sql_query.strip(), read="postgres")
    stmts = [s for s in parsed if s is not None]
    if len(stmts) != 1:
        raise ValueError("Envie exatamente uma instrução SELECT/WITH por vez.")

    stmt = stmts[0]
    if not isinstance(stmt, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ValueError("Apenas consultas SELECT ou WITH são permitidas.")

    if isinstance(stmt, exp.Select) and stmt.args.get("locks"):
        raise ValueError("Cláusulas de bloqueio (FOR UPDATE/SHARE) não são permitidas.")

    for node_type in FORBIDDEN_AST_NODES:
        if stmt.find(node_type) is not None:
            raise ValueError(f"Operação bloqueada pela AST: {node_type.__name__}.")

    cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE)}

    for table in stmt.find_all(exp.Table):
        if table.catalog:
            raise ValueError("Referências cross-database não são permitidas.")
        schema = (table.db or "").lower()
        nome = (table.name or "").lower()
        if not nome:
            continue
        if not schema and nome in cte_names:
            continue
        if schema not in ("", "semantic"):
            raise ValueError(f"Schema '{schema}' não autorizado. Use apenas 'semantic'.")
        if nome not in ALLOWED_SEMANTIC_VIEWS:
            raise ValueError(f"Objeto '{nome}' fora da allowlist do schema semantic.")

    for fn in stmt.find_all(exp.Func):
        raw_name = fn.name if isinstance(fn, exp.Anonymous) else getattr(fn, "key", "")
        fn_name = str(raw_name or "").lower()
        normalized = fn_name.replace("_", "")
        if normalized in FORBIDDEN_FUNCTIONS_NORMALIZED or fn_name.startswith(("pg_", "lo_")):
            raise ValueError(f"Função '{fn_name}' bloqueada pela política de segurança.")

    limit_node = stmt.args.get("limit")
    if limit_node is None:
        stmt = stmt.limit(max_rows)
    else:
        lim_expr = limit_node.expression
        if isinstance(lim_expr, exp.Literal) and lim_expr.is_int:
            if int(lim_expr.this) > 50:
                stmt = stmt.limit(50)
        else:
            raise ValueError("LIMIT deve ser um inteiro literal.")

    return stmt.sql(dialect="postgres")


def _criar_ferramentas(auditoria: list[dict[str, Any]]):
    def get_municipio(nome_municipio: str, uf: str | None = None) -> dict[str, Any]:
        """Consulta indicadores, benchmarks (UF e Brasil), causas de reclamação e CID-10 de um município."""
        termo = f"%{nome_municipio.strip()}%"
        uf_param = uf.strip().upper() if uf else None

        mun = fetch_one(
            """
            SELECT *
            FROM semantic.vw_painel_municipal
            WHERE public.unaccent(LOWER(municipio)) LIKE public.unaccent(LOWER(:termo))
              AND (:uf IS NULL OR uf = :uf)
            ORDER BY populacao_ibge DESC
            LIMIT 1
            """,
            {"termo": termo, "uf": uf_param},
        )
        if not mun:
            auditoria.append({"tool": "get_municipio", "params": {"nome_municipio": nome_municipio, "uf": uf}, "status": "not_found"})
            return {"erro": f"Município '{nome_municipio}' não encontrado."}

        cod = mun["cod_ibge_6"]
        benchmarks = fetch_one(
            """
            SELECT
                ROUND(AVG(CASE WHEN uf = :uf THEN taxa_cobertura_planos_pct END)::numeric, 2) AS media_uf_cobertura_planos_pct,
                ROUND(AVG(CASE WHEN uf = :uf THEN leitos_sus_por_1k_sus_dep END)::numeric, 2) AS media_uf_leitos_sus_1k,
                ROUND(AVG(CASE WHEN uf = :uf THEN taxa_ocupacao_real_sus_pct END)::numeric, 1) AS media_uf_ocupacao_sus_pct,
                ROUND(AVG(CASE WHEN uf = :uf THEN recl_pub_mensal_100k_sus_dep END)::numeric, 2) AS media_uf_recl_pub_100k,
                ROUND(AVG(CASE WHEN uf = :uf THEN recl_priv_mensal_100k_ajustada END)::numeric, 2) AS media_uf_recl_priv_100k,
                ROUND(AVG(CASE WHEN uf = :uf THEN indice_criticidade_sus END)::numeric, 1) AS media_uf_criticidade_sus,
                ROUND(AVG(leitos_sus_por_1k_sus_dep)::numeric, 2) AS media_brasil_leitos_sus_1k,
                ROUND(AVG(taxa_ocupacao_real_sus_pct)::numeric, 1) AS media_brasil_ocupacao_sus_pct,
                ROUND(AVG(indice_criticidade_sus)::numeric, 1) AS media_brasil_criticidade_sus
            FROM semantic.vw_painel_municipal
            WHERE populacao_ibge >= 50000
            """,
            {"uf": mun["uf"]},
        )
        causas = fetch_all(
            """
            SELECT setor, categoria_macro, causa_detalhada, qtd_reclamacoes_2026, media_mensal_2026
            FROM semantic.vw_causas_por_regiao
            WHERE cod_ibge_6 = :cod
            ORDER BY qtd_reclamacoes_2026 DESC
            LIMIT 10
            """,
            {"cod": cod},
        )
        clinico = fetch_all(
            """
            SELECT capitulo_cid10, internacoes_mensais_cid, diarias_uti_mensais_cid, valor_mensal_aih_cid, pct_invasao_polo_cid
            FROM semantic.vw_perfil_clinico_regional
            WHERE cod_ibge_6 = :cod
            ORDER BY internacoes_mensais_cid DESC
            LIMIT 5
            """,
            {"cod": cod},
        )
        auditoria.append({"tool": "get_municipio", "params": {"municipio": mun["municipio"], "uf": mun["uf"]}})
        return {
            "indicadores_municipio": mun,
            "benchmarks_municipios_50k_plus": benchmarks,
            "top_causas_reclamacao": causas,
            "top_capitulos_cid10": clinico,
        }

    def get_microrregiao(nome_microrregiao: str, uf: str | None = None) -> dict[str, Any]:
        """Consulta os indicadores consolidados de uma microrregião IBGE e seus principais municípios."""
        termo = f"%{nome_microrregiao.strip()}%"
        uf_param = uf.strip().upper() if uf else None

        micro = fetch_one(
            """
            SELECT *
            FROM semantic.vw_painel_microrregional
            WHERE public.unaccent(LOWER(microrregiao)) LIKE public.unaccent(LOWER(:termo))
              AND (:uf IS NULL OR uf = :uf)
            ORDER BY populacao_total DESC
            LIMIT 1
            """,
            {"termo": termo, "uf": uf_param},
        )
        if not micro:
            auditoria.append({"tool": "get_microrregiao", "params": {"nome_microrregiao": nome_microrregiao, "uf": uf}, "status": "not_found"})
            return {"erro": f"Microrregião '{nome_microrregiao}' não encontrada."}

        cidades = fetch_all(
            """
            SELECT municipio, populacao_ibge, taxa_cobertura_planos_pct,
                   leitos_sus_por_1k_sus_dep, taxa_ocupacao_real_sus_pct,
                   recl_pub_mensal_100k_sus_dep, recl_priv_mensal_100k_ajustada
            FROM semantic.vw_painel_municipal
            WHERE cod_microrregiao = :cod
            ORDER BY populacao_ibge DESC
            LIMIT 10
            """,
            {"cod": micro["cod_microrregiao"]},
        )
        auditoria.append({"tool": "get_microrregiao", "params": {"microrregiao": micro["microrregiao"], "uf": micro["uf"]}})
        return {"microrregiao": micro, "principais_municipios": cidades}

    def get_causas_reclamacao(
        uf: str | None = None,
        municipio: str | None = None,
        microrregiao: str | None = None,
        setor: str | None = None,
        limite: int = 8,
    ) -> dict[str, Any]:
        """Retorna as principais causas de reclamação em 2026 no Fala.BR (PUBLICO_SUS) e na ANS (PRIVADO_ANS),
        podendo filtrar por UF, município, microrregião ou setor ('PUBLICO_SUS' / 'PRIVADO_ANS')."""
        lim = max(1, min(int(limite), 20))
        setor_norm = setor.strip().upper() if setor else None
        setores = [setor_norm] if setor_norm in ("PUBLICO_SUS", "PRIVADO_ANS") else ["PUBLICO_SUS", "PRIVADO_ANS"]

        filtros = ["setor = :setor"]
        base_params: dict[str, Any] = {"lim": lim}

        if uf:
            filtros.append("uf = :uf")
            base_params["uf"] = uf.strip().upper()
        if municipio:
            filtros.append("public.unaccent(LOWER(municipio)) LIKE public.unaccent(LOWER(:mun))")
            base_params["mun"] = f"%{municipio.strip()}%"
        if microrregiao:
            filtros.append("public.unaccent(LOWER(microrregiao)) LIKE public.unaccent(LOWER(:micro))")
            base_params["micro"] = f"%{microrregiao.strip()}%"

        where_sql = " AND ".join(filtros)
        resultado: dict[str, Any] = {}

        for s in setores:
            params = {**base_params, "setor": s}
            rows = fetch_all(
                f"""
                SELECT
                    categoria_macro,
                    causa_detalhada,
                    SUM(qtd_reclamacoes_2026) AS qtd_reclamacoes_2026,
                    ROUND(SUM(media_mensal_2026)::numeric, 2) AS media_mensal_2026
                FROM semantic.vw_causas_por_regiao
                WHERE {where_sql}
                GROUP BY categoria_macro, causa_detalhada
                ORDER BY qtd_reclamacoes_2026 DESC
                LIMIT :lim
                """,
                params,
            )
            resultado[s.lower()] = rows

        auditoria.append({
            "tool": "get_causas_reclamacao",
            "params": {"uf": base_params.get("uf"), "municipio": municipio, "microrregiao": microrregiao, "setor": setor_norm},
        })
        return resultado

    def get_ranking(
        nivel: str = "municipio",
        criterio: str = "criticidade_sus",
        uf: str | None = None,
        pop_minima: int = 50000,
        limite: int = 10,
    ) -> list[dict[str, Any]]:
        """Retorna rankings de municípios ou microrregiões com filtros padronizados."""
        limite_seguro = max(1, min(int(limite), 25))
        uf_param = uf.strip().upper() if uf else None

        if nivel == "microrregiao":
            mapa_ord = {
                "criticidade_sus": "recl_pub_mensal_100k_micro DESC NULLS LAST",
                "recl_pub_100k": "recl_pub_mensal_100k_micro DESC NULLS LAST",
                "recl_priv_100k": "recl_priv_mensal_100k_ajustada DESC NULLS LAST",
                "ocupacao_sus": "taxa_ocupacao_sus_micro_pct DESC NULLS LAST",
                "deficit_leitos_sus": "leitos_sus_1k_sus_dep_micro ASC NULLS LAST",
                "cobertura_planos": "taxa_cobertura_planos_micro_pct DESC NULLS LAST",
            }
            order_sql = mapa_ord.get(criterio, "recl_pub_mensal_100k_micro DESC NULLS LAST")
            rows = fetch_all(
                f"""
                SELECT uf, microrregiao, populacao_total, taxa_cobertura_planos_micro_pct,
                       leitos_sus_1k_sus_dep_micro, leitos_priv_1k_benef_ajustado,
                       taxa_ocupacao_sus_micro_pct, recl_pub_mensal_100k_micro, recl_priv_mensal_100k_ajustada
                FROM semantic.vw_painel_microrregional
                WHERE (:uf IS NULL OR uf = :uf)
                  AND populacao_total >= :pop_min
                  AND (:so_priv = false OR recl_priv_mensal_100k_ajustada IS NOT NULL)
                ORDER BY {order_sql}
                LIMIT :lim
                """,
                {"uf": uf_param, "pop_min": pop_minima, "so_priv": criterio == "recl_priv_100k", "lim": limite_seguro},
            )
        else:
            mapa_ord = {
                "criticidade_sus": "indice_criticidade_sus DESC NULLS LAST",
                "recl_pub_100k": "recl_pub_mensal_100k_sus_dep DESC NULLS LAST",
                "recl_priv_100k": "recl_priv_mensal_100k_ajustada DESC NULLS LAST",
                "ocupacao_sus": "taxa_ocupacao_real_sus_pct DESC NULLS LAST",
                "deficit_leitos_sus": "leitos_sus_por_1k_sus_dep ASC NULLS LAST",
                "cobertura_planos": "taxa_cobertura_planos_pct DESC NULLS LAST",
            }
            order_sql = mapa_ord.get(criterio, "indice_criticidade_sus DESC NULLS LAST")
            rows = fetch_all(
                f"""
                SELECT uf, municipio, microrregiao, populacao_ibge, taxa_cobertura_planos_pct,
                       leitos_sus_por_1k_sus_dep, leitos_priv_por_1k_benef_ajustado,
                       taxa_ocupacao_real_sus_pct, recl_pub_mensal_100k_sus_dep,
                       recl_priv_mensal_100k_ajustada, indice_criticidade_sus
                FROM semantic.vw_painel_municipal
                WHERE (:uf IS NULL OR uf = :uf)
                  AND populacao_ibge >= :pop_min
                  AND (:so_priv = false OR recl_priv_mensal_100k_ajustada IS NOT NULL)
                ORDER BY {order_sql}
                LIMIT :lim
                """,
                {"uf": uf_param, "pop_min": pop_minima, "so_priv": criterio == "recl_priv_100k", "lim": limite_seguro},
            )

        auditoria.append({"tool": "get_ranking", "params": {"nivel": nivel, "criterio": criterio, "uf": uf_param}})
        return rows

    def run_sql(sql_query: str) -> dict[str, Any]:
        """Executa uma consulta SELECT somente leitura nas views do schema semantic (validada via AST)."""
        try:
            sql_validado = _validar_sql_seguro(sql_query)
            resultados = fetch_all(sql_validado)
            auditoria.append({"tool": "run_sql", "sql": sql_validado, "linhas": len(resultados)})
            return {"sql_executado": sql_validado, "resultados": resultados}
        except Exception as exc:
            auditoria.append({"tool": "run_sql", "sql": sql_query, "erro": str(exc)})
            return {"erro": f"Consulta rejeitada ou inválida: {exc}"}

    return [
        get_municipio,
        get_microrregiao,
        get_causas_reclamacao,
        get_ranking,
        run_sql,
    ]


def responder_pergunta_agente(pergunta: str, contexto_regiao: str | None = None) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "SUA_CHAVE_AQUI":
        return {
            "resposta": (
                "A chave **GEMINI_API_KEY** não está configurada no arquivo `.env` na raiz do projeto. "
                "Adicione uma chave válida e reinicie o Uvicorn."
            ),
            "auditoria": [],
        }

    auditoria: list[dict[str, Any]] = []
    ferramentas = _criar_ferramentas(auditoria)

    prompt_base = pergunta.strip()
    if contexto_regiao:
        prompt_base = f"[Contexto selecionado na tela: {contexto_regiao}]\nPergunta: {prompt_base}"

    client = genai.Client(api_key=api_key)
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    for tentativa in range(2):
        prompt_atual = prompt_base
        if tentativa > 0:
            prompt_atual += (
                f"\n\n[Aviso interno: use exatamente um destes nomes de ferramenta sem acentos: {VALID_TOOL_NAMES}]"
            )
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt_atual,
                config=types.GenerateContentConfig(
                    system_instruction=SCHEMA_CONTEXT,
                    tools=ferramentas,
                    temperature=0.2,
                ),
            )
            return {
                "resposta": response.text or "Não foi possível gerar uma resposta textual para essa consulta.",
                "auditoria": auditoria,
            }
        except KeyError as exc:
            auditoria.append({"tool": "tool_name_error", "erro": str(exc), "tentativa": tentativa + 1})
            if tentativa == 1:
                return {
                    "resposta": f"**Erro ao invocar ferramenta no modelo Gemini:** `KeyError: {exc}`. Tente reformular a pergunta.",
                    "auditoria": auditoria,
                }
        except Exception as exc:
            return {
                "resposta": f"**Erro ao consultar o modelo Gemini:** `{type(exc).__name__}: {exc}`",
                "auditoria": auditoria,
            }

    return {
        "resposta": "Não foi possível processar a pergunta após tentar novamente.",
        "auditoria": auditoria,
    }