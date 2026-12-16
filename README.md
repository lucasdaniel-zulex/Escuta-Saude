# 🏥 Escuta-Saúde: Inteligência Territorial e Comparativa da Saúde Pública (SUS) vs. Suplementar (ANS) no Brasil

![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)
![DuckDB](https://img.shields.io/badge/DuckDB-OLAP%20Warehouse-yellow.svg)
![Architecture](https://img.shields.io/badge/Architecture-Medallion%20(Bronze%20%7C%20Silver%20%7C%20Gold)-success.svg)
![Explainable AI](https://img.shields.io/badge/XAI-LightGBM%20%2B%20SHAP-orange.svg)

## 📌 Visão Geral

O **Escuta-Saúde** é um pipeline de Engenharia de Dados e Ciência de Dados desenvolvido como Trabalho de Conclusão de Curso (TCC) para mapear assimetrias de infraestrutura hospitalar, produção assistencial real e falhas percebidas pelos usuários entre o **Sistema Único de Saúde (SUS)** e a **Saúde Suplementar (planos privados regulados pela ANS)** nos **5.571 municípios brasileiros**.

A plataforma integra bases censitárias de oferta física, microdados de internações hospitalares, cobertura populacional e registros oficiais de ouvidoria/regulação em um **Data Warehouse analítico (`DuckDB`)**, permitindo identificar gargalos regionais e orientar decisões tanto de **gestores públicos** (habilitação de leitos, alocação de especialistas e eficiência de ouvidoria) quanto de **investidores e redes privadas** (mapeamento de lacunas de rede credenciada e demanda reprimida).

---

## 🏗️ Arquitetura de Dados (Medallion Architecture)

O pipeline foi estruturado em três camadas progressivas de refinamento, garantindo reprodutibilidade, saneamento lexical e alinhamento temporal entre variáveis de estoque e variáveis de fluxo:

```text
┌───────────────────────────────────────────────────────────────────────────────────┐
│                                 FONTES OFICIAIS (2026)                            │
│  • CGU / Fala.BR (815.9k manifestações)   • DataSUS CNES (643.5k estabelecimentos)  │
│  • ANS NIP (350.0k reclamações privadas)  • DataSUS SIH/SUS (4.95M AIHs / 4 trim.) │
│  • ANS Beneficiários (53.1M segurados)    • IBGE (5.571 municípios / 559 micro.)  │
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                              CAMADA BRONZE (Raw Data)                             │
│      Ingestão automatizada via FTP/HTTPS (CSVs, ZIPs e arquivos .DBC DataSUS)     │
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                       CAMADA SILVER (Integrated & Cleansed)                       │
│  • Descompressão .DBC e mapeamento CID-10 (21 capítulos clínicos)                 │
│  • Pareamento geográfico municipal (cod_ibge_6) e regional (559 microrregiões)    │
│  • Separação de público-alvo: SUS-Dependente (75,2%) vs. Beneficiários ANS (24,8%)│
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                         CAMADA GOLD (escuta_saude.duckdb)                         │
│  • Star Schema (2 Dimensões + 5 Tabelas Fato) com alinhamento mensal (2026)       │
│  • Índice Composto de Criticidade SUS & Modelagem Causal Explicável (SHAP)        │
└───────────────────────────────────────────────────────────────────────────────────┘
```

---

## 📊 Principais Descobertas e Achados Analíticos

1. **Assimetria na Natureza das Falhas (SUS vs. Privado):**
   * **Setor Público (`Fala.BR`):** As queixas concentram-se na **execução assistencial e operacional direta** (`Assistência Hospitalar e Ambulatorial` e `Vigilância Sanitária`), sendo fortemente impulsionadas por falhas de governança administrativa — o **atraso de resposta da ouvidoria (`SLA`)** é o principal preditor isolado no modelo SHAP (`0,599`), seguido pelo déficit de leitos SUS (`0,285`) e pela escassez de horas médicas (`0,240`).
   * **Setor Privado (`ANS NIP`):** As demandas refletem **barreiras contratuais e regulatórias de acesso** (`Regras para Acesso`, `Rol de Procedimentos`, `Rede Conveniada` e `Prazos Máximos`), diretamente explicadas pela relação entre **oferta de leitos privados por beneficiário (`SHAP = 10,296`)** e **taxa de cobertura local de planos (`9,343`)**.

2. **Efeito Cidade-Polo e Centralização de Alta Complexidade:**
   * **37,3%** de todas as internações hospitalares do SUS no Brasil ocorrem **fora do município de residência** do paciente, chegando a **51,4% em Oncologia** e **49,2% em Ortopedia**.
   * Hospitais regionais de referência absorvem até **87,9%** de pacientes externos, evidenciando a necessidade da visão **microrregional (`559` microrregiões)** para evitar distorções nas taxas per capita.

3. **Ajuste pelo Público-Alvo Real (`161,0M` SUS-Dependentes vs. `53,1M` Segurados):**
   * A população brasileira divide-se em **75,2% exclusivamente dependente do SUS** e **24,8% coberta por planos médico-hospitalares**.
   * Ajustar a oferta hospitalar pelo denominador real de cada sistema revela déficits ocultos em cidades com alta penetração de planos (ex.: municípios do interior paulista com cobertura $>50\%$ e baixa densidade de leitos privados por beneficiário).

---

## 🗄️ Estrutura do Data Warehouse (`escuta_saude.duckdb`)

A camada Gold materializa um **Star Schema** em `DuckDB` (acompanhado de arquivos `.parquet` otimizados):

| Tabela | Tipo | Registros | Granularidade e Descrição |
| :--- | :--- | :---: | :--- |
| **`dim_municipio`** | Dimensão | `5.571` | Cadastro municipal IBGE com hierarquia completa (Microrregião, Região Imediata, UF e Macrorregião). |
| **`dim_estabelecimento`** | Dimensão | `643.594` | Unidades do CNES enriquecidas com leitos (SUS/Privado), equipamentos ociosos, horas médicas e produção média mensal do SIH/SUS (`2026`). |
| **`fato_saude_municipal`** | Fato | `5.571` | Consolidação municipal de oferta, taxa de cobertura suplementar, ocupação real de leitos, queixas mensais (`2026`) e `indice_criticidade_sus`. |
| **`fato_saude_microrregional`** | Fato | `559` | Agregação regional que neutraliza o deslocamento intermunicipal de pacientes para cidades-polo. |
| **`fato_perfil_clinico_municipal`** | Fato | `45.132` | Internações mensais, diárias de UTI, mortalidade hospitalar e taxa de evasão por município e **Capítulo CID-10**. |
| **`fato_causas_reclamacao`** | Fato | `23.901` | Taxonomia saneada das causas de reclamação do Setor Público (`Fala.BR`) vs. Setor Privado (`ANS NIP`) em 2026. |
| **`fato_serie_historica_sus`** | Fato | `23.440` | Série histórica longitudinal do SUS (`2020-01` a `2026-09`) por UF, tipo de manifestação e cumprimento de SLA. |

---

## 📂 Estrutura do Repositório

```text
Escuta-Saude/
├── notebooks/
│   ├── 00_bronze_silver_falabr.ipynb               # Ingestão e saneamento das ouvidorias públicas (Fala.BR)
│   ├── 02_bronze_ingestao_cnes_ibge.ipynb          # Coleta bruta de estabelecimentos (CNES) e população (IBGE)
│   ├── 03_silver_integracao_cnes.ipynb             # Consolidação de leitos, equipamentos e horas por CBO
│   ├── 04_bronze_silver_ans_consumidor.ipynb       # Ingestão das demandas de saúde suplementar (ANS NIP)
│   ├── 04b_silver_sih_producao_sus.ipynb           # Descompressão .DBC (4 trimestres 2026) e perfil CID-10
│   ├── 04c_silver_ans_cobertura_beneficiarios.ipynb# Cobertura municipal de planos médico-hospitalares (ANS)
│   └── 05_gold_modelagem_analitica.ipynb           # Star Schema DuckDB, alinhamento temporal e análise SHAP
├── src/
│   └── utils.py                                    # Funções de normalização lexical, chaves IBGE e limpeza
├── docs/
│   └── dicionario_dados_escuta_saude.md            # Documentação detalhada de regras de negócio e colunas
├── requirements.txt                                # Dependências Python do projeto
└── README.md
```

---

## 🚀 Como Executar o Pipeline

1. **Clone o repositório e instale as dependências:**
   ```bash
   git clone https://github.com/lucasdaniel-zulex/Escuta-Saude.git
   cd Escuta-Saude
   pip install -r requirements.txt
   ```

2. **Execução dos Notebooks (Google Colab ou Ambiente Local):**
   * Execute os notebooks na ordem sequencial (`00` $\rightarrow$ `02` $\rightarrow$ `03` $\rightarrow$ `04` $\rightarrow$ `04b` $\rightarrow$ `04c` $\rightarrow$ `05`).
   * Os scripts são **idempotentes**: verificam a existência prévia dos arquivos brutos e intermediários antes de realizar downloads nos servidores públicos (`DataSUS`, `ANS`, `CGU` e `IBGE`).

3. **Consultando o Data Warehouse Gold via Python (`DuckDB`):**
   ```python
   import duckdb

   con = duckdb.connect("data/gold/escuta_saude.duckdb")
   df_top_micro = con.execute("""
       SELECT
           uf_clean,
           microrregiao_nome,
           taxa_cobertura_planos_micro_pct,
           leitos_sus_1k_sus_dep_micro,
           leitos_priv_1k_benef_micro,
           recl_pub_mensal_100k_micro,
           recl_priv_mensal_100k_micro
       FROM fato_saude_microrregional
       WHERE populacao_total >= 250000
       ORDER BY (recl_pub_mensal_100k_micro + recl_priv_mensal_100k_micro) DESC
       LIMIT 10
   """).df()
   print(df_top_micro)
   ```

---

## 🛠️ Stack Tecnológica

* **Linguagem & Manipulação:** `Python 3.11+`, `Pandas`, `NumPy`
* **Leitura de Dados Governamentais:** `readdbc`, `simpledbf`, `requests`, `ftplib`
* **Armazenamento & Data Warehouse:** `Apache Parquet`, `DuckDB`
* **Modelagem & Interpretabilidade:** `LightGBM`, `SHAP`, `RapidFuzz`

---

## 📄 Licença e Fontes de Dados

Todos os microdados utilizados neste projeto são **públicos, abertos e anonimizados** em conformidade com a Lei Geral de Proteção de Dados (LGPD), obtidos diretamente dos portais oficiais da **Controladoria-Geral da União (CGU / Fala.BR)**, **Departamento de Informática do SUS (DataSUS — CNES e SIH/SUS)**, **Agência Nacional de Saúde Suplementar (ANS)** e **Instituto Brasileiro de Geografia e Estatística (IBGE)**.
