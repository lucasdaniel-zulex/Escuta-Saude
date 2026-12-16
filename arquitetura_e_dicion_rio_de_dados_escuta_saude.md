# Arquitetura e Dicionário de Dados — Projeto Escuta-Saúde

## 1. Resumo da Arquitetura e Pipeline (`Bronze` $\rightarrow$ `Silver` $\rightarrow$ `Gold`)

O projeto **Escuta-Saúde** implementa uma **Arquitetura Medalhão** em Python, Pandas e DuckDB, integrando **6 fontes públicas oficiais** para comparar a capacidade instalada, a produção assistencial real e as falhas percebidas pelos usuários nos setores público (**SUS**) e privado (**Saúde Suplementar**) nos **5.571 municípios brasileiros**.

| Notebook / Etapa | Camada | Fontes Ingeridas | Principais Transformações e Regras de Negócio | Saídas Materializadas (`.parquet` / `.duckdb`) |
| :--- | :--- | :--- | :--- | :--- |
| **`00_bronze_silver_falabr`** | Bronze $\rightarrow$ Silver | **CGU / Fala.BR** (`815.955` registros, `2020-01` a `2026-09`) | Filtragem por palavras-chave de saúde, cálculo de tempo de resposta e SLA legal, padronização de UF e município. | `silver/fala_br_saude_silver.parquet` |
| **`02` e `03_silver_integracao_cnes`** | Bronze $\rightarrow$ Silver | **DataSUS CNES** (`643.594` unidades) + **IBGE** (`5.571` municípios) | Consolidação de leitos (SUS vs. não-SUS), equipamentos (em uso vs. ociosos) e carga horária profissional por CBO (`médicos`, `enfermeiros`, `técnicos`). | `silver/dim_municipio_ibge.parquet`<br>`silver/silver_cnes_unidades_consolidado.parquet` |
| **`04_bronze_silver_ans_consumidor`** | Bronze $\rightarrow$ Silver | **ANS NIP** (`350.064` demandas de planos privados, `2026-01` a `2026-11`) | Padronização de causas, extração de operadoras reclamadas e pareamento geográfico municipal via código IBGE. | `silver/ans_reclamacoes_nip_silver.parquet` |
| **`04b_silver_sih_producao_sus`** | Bronze $\rightarrow$ Silver | **DataSUS SIH/SUS** (`107` arquivos `.dbc` de 4 trimestres de 2026: `2601`, `2604`, `2607`, `2610` = `4,95M` AIHs) + **IBGE Regional** | Descompressão binária `.dbc`, mapeamento de `DIAG_PRINC` nos **21 capítulos do CID-10**, cálculo de taxa real de ocupação, mortalidade, dias de UTI e evasão/invasão de polos (`37,3%`), além de agregação em `559` microrregiões. | `silver/silver_sih_producao_hospitalar.parquet`<br>`silver/silver_sih_perfil_clinico_municipal.parquet` |
| **`04c_silver_ans_cobertura_beneficiarios`** | Bronze $\rightarrow$ Silver | **ANS Beneficiários** (`28` arquivos estaduais, competência `2026-10`) | Filtragem de planos **Médico-Hospitalares** (`53,16M` beneficiários = `24,8%` do país), isolando a **população exclusivamente dependente do SUS** (`161,04M` = `75,2%`). | `silver/silver_ans_cobertura_municipal.parquet` |
| **`05_gold_modelagem_analitica`** | Silver $\rightarrow$ Gold | Todas as 6 tabelas Silver integradas | Saneamento lexical (remoção de ruídos como `ENEM` e `Trânsito` no Fala.BR e correção de encoding `AA` na ANS), alinhamento temporal para **taxa mensal de 2026**, modelagem **Star Schema** em DuckDB e análise causal com **LightGBM + SHAP**. | `gold/*.parquet` (7 tabelas)<br>`gold/escuta_saude.duckdb` |

### Decisões Metodológicas Críticas (Para Defesa na Banca)

