import os
import re
from typing import Any

from google import genai
from google.genai import types

from .database import fetch_all, fetch_one

SCHEMA_CONTEXT = """
Você é o Agente Analítico do projeto Escuta-Saúde (Brasil, base temporal consolidada 2026).
Responda sempre em português técnico, claro e objetivo, citando os números exatos retornados pelas ferramentas.
Nunca invente valores: se um dado não existir ou estiver nulo, informe explicitamente.

REGRAS ESTRITAS DE FORMATAÇÃO (OBRIGATÓRIO):
- NUNCA use cifrões ($...$) ou sintaxe LaTeX (como \\mathbf, \\text, \\%). Isso faz percentuais e contagens parecerem valores monetários na tela.
- Formate números no padrão brasileiro usando apenas texto simples e negrito Markdown: ex.: **51,17%**, **1.081,75 diárias/mês**, **54,38 por 100 mil**, **R$ 1,2 milhão** (use R$ APENAS para colunas de gasto/valor AIH).
- Separe claramente o que é dado do **Município** e o que é dado da **Microrregião**.

ESTRUTURA DE DIAGNÓSTICO REGIONAL:
Sempre que analisar um município ou microrregião, cubra os 4 pilares comparando com as médias da UF e do Brasil fornecidas pela ferramenta:
1. **Capacidade Instalada e Ocupação SUS:** leitos SUS/1k SUS-dependentes, taxa real de ocupação de leitos (%) e ociosidade de equipamentos (%).
2. **Saúde Suplementar (Planos Privados):** taxa de cobertura (%), leitos privados/1k beneficiários e pressão de reclamações na ANS.
3. **Principais Causas de Insatisfação:** motivos líderes no SUS (Fala.BR) e nos Planos Privados (ANS NIP).
4. **Efeito Polo e Carga Clínica:** percentual de pacientes vindos de outros municípios (invasão de polo) e especialidades (CID-10) que mais consomem internações e UTI.

VIEWS SEMÂNTICAS DISPONÍVEIS NO POSTGRESQL (SOMENTE LEITURA):
1. vw_painel_municipal (5.571 municípios)
2. vw_painel_microrregional (559 microrregiões IBGE)
3. vw_causas_por_regiao (setor: 'PUBLICO_SUS' ou 'PRIVADO_ANS')
4. vw_perfil_clinico_regional (21 capítulos CID-10)
5. fato_serie_historica_sus (2020-01 a 2026-09)
"""

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|COPY|"
    r"EXECUTE|CALL|DO|SET|RESET|VACUUM|ANALYZE|ATTACH|PG_|INFORMATION_SCHEMA)\b",
    re.IGNORECASE,
)


def _validar_sql_seguro(sql_query: str) -> str:
    limpo = sql_query.strip().rstrip(";").strip()
    if ";" in limpo:
        raise ValueError("Múltiplas instruções SQL não são permitidas.")
    if not re.match(r"^(SELECT|WITH)\b", limpo, re.IGNORECASE):
        raise ValueError("Apenas consultas SELECT ou WITH são permitidas.")
    if FORBIDDEN_SQL_PATTERN.search(limpo):
        raise ValueError("Comando ou catálogo bloqueado pela política de segurança.")
    if not re.search(r"\bLIMIT\s+\d+\b", limpo, re.IGNORECASE):
        limpo = f"{limpo} LIMIT 30"
    return limpo


