#!/bin/bash
# ============================================================
# 弱电智能问答系统 — 一键启动（Docker 容器模式）
# ============================================================
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "=========================================="
echo "  弱电智能问答系统 - 容器化启动"
echo "=========================================="

# 检查 .env
if [ ! -f "$ROOT_DIR/backend/.env" ]; then
  echo "[1/4] 创建 backend/.env（从 .env.example 复制）..."
  cp "$ROOT_DIR/backend/.env.example" "$ROOT_DIR/backend/.env"
  echo "       ⚠️  请编辑 backend/.env 填入真实的 API Key"
  echo "          （DEEPSEEK_API_KEY / EMBEDDING_API_KEY 等）"
else
  echo "[1/4] backend/.env 已存在"
fi

# 构建并启动所有容器
echo "[2/4] 构建并启动所有服务..."
cd "$ROOT_DIR"
docker-compose build
docker-compose up -d

# 等待服务就绪
echo "[3/4] 等待后端就绪..."
for i in $(seq 1 30); do
  if curl -s http://localhost:8000/api/health > /dev/null 2>&1; then
    echo "       后端就绪"
    break
  fi
  if [ "$i" -eq 30 ]; then
    echo "       ❌ 后端启动超时，请查看日志: docker-compose logs backend"
    exit 1
  fi
  sleep 2
done

echo "[4/4] 初始化数据库..."
docker-compose exec -T backend python -c "
from app.services.storage import db
db.init_vector_extension()
db.ensure_tables()
print('       数据库表创建完成')
" 2>/dev/null || echo "       数据库已初始化（首次启动已完成）"

echo ""
echo "=========================================="
echo "  ✅ 系统启动完成！"
echo "=========================================="
echo ""
echo "  前端地址:     http://localhost:5173"
echo "  后端地址:     http://localhost:8000"
echo "  API 文档:     http://localhost:8000/docs"
echo "  MinIO 控制台: http://localhost:9001"
echo ""
echo "  查看日志: docker-compose logs -f"
echo "  停止:     docker-compose down"
echo "=========================================="
