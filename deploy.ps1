# Cloud Run 배포 스크립트 (PowerShell)
# deploy.py를 실행하여 배포를 자동화합니다.

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Cloud Run 배포 자동화" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# Python이 설치되어 있는지 확인
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "❌ 오류: Python이 설치되어 있지 않습니다." -ForegroundColor Red
    exit 1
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
