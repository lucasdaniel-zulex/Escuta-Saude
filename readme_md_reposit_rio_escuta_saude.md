# 🏥 Escuta-Saúde: Plataforma Analítica e Agente IA de Saúde Pública (SUS) vs. Suplementar (ANS)

## 📌 Visão Geral

O **Escuta-Saúde** é uma plataforma *end-to-end* de Engenharia de Dados, Ciência de Dados e Inteligência Artificial desenvolvida para mapear assimetrias de infraestrutura hospitalar, produção assistencial real e falhas percebidas pelos usuários entre o **Sistema Único de Saúde (SUS)** e a **Saúde Suplementar (planos privados regulados pela ANS)** nos **5.571 municípios** e **559 microrregiões** do Brasil.

O projeto combina:
1. **Pipeline ETL em Arquitetura Medalhão** (`Bronze → Silver → Gold`) processando milhões de registros públicos oficiais com `DuckDB` e `Apache Parquet`.
2. **Camada de Entrega (*Serving Layer*) em PostgreSQL 16 + `pgvector`**, orquestrada via Docker Compose, com **Views Semânticas** e governança de acesso (`readonly_agent`).
3. **API REST em FastAPI** com hierarquia regional completa (**Estado `UF` → Microrregião → Município**), neutralização de viés de denominador pequeno e proteção contra injeção SQL.
4. **Interface Web Responsiva** (`Tailwind CSS`, `Chart.js`, `Marked.js`) com busca instantânea, comparativos SUS × ANS e gráficos de perfil clínico (`CID-10`).
5. **Agente Analítico de IA (Google Gemini)** operando com arquitetura híbrida (*Function Calling* determinístico + *Text-to-SQL* auditável e *read-only*), capaz de traduzir indicadores técnicos em linguagem acessível com benchmarks automáticos (UF e Brasil).

---

## 🏗️ Arquitetura Completa

```text
┌───────────────────────────────────────────────────────────────────────────────────┐
│                         1. FONTES PÚBLICAS OFICIAIS (2026)                        │
│  • CGU / Fala.BR (815.9k manifestações)   • DataSUS CNES (643.5k estabelecimentos)│
│  • ANS NIP (350.0k reclamações privadas)  • DataSUS SIH/SUS (4.95M AIHs / 4 trim.)│
│  • ANS Beneficiários (53.1M segurados)    • IBGE (5.571 municípios / 559 micro.)  │
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                    2. PIPELINE MEDALHÃO (Python + DuckDB/Parquet)                 │
│  Bronze (Raw FTP/HTTPS) → Silver (Saneamento, .DBC, CID-10) → Gold (Star Schema)  │
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼  scripts/load_gold_to_db.py (COPY)
┌───────────────────────────────────────────────────────────────────────────────────┐
│               3. SERVING LAYER (Docker: PostgreSQL 16 + pgvector)                 │
│  • 7 tabelas Gold indexadas (~747k registros)                                     │
│  • Views Semânticas (vw_painel_municipal, vw_painel_microrregional, etc.)         │
│  • Role `readonly_agent` (default_transaction_read_only=on, statement_timeout)    │
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                         4. BACKEND API (Python + FastAPI)                         │
│  • Endpoints hierárquicos: /api/uf/{uf}, /api/microrregiao/{id}, /api/municipio/  │
│  • Busca sem acento (unaccent + pg_trgm) e rankings protegidos por allowlist      │
│  • Agente IA Híbrido (/api/agent/perguntar): Gemini 3.5 Flash-Lite + Auditoria SQL│
└─────────────────────────────────────────┬─────────────────────────────────────────┘
                                          ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                 5. FRONTEND WEB (HTML5 + Tailwind + Chart.js)                     │
│  • Navegação Estado → Microrregião → Município com carregamento automático        │
│  • KPIs SUS vs. Privado, gráficos CID-10/causas e chat com Markdown + auditoria   │
└───────────────────────────────────────────────────────────────────────────────────┘
```

---

## 📊 Principais Descobertas Analíticas

1. **Assimetria na Natureza das Falhas (SUS vs. Privado):**
   * **Setor Público (`Fala.BR`):** Queixas concentradas na **execução assistencial e operacional direta** (`Assistência Hospitalar e Ambulatorial` e `Vigilância Sanitária`), fortemente explicadas pelo **atraso de resposta da ouvidoria (`SLA`)** no modelo SHAP (`0,599`), déficit de leitos SUS (`0,285`) e escassez de horas médicas (`0,240`).
   * **Setor Privado (`ANS NIP`):** Demandas ligadas a **barreiras contratuais e regulatórias de acesso** (`Cobertura`, `Rol de Procedimentos`, `Rede Conveniada` e `Prazos Máximos`), explicadas pela relação entre **oferta de leitos privados por beneficiário (`SHAP = 10,296`)** e **taxa de cobertura local de planos (`9,343`)**.

