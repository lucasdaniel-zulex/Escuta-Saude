import csv
import io
import os
import pandas as pd
from sqlalchemy import create_engine, text

DB_URL = "postgresql+psycopg2://admin_escuta:escuta_dev_password_2026@localhost:5432/escuta_saude"
GOLD_DIR = os.path.join("data", "gold")
SQL_VIEWS_PATH = os.path.join("sql", "01_semantic_views.sql")

TABELAS = [
    "dim_municipio",
    "dim_estabelecimento",
    "fato_saude_municipal",
    "fato_saude_microrregional",
    "fato_perfil_clinico_municipal",
    "fato_causas_reclamacao",
    "fato_serie_historica_sus",
]


def psql_insert_copy(table, conn, keys, data_iter):
    """Carga em lote via PostgreSQL COPY FROM STDIN (alta velocidade e baixo uso de RAM)."""
    dbapi_conn = conn.connection
    with dbapi_conn.cursor() as cur:
        s_buf = io.StringIO()
        writer = csv.writer(s_buf)
        writer.writerows(data_iter)
        s_buf.seek(0)

        columns = ", ".join(f'"{k}"' for k in keys)
        table_name = f'"{table.schema}"."{table.name}"' if table.schema else f'"{table.name}"'
        sql = f"COPY {table_name} ({columns}) FROM STDIN WITH CSV"
        cur.copy_expert(sql=sql, file=s_buf)


def main():
    engine = create_engine(DB_URL)

    # Remove views dependentes antes de substituir as tabelas base
    with engine.begin() as conn:
        conn.execute(
            text(
                "DROP VIEW IF EXISTS vw_painel_municipal, vw_painel_microrregional, "
                "vw_causas_por_regiao, vw_perfil_clinico_regional CASCADE;"
            )
        )

    for tabela in TABELAS:
        caminho_parquet = os.path.join(GOLD_DIR, f"{tabela}.parquet")
        if not os.path.exists(caminho_parquet):
            raise FileNotFoundError(f"Arquivo não encontrado: {caminho_parquet}")

        df = pd.read_parquet(caminho_parquet)
        df.columns = [c.lower() for c in df.columns]

        print(f"Carregando {tabela:<32} ({len(df):>8,} linhas)...")
        df.to_sql(
            tabela,
            engine,
            if_exists="replace",
            index=False,
            method=psql_insert_copy,
        )

    print("\nCriando índices e aplicando Views Semânticas + permissões readonly_agent...")
    with engine.begin() as conn:
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_mun_cod ON dim_municipio (cod_ibge_6);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_mun_uf ON dim_municipio (uf_clean);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_estab_mun ON dim_estabelecimento (cod_ibge_6);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_estab_cnes ON dim_estabelecimento (co_cnes);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_fato_mun_cod ON fato_saude_municipal (cod_ibge_6);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_causas_mun ON fato_causas_reclamacao (cod_ibge_6);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cid_mun ON fato_perfil_clinico_municipal (cod_ibge_6);"))

        with open(SQL_VIEWS_PATH, "r", encoding="utf-8") as f_sql:
            conn.execute(text(f_sql.read()))

    print("Carga concluída com sucesso! Camada semântica pronta para FastAPI e Agente IA.")


if __name__ == "__main__":
    main()