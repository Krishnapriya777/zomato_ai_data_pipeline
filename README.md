# Zomato AI data pipeline

A daily batch pipeline for food delivery data: Airflow loads files into Snowflake, dbt models them,
Gemini tags reviews, and two Streamlit apps let you query the results.

## Architecture

```mermaid
flowchart LR
    S[Snowflake stage] -->|COPY INTO| R[RAW]
    R -->|dbt| T[STAGING]
    T -->|dbt| M[MARTS]
    R -->|Gemini| A[AI.REVIEW_ENRICHED]
    A -->|dbt| M
    T --> RAG[RAG review chat]
    M --> SQL[Text-to-SQL app]
```

Airflow DAG: `reload_raw` -> `dbt_build_core` -> `enrich_reviews` -> `dbt_build_ai`

## What you need

- A Snowflake account with database `ZOMATO`, warehouse `ZOMATO_WH`, role `DBT_ROLE`,
  the `RAW` tables and the stage `ZOMATO.RAW.ZOMATO_RAW_STAGE` (their setup SQL is not in this repo)
- A Gemini API key
- Docker, Python 3.12 and [uv](https://docs.astral.sh/uv/)
- `zomato/profiles.yml` for dbt (not committed)

## Run the pipeline

```bash
cd airflow
cp .env.example .env    # fill in your credentials
docker compose build
docker compose up -d    # http://localhost:8080
```

Trigger the `zomato_batch` DAG.

## Run the apps

Run `snowflake/reporter_role.sql` once, after the marts exist. Put the same variables in a `.env`
file at the project root, plus `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE` and `SNOWFLAKE_SCHEMA`.

```bash
uv sync
uv run streamlit run ai/text_to_sql.py
uv run streamlit run ai/rag_chat.py
```

## Known limitations

- Incremental facts miss late-arriving orders and later status changes
- Review embeddings are cached in a file and do not refresh
- LLM labels are not validated or measured for accuracy
- The SQL keyword filter is basic; the read-only role is the main protection
