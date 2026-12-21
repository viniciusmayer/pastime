# Deploy em Produção — Google Cloud Run + Cloud Scheduler + Neon (PostgreSQL)

Guia passo a passo para hospedar o **pastime** em **`https://pastime.eleonorvinicius.com`** usando a camada gratuita (*Always Free* / *Free Tier*):

- **Google Cloud Run**: 1 serviço unificado (FastAPI + React SPA estática), `min-instances=0` (escala a zero).
- **Neon (PostgreSQL Serverless)**: 1 GB grátis, `scale-to-zero` após 5 min sem uso, acorda automaticamente em ms.
- **Google Cloud Scheduler**: até **3 jobs gratuitos/mês** para rodar os extratores sem precisar de worker 24/7.
- **Custo esperado**: **US$ 0/mês** para uso pessoal/amigos.

---

## 1. Criar o banco PostgreSQL gratuito no Neon

1. Acesse https://console.neon.tech e crie uma conta gratuita.
2. Clique em **New Project**:
   - **Project name**: `pastime`
   - **Postgres version**: `16` (ou mais recente)
   - **Region**: escolha **US East (Ohio `us-east-2` ou N. Virginia `us-east-1`)** para ficar bem próximo do Cloud Run em `us-east1`.
3. Copie a **Connection string** (com **Pooled connection** ativado), no formato:
   ```text
   postgresql://neondb_owner:SENHA@ep-xxxx-pooler.us-east-1.aws.neon.tech/neondb?sslmode=require
   ```
   > O `pastime` converte automaticamente `postgresql://` ou `postgres://` para `postgresql+psycopg://` e recicla conexões ociosas antes do *scale-to-zero* do Neon.

---

## 2. Preparar o projeto no Google Cloud

Instale a CLI do Google Cloud (`gcloud`) caso ainda não tenha: https://cloud.google.com/sdk/docs/install

Faça login e configure o projeto (use o mesmo projeto GCP onde criou o Google OAuth, ou um novo):

```powershell
gcloud auth login
$PROJECT_ID = "SEU_PROJECT_ID"
$REGION = "us-east1"

gcloud config set project $PROJECT_ID
gcloud config set run/region $REGION
```

Habilite as APIs necessárias:

```powershell
gcloud services enable `
  run.googleapis.com `
  cloudbuild.googleapis.com `
  artifactregistry.googleapis.com `
  cloudscheduler.googleapis.com `
  secretmanager.googleapis.com
```

Crie o repositório de imagens no Artifact Registry (uma única vez):

```powershell
gcloud artifacts repositories create pastime `
  --repository-format=docker `
  --location=$REGION `
  --description="Imagens Docker do pastime"
```

---

## 3. Gerar segredos e salvar no Secret Manager

Gere valores aleatórios fortes para `SECRET_KEY` e `CRON_SECRET` (pode rodar no PowerShell ou Python):

```powershell
# Exemplo gerando dois segredos aleatórios de 32 bytes em hex/base64 no PowerShell:
[Convert]::ToBase64String((1..48 | ForEach-Object { Get-Random -Maximum 256 }))
[Convert]::ToBase64String((1..32 | ForEach-Object { Get-Random -Maximum 256 }))
```

Crie os segredos no Secret Manager (substitua os valores abaixo pelos seus reais):

```powershell
function Set-GcpSecret($Name, $Value) {
  $exists = gcloud secrets describe $Name --format="value(name)" 2>$null
  if (-not $exists) {
    gcloud secrets create $Name --replication-policy="automatic"
  }
  $Value | gcloud secrets versions add $Name --data-file=-
}

Set-GcpSecret "pastime-database-url"         "postgresql://USER:PASS@ep-xxx-pooler.us-east-1.aws.neon.tech/neondb?sslmode=require"
Set-GcpSecret "pastime-secret-key"           "COLE_SEU_SECRET_KEY_ALEATORIO"
Set-GcpSecret "pastime-cron-secret"          "COLE_SEU_CRON_SECRET_ALEATORIO"
Set-GcpSecret "pastime-google-client-id"     "SEU_GOOGLE_CLIENT_ID"
Set-GcpSecret "pastime-google-client-secret" "SEU_GOOGLE_CLIENT_SECRET"
Set-GcpSecret "pastime-tmdb-api-key"         "SUA_TMDB_API_KEY"
Set-GcpSecret "pastime-mdblist-api-key"      "SUA_MDBLIST_API_KEY"
Set-GcpSecret "pastime-omdb-api-key"         "SUA_OMDB_API_KEY"
Set-GcpSecret "pastime-trakt-client-id"      "SEU_TRAKT_CLIENT_ID"
```

Dê permissão de leitura nos segredos para a Service Account padrão do Cloud Run:

```powershell
$PROJECT_NUMBER = gcloud projects describe $PROJECT_ID --format="value(projectNumber)"
$RUN_SA = "$PROJECT_NUMBER-compute@developer.gserviceaccount.com"

gcloud projects add-iam-policy-binding $PROJECT_ID `
  --member="serviceAccount:$RUN_SA" `
  --role="roles/secretmanager.secretAccessor"
```

---

## 4. Build e primeiro Deploy no Cloud Run

Na raiz do repositório, faça o build da imagem unificada (`Dockerfile.cloudrun`) via Cloud Build:

```powershell
gcloud builds submit --config cloudbuild.yaml --substitutions=_REGION=$REGION,_REPO=pastime,_SERVICE=pastime
```

