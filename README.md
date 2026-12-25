# 企业知识库与 AI 数据分析平台 v1.1.0

一个基于 **FastAPI + RAG** 的企业知识库问答平台：
上传文档 → 自动切块 → 向量化 → 检索 → 大模型问答（带来源）。

## 功能

- 用户注册 / 登录（JWT），角色权限（admin / user）
- CSV 上传 → Python 清洗 → SQLite 入库 → SQL 查询 / 统计
- 知识库：.txt / .md / .pdf 上传，自动切块、向量化、存入 SQLite
- 问答：检索最相关片段（余弦相似度）+ 智谱 GLM 生成回答，返回来源
- 日志：`app.log` 记录每个请求（方法、路径、状态码、耗时）
- 自动化测试：pytest（清洗逻辑、登录、权限、上传）

## 技术栈

| 模块 | 技术 |
|---|---|
| 后端 | FastAPI + Uvicorn |
| 数据处理 | pandas |
| 数据库 | SQLite |
| 鉴权 | JWT（PyJWT），密码 PBKDF2 哈希 |
| 大模型 | 智谱 GLM（OpenAI 兼容接口） |
| 向量检索 | embedding-3 + 余弦相似度（当前用 SQLite 存向量，MVP 简化） |
| 测试 | pytest + TestClient |
| 部署 | Docker / docker-compose |

## 目录结构

```
.
├── app.py                # FastAPI 应用（用户、数据接口、知识库接口、日志、权限）
├── rag.py                # RAG 核心：切块、向量化、检索、调用大模型
├── test_app.py           # pytest 测试
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── samples/              # 示例文件（可直接用于接口测试）
│   ├── people.csv
│   └── knowledge_demo.txt
├── data/                 # 运行时数据（已 gitignore）
│   ├── people.db
│   └── people_clean.csv
├── scripts/
│   └── learning_pipeline.py   # 最开始的数据清洗 / SQL 练习脚本
├── .env.example          # 环境变量模板（复制成 .env 填 key）
└── .env                  # 本地环境变量（已 gitignore）
```

## v1.1 升级说明

- 启动时读取 SECRET_KEY（至少32字符）和 ADMIN_PASSWORD（至少12字符）。切换密钥后需重新登录。启动时按配置同步内置 admin 密码，旧版其他账号统一恢复为普通用户。注册只接受 username 和 password。
- /upload 接受最多 5 MiB 的 UTF-8 CSV，字段为 id、name、age、city。id 为非负整数，姓名与城市必填。年龄范围 0–150，部分空值用去重后的批内均值填补，全空退回。完全重复行合并，批内同号不同记录返回 422。
- 导入按事务追加。已有 ID 冲突返回 409，整批回滚。重复导入示例也会返回 409。练习脚本使用 data/practice.db 和 data/practice_people.csv。
- 旧库如曾导入非标准列，请先备份并核对 people 表包含 id、name、age、city、age_group。

## 快速开始

### 1. 配置环境变量

复制 `.env.example` 为 `.env`，填入智谱 API Key 和两个独立的随机值。可执行两次 `python -c "import secrets; print(secrets.token_urlsafe(36))"` 分别生成。

```
SECRET_KEY=
ADMIN_PASSWORD=
ZHIPU_API_KEY=你的key
ZHIPU_CHAT_MODEL=glm-4-flash
ZHIPU_EMBED_MODEL=embedding-3
```

### 2. 本地运行

```bash
pip install -r requirements.txt
uvicorn app:app --reload
```

打开 <http://127.0.0.1:8000/docs>

管理员用户名为 `admin`，密码见本地 `.env` 的 `ADMIN_PASSWORD`。

测试：`POST /upload` 选 `samples/people.csv`，`POST /knowledge/upload` 选
`samples/knowledge_demo.txt`，然后 `POST /chat` 提问。

### 3. Docker 运行

```bash
docker compose up --build
```

同样访问 <http://127.0.0.1:8000/docs>。管理员使用同一份环境配置。

端口冲突时可用 `APP_PORT` 换端口，例如 `APP_PORT=8020 docker compose up -d`
（PowerShell：`$env:APP_PORT=8020; docker compose up -d`）。

如果国内网络拉不动 Docker Hub 的基础镜像，可以用镜像源：

```bash
docker pull docker.m.daocloud.io/library/python:3.12-slim
docker tag docker.m.daocloud.io/library/python:3.12-slim python:3.12-slim
docker compose up --build
```

## 接口

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | `/` | 无 | 健康检查 |
| POST | `/register` | 无 | 注册用户 |
| POST | `/login` | 无 | 登录，返回 JWT |
| POST | `/upload` | admin | 上传 CSV → 清洗 → 入库 |
| GET | `/people` | 登录 | 查询数据 |
| GET | `/stats` | 登录 | 按城市统计 |
| POST | `/knowledge/upload` | admin | 上传知识库文档（txt/md/pdf） |
| POST | `/chat` | 登录 | RAG 问答 |

## RAG 流程

```
文档 → chunk_text() 切块 → embed() 向量化 → 存入 knowledge_chunks 表
问题 → 向量化 → 余弦相似度检索 top_k → 拼 prompt → GLM 回答 + 来源
```

## 测试

```bash
pytest -q
```

覆盖：数据清洗（去重、缺失值、年龄分组）、未登录拦截、注册登录、普通用户无权上传、管理员上传。

## 已知简化 / 后续可做

- 向量检索目前是 SQLite + 暴力余弦相似度，数据量大时可换成 pgvector / Chroma / FAISS
- 没有做流式输出（SSE）
- 没有做更细的权限（如按文档/部门隔离）
- 前端只有 FastAPI 自带的 /docs
