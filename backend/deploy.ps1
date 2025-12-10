# deploy.ps1
$PROJECT_ID = "jinmoo-1d59a"
$SERVICE_NAME = "jinmoo"
$REGION = "asia-northeast3"
$GEMINI_API_KEY = "AIzaSyAxOuEOFztXGlH05HjujNoj261d-Y3ShMY"

Write-Host "Building Docker image..." -ForegroundColor Green
gcloud builds submit --tag gcr.io/$PROJECT_ID/$SERVICE_NAME

Write-Host "Deploying to Cloud Run..." -ForegroundColor Green
gcloud run deploy $SERVICE_NAME `
  --image gcr.io/$PROJECT_ID/$SERVICE_NAME `
  --platform managed `
  --region $REGION `
  --allow-unauthenticated `
  --memory 4Gi `
  --timeout 600 `
  --port 8080 `
  --set-env-vars GEMINI_API_KEY=$GEMINI_API_KEY

Write-Host "Deployment complete!" -ForegroundColor Green