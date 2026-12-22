# pastime

Plataforma web **multi-fonte** e **multi-usuário** para descoberta e ranqueamento personalizado de filmes e séries, com extração agendada via jobs em Python.

- **URL de produção**: https://pastime.eleonorvinicius.com

> O código original da v1 (Django + Scrapy) foi preservado em [`legacy/`](./legacy).

## Principais Recursos

- **Extração multi-fonte em Python (com jobs configuráveis via Cron)**:
  - **IMDb (Datasets Oficiais Diários)**: baixa `title.basics.tsv.gz` e `title.ratings.tsv.gz` de `datasets.imdbws.com` (sem scraping frágil).
  - **TMDb API**: pôsteres, títulos/sinopses em PT-BR, plataformas de streaming no Brasil (JustWatch) e nota TMDb.
  - **MDBList API**: agrega em uma única chamada por título as notas de **Rotten Tomatoes (Críticos e Audiência)**, **Metacritic**, **Letterboxd** e **Trakt**.
  - **OMDb API**: fonte alternativa/fallback para Rotten Tomatoes e Metacritic.
  - **Trakt API**: integração oficial com foco em engajamento de filmes e séries.
- **Ranking configurável por usuário**:
  - Tela **"Meus Critérios"** para escolher relevância (`Desativado`, `Baixo`, `Médio`, `Alto`) por fonte de avaliação e por metadado (ano de lançamento, volume de votos em escala logarítmica e duração), incluindo **direção** (ex.: *mais antigo é melhor* vs *mais recente é melhor*).
  - Tratamento justo de valores ausentes (títulos sem nota em alguma fonte não são penalizados).
  - Recálculo imediato ao salvar as configurações, exibindo variação (`score_delta`) e detalhamento do cálculo por título.
- **Controle por usuário ("Já assisti")**:
  - Cada usuário marca independentemente **Já assisti**, **Quero assistir (Watchlist)** ou **Ignorar**.
- **Autenticação via Google OAuth 2.0 + Painel Admin**:
  - Login com conta Google.
  - Usuário **`viniciusmayer@gmail.com`** pré-configurado automaticamente como `admin` na inicialização.
  - Painel exclusivo para administradores configurarem expressões **Cron**, parâmetros por fonte, dispararem execuções manuais ("Executar agora") e inspecionarem logs de execução.

---

## Arquitetura e Componentes do Sistema

```mermaid
flowchart TB
    subgraph Entry["Entrada, Agendamento e Operação (Browser + GCP)"]
        browser["Navegador (Usuários & Admin) — pastime.eleonorvinicius.com"]
        scheduler["Google Cloud Scheduler — pastime-daily-sync (06:00 UTC)"]
        gcp_ops["Cloud Build + Artifact Registry + GCP Secret Manager"]
    end

    subgraph CloudRun["Google Cloud Run — Container Unificado pastime (us-east1, min=0, timeout=900s)"]
        spa["Frontend React SPA (Vite + TypeScript + Tailwind em /app/static)"]

        subgraph Backend["Backend FastAPI (Uvicorn · Python 3.12 · JOB_EXECUTION_MODE=inline)"]
            auth["Auth & RBAC (/api/auth/* · OAuth 2.0 + Cookies)"]
            catalog["Catálogo & Estados (/api/titles · Watchlist)"]
            ranking["Motor de Ranking (/api/ranking/* · Bulk Upsert)"]
            jobs["Orquestrador de Jobs & Cron (/api/admin/sources · /api/internal/cron/*)"]
            orm["Camada de Dados (SQLAlchemy 2.0 + Alembic + Seed)"]
            extractors["Extratores Plugáveis (IMDb · TMDb · MDBList · OMDb · Trakt)"]
        end
    end

    subgraph Neon["Neon PostgreSQL 16 (Serverless · scale-to-zero)"]
        db_catalog[("Catálogo & Notas (titles, title_ratings, genres, people)")]
        db_users[("Usuários, Ranking & Jobs (users, user_title_ranking, user_title_state, data_sources, job_runs)")]
    end

    subgraph External["Serviços e Fontes Externas"]
        google_oauth["Google Identity (OpenID Connect / OAuth 2.0)"]
        imdb_ds["IMDb Datasets (datasets.imdbws.com · TSV.GZ)"]
        ext_apis["APIs de Enriquecimento (TMDb · MDBList · OMDb · Trakt)"]
    end

    browser -->|"HTTPS / Cookie"| spa
    scheduler -->|"POST /api/internal/cron/tick (X-Cron-Secret)"| jobs
    gcp_ops -.->|"Build, Deploy & Env Secrets"| CloudRun

    spa --> auth
    spa --> catalog
    spa --> ranking
    spa --> jobs

    catalog -->|"Recálculo lazy"| ranking
    jobs -->|"Recálculo pós-extração"| ranking
    jobs --> extractors

    auth --> orm
    catalog --> orm
    ranking --> orm
    extractors --> orm

    orm -->|"psycopg3 (SSL / Pooled)"| db_catalog
    orm -->|"psycopg3 (SSL / Pooled)"| db_users

    auth -->|"OIDC / OAuth 2.0"| google_oauth
    extractors -->|"HTTPX Stream"| imdb_ds
    extractors -->|"HTTPX REST"| ext_apis
```

### Resumo dos Componentes