1. **Alinhamento Temporal (Equivalência de Janela):** Como o Fala.BR possui 81 meses (`2020–2026`) e a ANS NIP possui 11 meses (`2026`), a comparação direta na camada Gold recorta o Fala.BR para `2026` (`9 meses`) e converte todas as métricas de demanda e internação em **médias mensais de 2026**, preservando a série completa `2020–2026` em uma tabela histórica separada.
2. **Ajuste pelo Público-Alvo Real:** Em vez de dividir leitos e queixas do SUS pela população total do município (o que distorce cidades com alta cobertura de planos como Vitória-ES ou Niterói-RJ), os indicadores públicos usam como denominador a **população SUS-dependente**, enquanto os indicadores privados usam os **beneficiários de planos médico-hospitalares**.
3. **Correção do Efeito Cidade-Polo:** Como `37,3%` das internações do SUS ocorrem fora do município de residência do paciente, foi criada a tabela `fato_saude_microrregional` para consolidar oferta e demanda na área real de deslocamento assistencial.

---

## 2. Dicionário de Dados da Camada Gold (`escuta_saude.duckdb`)

O Data Warehouse Gold segue o padrão **Star Schema** com **2 tabelas de dimensão** e **5 tabelas fato**.

### A. Tabelas de Dimensão

#### 1. `dim_municipio` (Granularidade: 1 linha por município brasileiro — `5.571` linhas)

| Coluna | Tipo | Chave | Descrição |
| :--- | :--- | :--- | :--- |
| `cod_ibge_6` | `VARCHAR` | **PK** | Código IBGE municipal de 6 dígitos (chave padrão de ligação com DataSUS/CNES/SIH/ANS). |
| `cod_ibge_7` | `VARCHAR` | UK | Código IBGE municipal completo de 7 dígitos (com dígito verificador). |
| `uf_clean` | `VARCHAR` | — | Sigla da Unidade da Federação (ex.: `SP`, `RJ`, `MA`). |
| `municipio_ibge` | `VARCHAR` | — | Nome oficial do município segundo o IBGE. |
| `macrorregiao` | `VARCHAR` | — | Grande região geográfica (`Norte`, `Nordeste`, `Centro-Oeste`, `Sudeste`, `Sul`). |
| `populacao_ibge` | `BIGINT` | — | População residente total do município. |
| `cod_microrregiao` / `microrregiao_nome` | `VARCHAR` | — | Código e nome da Microrregião IBGE (`559` agrupamentos). |
| `cod_regiao_imediata` / `regiao_imediata_nome` | `VARCHAR` | — | Código e nome da Região Geográfica Imediata IBGE (`510` agrupamentos). |

#### 2. `dim_estabelecimento` (Granularidade: 1 linha por estabelecimento de saúde — `643.594` linhas)

