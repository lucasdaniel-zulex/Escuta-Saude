# Escuta-Saúde — Inteligência Analítica e NLP na Saúde Pública (SUS)

Pipeline de Engenharia de Dados, Análise Estatística e Processamento de Linguagem Natural (NLP) estruturado em **Arquitetura Medalhão** para cruzar demandas de ouvidoria pública, capacidade instalada hospitalar, indicadores demográficos e relatos espontâneos de pacientes no Sistema Único de Saúde (SUS).

---

## 1. Resumo Executivo

As ouvidorias públicas e os cadastros administrativos do SUS operam em silos desconectados, dificultando distinguir se o alto volume de queixas em um município decorre apenas do tamanho populacional, de gargalos físicos (falta de leitos, equipamentos parados ou déficit de profissionais) ou da esfera de gestão hospitalar.

Na etapa atual do projeto, consolidamos **754.070 manifestações de saúde** (filtradas de uma base histórica de **8,08 milhões** de registros federais) com **643.594 estabelecimentos do CNES** (competência `202610`) e dados demográficos dos **5.571 municípios brasileiros (IBGE)**:

- **Efeito População vs. Gargalo Real ($R^2 = 0,67$):** Enquanto o ranking absoluto é liderado pelas maiores metrópoles (Rio de Janeiro com `15.140` reclamações e São Paulo com `13.791`), a modelagem log-log demonstra que **33% da variação** nas queixas não é explicada pelo porte populacional.
- **Concentração na Rede Federal / EBSERH:** Normalizando por 100 mil habitantes (municípios $\ge 100\text{k}$ hab.), cidades com grandes Hospitais Universitários Federais registram entre **18x e 21x mais manifestações que o esperado** pela tendência demográfica — com destaque para **Niterói (`703,15/100k`)**, **Rio Grande (`687,66/100k`)**, **São Luís (`686,92/100k`)**, **Florianópolis (`660,13/100k`)** e **Natal (`631,51/100k`)**.
- **Assimetria de Infraestrutura SUS:** O cruzamento com o CNES identifica municípios com alta intensidade de queixas combinada a baixa cobertura hospitalar (abaixo do parâmetro de `2,5–3,0` leitos SUS/1.000 hab.), como **São Carlos (`1,08` leitos/1k hab.)**, **Petrolina (`1,68` leitos/1k hab.)** e **Campo Grande (`1,93` leitos/1k hab.)**.

---

## 2. Fontes de Dados e Arquitetura do Pipeline

O repositório utiliza uma abordagem híbrida: **código, módulos e notebooks versionados no GitHub**, enquanto as camadas de dados (`bronze`, `silver`, `gold`) residem no **Google Drive** em formato **Parquet (Snappy)**, conectadas ao ambiente de execução via *symlink*.

| Camada | Fonte Oficial | Origem / Endpoint | Artefatos Gerados | Volume Consolidado |
| :--- | :--- | :--- | :--- | :--- |
| **Bronze $\rightarrow$ Silver** | **Fala.BR / CGU** | CSVs históricos (`Manifestacoes_Ouvidoria_*.csv`) | `fala_br_saude_silver.parquet` | `754.070` manifestações (de `8.084.644` brutas) |
| **Bronze $\rightarrow$ Silver** | **CNES / DataSUS** (`202610`) | `ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202610.ZIP` | `silver_cnes_unidades_consolidado.parquet` + 6 tabelas auxiliares | `643.594` unidades (`169.370` com vínculo SUS ativo) |
| **Silver** | **IBGE (Localidades & SIDRA)** | APIs REST `localidades/municipios` e `apisidra` (Tab. `6579`/`4714`) | `dim_municipio_ibge.parquet` | `5.571` municípios (`cod_ibge_6`, `cod_ibge_7` e população) |
| **Silver Integrada** | **Fala.BR $\times$ IBGE $\times$ CNES** | Cruzamento relacional por `cod_ibge_6` e `cod_ibge_7` | `silver_saude_municipal_integrada.parquet` | Base municipal unificada (SLA, infraestrutura SUS e taxas per capita) |

---

## 3. Estrutura do Repositório

```text
Escuta-Saude/
├── .gitignore
├── README.md
├── requirements.txt
├── src/
│   ├── __init__.py
│   ├── config.py              # Caminhos relativos, competência CNES e regex de domínio Saúde/SUS
│   ├── utils.py               # Normalização textual, detecção de encoding e cálculo geodésico (Haversine)
│   └── extracao.py            # Utilitários legados de extração
└── notebooks/
    ├── 00_bronze_silver_falabr.ipynb      # Ingestão em chunks, filtro Saúde/SUS e cálculo de SLA legal
    ├── 02_bronze_ingestao_cnes_ibge.ipynb # Coleta API IBGE + extração seletiva do ZIP do CNES
    └── 03_silver_integracao_cnes.ipynb    # Consolidação SUS, reparo geográfico, join IBGE e análise per capita