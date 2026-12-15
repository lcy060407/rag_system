# Spark 本地后端部署

代码基线：`lcy060407/rag_system` 的 `58a6ef1474dcbf51925c12ec4347e31ccb26a4fc`。
Spark 工作目录：`/home/chenyue/apps/rag_system`。
以上为最初部署基线；当前交付版本以代码包的 `REVISION.txt` 为准。
仓库内的定制 `raganything/` 一并保留，数据迁移见 [交接说明](handoff.md)。

## 当前部署结构

```text
客户端 -> FastAPI :8000 -> LightRAG / RAG-Anything
                             |-- MinerU 2.7.6 pipeline / CUDA
                             |-- 本地 BGE small zh v1.5 / CPU
                             |-- 本地 BGE reranker v2 m3 / CPU
                             `-- SGLang :30000 / Qwen3.8-27B-NVFP4（文本与视觉）
```

后端使用 `.venv` 与用户级 systemd 服务；推理使用独立 Docker 容器
`rag-local-llm`。两个服务只监听宿主机回环地址。图片、表格、公式、通用内容处理与
本地重排全部开启。PDF 经过真实 MinerU 解析，实体/关系抽取、视觉理解与回答均使用本地模型。

主要文件：

```text
api_server.py                         FastAPI 入口
backend/rag/factory.py                本地模型调用、超时、思考模式与建库并发
backend/rag/embedding.py              本地向量模型与设备选择
backend/rag/rerank.py                 本地交叉编码器重排、结果排序与执行计数
backend/api/health.py                 存活检查与模型就绪检查
backend/services/                    原有文档、检索、引用、会话、小测业务
backend/rag/storage.py                重建索引时保留 LightRAG 配置身份与锁
raganything/                         仓库自带的定制 RAG-Anything
deploy/start-model.sh                固定镜像 digest 的推理服务启动命令
deploy/spark.env.example              本次 Spark 配置模板
deploy/rag-backend.service            后端 systemd 用户服务
requirements-spark.lock.txt           此 ARM64 环境的完整依赖版本
scripts/smoke_local_llm.py             真实文本和 JSON 生成验证
scripts/smoke_local_rag_e2e.py         真实上传、解析、建库、问答验证
scripts/smoke_local_isolation.py       随机事实检索、跨文档隔离与无证据回答验证
scripts/smoke_local_vision.py          真实图片输入与视觉适配器验证
scripts/smoke_local_multimodal.py      图片、表格、公式 PDF 全流程与图片引用验证
scripts/smoke_local_rerank.py          真实相关性分数与排序验证
test-results/                        验收 JSON（运行产物，不提交）
uploads/ output/ rag_storage/         原文、解析结果、文档独立索引
app_data/                            SQLite 与部署基线记录
```

## 在 Spark 重建后端环境

以下命令在项目目录执行。锁文件针对 Linux ARM64 与此次 CUDA 环境，不能用于 macOS。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install uv==0.13.13
.venv/bin/uv pip install --python .venv/bin/python -r requirements-spark.lock.txt
.venv/bin/python -c 'from modelscope import snapshot_download; snapshot_download("BAAI/bge-small-zh-v1.5", local_dir=".cache/models/bge-small-zh-v1.5")'
.venv/bin/python -c 'from modelscope import snapshot_download; snapshot_download("BAAI/bge-reranker-v2-m3", local_dir=".cache/models/bge-reranker-v2-m3", allow_patterns=["*.json", "*.model", "*.safetensors"], ignore_patterns=["onnx/*"])'
cp deploy/spark.env.example .env
chmod 600 .env
mkdir -p ~/.config/systemd/user
cp deploy/rag-backend.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rag-backend
loginctl enable-linger "$USER"
```

模板中的模型路径与 service 中的项目路径针对本次账号配置；换账号时同步修改。
使用 uv 安装依赖。NVIDIA cuSPARSELt 的 ARM 包带有 `manylinux2014_sbsa`
标签，pip/uv 的依赖检查均报告平台标签不匹配；实际共享库已确认是 ARM aarch64，
PyTorch CUDA 张量运算通过。该元数据检查告警仍存在，不应将依赖检查描述为全通过，
也不要手工修改 wheel 元数据掩盖它。
MinerU 首次解析会从 ModelScope 下载解析模型。Embedding 下载后使用本地路径，
不会在每次启动时访问 Hugging Face。首次使用的 tokenizer 也可能需要下载缓存。
当前并未将所有模型下载工具改造成严格离线安装器。