| Coluna | Tipo | Chave | Descrição |
| :--- | :--- | :--- | :--- |
| `CO_UNIDADE` | `VARCHAR` | **PK** | Identificador único interno do estabelecimento no CNES. |
| `CO_CNES` | `VARCHAR` | UK | Código nacional de 7 dígitos do estabelecimento (liga CNES ao SIH/SUS). |
| `NO_FANTASIA` | `VARCHAR` | — | Nome fantasia do hospital, UPA, UBS ou clínica. |
| `TP_UNIDADE_CLEAN` / `DS_TIPO_UNIDADE` | `VARCHAR` | — | Código e descrição do tipo de estabelecimento (ex.: `05` Hospital Geral, `07` Hospital Especializado, `73` UPA). |
| `cod_ibge_6` | `VARCHAR` | **FK** | Município onde o estabelecimento está localizado. |
| `atende_sus` | `BOOLEAN` | — | Indica se o estabelecimento possui convênio/atendimento pelo SUS (`True`) ou se é exclusivamente privado (`False`). |
| `leitos_sus` / `leitos_privados` | `DOUBLE` | — | Quantidade de leitos cadastrados para o SUS e leitos não-SUS (privados/convênios). |
| `equip_existentes` / `equip_em_uso` / `equip_ociosos` | `DOUBLE` | — | Inventário físico de equipamentos médico-hospitalares e parcela sem uso ativo. |
| `profissionais_sus_unicos` | `DOUBLE` | — | Contagem de profissionais distintos vinculados ao SUS na unidade. |
| `horas_medicas_sus` / `horas_enfermeiros_sus` / `horas_tec_enf_sus` | `DOUBLE` | — | Carga horária semanal SUS contratada por categoria profissional. |
| `internacoes_sih` / `internacoes_urgencia` | `DOUBLE` | — | Média mensal de internações totais e de urgência/emergência faturadas no SIH/SUS em 2026. |
| `internacoes_cardio` / `onco` / `respiratorio` / `trauma` / `obstetricia` | `DOUBLE` | — | Média mensal de internações estratificadas nas 5 principais linhas de cuidado críticas. |
| `dias_permanencia_total` / `diarias_uti_total` | `DOUBLE` | — | Média mensal de diárias hospitalares totais e diárias de UTI consumidas. |
| `taxa_ocupacao_leitos_sus_pct` | `DOUBLE` | — | Taxa real de ocupação mensal dos leitos SUS: $\frac{\text{Dias-Paciente}}{\text{Leitos SUS} \times 30} \times 100$. |
| `taxa_mortalidade_hosp_pct` | `DOUBLE` | — | Percentual de internações que evoluíram para óbito hospitalar. |
| `pct_invasao_polo` | `DOUBLE` | — | Percentual de pacientes internados no hospital que residem em **outro** município. |

---

### B. Tabelas Fato

#### 3. `fato_saude_municipal` (Granularidade: 1 linha por município — `5.571` linhas)

Tabela analítica central que consolida oferta, cobertura, produção e demanda em nível municipal.

* **Chaves:** `cod_ibge_6` (**PK / FK** para `dim_municipio`).
* **Indicadores de Capacidade e Cobertura:**
  * `qtd_unidades_sus` / `qtd_unidades_privadas`: Total de estabelecimentos públicos e privados.
  * `total_leitos_sus` / `total_leitos_privados`: Soma de leitos SUS e não-SUS.
  * `pct_ociosidade_equip`: Percentual de equipamentos cadastrados no CNES que estão fora de uso.
  * `beneficiarios_planos_saude` / `taxa_cobertura_planos_pct`: Quantidade e percentual da população com plano médico-hospitalar (ANS).
  * `populacao_sus_dependente`: População sem plano médico privado (`populacao_ibge - beneficiarios_planos_saude`).
  * `leitos_sus_por_1k_sus_dep`: Leitos SUS por 1.000 habitantes dependentes do SUS (parâmetro de referência: `2,5` a `3,0`).
  * `leitos_privados_por_1k_benef`: Leitos privados por 1.000 beneficiários de planos de saúde.
  * `horas_medicas_por_100k_sus_dep`: Carga horária médica semanal no SUS por 100 mil usuários SUS-dependentes.
* **Indicadores de Uso Real (SIH/SUS 2026):**
  * `internacoes_sih_mes`, `taxa_ocupacao_real_sus_pct`, `pct_invasao_polo`, `gasto_aih_mes`.
* **Indicadores de Reclamação e Gestão (Taxa Mensal 2026):**
  * `recl_pub_mensal_2026` / `recl_pub_mensal_100k_sus_dep`: Média mensal de reclamações no Fala.BR (bruta e por 100k usuários SUS).
  * `mediana_dias_resposta_sus` / `pct_sla_atrasado_sus`: Tempo mediano de resposta da ouvidoria pública e taxa de atraso legal.
  * `recl_priv_mensal_2026` / `recl_priv_mensal_100k_benef`: Média mensal de reclamações na ANS NIP (bruta e por 100k beneficiários).
  * `indice_criticidade_sus`: Score composto (`0` a `100`) ponderando déficit de leitos (`30%`), superlotação real acima de 85% (`25%`), ociosidade de equipamentos (`20%`) e volume relativo de reclamações (`25%`).

