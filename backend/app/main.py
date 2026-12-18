import os
import time
from collections import defaultdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .agent import responder_pergunta_agente
from .database import fetch_all, fetch_one

BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_INDEX = BASE_DIR / "frontend" / "index.html"

app = FastAPI(
    title="Escuta-Saúde API",
    description="API analítica sobre a Camada Semântica Única (schema semantic — SUS vs. ANS 2026).",
    version="1.2.0",
)

allowed_origins = os.getenv("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

_RATE_WINDOW_SEC = 60
_RATE_MAX_REQ = 15
_ip_requests: dict[str, list[float]] = defaultdict(list)


def _verificar_rate_limit(ip: str):
    agora = time.time()
    historico = [t for t in _ip_requests[ip] if agora - t < _RATE_WINDOW_SEC]
    if len(historico) >= _RATE_MAX_REQ:
        raise HTTPException(
            status_code=429,
            detail="Limite de perguntas por minuto atingido. Aguarde alguns segundos.",
        )
    historico.append(agora)
    _ip_requests[ip] = historico


class PerguntaAgentRequest(BaseModel):
    pergunta: str = Field(..., min_length=3, max_length=400)
    contexto_regiao: str | None = Field(None, max_length=160)


ORDENACAO_MICRORREGIOES = {
    "recl_pub_100k": "recl_pub_mensal_100k_micro DESC NULLS LAST",
    "recl_priv_100k": "recl_priv_mensal_100k_ajustada DESC NULLS LAST",
    "ocupacao_sus": "taxa_ocupacao_sus_micro_pct DESC NULLS LAST",
    "cobertura_planos": "taxa_cobertura_planos_micro_pct DESC NULLS LAST",
    "deficit_leitos_sus": "leitos_sus_1k_sus_dep_micro ASC NULLS LAST",
}

ORDENACAO_MUNICIPIOS = {
    "criticidade_sus": "indice_criticidade_sus DESC NULLS LAST",
    "recl_pub_100k": "recl_pub_mensal_100k_sus_dep DESC NULLS LAST",
    "recl_priv_100k": "recl_priv_mensal_100k_ajustada DESC NULLS LAST",
    "ocupacao_sus": "taxa_ocupacao_real_sus_pct DESC NULLS LAST",
    "cobertura_planos": "taxa_cobertura_planos_pct DESC NULLS LAST",
    "ociosidade_equip": "pct_ociosidade_equip DESC NULLS LAST",
}


@app.get("/", include_in_schema=False)
def servir_frontend():
    if FRONTEND_INDEX.exists():
        return FileResponse(FRONTEND_INDEX)
    return {"mensagem": "Frontend ainda não criado. Acesse /docs para testar a API."}


@app.get("/api/health")
def health_check():
    res = fetch_one(
        """
        SELECT
            (SELECT COUNT(*) FROM semantic.vw_painel_municipal) AS municipios,
            (SELECT COUNT(*) FROM semantic.vw_painel_microrregional) AS microrregioes,
            (SELECT COUNT(*) FROM semantic.vw_estabelecimentos) AS estabelecimentos,
            current_user AS db_role
        """
    )
    return {"status": "ok", "database": res}


@app.get("/api/ufs")
def listar_ufs():
    return fetch_all(
        """
        SELECT
            uf,
            macrorregiao,
            qtd_municipios,
            populacao_total,
            populacao_sus_dependente AS populacao_sus_dep,
            beneficiarios_planos,
            taxa_cobertura_planos_pct
        FROM semantic.vw_painel_uf
        ORDER BY uf
        """
    )


@app.get("/api/uf/{uf}")
def detalhe_uf(uf: str):
    sigla = uf.strip().upper()
    indicadores = fetch_one(
        "SELECT * FROM semantic.vw_painel_uf WHERE uf = :uf",
        {"uf": sigla},
    )
    if not indicadores:
        raise HTTPException(status_code=404, detail="UF não encontrada.")

    microrregioes = fetch_all(
        """
        SELECT
            cod_microrregiao,
            microrregiao,
            qtd_municipios,
            populacao_total,
            taxa_cobertura_planos_micro_pct,
            leitos_sus_1k_sus_dep_micro,
            taxa_ocupacao_sus_micro_pct,
            recl_pub_mensal_100k_micro,
            recl_priv_mensal_100k_ajustada
        FROM semantic.vw_painel_microrregional
        WHERE uf = :uf
        ORDER BY populacao_total DESC
        LIMIT 70
        """,
        {"uf": sigla},
    )

    causas_sus = fetch_all(
        """
        SELECT
            causa_detalhada,
            ROUND(SUM(media_mensal_2026)::numeric, 2) AS media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE uf = :uf AND setor = 'PUBLICO_SUS'
        GROUP BY causa_detalhada
        ORDER BY media_mensal_2026 DESC
        LIMIT 8
        """,
        {"uf": sigla},
    )

    causas_ans = fetch_all(
        """
        SELECT
            categoria_macro,
            ROUND(SUM(media_mensal_2026)::numeric, 2) AS media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE uf = :uf AND setor = 'PRIVADO_ANS'
        GROUP BY categoria_macro
        ORDER BY media_mensal_2026 DESC
        LIMIT 8
        """,
        {"uf": sigla},
    )

    perfil_clinico = fetch_all(
        """
        SELECT
            capitulo_cid10,
            ROUND(SUM(internacoes_mensais_cid)::numeric, 1) AS internacoes_mensais_cid
        FROM semantic.vw_perfil_clinico_regional
        WHERE uf = :uf
        GROUP BY capitulo_cid10
        ORDER BY internacoes_mensais_cid DESC
        LIMIT 8
        """,
        {"uf": sigla},
    )

    return {
        "indicadores": indicadores,
        "microrregioes": microrregioes,
        "causas_sus": causas_sus,
        "causas_ans": causas_ans,
        "perfil_clinico": perfil_clinico,
    }


@app.get("/api/busca")
def buscar_regioes(
    q: str = Query(..., min_length=2, max_length=80),
    uf: str | None = Query(None, min_length=2, max_length=2),
    limit: int = Query(15, ge=1, le=50),
):
    termo = f"%{q.strip()}%"
    uf_param = uf.strip().upper() if uf else None

    municipios = fetch_all(
        """
        SELECT
            'municipio' AS tipo,
            cod_ibge_6 AS codigo,
            municipio AS nome,
            uf,
            microrregiao,
            populacao_ibge AS populacao
        FROM semantic.vw_painel_municipal
        WHERE public.unaccent(LOWER(municipio)) LIKE public.unaccent(LOWER(:termo))
          AND (:uf IS NULL OR uf = :uf)
        ORDER BY populacao_ibge DESC
        LIMIT :limit
        """,
        {"termo": termo, "uf": uf_param, "limit": limit},
    )

    microrregioes = fetch_all(
        """
        SELECT
            'microrregiao' AS tipo,
            cod_microrregiao AS codigo,
            microrregiao AS nome,
            uf,
            microrregiao,
            populacao_total AS populacao
        FROM semantic.vw_painel_microrregional
        WHERE public.unaccent(LOWER(microrregiao)) LIKE public.unaccent(LOWER(:termo))
          AND (:uf IS NULL OR uf = :uf)
        ORDER BY populacao_total DESC
        LIMIT :limit
        """,
        {"termo": termo, "uf": uf_param, "limit": max(5, limit // 2)},
    )

    return {"municipios": municipios, "microrregioes": microrregioes}


@app.get("/api/municipio/{cod_ibge_6}")
def detalhe_municipio(cod_ibge_6: str):
    cod = cod_ibge_6.strip()
    indicadores = fetch_one(
        "SELECT * FROM semantic.vw_painel_municipal WHERE cod_ibge_6 = :cod",
        {"cod": cod},
    )
    if not indicadores:
        raise HTTPException(status_code=404, detail="Município não encontrado.")

    causas_sus = fetch_all(
        """
        SELECT categoria_macro, causa_detalhada, qtd_reclamacoes_2026, media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE cod_ibge_6 = :cod AND setor = 'PUBLICO_SUS'
        ORDER BY qtd_reclamacoes_2026 DESC
        LIMIT 8
        """,
        {"cod": cod},
    )

    causas_ans = fetch_all(
        """
        SELECT categoria_macro, causa_detalhada, qtd_reclamacoes_2026, media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE cod_ibge_6 = :cod AND setor = 'PRIVADO_ANS'
        ORDER BY qtd_reclamacoes_2026 DESC
        LIMIT 8
        """,
        {"cod": cod},
    )

    perfil_clinico = fetch_all(
        """
        SELECT
            capitulo_cid10,
            internacoes_mensais_cid,
            diarias_uti_mensais_cid,
            valor_mensal_aih_cid,
            pct_invasao_polo_cid,
            taxa_mortalidade_cid_pct
        FROM semantic.vw_perfil_clinico_regional
        WHERE cod_ibge_6 = :cod
        ORDER BY internacoes_mensais_cid DESC
        LIMIT 10
        """,
        {"cod": cod},
    )

    hospitais = fetch_all(
        """
        SELECT
            co_cnes,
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
        FROM semantic.vw_estabelecimentos
        WHERE cod_ibge_6 = :cod
          AND (leitos_sus > 0 OR leitos_privados > 0 OR internacoes_sih > 0)
        ORDER BY COALESCE(internacoes_sih, 0) DESC, (COALESCE(leitos_sus, 0) + COALESCE(leitos_privados, 0)) DESC
        LIMIT 12
        """,
        {"cod": cod},
    )

    return {
        "indicadores": indicadores,
        "causas_sus": causas_sus,
        "causas_ans": causas_ans,
        "perfil_clinico": perfil_clinico,
        "principais_unidades": hospitais,
    }


@app.get("/api/microrregiao/{cod_microrregiao}")
def detalhe_microrregiao(cod_microrregiao: str):
    cod = cod_microrregiao.strip()
    indicadores = fetch_one(
        "SELECT * FROM semantic.vw_painel_microrregional WHERE cod_microrregiao = :cod",
        {"cod": cod},
    )
    if not indicadores:
        raise HTTPException(status_code=404, detail="Microrregião não encontrada.")

    municipios = fetch_all(
        """
        SELECT
            cod_ibge_6,
            municipio,
            populacao_ibge,
            taxa_cobertura_planos_pct,
            leitos_sus_por_1k_sus_dep,
            leitos_privados_por_1k_benef,
            taxa_ocupacao_real_sus_pct,
            recl_pub_mensal_100k_sus_dep,
            recl_priv_mensal_100k_benef,
            indice_criticidade_sus
        FROM semantic.vw_painel_municipal
        WHERE cod_microrregiao = :cod
        ORDER BY populacao_ibge DESC
        """,
        {"cod": cod},
    )

    causas_sus = fetch_all(
        """
        SELECT
            causa_detalhada,
            SUM(qtd_reclamacoes_2026) AS qtd_reclamacoes_2026,
            ROUND(SUM(media_mensal_2026)::numeric, 2) AS media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE cod_microrregiao = :cod AND setor = 'PUBLICO_SUS'
        GROUP BY causa_detalhada
        ORDER BY qtd_reclamacoes_2026 DESC
        LIMIT 8
        """,
        {"cod": cod},
    )

    causas_ans = fetch_all(
        """
        SELECT
            categoria_macro,
            SUM(qtd_reclamacoes_2026) AS qtd_reclamacoes_2026,
            ROUND(SUM(media_mensal_2026)::numeric, 2) AS media_mensal_2026
        FROM semantic.vw_causas_por_regiao
        WHERE cod_microrregiao = :cod AND setor = 'PRIVADO_ANS'
        GROUP BY categoria_macro
        ORDER BY qtd_reclamacoes_2026 DESC
        LIMIT 8
        """,
        {"cod": cod},
    )

    perfil_clinico = fetch_all(
        """
        SELECT
            capitulo_cid10,
            ROUND(SUM(internacoes_mensais_cid)::numeric, 1) AS internacoes_mensais_cid,
            ROUND(SUM(diarias_uti_mensais_cid)::numeric, 1) AS diarias_uti_mensais_cid,
            ROUND(
                (SUM(externas_amostra_cid)::numeric * 100.0)
                / NULLIF(SUM(internacoes_amostra_cid)::numeric, 0),
                1
            ) AS pct_invasao_polo_cid,
            ROUND(
                (SUM(obitos_amostra_cid)::numeric * 100.0)
                / NULLIF(SUM(internacoes_amostra_cid)::numeric, 0),
                2
            ) AS taxa_mortalidade_cid_pct
        FROM semantic.vw_perfil_clinico_regional
        WHERE cod_microrregiao = :cod
        GROUP BY capitulo_cid10
        ORDER BY internacoes_mensais_cid DESC
        LIMIT 10
        """,
        {"cod": cod},
    )

    return {
        "indicadores": indicadores,
        "municipios": municipios,
        "causas_sus": causas_sus,
        "causas_ans": causas_ans,
        "perfil_clinico": perfil_clinico,
    }


@app.get("/api/ranking/microrregioes")
def ranking_microrregioes(
    uf: str | None = Query(None, min_length=2, max_length=2),
    ordenar_por: Literal[
        "recl_pub_100k",
        "recl_priv_100k",
        "ocupacao_sus",
        "cobertura_planos",
        "deficit_leitos_sus",
    ] = "recl_pub_100k",
    pop_minima: int = Query(100_000, ge=0),
    benef_minimo: int = Query(15_000, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    order_sql = ORDENACAO_MICRORREGIOES[ordenar_por]
    uf_param = uf.strip().upper() if uf else None

    return fetch_all(
        f"""
        SELECT *
        FROM semantic.vw_painel_microrregional
        WHERE (:uf IS NULL OR uf = :uf)
          AND populacao_total >= :pop_minima
          AND (:ordenar_priv = false OR beneficiarios_planos >= :benef_minimo)
        ORDER BY {order_sql}
        LIMIT :limit
        """,
        {
            "uf": uf_param,
            "pop_minima": pop_minima,
            "benef_minimo": benef_minimo,
            "ordenar_priv": ordenar_por == "recl_priv_100k",
            "limit": limit,
        },
    )


@app.get("/api/ranking/municipios")
def ranking_municipios(
    uf: str | None = Query(None, min_length=2, max_length=2),
    ordenar_por: Literal[
        "criticidade_sus",
        "recl_pub_100k",
        "recl_priv_100k",
        "ocupacao_sus",
        "cobertura_planos",
        "ociosidade_equip",
    ] = "criticidade_sus",
    pop_minima: int = Query(50_000, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    order_sql = ORDENACAO_MUNICIPIOS[ordenar_por]
    uf_param = uf.strip().upper() if uf else None

    return fetch_all(
        f"""
        SELECT *
        FROM semantic.vw_painel_municipal
        WHERE (:uf IS NULL OR uf = :uf)
          AND populacao_ibge >= :pop_minima
        ORDER BY {order_sql}
        LIMIT :limit
        """,
        {"uf": uf_param, "pop_minima": pop_minima, "limit": limit},
    )


@app.post("/api/agent/perguntar")
def perguntar_agente(payload: PerguntaAgentRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    _verificar_rate_limit(client_ip)
    return responder_pergunta_agente(
        pergunta=payload.pergunta,
        contexto_regiao=payload.contexto_regiao,
    )