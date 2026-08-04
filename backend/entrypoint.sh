#!/bin/bash
# 启动前自动初始化数据库
python -c "
from app.services.storage import db
print('[entrypoint] 初始化数据库表和向量扩展...')
db.init_vector_extension()
db.ensure_tables()
print('[entrypoint] 数据库准备就绪')
"

# 启动 uvicorn
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