## 推理服务

`deploy/start-model.sh` 使用已验证镜像 digest，挂载已有模型目录为只读，
将缓存占用比例设为 0.55、上下文设为 32768、最大同时请求数设为 2。
后端建库并发设为 2，调用与 LightRAG 外层超时均设为 900 秒，以适应共享 GPU。
`MAX_GLEANING=1` 开启额外一轮实体和关系补充抽取；`ENABLE_LLM_QUIZ=true` 开启模型出题。
文本问答设置 `CHAT_FAST_TEXT_QUERY_MODE=hybrid` 和
`CHAT_FAST_TEXT_LIVE_CITATIONS=true`，使用图检索与真实检索来源。
业务提示词通过 LightRAG 的 `user_prompt` 参数追加，保留默认模板中检索上下文的位置；
不能把普通业务提示词直接作为 `system_prompt` 覆盖检索模板，否则模型收不到证据。
原容器 `qwen38-nvfp4` 保留并停止，不能与新容器同时占用 30000 端口。

```bash
bash deploy/start-model.sh
curl http://127.0.0.1:30000/v1/models
curl http://127.0.0.1:8000/api/ready
```

实际服务模型 ID 为 `/model`，不要将模型目录名称用作 API model 参数。
本次复用 `/data/models/Qwen3.8-27B-NVFP4`，模型下载元数据的 revision 为
`482ca0f3832238542f8f5295dde86b5f22711d80`；镜像、启动参数、配置哈希和依赖版本
保存在 Spark 的 `app_data/deployment/manifest.json`，便于核对历史版本。
`local-no-auth` 是 SDK 占位字符串，不是真实认证；服务通过回环地址与 SSH 访问。
视觉适配器沿用项目的 `QWEN_*` 环境变量名称；本次 `QWEN_BASE_URL`
明确指向本机 `http://127.0.0.1:30000/v1`，`QWEN_VL_MODEL=/model`，不调用 DashScope。
视觉调用保留系统提示词、图片消息，并设置本地推理超时和关闭思考模式。

`/api/health` 表示后端存活。`/api/ready` 检查模型服务是否可达且配置模型存在，
不代表所有 PDF 已建库，也不代替实际生成测试。

## 本机访问

```bash
ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 spark
```

API 文档：`http://127.0.0.1:18000/docs`。前端如需接入，设置
`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:18000`。不要让前端直接连接模型端口。
本次部署设置 `CHAT_FORCE_MULTIMODAL=true`，所有 `/api/chat` 请求统一使用多模态；
即使旧客户端发送 `vlm_enhanced=false`，后端也会按多模态处理。
切换多模态开关后，已有的纯文本知识库需要重新处理文档，
才能加入图片描述、表格和公式索引；仅重启服务不会自动补建旧文档。

## 验证与日志

```bash
.venv/bin/python -m pytest tests -q
.venv/bin/python scripts/smoke_local_llm.py
.venv/bin/python scripts/smoke_local_rag_e2e.py uploads/signal_chap4.pdf \
  --question '文档列出的傅里叶变换 Dirichlet 收敛条件有哪些？请基于文档回答。' \
  --expect '绝对可积' --expect '有限'
.venv/bin/python scripts/smoke_local_isolation.py
.venv/bin/python scripts/smoke_local_vision.py
.venv/bin/python scripts/smoke_local_rerank.py
.venv/bin/python scripts/smoke_local_multimodal.py
journalctl --user -u rag-backend -n 100 --no-pager
docker logs --tail 100 rag-local-llm
```

端到端脚本以唯一文件名上传，不覆盖已有文档；不删除测试知识库，便于复查来源。
`test-results/local-rag-e2e.json` 保存实际处理响应、回答、来源和耗时。
只验证已持久化的文档时，使用 `--query-only --document-id <已上传文档ID>`，
并用 `--report` 指定独立报告；该报告不代表重新完成了解析和建库。
隔离测试会生成一页包含随机校验码的测试 PDF；它要求选中该文档才能找出校验码，
并验证选中傅里叶文档时明确说明没有依据，且来源不串文档。
如果首个文档使用了其他报告名称，为隔离脚本传入 `--reference-report <报告路径>`。

