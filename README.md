# Tiros

Tiros 是一个给学生社群用的社交网络，每个人都有一个自己的 AI 助手 Tiro。你告诉 Tiro 想找什么样的人（比如「找一个会前端、这学期有空的人一起做心理健康 App」），Tiro 会在你所在的群里，按成员自己填写、同意被推荐的资料找人，并说明推荐理由。你同意后它才去联系对方，对方接受后你们才开始聊天。

- 线上内测地址：https://tiro.tryalook.cn （邀请制，注册需要群邀请码）
- 产品文档（PRD）：[product/README.md](product/README.md)
- 实现说明：[src/README.md](src/README.md)

## 仓库结构

```
README.md            本文件：项目简介和部署方法
src/                 全部代码
  README.md          实现说明：架构、模块、关键设计
  backend/           后端，FastAPI + SQLModel + Alembic
  frontend/          前端，React 19 + TanStack Query + Vite（手机 H5）
  app-shell/         Android / iOS 外壳（Capacitor）
  deploy/            线上部署用的 Compose、Dockerfile、发布和扩容脚本
  compose.yml        本地完整环境（PostgreSQL、Redis、后端、worker）
product/
  README.md          PRD
  user-flow.md       用户流程图
  ui/                界面截图
```

## 如何部署

### 需要准备的

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| Docker 和 Docker Compose | Docker 24 以上 | 用容器部署时 |
| Python 和 uv | Python 3.14 | 不用容器、直接跑后端时 |
| Node.js 或 Bun | Node 20 以上 | 构建前端（打包脚本用 Bun） |
| PostgreSQL + pgvector | 16 以上 | 数据库（容器方式已自带） |
| Redis | 7 | 任务队列和限流计数（容器方式已自带） |

外部服务都是可选的。不配置时用内置的假模型，能走通全部页面，只是回复是固定文本：

| 变量 | 服务 | 作用 |
| --- | --- | --- |
| `LLM_PROVIDER=openai`、`LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` | 任意 OpenAI 兼容接口，线上用 DeepSeek | Tiro 对话、找人理由、帖子供需提取 |
| `SEARCH_PROVIDER=siliconflow`、`SILICONFLOW_API_KEY` | 硅基流动 | 向量检索和重排 |
| `WEB_SEARCH_PROVIDER=bocha`、`BOCHA_API_KEY` | 博查 | Tiro 联网搜索 |
| `SMTP_*` 或 `MAIL_TRANSPORT=gmail_api` | 邮件 | 注册和找回密码的验证码；不配置时注册不要验证码 |

全部配置项和默认值在 `src/backend/app/core/config.py`。

### 方式一：本地最快跑起来（SQLite，不用 Docker）

```bash
cd src/backend
uv sync
export DATABASE_URL=sqlite:///./dev.db LLM_PROVIDER=fake WEB_SEARCH_PROVIDER=fake \
       SEARCH_PROVIDER=local TASK_QUEUE_MODE=inline ENVIRONMENT=local \
       FRONTEND_HOST=http://localhost:8000
uv run python -c "from sqlmodel import SQLModel, Session; from app.core.db import engine, init_db; import app.models; SQLModel.metadata.create_all(engine); init_db(Session(engine))"

# 构建前端，产物放到后端目录，由后端在同一个端口提供
cd ../frontend && npm ci && VITE_API_URL= npx vite build && cd ../backend
uv run uvicorn app.main:app --port 8000
```

浏览器打开 http://localhost:8000 。手机尺寸看效果最好（开发者工具切到 390×844）。

### 方式二：Docker Compose 完整环境

```bash
cd src
cp .env.example .env        # 改掉 SECRET_KEY、FIRST_SUPERUSER_PASSWORD、POSTGRES_PASSWORD，按需填上面的外部服务
docker compose up -d --build
```

`prestart` 容器启动时会自动执行数据库迁移（`alembic upgrade head`）。后端在 http://localhost:8000 。接口文档只在开发模式下打开：`.env` 里设 `FASTAPI_ENV=development`，再访问 http://localhost:8000/docs 。

### 方式三：线上服务器（我们现在的做法）

线上是一台 2 核 4 GB 的腾讯云轻量服务器，前面用 Caddy 做 HTTPS，Compose 文件是 `src/deploy/compose.tiros-hk.yml`，包含 db（PostgreSQL 18 + pgvector）、redis、prestart（迁移）、api、worker 五个服务。

1. 服务器上准备私密配置 `/opt/tiros/tiros.env`（权限 0600），变量见上表，另外设 `TASK_QUEUE_MODE=arq`、`TRUST_PROXY_HEADERS=true`、`FRONTEND_HOST=https://你的域名`。
2. 开发机打包：`bash src/deploy/pack-release.sh`，会构建前端，并把当前代码和前端产物打成 `tiros-release.tar.gz`。
3. 把包传到服务器 /tmp，执行 `bash /opt/tiros/release/deploy/server/release.sh /tmp/tiros-release.tar.gz`（第一次部署时先把这个脚本单独拷过去）。脚本会先备份数据库，再构建镜像、切换版本、等健康检查通过；上一版保留，用于回滚。
4. 反向代理把域名转到 api 容器的 8000 端口（Caddy 片段示例见 `src/deploy/`）。
5. 可选：`src/deploy/server/tiros-autoscale.service` 按服务器内存和 CPU 自动调整 worker 数量；`src/deploy/server/backup.sh` 配合 systemd 定时器每天备份。

可选：设 `TIROS_ASSET_BASE` 后，前端静态文件从对象存储加载（`src/deploy/server/cos_sync.py` 负责上传），服务器只处理接口请求。

### 跑测试

```bash
cd src/backend && DATABASE_URL=sqlite:///./test.db uv run pytest -q
cd src/frontend && npx tsc --noEmit -p .
```

## 许可

代码基于 [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template)（MIT）开发，见 [LICENSE](LICENSE)。
