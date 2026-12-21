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