## 首阶段文本验收结果（2026-12-05）

- 35 项回归测试通过；真实本地模型的中文与 JSON 生成测试通过。
- 六页 `signal_chap4.pdf` 经 MinerU 解析并建立 7 个文本块、55 个实体、60 条关系。
  重启后回答 Dirichlet 条件，耗时 93.43 秒，返回 7 条 `retrieval_context` 来源，
  日志确认 `fallback_used=False`。其中 4 条来源映射到页码，其余保留块级引用。
  证据：`test-results/local-rag-query-after-restart.json`。
- 新上传的一页随机校验码 PDF 完整通过上传、解析、建库、问答、引用验证；
  处理耗时 122.63 秒，问答 45.09 秒，准确返回随机码 `LANTERN-92E69F1B`。
  证据：`test-results/local-rag-fixture.json`。
- 切换回傅里叶文档询问校验码，回答明确说明文档中没有该信息，
  来源全部属于所选文档。证据：`test-results/local-rag-isolation.json`。
- 后端服务为 active/enabled，用户 linger 已开启，推理容器运行中；
  本机 SSH 隧道的 `/api/ready` 返回 `ok=true`。

首次六页建库曾完成索引，但处理响应错误地返回 `indexing`，导致旧验收报告
`local-rag-build.json` / `local-rag-e2e.json` 的 `ok=false`。这些原始失败记录保留不改；
状态响应问题已修复，并由上述新 PDF 完整验收覆盖。后续通过报告使用独立文件名。

以上耗时来自共享 GPU 上的单次实测，不是性能承诺。
多模态验证使用独立的三页 PDF 与 `test-results/multimodal/` 报告，
不将首阶段纯文本测试算作多模态通过项。

## 多模态与重排配置

`ENABLE_MULTIMODAL`、`ENABLE_IMAGE_PROCESSING`、`ENABLE_TABLE_PROCESSING`、
`ENABLE_EQUATION_PROCESSING`、`ENABLE_FORMULA_PROCESSING`、`ENABLE_GENERIC_PROCESSING`、
`ENABLE_RERANK` 均为 `true`，未设置多模态条目数量限制。

重排使用 [BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3)，
通过现有 sentence-transformers 的 CrossEncoder 在本机 CPU 上评分。
模型只从指定本地目录加载，评分通过 sigmoid 映射到 0–1，保留候选片段原始索引并按分数排序。
单次评分输入长度上限为 1024 token、批大小 4；回答上下文仍使用原始检索片段。
模型实例在后端进程内复用，推理在工作线程执行。

`/api/rag/status` 的 `retrieval.successful_calls` 记录成功执行重排的次数；
`rerank_enabled=true` 本身不足以证明实际执行。多模态验收脚本要求每次问答后该计数增加，
且 `rerank_last_error` 为空，同时检查答案事实、来源和图片 URL。

## 最终多模态与重排验收（2026-12-05）

- 43 项回归测试通过，包括真实 LightRAG 存储集成、重排索引排序、加载失败状态，
  以及旧客户端发送 `false` 时仍强制走多模态的入口测试。
- 本地视觉模型正确识别“上方红色三角形、下方蓝色圆形”，首次探针约 5.03 秒。
- 三页 PDF 被 MinerU 实际解析为 7 个文本块、1 张图片、1 张表格和 1 个公式。
  建库形成 4 个索引块，图片、表格、公式状态均为 `processed`，处理警告和跳过条目均为 0。
  `formula_status` 和 `generic_status` 的 `skipped` 表示本次没有单独的对应输入类型；
  公式实际进入 `equation` 处理器，并非关闭公式能力。
- 本地重排探针将“法国的首都是巴黎”排在首位，分数为 0.99976；
  德国首都片段约 0.02178，无关水果片段约 0.000016。该短文本探针约 0.2 秒。
- 最终配置重启后，图片问答 57.62 秒、表格问答 38.30 秒、公式问答 74.90 秒；
  三项均通过事实、引用和实际重排检查。图片和表格的内联引用分别对应第 1 页图片和
  第 2 页表格，图片 URL 可访问；公式 `Q=7x²+13` 在 `x=3` 时返回 `Q=76`。
