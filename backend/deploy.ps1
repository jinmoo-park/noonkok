# deploy.ps1 - GEMINI_API_KEY는 환경 변수 또는 backend/.env에서 설정
$PROJECT_ID = "jinmoo-1d59a"
$SERVICE_NAME = "jinmoo"
$REGION = "asia-northeast3"
$GEMINI_API_KEY = $env:GEMINI_API_KEY
if (-not $GEMINI_API_KEY) {
    Write-Host "오류: GEMINI_API_KEY 환경 변수를 설정하거나 backend/.env에 넣어주세요." -ForegroundColor Red
    exit 1
}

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