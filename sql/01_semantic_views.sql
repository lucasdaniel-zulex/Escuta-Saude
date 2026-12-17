-- ==============================================================================
-- 1. EXTENSÕES PARA BUSCA TEXTUAL RÁPIDA (ACENTOS E SIMILARIDADE)
-- ==============================================================================
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ==============================================================================
-- 2. VIEWS SEMÂNTICAS (CONTRATO ÚNICO PARA DASHBOARD E AGENTE DE IA)
-- ==============================================================================

-- View 1: Painel Municipal Completo (Filtro por Município / UF)
CREATE OR REPLACE VIEW vw_painel_municipal AS
SELECT
    cod_ibge_6,
    cod_ibge_7,
    uf_clean AS uf,
    municipio_ibge AS municipio,
    macrorregiao,
    microrregiao_nome AS microrregiao,
    populacao_ibge,
    populacao_sus_dependente,
    beneficiarios_planos_saude,
    taxa_cobertura_planos_pct,
    total_leitos_sus,
    total_leitos_privados,
    leitos_sus_por_1k_sus_dep,
    leitos_privados_por_1k_benef,
    pct_ociosidade_equip,
    horas_medicas_por_100k_sus_dep,
    internacoes_sih_mes,
    taxa_ocupacao_real_sus_pct,
    pct_invasao_polo,
    recl_pub_mensal_2026,
    recl_pub_mensal_100k_sus_dep,
    mediana_dias_resposta_sus,
    pct_sla_atrasado_sus,
    recl_priv_mensal_2026,
    recl_priv_mensal_100k_benef,
    indice_criticidade_sus
FROM fato_saude_municipal;

-- View 2: Painel Microrregional (Neutraliza cidades-polo e denominador pequeno)
CREATE OR REPLACE VIEW vw_painel_microrregional AS
SELECT
    uf_clean AS uf,
    macrorregiao,
    cod_microrregiao,
    microrregiao_nome AS microrregiao,
    qtd_municipios,
    populacao_total,
    populacao_sus_dependente,
    beneficiarios_planos,
    taxa_cobertura_planos_micro_pct,
    total_leitos_sus,
    total_leitos_privados,
    leitos_sus_1k_sus_dep_micro,
    leitos_priv_1k_benef_micro,
    internacoes_sih_mes,
    taxa_ocupacao_sus_micro_pct,
    recl_pub_mensal,
    recl_pub_mensal_100k_micro,
    recl_priv_mensal,
    CASE
        WHEN beneficiarios_planos >= 15000 THEN recl_priv_mensal_100k_micro
        ELSE NULL
    END AS recl_priv_mensal_100k_ajustada
FROM fato_saude_microrregional;

-- View 3: Causas de Reclamação Enriquecidas com Município e UF
CREATE OR REPLACE VIEW vw_causas_por_regiao AS
SELECT
    m.uf_clean AS uf,
    m.municipio_ibge AS municipio,
    m.microrregiao_nome AS microrregiao,
    c.cod_ibge_6,
    c.setor,
    c.categoria_macro,
    c.causa_detalhada,
    c.qtd_reclamacoes_2026,
    c.media_mensal_2026
FROM fato_causas_reclamacao c
JOIN dim_municipio m ON c.cod_ibge_6 = m.cod_ibge_6;

-- View 4: Perfil Clínico (CID-10) Enriquecido por Município e Microrregião
CREATE OR REPLACE VIEW vw_perfil_clinico_regional AS
SELECT
    m.uf_clean AS uf,
    m.municipio_ibge AS municipio,
    m.microrregiao_nome AS microrregiao,
    p.cod_ibge_6,
    p.capitulo_cid10,
    p.internacoes_mensais_cid,
    p.diarias_uti_mensais_cid,
    p.valor_mensal_aih_cid,
    p.pct_invasao_polo_cid,
    p.taxa_mortalidade_cid_pct
FROM fato_perfil_clinico_municipal p
JOIN dim_municipio m ON p.cod_ibge_6 = m.cod_ibge_6;

-- ==============================================================================
-- 3. GOVERNANÇA: USUÁRIO SOMENTE LEITURA PARA O AGENTE DE IA
-- ==============================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'readonly_agent') THEN
        CREATE ROLE readonly_agent LOGIN PASSWORD 'agent_readonly_2026';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE escuta_saude TO readonly_agent;
GRANT USAGE ON SCHEMA public TO readonly_agent;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO readonly_agent;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO readonly_agent;