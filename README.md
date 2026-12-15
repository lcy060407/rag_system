# rag_system

面向教学场景的多模态 RAG 系统，使用 FastAPI 后端与 Next.js 前端。
当前 Spark 部署通过 Docker 中的本地 Qwen 模型完成文本生成与视觉理解，
MinerU 负责 PDF 解析，LightRAG / RAG-Anything 负责文档索引与检索，
本地 BGE 模型负责 embedding 与 rerank。图片、表格、公式、通用内容处理和重排全部开启。

部署路径、模型版本、配置和真实验收记录见 [Spark 部署指南](docs/spark_local.md)。
旧 Streamlit 入口已移除，需要参考历史实现时可查 Git 历史。

**交接给合作者请先阅读 [交接与数据恢复](docs/handoff.md)。** 代码包与数据包需要一起交付；
仅克隆 Git 不会包含已解析文档、索引和历史记录。

## 目录

```text
api_server.py          FastAPI 入口
backend/
  api/                 HTTP 路由
  services/            文档、检索、引用、会话、记忆、画像、小测业务
  rag/                 模型适配、embedding、rerank、索引与就绪检查
  storage/             SQLite 持久化
  prompts/             业务提示词
  core/                路径、标识与运行状态
raganything/           本仓库定制的 RAG-Anything 处理链
frontend/              Next.js UI、交互、引用展示与 API 调用
deploy/                Spark 环境模板、模型启动脚本、systemd 服务
scripts/               模型、RAG、多模态、重排与业务冒烟测试
tests/                 Python 回归测试
docs/                  部署与功能说明
examples/              保留的图片、Office、文本格式手动测试
pyproject.toml         Python 构建与包元数据
requirements.txt       直接运行依赖；pyproject 从此文件读取
requirements-spark.lock.txt  已验证 Spark 环境的完整版本快照
uploads/               上传的原始 PDF；保留现有测试样本
output/                文档解析结果（运行产物）
rag_storage/           按文档隔离的向量、图谱与缓存（运行产物）
app_data/              SQLite 数据与部署记录（运行产物）
test-results/          测试报告（运行产物）
```

旧云模型演示入口和上游 PyPI 发布流程已移除。`docs/` 中的核心库说明仅供开发参考，
本应用以 `api_server.py` 和 `frontend/` 为入口。上游 RAG-Anything 的署名与许可证保留。

## 使用已部署的 Spark 后端

后端工作目录为 `/home/chenyue/apps/rag_system`，由用户级 systemd 服务管理。
在本机建立 SSH 隧道：

```bash
ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 spark
```

API 文档：<http://127.0.0.1:18000/docs>。后端与模型服务仅监听 Spark 回环地址。
本机前端在 `frontend/.env.local` 中设置：

```env
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:18000
```

启动前端：

```bash
cd frontend
npm ci
npm run dev
```

打开 <http://localhost:3000>。前端只调用后端 API，不保存模型、embedding、向量库或数据库密钥。
若后端在本机 8000 端口运行，将 API 地址改为 `http://127.0.0.1:8000`。

## 部署与配置

在 Spark 重建服务，请按 [Spark 部署指南](docs/spark_local.md) 安装环境与本地模型，
使用 `deploy/spark.env.example` 创建 `.env`。不要覆盖已有部署的 `.env`。
`requirements-spark.lock.txt` 是 Linux ARM64 / CUDA 环境快照，不能直接用于 macOS；
其中保留的历史环境依赖不代表应用仍使用旧 Streamlit 入口。
本地部署统一使用 `deploy/spark.env.example`。

后端入口始终为：

```bash
.venv/bin/uvicorn api_server:app --host 127.0.0.1 --port 8000
```

上传 PDF 后需要完成解析和建库，问答只检索所选文档的独立索引。
切换多模态配置后，旧纯文本索引需要重新处理文档才能包含视觉内容。
回答返回检索来源、可映射的页码和相关图片；来源是检索证据，不代表逐句事实核验。

## 验证

在 Spark 项目目录运行后端回归测试与真实模型验收：

```bash
.venv/bin/python -m pytest tests -q
.venv/bin/python scripts/smoke_local_llm.py
.venv/bin/python scripts/smoke_local_vision.py
.venv/bin/python scripts/smoke_local_rerank.py
.venv/bin/python scripts/smoke_local_multimodal.py
```

多模态脚本生成独立测试 PDF，验证上传、解析、建库、图片/表格/公式问答、引用与实际重排计数。
报告写入 `test-results/`，测试文档保留以便复查。更多参数与文档隔离测试见部署指南。

前端修改后运行：

```bash
cd frontend
npm run lint
npm run build
```

快速检查后端：

```bash
curl http://127.0.0.1:18000/api/health
curl http://127.0.0.1:18000/api/ready
curl http://127.0.0.1:18000/api/rag/status
```

`health` 检查进程存活，`ready` 检查模型服务可达且配置模型存在；二者不代替真实生成与建库测试。
运行数据、模型缓存和索引不属于废弃代码，清理代码时不应删除。
