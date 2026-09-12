# ============================================================
# 弱电智能问答系统 — 本地一键启动（零依赖模式，无需 Docker）
#
# 默认使用 SQLite + 本地文件存储，不需要 PostgreSQL / MinIO。
# 需要容器化部署（PG + pgvector + MinIO）时改用 start-docker.ps1
# ============================================================
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  弱电智能问答系统 - 本地启动（零依赖）" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# ---------- [1/5] 环境变量文件 ----------
$EnvFile = Join-Path $BackendDir ".env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
  Copy-Item (Join-Path $BackendDir ".env.example") $EnvFile
  Write-Host "[1/5] 已创建 backend/.env" -ForegroundColor Yellow
  Write-Host "      请填入 DEEPSEEK_API_KEY（问答生成需要；上传与检索不需要）" -ForegroundColor Yellow
} else {
  Write-Host "[1/5] backend/.env 已存在" -ForegroundColor Green
}

# ---------- [2/5] 虚拟环境与依赖 ----------
if (-not (Test-Path -LiteralPath $VenvPy)) {
  Write-Host "[2/5] 创建虚拟环境 backend/.venv ..." -ForegroundColor Yellow
  python -m venv (Join-Path $BackendDir ".venv")
} else {
  Write-Host "[2/5] 虚拟环境已存在" -ForegroundColor Green
}
Write-Host "      安装/校验后端依赖 ..." -ForegroundColor Yellow
Push-Location $BackendDir
& $VenvPy -m pip install --quiet --upgrade pip
& $VenvPy -m pip install --quiet -e .
Pop-Location

# ---------- [3/5] 环境自检 ----------
Write-Host "[3/5] 环境自检 ..." -ForegroundColor Yellow
Push-Location $BackendDir
& $VenvPy "scripts\check_env.py"
$envOk = ($LASTEXITCODE -eq 0)
Pop-Location
if (-not $envOk) {
  Write-Host "      ❌ 环境自检未通过，请按上方 FAIL 项处理后再启动" -ForegroundColor Red
  exit 1
}

# ---------- [4/5] 启动后端 ----------
Write-Host "[4/5] 启动后端 http://localhost:8000 ..." -ForegroundColor Yellow
Start-Process -FilePath $VenvPy `
  -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
  -WorkingDirectory $BackendDir

# 等待后端就绪
$ready = $false
for ($i = 1; $i -le 30; $i++) {
  try {
    $resp = Invoke-WebRequest -Uri "http://localhost:8000/api/health" -UseBasicParsing -TimeoutSec 2
    if ($resp.StatusCode -eq 200) { $ready = $true; break }
  } catch {}
  Start-Sleep -Seconds 1
}
if ($ready) {
  Write-Host "      后端就绪" -ForegroundColor Green
} else {
  Write-Host "      ⚠️  后端未在预期时间内就绪，请检查窗口输出" -ForegroundColor Yellow
}

# ---------- [5/5] 启动前端 ----------
Write-Host "[5/5] 启动前端 http://localhost:5173 ..." -ForegroundColor Yellow
if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir "node_modules"))) {
  Write-Host "      前端依赖未安装，执行 npm install（首次较慢）..." -ForegroundColor Yellow
  Push-Location $FrontendDir
  npm install
  Pop-Location
}
Start-Process -FilePath "npm" -ArgumentList "run", "dev" -WorkingDirectory $FrontendDir

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  ✅ 启动完成（零依赖模式）" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  前端地址: http://localhost:5173" -ForegroundColor White
Write-Host "  后端地址: http://localhost:8000" -ForegroundColor White
Write-Host "  API 文档: http://localhost:8000/docs" -ForegroundColor White
Write-Host ""
Write-Host "  数据文件: backend/data/rag.db（SQLite）" -ForegroundColor Gray
Write-Host "  首次使用请创建管理员:" -ForegroundColor Yellow
Write-Host "    cd backend" -ForegroundColor Gray
Write-Host "    .venv\Scripts\python scripts\create_admin.py --username admin --password \"Your-Str0ng-Pass\"" -ForegroundColor Gray
Write-Host "==========================================" -ForegroundColor Cyan