Configure as variáveis de ambiente e segredos no serviço Cloud Run `pastime`:

```powershell
gcloud run services update pastime `
  --region=$REGION `
  --memory=1Gi `
  --cpu=1 `
  --min-instances=0 `
  --max-instances=2 `
  --timeout=900 `
  --set-env-vars="APP_BASE_URL=https://pastime.eleonorvinicius.com,FRONTEND_URL=https://pastime.eleonorvinicius.com,COOKIE_SECURE=true,DEV_AUTH_BYPASS=false,ADMIN_EMAILS=viniciusmayer@gmail.com,JOB_EXECUTION_MODE=inline,STATIC_DIR=/app/static" `
  --set-secrets="DATABASE_URL=pastime-database-url:latest,SECRET_KEY=pastime-secret-key:latest,CRON_SECRET=pastime-cron-secret:latest,GOOGLE_CLIENT_ID=pastime-google-client-id:latest,GOOGLE_CLIENT_SECRET=pastime-google-client-secret:latest,TMDB_API_KEY=pastime-tmdb-api-key:latest,MDBLIST_API_KEY=pastime-mdblist-api-key:latest,OMDB_API_KEY=pastime-omdb-api-key:latest,TRAKT_CLIENT_ID=pastime-trakt-client-id:latest"
```

> Na primeira subida, o container executa `alembic upgrade head` automaticamente no Neon e faz o seed inicial do admin (`viniciusmayer@gmail.com`) e das 5 fontes de dados.

---

## 5. Mapear o domínio `pastime.eleonorvinicius.com` (HTTPS automático)

1. No Google Cloud Console, acesse **Cloud Run → Custom Domains** (ou via CLI):
   ```powershell
   gcloud beta run domain-mappings create `
     --service=pastime `
     --domain=pastime.eleonorvinicius.com `
     --region=$REGION
   ```
2. Se o domínio `eleonorvinicius.com` ainda não estiver verificado na sua conta Google, o GCP pedirá para adicionar um registro `TXT` no DNS (via Google Search Console).
3. Após verificado, o Cloud Run exibirá um registro **`CNAME`** (`pastime` → `ghs.googlehosted.com.`). Cadastre esse `CNAME` no seu provedor de DNS.
4. Em poucos minutos o certificado TLS/HTTPS será emitido automaticamente.
5. Confirme no **Google Cloud Console → APIs & Services → Credentials** que o seu OAuth Client já contém:
   - **Authorized JavaScript origin**: `https://pastime.eleonorvinicius.com`
   - **Authorized redirect URI**: `https://pastime.eleonorvinicius.com/api/auth/google/callback`

---

## 6. Configurar os Cronjobs gratuitos no Cloud Scheduler

O Google Cloud oferece **3 jobs gratuitos/mês** no Cloud Scheduler. Você tem duas opções:

### Opção recomendada (1 único job diário — respeita os crons configurados na UI Admin)

Um único job no Cloud Scheduler acorda a aplicação **1x por dia** (ex.: `0 6 * * *` UTC = 03:00 BRT) e chama `/api/internal/cron/tick`, que executa sequencialmente todas as fontes ativas vencidas e deixa o Neon dormir nas outras ~23h50 do dia:

```powershell
$CRON_SECRET = "COLE_SEU_CRON_SECRET_ALEATORIO"

gcloud scheduler jobs create http pastime-daily-sync `
  --location=$REGION `
  --schedule="0 6 * * *" `
  --time-zone="UTC" `
  --uri="https://pastime.eleonorvinicius.com/api/internal/cron/tick" `
  --http-method=POST `
  --headers="X-Cron-Secret=$CRON_SECRET" `
  --attempt-deadline=900s
```

### Alternativa (até 3 jobs independentes — IMDb, TMDb e MDBList)

Se preferir horários separados e isolar timeouts entre fontes pesadas (ainda dentro dos **3 jobs grátis** do GCP):

```powershell
gcloud scheduler jobs create http pastime-imdb `
  --location=$REGION --schedule="0 3 * * *" --time-zone="UTC" `
  --uri="https://pastime.eleonorvinicius.com/api/internal/cron/run/imdb" `
  --http-method=POST --headers="X-Cron-Secret=$CRON_SECRET" --attempt-deadline=900s

gcloud scheduler jobs create http pastime-tmdb `
  --location=$REGION --schedule="30 4 * * *" --time-zone="UTC" `
  --uri="https://pastime.eleonorvinicius.com/api/internal/cron/run/tmdb" `
  --http-method=POST --headers="X-Cron-Secret=$CRON_SECRET" --attempt-deadline=900s

gcloud scheduler jobs create http pastime-mdblist `
  --location=$REGION --schedule="0 5 * * *" --time-zone="UTC" `
  --uri="https://pastime.eleonorvinicius.com/api/internal/cron/run/mdblist" `
  --http-method=POST --headers="X-Cron-Secret=$CRON_SECRET" --attempt-deadline=900s
```

---

## 7. Atualizações futuras (re-deploy)

Sempre que alterar o código e quiser publicar uma nova versão:

```powershell
gcloud builds submit --config cloudbuild.yaml --substitutions=_REGION=$REGION,_REPO=pastime,_SERVICE=pastime
```

As variáveis de ambiente e segredos já configurados no serviço `pastime` são preservados automaticamente entre revisões.