def _criar_ferramentas(auditoria: list[dict[str, Any]]):
    def consultar_municipio(nome_municipio: str, uf: str | None = None) -> dict[str, Any]:
        """Consulta indicadores completos de infraestrutura, ocupação SUS, planos privados,
        benchmarks (média UF e Brasil), principais causas de reclamação e perfil clínico (CID-10) de um município."""
        termo = f"%{nome_municipio.strip()}%"
        uf_param = uf.strip().upper() if uf else None

        mun = fetch_one(
            """
            SELECT *
            FROM vw_painel_municipal
            WHERE public.unaccent(LOWER(municipio)) LIKE public.unaccent(LOWER(:termo))
              AND (:uf IS NULL OR uf = :uf)
            ORDER BY populacao_ibge DESC
            LIMIT 1
            """,
            {"termo": termo, "uf": uf_param},
        )
        if not mun:
            auditoria.append({"tool": "consultar_municipio", "params": {"nome_municipio": nome_municipio, "uf": uf}, "status": "not_found"})
            return {"erro": f"Município '{nome_municipio}' não encontrado."}

        cod = mun["cod_ibge_6"]
        benchmarks = fetch_one(
            """
            SELECT
                ROUND(AVG(CASE WHEN uf = :uf THEN taxa_cobertura_planos_pct END)::numeric, 2) AS media_uf_cobertura_planos_pct,
                ROUND(AVG(CASE WHEN uf = :uf THEN leitos_sus_por_1k_sus_dep END)::numeric, 2) AS media_uf_leitos_sus_1k,
                ROUND(AVG(CASE WHEN uf = :uf THEN taxa_ocupacao_real_sus_pct END)::numeric, 1) AS media_uf_ocupacao_sus_pct,
                ROUND(AVG(CASE WHEN uf = :uf THEN recl_pub_mensal_100k_sus_dep END)::numeric, 2) AS media_uf_recl_pub_100k,
                ROUND(AVG(CASE WHEN uf = :uf AND beneficiarios_planos_saude >= 15000 THEN recl_priv_mensal_100k_benef END)::numeric, 2) AS media_uf_recl_priv_100k,
                ROUND(AVG(CASE WHEN uf = :uf THEN indice_criticidade_sus END)::numeric, 1) AS media_uf_criticidade_sus,
                ROUND(AVG(leitos_sus_por_1k_sus_dep)::numeric, 2) AS media_brasil_leitos_sus_1k,
                ROUND(AVG(taxa_ocupacao_real_sus_pct)::numeric, 1) AS media_brasil_ocupacao_sus_pct,
                ROUND(AVG(indice_criticidade_sus)::numeric, 1) AS media_brasil_criticidade_sus
            FROM vw_painel_municipal
            WHERE populacao_ibge >= 50000
            """,
            {"uf": mun["uf"]},
        )
        causas = fetch_all(
            """
            SELECT setor, categoria_macro, causa_detalhada, qtd_reclamacoes_2026, media_mensal_2026
            FROM vw_causas_por_regiao
            WHERE cod_ibge_6 = :cod
            ORDER BY qtd_reclamacoes_2026 DESC
            LIMIT 10
            """,
            {"cod": cod},
        )
        clinico = fetch_all(
            """
            SELECT capitulo_cid10, internacoes_mensais_cid, diarias_uti_mensais_cid, valor_mensal_aih_cid, pct_invasao_polo_cid
            FROM vw_perfil_clinico_regional
            WHERE cod_ibge_6 = :cod
            ORDER BY internacoes_mensais_cid DESC
            LIMIT 5
            """,
            {"cod": cod},
        )
        auditoria.append({"tool": "consultar_municipio", "params": {"municipio": mun["municipio"], "uf": mun["uf"]}})
        return {
            "indicadores_municipio": mun,
            "benchmarks_municipios_50k_plus": benchmarks,
            "top_causas_reclamacao": causas,
            "top_capitulos_cid10": clinico,
        }


    def consultar_microrregiao(nome_microrregiao: str, uf: str | None = None) -> dict[str, Any]:
        """Consulta os indicadores consolidados de uma microrregião IBGE e lista seus principais municípios."""
        termo = f"%{nome_microrregiao.strip()}%"
        uf_param = uf.strip().upper() if uf else None

        micro = fetch_one(
            """
            SELECT *
            FROM vw_painel_microrregional
            WHERE public.unaccent(LOWER(microrregiao)) LIKE public.unaccent(LOWER(:termo))
              AND (:uf IS NULL OR uf = :uf)
            ORDER BY populacao_total DESC
            LIMIT 1
            """,
            {"termo": termo, "uf": uf_param},
        )
        if not micro:
            auditoria.append({"tool": "consultar_microrregiao", "params": {"nome_microrregiao": nome_microrregiao, "uf": uf}, "status": "not_found"})
            return {"erro": f"Microrregião '{nome_microrregiao}' não encontrada."}

        cidades = fetch_all(
            """
            SELECT v.municipio, v.populacao_ibge, v.taxa_cobertura_planos_pct,
                   v.leitos_sus_por_1k_sus_dep, v.taxa_ocupacao_real_sus_pct,
                   v.recl_pub_mensal_100k_sus_dep, v.recl_priv_mensal_100k_benef
            FROM vw_painel_municipal v
            JOIN dim_municipio m ON m.cod_ibge_6 = v.cod_ibge_6
            WHERE m.cod_microrregiao = :cod
            ORDER BY v.populacao_ibge DESC
            LIMIT 10
            """,
            {"cod": micro["cod_microrregiao"]},
        )
        auditoria.append({"tool": "consultar_microrregiao", "params": {"microrregiao": micro["microrregiao"], "uf": micro["uf"]}})
        return {"microrregiao": micro, "principais_municipios": cidades}

    def ranking_regional(
        nivel: str = "municipio",
        criterio: str = "criticidade_sus",
        uf: str | None = None,
        pop_minima: int = 50000,
        limite: int = 10,
    ) -> list[dict[str, Any]]:
        """Retorna rankings de municípios ou microrregiões.
        nivel: 'municipio' ou 'microrregiao'.
        criterio: 'criticidade_sus', 'recl_pub_100k', 'recl_priv_100k', 'ocupacao_sus', 'deficit_leitos_sus', 'cobertura_planos'.
        """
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
                       leitos_sus_1k_sus_dep_micro, leitos_priv_1k_benef_micro,
                       taxa_ocupacao_sus_micro_pct, recl_pub_mensal_100k_micro, recl_priv_mensal_100k_ajustada
                FROM vw_painel_microrregional
                WHERE (:uf IS NULL OR uf = :uf)
                  AND populacao_total >= :pop_min
                  AND (:so_priv = false OR beneficiarios_planos >= 15000)
                ORDER BY {order_sql}
                LIMIT :lim
                """,
                {"uf": uf_param, "pop_min": pop_minima, "so_priv": criterio == "recl_priv_100k", "lim": limite_seguro},
            )
        else:
            mapa_ord = {
                "criticidade_sus": "indice_criticidade_sus DESC NULLS LAST",
                "recl_pub_100k": "recl_pub_mensal_100k_sus_dep DESC NULLS LAST",
                "recl_priv_100k": "recl_priv_mensal_100k_benef DESC NULLS LAST",
                "ocupacao_sus": "taxa_ocupacao_real_sus_pct DESC NULLS LAST",
                "deficit_leitos_sus": "leitos_sus_por_1k_sus_dep ASC NULLS LAST",
                "cobertura_planos": "taxa_cobertura_planos_pct DESC NULLS LAST",
            }
            order_sql = mapa_ord.get(criterio, "indice_criticidade_sus DESC NULLS LAST")
            rows = fetch_all(
                f"""
                SELECT uf, municipio, microrregiao, populacao_ibge, taxa_cobertura_planos_pct,
                       leitos_sus_por_1k_sus_dep, leitos_privados_por_1k_benef,
                       taxa_ocupacao_real_sus_pct, recl_pub_mensal_100k_sus_dep,
                       recl_priv_mensal_100k_benef, indice_criticidade_sus
                FROM vw_painel_municipal
                WHERE (:uf IS NULL OR uf = :uf)
                  AND populacao_ibge >= :pop_min
                  AND (:so_priv = false OR beneficiarios_planos_saude >= 15000)
                ORDER BY {order_sql}
                LIMIT :lim
                """,
                {"uf": uf_param, "pop_min": pop_minima, "so_priv": criterio == "recl_priv_100k", "lim": limite_seguro},
            )

        auditoria.append({"tool": "ranking_regional", "params": {"nivel": nivel, "criterio": criterio, "uf": uf_param}})
        return rows

    def executar_consulta_sql_somente_leitura(sql_query: str) -> dict[str, Any]:
        """Executa uma consulta SQL SELECT de somente leitura nas views semânticas do Escuta-Saúde
        quando nenhuma ferramenta estruturada atender à pergunta."""
        try:
            sql_validado = _validar_sql_seguro(sql_query)
            resultados = fetch_all(sql_validado)
            auditoria.append({"tool": "sql_readonly", "sql": sql_validado, "linhas": len(resultados)})
            return {"sql_executado": sql_validado, "resultados": resultados}
        except Exception as exc:
            auditoria.append({"tool": "sql_readonly", "sql": sql_query, "erro": str(exc)})
            return {"erro": f"Consulta rejeitada ou inválida: {exc}"}

    return [
        consultar_municipio,
        consultar_microrregiao,
        ranking_regional,
        executar_consulta_sql_somente_leitura,
    ]


def responder_pergunta_agente(pergunta: str, contexto_regiao: str | None = None) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {
            "resposta": (
                "A chave **GEMINI_API_KEY** ainda não está configurada no arquivo `.env` do backend. "
                "Crie uma chave gratuita no Google AI Studio, adicione `GEMINI_API_KEY=sua_chave` no `.env` "
                "e reinicie o servidor para ativar as respostas em linguagem natural."
            ),
            "auditoria": [],
        }

    auditoria: list[dict[str, Any]] = []
    ferramentas = _criar_ferramentas(auditoria)

    prompt_usuario = pergunta.strip()
    if contexto_regiao:
        prompt_usuario = f"[Contexto selecionado na tela pelo usuário: {contexto_regiao}]\nPergunta: {prompt_usuario}"

    client = genai.Client(api_key=api_key)
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    response = client.models.generate_content(
        model=model_name,
        contents=prompt_usuario,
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