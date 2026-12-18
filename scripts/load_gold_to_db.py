import csv
import io
import os
import pandas as pd
from dotenv import load_dotenv
from psycopg2 import sql as psql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

load_dotenv()

GOLD_DIR = os.path.join("data", "gold")
SQL_VIEWS_PATH = os.path.join("sql", "01_semantic_views.sql")
STAGING_SCHEMA = "mart_staging"
TARGET_SCHEMA = "mart"
SEMANTIC_SCHEMA = "semantic"

TABELAS = [
    "dim_municipio",
    "dim_estabelecimento",
    "fato_saude_municipal",
    "fato_saude_microrregional",
    "fato_perfil_clinico_municipal",
    "fato_causas_reclamacao",
    "fato_serie_historica_sus",
]


def _get_env_required(key: str) -> str:
    val = os.getenv(key, "").strip()
    if not val:
        raise RuntimeError(f"Variável obrigatória ausente no .env: {key}")
    return val


def _build_admin_url() -> URL:
    return URL.create(
        drivername="postgresql+psycopg2",
        username=_get_env_required("POSTGRES_USER"),
        password=_get_env_required("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_HOST", "localhost").strip(),
        port=int(os.getenv("POSTGRES_PORT", "5432").strip()),
        database=_get_env_required("POSTGRES_DB"),
    )


def psql_insert_copy(table, conn, keys, data_iter):
    """Carga em lote via PostgreSQL COPY FROM STDIN."""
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


def run_quality_gate(conn) -> None:
    """Data Quality Gate: aborta a troca atomica se algum contrato falhar."""
    print("\nExecutando Data Quality Gate em mart_staging...")
    erros: list[str] = []

    for tabela in TABELAS:
        total = conn.execute(
            text(f'SELECT COUNT(*) FROM "{STAGING_SCHEMA}"."{tabela}"')
        ).scalar_one()
        if total == 0:
            erros.append(f"{tabela} está vazia (0 linhas).")

    checks_pk = [
        ("dim_municipio", "cod_ibge_6"),
        ("fato_saude_municipal", "cod_ibge_6"),
        ("fato_saude_microrregional", "cod_microrregiao"),
    ]
    for tabela, col in checks_pk:
        nulos = conn.execute(
            text(f'SELECT COUNT(*) FROM "{STAGING_SCHEMA}"."{tabela}" WHERE "{col}" IS NULL')
        ).scalar_one()
        dups = conn.execute(
            text(
                f"""
                SELECT COUNT(*) FROM (
                    SELECT "{col}" FROM "{STAGING_SCHEMA}"."{tabela}"
                    GROUP BY "{col}" HAVING COUNT(*) > 1
                ) t
                """
            )
        ).scalar_one()
        if nulos > 0:
            erros.append(f"{tabela}.{col} possui {nulos} valor(es) NULL.")
        if dups > 0:
            erros.append(f"{tabela}.{col} possui {dups} chave(s) duplicada(s).")

    mun_dim = conn.execute(text(f'SELECT COUNT(*) FROM "{STAGING_SCHEMA}".dim_municipio')).scalar_one()
    mun_fato = conn.execute(text(f'SELECT COUNT(*) FROM "{STAGING_SCHEMA}".fato_saude_municipal')).scalar_one()
    if mun_dim != mun_fato:
        erros.append(
            f"Desalinhamento de granularidade: dim_municipio={mun_dim} vs fato_saude_municipal={mun_fato}."
        )

    cnes_nulos = conn.execute(
        text(f'SELECT COUNT(*) FROM "{STAGING_SCHEMA}".dim_estabelecimento WHERE co_cnes IS NULL')
    ).scalar_one()
    if cnes_nulos > 0:
        erros.append(f"dim_estabelecimento.co_cnes possui {cnes_nulos} valor(es) NULL.")

    if erros:
        raise ValueError("Data Quality Gate FALHOU (swap abortado):\n- " + "\n- ".join(erros))
    print("Quality Gate aprovado com sucesso!")


def aplicar_rbac(cur, db_name: str, ro_user: str, ro_pass: str) -> None:
    """Restringe readonly_agent EXCLUSIVAMENTE ao schema semantic."""
    cur.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (ro_user,))
    if cur.fetchone() is None:
        cur.execute(
            psql.SQL("CREATE ROLE {} LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                psql.Identifier(ro_user)
            ),
            (ro_pass,),
        )
    else:
        cur.execute(
            psql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD %s").format(
                psql.Identifier(ro_user)
            ),
            (ro_pass,),
        )

    cur.execute(
        psql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            psql.Identifier(db_name),
            psql.Identifier(ro_user),
        )
    )
    # Bloqueio explicito nos schemas internos e tabelas legadas de public
    for schema_bloqueado in (TARGET_SCHEMA, STAGING_SCHEMA):
        cur.execute(
            psql.SQL("REVOKE ALL ON SCHEMA {} FROM {}").format(
                psql.Identifier(schema_bloqueado),
                psql.Identifier(ro_user),
            )
        )
    cur.execute(
        psql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(
            psql.Identifier(ro_user)
        )
    )
    cur.execute(
        psql.SQL("REVOKE CREATE ON SCHEMA public, {}, {} FROM {}").format(
            psql.Identifier(TARGET_SCHEMA),
            psql.Identifier(SEMANTIC_SCHEMA),
            psql.Identifier(ro_user),
        )
    )
    # Acesso permitido apenas para leitura nas views do schema semantic
    cur.execute(
        psql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
            psql.Identifier(SEMANTIC_SCHEMA),
            psql.Identifier(ro_user),
        )
    )
    cur.execute(
        psql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
            psql.Identifier(SEMANTIC_SCHEMA),
            psql.Identifier(ro_user),
        )
    )
    cur.execute(
        psql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT ON TABLES TO {}").format(
            psql.Identifier(SEMANTIC_SCHEMA),
            psql.Identifier(ro_user),
        )
    )
    cur.execute(
        psql.SQL("ALTER ROLE {} SET search_path TO {}, public").format(
            psql.Identifier(ro_user),
            psql.Identifier(SEMANTIC_SCHEMA),
        )
    )