#### 4. `fato_saude_microrregional` (Granularidade: 1 linha por microrregião IBGE — `559` linhas)

Agrega as métricas da `fato_saude_municipal` por `cod_microrregiao` (**PK**), neutralizando a distorção causada pelo deslocamento de pacientes para hospitais de referência em cidades-polo (`leitos_sus_1k_sus_dep_micro`, `taxa_ocupacao_sus_micro_pct`, `recl_pub_mensal_100k_micro`, `recl_priv_mensal_100k_micro`).

#### 5. `fato_perfil_clinico_municipal` (Granularidade: Município $\times$ Capítulo CID-10)

* **Chaves:** `cod_ibge_6` (**FK**), `capitulo_cid10` (`21` capítulos clínicos da OMS).
* **Métricas:** `internacoes_mensais_cid`, `diarias_uti_mensais_cid`, `valor_mensal_aih_cid`, `pct_invasao_polo_cid` (identifica quais doenças obrigam o paciente a viajar para outro município) e `taxa_mortalidade_cid_pct`.

#### 6. `fato_causas_reclamacao` (Granularidade: Município $\times$ Setor $\times$ Causa)

* **Chaves:** `cod_ibge_6` (**FK**), `setor` (`PUBLICO_SUS` ou `PRIVADO_ANS`).
* **Colunas:** `categoria_macro`, `causa_detalhada` (assunto saneado), `qtd_reclamacoes_2026` e `media_mensal_2026`.

#### 7. `fato_serie_historica_sus` (Granularidade: Mês $\times$ UF $\times$ Tipo $\times$ SLA)

* **Colunas:** `ano_mes` (`2020-01` a `2026-09`), `uf_clean`, `tipo_manifestacao` (`RECLAMACAO`, `SOLICITACAO`, `DENUNCIA`, `ELOGIO`, `SUGESTAO`), `status_sla` e `qtd_manifestacoes`.

---

## 3. Glossário Técnico e Estatístico para Estudo

| Termo / Método | Significado no Contexto do Projeto |
| :--- | :--- |
| **AIH (Autorização de Internação Hospitalar)** | Documento administrativo e clínico do **SIH/SUS** que registra cada internação financiada pelo SUS, contendo o diagnóstico principal (`DIAG_PRINC`), tempo de permanência, uso de UTI, valor pago e desfecho (alta ou óbito). |
| **CNES (Cadastro Nacional de Estabelecimentos de Saúde)** | Base censitária do Ministério da Saúde que registra a **capacidade instalada estática** (leitos, aparelhos, profissionais) de todas as unidades públicas e privadas do Brasil. |
| **NIP (Notificação de Intermediação Preliminar)** | Instrumento regulatório da **ANS** que media conflitos entre beneficiários e operadoras de planos de saúde antes da abertura de processo administrativo sancionador. |
| **Efeito Cidade-Polo (Invasão Assistencial)** | Fenômeno em que municípios de referência absorvem pacientes residentes em cidades vizinhas sem estrutura hospitalar. Sem o recorte microrregional (`fato_saude_microrregional`), cidades-polo aparentam ter excesso de internações e reclamações por habitante residente. |
| **Taxa de Ocupação Real (`SIH / CNES`)** | Relação entre os dias efetivamente ocupados por pacientes internados e a capacidade teórica máxima de leitos no mês (`leitos * 30`). Acima de **85%**, indica saturação operacional e risco de fila em pronto-socorro. |
| **Correlação de Spearman ($r_s$)** | Medida estatística não-paramétrica baseada em postos (*ranks*), utilizada na análise exploratória por ser resistente a valores extremos (*outliers*) presentes em metrópoles como São Paulo e Rio de Janeiro. |
| **LightGBM + Valores SHAP** | Algoritmo de *Gradient Boosting* combinado à teoria dos jogos (**SHapley Additive exPlanations**), empregado no Notebook `05` para decompor quanto cada variável estrutural (ex.: cobertura de planos, ocupação de leitos, horas médicas) contribui para aumentar ou reduzir a taxa de reclamações em cada município. |