# Cloud Run 배포 스크립트 (PowerShell)
# deploy.py를 실행하여 배포를 자동화합니다.

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Cloud Run 배포 자동화" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# gcloud CLI가 설치되어 있는지 확인
$gcloudCmd = Get-Command gcloud -ErrorAction SilentlyContinue
if (-not $gcloudCmd) {
    Write-Host "❌ 오류: gcloud CLI가 설치되어 있지 않습니다." -ForegroundColor Red
    Write-Host "   https://cloud.google.com/sdk/docs/install 에서 설치하세요." -ForegroundColor Yellow
    exit 1
}

# Python이 설치되어 있는지 확인
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "❌ 오류: Python이 설치되어 있지 않습니다." -ForegroundColor Red
    exit 1
}

# Google 계정 인증 확인 및 로그인
Write-Host "`n🔐 Google 계정 인증 확인 중...`n" -ForegroundColor Yellow
$currentAccount = gcloud auth list --filter=status:ACTIVE --format="value(account)" 2>$null

if ($LASTEXITCODE -ne 0 -or -not $currentAccount) {
    Write-Host "⚠️  인증된 계정이 없습니다. 브라우저에서 로그인합니다." -ForegroundColor Yellow
    Write-Host "   계정: jinmoo@utomo.co.kr`n" -ForegroundColor Cyan
    gcloud auth login jinmoo@utomo.co.kr
    
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ 인증 실패" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "✅ 현재 인증된 계정: $currentAccount" -ForegroundColor Green
    
    # 원하는 계정과 다르면 재인증
    if ($currentAccount -ne "jinmoo@utomo.co.kr") {
        Write-Host "⚠️  다른 계정이 인증되어 있습니다. 재인증합니다." -ForegroundColor Yellow
        gcloud auth login jinmoo@utomo.co.kr
        
        if ($LASTEXITCODE -ne 0) {
            Write-Host "❌ 인증 실패" -ForegroundColor Red
            exit 1
        }
    }
}

# deploy.py 실행
Write-Host "`n🚀 배포 스크립트 실행 중...`n" -ForegroundColor Green
python deploy.py

if ($LASTEXITCODE -eq 0) {
    Write-Host "`n✅ 배포 완료!" -ForegroundColor Green
} else {
    Write-Host "`n❌ 배포 실패" -ForegroundColor Red
    exit $LASTEXITCODE
}