def main():
    db_name = _get_env_required("POSTGRES_DB")
    ro_user = _get_env_required("READONLY_DB_USER")
    ro_pass = _get_env_required("READONLY_DB_PASSWORD")

    # Falha rapido se algum parquet estiver faltando antes de tocar no banco
    caminhos = {t: os.path.join(GOLD_DIR, f"{t}.parquet") for t in TABELAS}
    for tabela, caminho in caminhos.items():
        if not os.path.exists(caminho):
            raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    engine = create_engine(_build_admin_url())

    # 1. Extensoes necessarias (idempotente)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;"))

    # 2. Carga + Indices + Quality Gate em mart_staging (sem travar mart/semantic)
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{STAGING_SCHEMA}" CASCADE;'))
        conn.execute(text(f'CREATE SCHEMA "{STAGING_SCHEMA}";'))

        for tabela, caminho in caminhos.items():
            df = pd.read_parquet(caminho)
            df.columns = [c.lower() for c in df.columns]
            print(f"Carregando {STAGING_SCHEMA}.{tabela:<30} ({len(df):>8,} linhas)...")
            df.to_sql(
                tabela,
                conn,
                schema=STAGING_SCHEMA,
                if_exists="replace",
                index=False,
                method=psql_insert_copy,
            )

        print("Criando índices em mart_staging...")
        conn.execute(text(f'CREATE INDEX idx_mun_cod ON "{STAGING_SCHEMA}".dim_municipio (cod_ibge_6);'))
        conn.execute(text(f'CREATE INDEX idx_mun_uf ON "{STAGING_SCHEMA}".dim_municipio (uf_clean);'))
        conn.execute(text(f'CREATE INDEX idx_mun_micro ON "{STAGING_SCHEMA}".dim_municipio (cod_microrregiao);'))
        conn.execute(text(f'CREATE INDEX idx_estab_mun ON "{STAGING_SCHEMA}".dim_estabelecimento (cod_ibge_6);'))
        conn.execute(text(f'CREATE INDEX idx_estab_cnes ON "{STAGING_SCHEMA}".dim_estabelecimento (co_cnes);'))
        conn.execute(text(f'CREATE INDEX idx_fato_mun_cod ON "{STAGING_SCHEMA}".fato_saude_municipal (cod_ibge_6);'))
        conn.execute(text(f'CREATE INDEX idx_fato_mun_uf ON "{STAGING_SCHEMA}".fato_saude_municipal (uf_clean);'))
        conn.execute(text(f'CREATE INDEX idx_causas_mun ON "{STAGING_SCHEMA}".fato_causas_reclamacao (cod_ibge_6);'))
        conn.execute(text(f'CREATE INDEX idx_cid_mun ON "{STAGING_SCHEMA}".fato_perfil_clinico_municipal (cod_ibge_6);'))

        run_quality_gate(conn)

    # 3. Swap atomico (Blue-Green): troca mart_staging -> mart, recria semantic e aplica RBAC
    with open(SQL_VIEWS_PATH, "r", encoding="utf-8") as f_sql:
        views_sql = f_sql.read()

    print("\nExecutando swap atômico mart_staging -> mart e aplicando camada semantic + RBAC...")
    with engine.begin() as conn:
        with conn.connection.cursor() as cur:
            cur.execute(psql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(psql.Identifier(TARGET_SCHEMA)))
            cur.execute(
                psql.SQL("ALTER SCHEMA {} RENAME TO {}").format(
                    psql.Identifier(STAGING_SCHEMA),
                    psql.Identifier(TARGET_SCHEMA),
                )
            )
            cur.execute(views_sql)
            # Garante que mart_staging não existe mais (caso alguma rotina tenha recriado)
            cur.execute(psql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(psql.Identifier(STAGING_SCHEMA)))
            aplicar_rbac(cur, db_name, ro_user, ro_pass)

    print("Concluído! mart e semantic atualizados atomicamente; readonly_agent restrito a semantic.*.")


if __name__ == "__main__":
    main()