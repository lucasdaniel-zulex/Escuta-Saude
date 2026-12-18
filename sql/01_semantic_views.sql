-- ==============================================================================
-- CAMADA SEMANTICA UNICA (SCHEMA semantic -> LEITURA DE mart)
-- Contrato unico consumido pela API FastAPI e pelo Agente IA
-- ==============================================================================
CREATE SCHEMA IF NOT EXISTS semantic;

-- 1. Painel Municipal
CREATE OR REPLACE VIEW semantic.vw_painel_municipal AS
SELECT
    v.cod_ibge_6,
    v.cod_ibge_7,
    v.uf_clean AS uf,
    v.municipio_ibge AS municipio,
    v.macrorregiao,
    m.cod_microrregiao,
    v.microrregiao_nome AS microrregiao,
    v.populacao_ibge,
    v.populacao_sus_dependente,
    v.beneficiarios_planos_saude,
    v.taxa_cobertura_planos_pct,
    v.total_leitos_sus,
    v.total_leitos_privados,
    (COALESCE(v.total_leitos_sus, 0) <= 0) AS sem_leito_sus_proprio,
    v.leitos_sus_por_1k_sus_dep,
    v.leitos_privados_por_1k_benef,
    CASE
        WHEN v.beneficiarios_planos_saude >= 5000 THEN v.leitos_privados_por_1k_benef
        ELSE NULL
    END AS leitos_priv_por_1k_benef_ajustado,
    v.pct_ociosidade_equip,
    v.total_equip_existentes,
    v.total_equip_ociosos,
    v.horas_medicas_por_100k_sus_dep,
    v.internacoes_sih_mes,
    v.dias_permanencia_mes,
    v.taxa_ocupacao_real_sus_pct,
    v.pct_invasao_polo,
    v.recl_pub_mensal_2026,
    v.recl_pub_mensal_100k_sus_dep,
    v.mediana_dias_resposta_sus,
    v.pct_sla_atrasado_sus,
    v.recl_priv_mensal_2026,
    v.recl_priv_mensal_100k_benef,
    CASE
        WHEN v.beneficiarios_planos_saude >= 15000 THEN v.recl_priv_mensal_100k_benef
        ELSE NULL
    END AS recl_priv_mensal_100k_ajustada,
    v.indice_criticidade_sus
FROM mart.fato_saude_municipal v
JOIN mart.dim_municipio m ON m.cod_ibge_6 = v.cod_ibge_6;

COMMENT ON VIEW semantic.vw_painel_municipal IS
    'Indicadores municipais consolidados SUS vs ANS com regras de ajuste de base pequena (5k para leitos privados e 15k para reclamacoes ANS).';

-- 2. Painel Microrregional
CREATE OR REPLACE VIEW semantic.vw_painel_microrregional AS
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
    CASE
        WHEN beneficiarios_planos >= 5000 THEN leitos_priv_1k_benef_micro
        ELSE NULL
    END AS leitos_priv_1k_benef_ajustado,
    internacoes_sih_mes,
    taxa_ocupacao_sus_micro_pct,
    recl_pub_mensal,
    recl_pub_mensal_100k_micro,
    recl_priv_mensal,
    CASE
        WHEN beneficiarios_planos >= 15000 THEN recl_priv_mensal_100k_micro
        ELSE NULL
    END AS recl_priv_mensal_100k_ajustada
FROM mart.fato_saude_microrregional;

COMMENT ON VIEW semantic.vw_painel_microrregional IS
    'Consolidacao das 559 microrregioes IBGE para neutralizar efeito de cidades-polo e denominadores pequenos.';

-- 3. Painel Estadual (elimina consulta direta da API em fato_saude_municipal)
CREATE OR REPLACE VIEW semantic.vw_painel_uf AS
SELECT
    uf_clean AS uf,
    macrorregiao,
    COUNT(*) AS qtd_municipios,
    COUNT(*) FILTER (WHERE total_leitos_sus > 0) AS municipios_com_leito_sus,
    SUM(populacao_ibge) AS populacao_total,
    SUM(populacao_sus_dependente) AS populacao_sus_dependente,
    SUM(beneficiarios_planos_saude) AS beneficiarios_planos,
    ROUND(
        (SUM(beneficiarios_planos_saude)::numeric * 100.0)
        / NULLIF(SUM(populacao_ibge)::numeric, 0),
        1
    ) AS taxa_cobertura_planos_pct,
    SUM(total_leitos_sus) AS total_leitos_sus,
    SUM(total_leitos_privados) AS total_leitos_privados,
    ROUND(
        (SUM(total_leitos_sus)::numeric * 1000.0)
        / NULLIF(SUM(populacao_sus_dependente)::numeric, 0),
        2
    ) AS leitos_sus_1k_sus_dep,
    ROUND(
        (SUM(total_leitos_privados)::numeric * 1000.0)
        / NULLIF(SUM(beneficiarios_planos_saude)::numeric, 0),
        2
    ) AS leitos_priv_1k_benef,
    ROUND(SUM(internacoes_sih_mes)::numeric, 0) AS internacoes_sih_mes,
    ROUND(
        (SUM(dias_permanencia_mes)::numeric * 100.0)
        / NULLIF(SUM(total_leitos_sus)::numeric * 30.0, 0),
        1
    ) AS taxa_ocupacao_sus_pct,
    ROUND(
        (SUM(total_equip_ociosos)::numeric * 100.0)
        / NULLIF(SUM(total_equip_existentes)::numeric, 0),
        1
    ) AS pct_ociosidade_equip,
    ROUND(SUM(recl_pub_mensal_2026)::numeric, 1) AS recl_pub_mensal,
    ROUND(
        (SUM(recl_pub_mensal_2026)::numeric * 100000.0)
        / NULLIF(SUM(populacao_sus_dependente)::numeric, 0),
        1
    ) AS recl_pub_mensal_100k,
    ROUND(SUM(recl_priv_mensal_2026)::numeric, 1) AS recl_priv_mensal,
    ROUND(
        (SUM(recl_priv_mensal_2026)::numeric * 100000.0)
        / NULLIF(SUM(beneficiarios_planos_saude)::numeric, 0),
        1
    ) AS recl_priv_mensal_100k
