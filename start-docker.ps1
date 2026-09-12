# ============================================================
# 弱电智能问答系统 — 一键启动（Docker 容器模式，可选）
#
# 说明：默认部署方式已改为本地零依赖（见 start.ps1）。
#       本脚本保留给需要 PostgreSQL + pgvector + MinIO 的部署场景。
# ============================================================
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  弱电智能问答系统 - 容器化启动" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# 检查 .env
if (-not (Test-Path (Join-Path $RootDir "backend\.env"))) {
  Write-Host "[1/4] 创建 backend/.env（从 .env.example 复制）..." -ForegroundColor Yellow
  Copy-Item (Join-Path $RootDir "backend\.env.example") (Join-Path $RootDir "backend\.env")
  Write-Host "       ⚠️  请编辑 backend/.env 填入真实的 API Key" -ForegroundColor Yellow
} else {
  Write-Host "[1/4] backend/.env 已存在" -ForegroundColor Green
}

# 容器模式需显式切回 PostgreSQL / MinIO
Write-Host "[2/4] 构建并启动所有服务..." -ForegroundColor Yellow
Write-Host "       提示：容器模式请在 backend/.env 中设置" -ForegroundColor Yellow
Write-Host "             DB_BACKEND=postgres / STORAGE_BACKEND=minio" -ForegroundColor Yellow
Set-Location $RootDir
docker-compose build
docker-compose up -d

# 等待后端就绪
Write-Host "[3/4] 等待后端就绪..." -ForegroundColor Yellow
$ready = $false
for ($i = 1; $i -le 30; $i++) {
  try {
    $resp = Invoke-WebRequest -Uri "http://localhost:8000/api/health" -UseBasicParsing -TimeoutSec 2
    if ($resp.StatusCode -eq 200) {
      Write-Host "       后端就绪" -ForegroundColor Green
      $ready = $true
      break
    }
  } catch {}
  Start-Sleep -Seconds 2
}
if (-not $ready) {
  Write-Host "       ❌ 后端启动超时，请查看日志: docker-compose logs backend" -ForegroundColor Red
  exit 1
}

# 初始化数据库
Write-Host "[4/4] 初始化数据库..." -ForegroundColor Yellow
docker-compose exec -T backend python -c "
from app.services.storage import db
db.init_vector_extension()
db.ensure_tables()
print('       数据库表创建完成')
" 2>$null

Write-Host "" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  ✅ 系统启动完成！" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  前端地址:     http://localhost:5173" -ForegroundColor White
Write-Host "  后端地址:     http://localhost:8000" -ForegroundColor White
Write-Host "  API 文档:     http://localhost:8000/docs" -ForegroundColor White
Write-Host "  MinIO 控制台: http://localhost:9001" -ForegroundColor White
Write-Host ""
Write-Host "  查看日志: docker-compose logs -f" -ForegroundColor Yellow
Write-Host "  停止:     docker-compose down" -ForegroundColor Yellow
Write-Host "==========================================" -ForegroundColor Cyan