- 三次问答后重排成功计数依次为 2、4、6（回答检索与来源检索均参与重排），
  后端日志为 `rerank_applied=True`、`rerank_failed_fallback=false`、
  `fallback_used=False`、`answer_source_path=vlm`。完整片段的单次重排约 4 秒。

最终依据：`test-results/multimodal/query-after-restart.json`、
`test-results/multimodal/final-status.json`、`test-results/multimodal/regression-final.log`、
`test-results/local-rerank.json`。`test-results/multimodal/e2e.json` 保留此前完整建库记录：
处理 530.88 秒，当时尚未开启额外实体抽取轮次和重排；重排仅影响查询，最终查询验收
使用同一已持久化的多模态索引。新建库按当前 `MAX_GLEANING=1` 执行，不承诺同样耗时。
历史失败和修复前记录另存为 `before-*.json`，不作为最终通过依据。

会话/记忆和小测业务冒烟脚本也通过；小测脚本验证固定题目路径，不将其冒充真实模型出题验收。
生产配置的模型出题开关已开启。此次未进行高并发压力测试。

## 回滚

停止后端：`systemctl --user stop rag-backend`。
恢复原模型容器：先 `docker stop rag-local-llm`，再 `docker start qwen38-nvfp4`。
原容器配置快照保存在 Spark 的 `app_data/deployment/original-container.json`。
回滚代码前备份 `.env`、`uploads/`、`output/`、`rag_storage/` 和 `app_data/`；
不要用删除整个知识库的方式解决版本问题。

## 可恢复的流式问答

前端先调用 `POST /api/chat/requests`，提交 `request_id`、`conversation_id`、
`client_user_message_id` 以及原问答参数。后台返回 202 后独立执行，浏览器断开不会取消生成。
相同请求 ID 和相同参数只执行一次；同一 ID 携带不同参数返回 409。

- `GET /api/chat/requests/{request_id}`：读取已保存的阶段、部分正文或最终结果。
- `GET /api/chat/requests/{request_id}/events`：SSE `snapshot` 事件，包含递增 `revision`。
  重连会先返回最新完整快照，客户端按版本覆盖正文，避免重连后重复拼接。
- `GET /api/conversations/{conversation_id}/requests`：恢复该对话的请求状态。
- `GET /api/conversations/{conversation_id}/messages`：恢复后台保存的完整消息。

阶段为 `reading`（读取文档）、`retrieving`（检索重排）、`generating`（生成答案）、
`completed` 或 `failed`。请求、证据快照和部分正文保存在 `app_data/metadata.sqlite3` 的
`chat_requests` 表；完成后答案同时进入 `conversation_messages`。前端不再将旧本地消息
覆盖后台消息。提交确认丢失时，浏览器保留待确认请求并使用原 ID 重试。

生成使用真实模型 token 流。每个文档只检索一次，保存片段顺序、重排分数和页码；
模型正文、引用和图片来自同一批证据。多文档合并证据后只生成一份综合答案。
无相关图片时直接使用已有文本证据。旧 `POST /api/chat` 仍可等待完整结果，使用同一执行链。

当前任务执行器要求 **一个 Uvicorn worker**，与部署服务中的 `--workers 1` 一致。
服务进程重启会将尚未完成的请求标为失败并保留部分正文，不自动重复推理；
若答案已提交到消息表，则恢复为完成。清空或删除对话会取消对应任务。

验收时选择已解析文档，提交问题后切换到文档页，再刷新并返回对话；应看到后台真实阶段
或已有正文。可在生成中短暂断网后恢复网络，确认内容继续更新。完成后刷新，答案应仍然存在，
请求 ID 不变。流式输出改善首段可见时间，不保证整篇生成时间同步缩短。

### 本地前端预览

构建后从仓库根目录运行 `python3 scripts/serve_frontend.py`，访问 `http://127.0.0.1:3000`。
服务直接读取 `frontend/out`，发送 `Cache-Control: no-store`，避免更新构建后继续缓存旧页面。
已打开的旧页面仍需重新加载；不要以仅构建成功代替实际页面验收。