2. **Efeito Cidade-Polo e Centralização da Alta Complexidade:**
   * **37,3%** de todas as internações hospitalares do SUS no Brasil ocorrem **fora do município de residência** do paciente, chegando a **51,4% em Oncologia** e **49,2% em Ortopedia**.
   * Como a maior parte dos municípios brasileiros não possui hospital próprio de internação, a plataforma adota a visão **Estado → Microrregião → Município** para evitar interpretações distorcidas.

3. **Ajuste pelo Público-Alvo Real (`161,0M` SUS-Dependentes vs. `53,1M` Segurados):**
   * A população divide-se em **75,2% exclusivamente dependente do SUS** e **24,8% coberta por planos médico-hospitalares**.
   * Taxas per capita de reclamações e leitos privados aplicam travas de base mínima (`< 5k` ou `< 15k` beneficiários) para evitar distorções estatísticas em municípios pequenos.

---

## 🗄️ Camada de Dados (`PostgreSQL 16` + Views Semânticas)

### Tabelas Gold Carregadas (~747 mil registros)

| Tabela | Tipo | Registros | Descrição |
| :--- | :--- | ---: | :--- |
| **`dim_municipio`** | Dimensão | `5.571` | Cadastro municipal IBGE com hierarquia completa (Microrregião, UF e Macrorregião). |
| **`dim_estabelecimento`** | Dimensão | `643.594` | Unidades do CNES enriquecidas com leitos (SUS/Privado), equipamentos ociosos, horas médicas e internações SIH/SUS (`2026`). |
| **`fato_saude_municipal`** | Fato | `5.571` | Consolidação municipal de oferta, cobertura suplementar, ocupação real de leitos, queixas mensais e `indice_criticidade_sus`. |
| **`fato_saude_microrregional`** | Fato | `559` | Agregação regional que neutraliza o deslocamento intermunicipal de pacientes para cidades-polo. |
| **`fato_perfil_clinico_municipal`** | Fato | `45.132` | Internações mensais, diárias de UTI, mortalidade hospitalar e evasão por município e **Capítulo CID-10**. |
| **`fato_causas_reclamacao`** | Fato | `23.901` | Taxonomia saneada das causas de reclamação do Setor Público (`Fala.BR`) vs. Setor Privado (`ANS NIP`). |
| **`fato_serie_historica_sus`** | Fato | `23.440` | Série histórica longitudinal do SUS (`2020-01` a `2026-09`) por UF, tipo de manifestação e cumprimento de SLA. |

### Views Semânticas e Governança

* **`vw_painel_municipal`:** Indicadores completos por município prontos para API e IA.
* **`vw_painel_microrregional`:** Indicadores agregados com ajuste automático de denominador privado (`recl_priv_mensal_100k_ajustada` apenas quando `beneficiarios_planos >= 15000`).
* **`vw_causas_por_regiao`:** Motivos de reclamação enriquecidos com UF, município e microrregião.
* **`vw_perfil_clinico_regional`:** Perfil de internações e UTI por capítulo `CID-10`.
* **Segurança da IA (`readonly_agent`):** O backend FastAPI e o agente LLM conectam-se exclusivamente com privilégio `SELECT`, transações `default_transaction_read_only=on`, `statement_timeout=10000` (10s) e bloqueio léxico de comandos DDL/DML no fallback SQL.

---

## 🤖 Agente Analítico de IA (Arquitetura Híbrida)

O agente (`backend/app/agent.py`) combina confiabilidade e flexibilidade:
* **Ferramentas Estruturadas (*Function Calling*):**
  * `consultar_municipio(nome_municipio, uf)`: retorna indicadores municipais, **benchmarks automáticos (média UF e Brasil)**, causas de reclamação e top capítulos CID-10.
  * `consultar_microrregiao(nome_microrregiao, uf)`: consolida a microrregião e seus principais municípios.
  * `ranking_regional(nivel, criterio, uf, pop_minima, limite)`: ranqueamento seguro de criticidade, ocupação, déficit de leitos e queixas.
* **Fallback *Text-to-SQL* Auditado:** Para cruzamentos inéditos, o modelo gera consultas `SELECT`/`WITH` validadas contra uma lista de comandos proibidos e executadas sob a role `readonly_agent`.
* **Transparência:** Toda resposta exibida no chat inclui um painel recolhível de **Auditoria** mostrando exatamente quais ferramentas ou queries SQL foram executadas.
* **Explicabilidade:** O *prompt* instrui o agente a traduzir indicadores técnicos em linguagem acessível, comparando sempre com as referências estaduais/nacionais e explicando o impacto prático para cidadãos e gestores.

---

## 📂 Estrutura do Repositório