| Camada | Componente | Responsabilidade | Principais Arquivos |
| --- | --- | --- | --- |
| **Frontend** | React SPA | Interface do usuário (*O que Assistir*, *Meus Critérios*, *Fontes & Cronjobs* e *Login*), servida estaticamente em `/app/static` | `frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src/pages/` |
| **Backend API** | Auth & RBAC | Autenticação Google OAuth 2.0 / OIDC, cookies assinados e controle de acesso (`admin` / `user`) | `backend/app/auth/router.py`, `security.py`, `deps.py` |
| **Backend API** | Catálogo & Estados | Listagem paginada/filtrada de títulos rankeados e persistência de estado por usuário (`watched`, `watchlist`, `ignored`) | `backend/app/catalog/router.py` |
| **Backend Core** | Motor de Ranking | Cálculo normalizado `0–10` por usuário sem penalizar fontes ausentes, com `score_delta`, `breakdown_json` e *bulk upsert* em lote | `backend/app/ranking/engine.py`, `router.py` |
| **Backend ETL** | Orquestrador de Jobs & Cron | Execução manual/agendada (`inline` no Cloud Run ou `APScheduler` local), logs incrementais, recuperação de jobs travados (>20 min) e cancelamento manual | `backend/app/jobs/router.py`, `runner.py`, `scheduler.py` |
| **Backend ETL** | Extratores Plugáveis | Ingestão em lote dos TSVs oficiais do IMDb e enriquecimento incremental via TMDb, MDBList, OMDb e Trakt | `backend/app/jobs/registry.py`, `imdb.py`, `tmdb.py`, `mdblist.py`, `omdb.py`, `trakt.py` |
| **Dados** | SQLAlchemy + Neon PostgreSQL 16 | Migrações automáticas (`alembic upgrade head` no boot), seed idempotente, pool reciclável (`240s`) e tabelas de catálogo, usuários, ranking e jobs | `backend/app/database.py`, `models.py`, `seed.py`, `alembic/` |
| **Infra GCP** | Cloud Run, Scheduler & Secret Manager | Execução serverless *scale-to-zero*, disparo diário do cron (`/api/internal/cron/tick`), build multi-stage e injeção segura de credenciais | `Dockerfile.cloudrun`, `cloudbuild.yaml`, `deploy/DEPLOY_GCP_NEON.md` |

---

## Como Rodar com Docker Compose (Recomendado)

### 1. Configurar variáveis de ambiente

Copie o arquivo de exemplo:

```bash
cp .env.example .env
```

Edite o `.env` conforme necessário:
- **Para testar localmente na hora (sem credenciais Google ainda)**: deixe `DEV_AUTH_BYPASS=true`. Na tela de login haverá um botão de acesso rápido para `viniciusmayer@gmail.com (Admin)` ou qualquer outro e-mail.
- **Para ativar Login com Google**:
  1. Acesse [Google Cloud Console → Credentials](https://console.cloud.google.com/apis/credentials).
  2. Crie um **OAuth 2.0 Client ID** (tipo *Web application*).
  3. Adicione em *Authorized redirect URIs*:
     - Local: `http://localhost:5173/api/auth/google/callback`
     - Produção: `https://pastime.eleonorvinicius.com/api/auth/google/callback` (o Nginx/Vite faz proxy de `/api/` para o backend, mantendo tudo na mesma origem).
  4. Preencha `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` no `.env` e, em produção, configure `APP_BASE_URL=https://pastime.eleonorvinicius.com`, `FRONTEND_URL=https://pastime.eleonorvinicius.com`, `COOKIE_SECURE=true` e `DEV_AUTH_BYPASS=false`.
- **Chaves gratuitas das fontes extras** (o extrator **IMDb** já funciona sem nenhuma API key!):
  - `TMDB_API_KEY`: https://www.themoviedb.org/settings/api
  - `MDBLIST_API_KEY`: https://mdblist.com/preferences/ *(1.000 req/dia grátis — traz RT Críticos, RT Audiência, Metacritic, Letterboxd e Trakt)*
  - `OMDB_API_KEY`: https://www.omdbapi.com/apikey.aspx *(opcional/fallback)*
  - `TRAKT_CLIENT_ID`: https://trakt.tv/oauth/applications *(opcional)*

### 2. Subir a aplicação

```bash
docker compose up --build
```

Serviços disponíveis:
- **Frontend Web**: http://localhost:5173
- **Backend API / Swagger Docs**: http://localhost:8000/docs
- **PostgreSQL**: `localhost:5432`
- **Worker (APScheduler + Extratores)**: roda em background sincronizando os cronjobs configurados no painel admin.

### 3. Primeira carga de dados

1. Acesse http://localhost:5173 e entre como `viniciusmayer@gmail.com` (**Admin**).
2. Abra a aba **Fontes & Cronjobs**.
3. Clique em **Executar agora** na fonte **IMDb (Datasets Oficiais)** para popular a base inicial de filmes e séries.
4. Em seguida, execute **TMDb** e **MDBList** (após informar as chaves no `.env`) para enriquecer pôsteres, streaming e notas de Rotten Tomatoes, Metacritic, Letterboxd e Trakt.

---

## Deploy em Produção (Google Cloud Run + Cloud Scheduler + Neon)

Para publicar gratuitamente em `https://pastime.eleonorvinicius.com` usando **Cloud Run (imagem unificada `Dockerfile.cloudrun`) + Cloud Scheduler + Neon PostgreSQL Serverless**, siga o guia passo a passo em [`deploy/DEPLOY_GCP_NEON.md`](./deploy/DEPLOY_GCP_NEON.md).

---

## Executando os Testes Automatizados (Backend)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate | Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
pytest -v
```