FROM mart.fato_saude_municipal
GROUP BY uf_clean, macrorregiao;

COMMENT ON VIEW semantic.vw_painel_uf IS
    'Visao estadual ponderada com taxa real de ocupacao calculada via dias_permanencia_mes sobre capacidade instalada.';

-- 4. Causas de Reclamacao (filtro de ruido Fala.BR centralizado aqui!)
CREATE OR REPLACE VIEW semantic.vw_causas_por_regiao AS
SELECT
    m.uf_clean AS uf,
    m.municipio_ibge AS municipio,
    m.cod_microrregiao,
    m.microrregiao_nome AS microrregiao,
    c.cod_ibge_6,
    c.setor,
    c.categoria_macro,
    c.causa_detalhada,
    c.qtd_reclamacoes_2026,
    c.media_mensal_2026
FROM mart.fato_causas_reclamacao c
JOIN mart.dim_municipio m ON c.cod_ibge_6 = m.cod_ibge_6
WHERE NOT (
    c.setor = 'PUBLICO_SUS'
    AND (
        c.causa_detalhada ILIKE '%TRANSPORTE PASSAGEIROS%'
        OR c.causa_detalhada ILIKE '%TRANSPORTE DE CARGA%'
    )
);

COMMENT ON VIEW semantic.vw_causas_por_regiao IS
    'Causas de reclamacao SUS e ANS enriquecidas com hierarquia regional e filtro centralizado de ruido administrativo do Fala.BR.';

-- 5. Perfil Clinico (inclui contagens de amostra para ponderacao real)
CREATE OR REPLACE VIEW semantic.vw_perfil_clinico_regional AS
SELECT
    m.uf_clean AS uf,
    m.municipio_ibge AS municipio,
    m.cod_microrregiao,
    m.microrregiao_nome AS microrregiao,
    p.cod_ibge_6,
    p.capitulo_cid10,
    p.internacoes_mensais_cid,
    p.diarias_uti_mensais_cid,
    p.valor_mensal_aih_cid,
    p.pct_invasao_polo_cid,
    p.taxa_mortalidade_cid_pct,
    p.externas_amostra_cid,
    p.internacoes_amostra_cid,
    p.obitos_amostra_cid
FROM mart.fato_perfil_clinico_municipal p
JOIN mart.dim_municipio m ON p.cod_ibge_6 = m.cod_ibge_6;

COMMENT ON VIEW semantic.vw_perfil_clinico_regional IS
    'Internacoes mensais por capitulo CID-10 incluindo contadores de amostra para agregacao ponderada de invasao e mortalidade.';

-- 6. Estabelecimentos (exposicao controlada sem liberar acesso direto a mart)
CREATE OR REPLACE VIEW semantic.vw_estabelecimentos AS
SELECT
    co_cnes,
    cod_ibge_6,
    no_fantasia,
    ds_tipo_unidade,
    atende_sus,
    leitos_sus,
    leitos_privados,
    equip_existentes,
    equip_ociosos,
    horas_medicas_sus,
    internacoes_sih,
    taxa_ocupacao_leitos_sus_pct,
    pct_invasao_polo
FROM mart.dim_estabelecimento;

COMMENT ON VIEW semantic.vw_estabelecimentos IS
    'Contrato de leitura das unidades de saude CNES para exibicao municipal e contagem de estabelecimentos.';

-- 7. Serie Historica SUS
CREATE OR REPLACE VIEW semantic.vw_serie_historica_sus AS
SELECT
    ano_mes,
    uf_clean AS uf,
    tipo_manifestacao,
    status_sla,
    qtd_manifestacoes
FROM mart.fato_serie_historica_sus;

COMMENT ON VIEW semantic.vw_serie_historica_sus IS
    'Serie historica mensal de manifestacoes e SLA do Fala.BR por UF.';