```text
Escuta-Saude/
├── notebooks/                        # Pipeline ETL Medalhão (00 a 05)
│   ├── 00_bronze_silver_falabr.ipynb
│   ├── 02_bronze_ingestao_cnes_ibge.ipynb
│   ├── 03_silver_integracao_cnes.ipynb
│   ├── 04_bronze_silver_ans_consumidor.ipynb
│   ├── 04b_silver_sih_producao_sus.ipynb
│   ├── 04c_silver_ans_cobertura_beneficiarios.ipynb
│   └── 05_gold_modelagem_analitica.ipynb
├── sql/
│   └── 01_semantic_views.sql         # Extensões (unaccent, pg_trgm), Views e role readonly_agent
├── scripts/
│   └── load_gold_to_db.py            # Carga rápida (PostgreSQL COPY) dos Parquets Gold + índices
├── backend/
│   ├── requirements.txt              # Dependências da API e do Agente Gemini
│   └── app/
│       ├── __init__.py
│       ├── database.py               # Pool SQLAlchemy read-only + sanitização JSON
│       ├── agent.py                  # Agente híbrido Gemini (Tools + SQL blindado)
│       └── main.py                   # Rotas REST regionais, rate limit e servidor do frontend
├── frontend/
│   └── index.html                    # SPA (Tailwind CSS, Chart.js, Marked.js, DOMPurify)
├── src/
│   └── utils.py                      # Funções auxiliares de limpeza e chaves IBGE
├── docs/
│   └── dicionario_dados_escuta_saude.md
├── docker-compose.yml                # Serviço PostgreSQL 16 + pgvector
├── .env.example                      # Modelo de variáveis de ambiente
├── requirements.txt                  # Dependências do pipeline ETL
└── README.md
```

---

## 🚀 Como Executar Localmente (Docker + WSL/Linux)

### 1. Pré-requisitos
* **Docker Desktop** (com integração WSL 2 ativa no Windows)
* **Python 3.11+**
* Chave gratuita da API do Google AI Studio (`GEMINI_API_KEY`) para o agente de IA

### 2. Clone o repositório e prepare os dados Gold
```bash
git clone https://github.com/lucasdaniel-zulex/Escuta-Saude.git
cd Escuta-Saude

# Coloque os 7 arquivos .parquet da camada Gold em data/gold/
mkdir -p data/gold
```

### 3. Suba o PostgreSQL com `pgvector` e carregue a camada Gold
```bash
# Inicia o banco de dados
docker compose up -d postgres

# Cria ambiente virtual e instala dependências de carga + backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt pandas pyarrow

# Migra os Parquets Gold via COPY, cria índices e aplica Views Semânticas + readonly_agent
python scripts/load_gold_to_db.py
```

### 4. Configure as variáveis de ambiente (`.env`)
Copie o `.env.example` para `.env` na raiz do projeto e preencha sua chave:
```bash
cp .env.example .env
```
Conteúdo esperado:
```env
DATABASE_URL=postgresql+psycopg2://readonly_agent:agent_readonly_2026@localhost:5432/escuta_saude
GEMINI_API_KEY=sua_chave_do_google_ai_studio_aqui
GEMINI_MODEL=gemini-3.5-flash-lite
CORS_ORIGINS=*
```

### 5. Inicie a aplicação (API + Dashboard Web)
```bash
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```
Acesse no navegador:
* **Dashboard & Agente IA:** `http://localhost:8000`
* **Documentação Interativa (Swagger):** `http://localhost:8000/docs`
* **Healthcheck do Banco (`readonly_agent`):** `http://localhost:8000/api/health`

---

## 🛠️ Stack Tecnológica

* **Engenharia de Dados & ETL:** `Python 3.11+`, `Pandas`, `NumPy`, `DuckDB`, `Apache Parquet`, `readdbc`, `simpledbf`
* **Banco de Entrega (*Serving Layer*):** `PostgreSQL 16`, `pgvector`, `pg_trgm`, `unaccent`, `Docker Compose`
* **Backend & IA:** `FastAPI`, `Uvicorn`, `SQLAlchemy`, `Google Gemini (google-genai)`
* **Frontend:** `HTML5`, `Tailwind CSS`, `Chart.js`, `Marked.js`, `DOMPurify`
* **Modelagem Analítica:** `LightGBM`, `SHAP`, `RapidFuzz`

---

## 📄 Licença e Fontes de Dados

Todos os microdados utilizados neste projeto são **públicos, abertos e anonimizados**, em conformidade com a Lei Geral de Proteção de Dados (LGPD), obtidos diretamente dos portais oficiais da **Controladoria-Geral da União (CGU / Fala.BR)**, **Departamento de Informática do SUS (DataSUS — CNES e SIH/SUS)**, **Agência Nacional de Saúde Suplementar (ANS)** e **Instituto Brasileiro de Geografia e Estatística (IBGE)**.