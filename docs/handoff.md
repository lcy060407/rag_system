# 合作者交接与已解析数据复用

## 交付内容

将本次生成的 `handoff/rag-system-handoff-20261206.zip` 整包交给合作者。
解压后包含：

```text
START_HERE.md          本说明的副本
REVISION.txt           代码提交版本
SHA256SUMS             文件完整性校验值
source/                当前应用代码、依赖锁文件、测试、部署模板、设计 skill
runtime-data.zip       原始 PDF + MinerU 解析结果/图片 + LightRAG 索引 + SQLite
reports/local/         本机保留的历史测试报告及题目质量验收结果
reports/spark/         Spark 上的测试报告
reports/document-inventory.json  数据快照时各文档的真实状态
reports/handoff-validation.json  异地目录恢复后的验证结果
reports/handoff-pytest.log       交付代码的后端回归结果
```

代码是当前 Next.js + FastAPI 版本。保留 `backend/`、定制 `raganything/`、
`frontend/`、所有 `tests/` 和业务冒烟测试脚本、三份原始测试 PDF，
以及 `examples/` 中的三个格式测试。小测服务中被后续同名函数覆盖的
七个重复定义已删除，只保留实际生效的实现。旧上游演示入口、旧云模型环境模板、
重复上游 README/配图与 PyPI 自动发布流程已删除；旧实现可在原仓库 Git 历史查找。

数据包保留会话、画像、记忆、题目及作答历史，供合作者复现。
`.env`、旧部署配置备份、SSH 凭据、虚拟环境、node_modules、构建缓存和模型权重不在包内。
该包是项目交接资料，不会由本工具上传或发布到 GitHub。

## 最快开始：继续使用现有 Spark 后端

合作者获得 Spark 访问权限后，沿用服务 `/home/chenyue/apps/rag_system` 即可。
不要覆盖其 `.env` 或运行数据，也不要重复解析已就绪文档。

```bash
ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 spark
```

在代码包的 `source/frontend/.env.local` 写入：

```env
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:18000
```

```bash
cd source/frontend
npm ci
npm run dev
```

访问 `http://127.0.0.1:3000`。`spark` 是当前开发者的 SSH 别名，合作者需按自己的账号设置。

## 在新目录恢复已有数据

先解压代码，保持新项目尚未启动。进入 `source/`，运行：

```bash
python3 scripts/handoff_data.py restore ../runtime-data.zip
```

恢复工具只依赖 Python 标准库。它会校验 SHA-256，恢复原始 PDF、解析文件、
向量/图谱/缓存和 SQLite，并将 Spark 项目绝对路径替换为当前项目路径。
文档 ID、图片 ID、已有向量和图谱身份保持不变。目标目录已有 `output/`、
`rag_storage/` 或 `app_data/` 时会拒绝恢复，避免覆盖现有知识库。
代码包自带的同内容 PDF 可以共存；不同内容的同名 PDF 会被拒绝覆盖。

然后按照 [Spark 部署指南](spark_local.md) 安装 Python 依赖并配置模型。
复制 `deploy/spark.env.example` 为 `.env`，调整账号、模型目录、设备与服务路径。
恢复快照无需运行 `/process`，也无需调用上传或建库脚本。

要复用向量，embedding 必须继续使用 **BAAI/bge-small-zh-v1.5、512 维**。
保留多模态、所有模态处理和 rerank 开关；现有部署使用本地 BGE reranker v2 m3。
模型权重仍位于 Spark 的 `.cache/models/` 及 `/data/models/Qwen3.8-27B-NVFP4`。
迁到另一台主机需要另行复制/下载模型或连接有权限访问的模型服务；数据包不是离线模型安装包。
`requirements-spark.lock.txt` 适用于已验证的 Linux ARM64/CUDA 环境，不能直接安装到 macOS。

从新项目目录启动单 worker 后端：

```bash
source .venv/bin/activate
.venv/bin/uvicorn api_server:app --host 127.0.0.1 --port 8000 --workers 1
```

必须激活环境，使 `mineru` 命令在 `PATH` 中可见；即便复用索引，初始化也会检查解析器安装。
部署为 systemd 服务时，沿用服务模板中的虚拟环境 `PATH` 配置。

前端改为连接 `http://127.0.0.1:8000`。在文档页直接选择“可提问”文档。
不要点击“解析/更新知识库”；该操作用于主动重建。解析缓存的键含原始路径，
即使解析结果保留，主动重建仍可能重新执行解析。

## 本次保留的文档

快照有 7 份原始 PDF，其中 5 份已就绪：

- `RAG_test1.pdf`：当前学科问答与小测主要材料。
- `multimodal_1796458787184274267.pdf`：图片、表格、校准公式验收材料。
- `smoke_1796442538698847484.pdf`：傅里叶变换材料的已建库副本。
- `smoke_1796445074576000078.pdf`：随机事实检索测试。
- `smoke_1796464194254133420.pdf`：隔离检索测试。

`7.4 达朗贝尔公式     定解问题.pdf` 和 `signal_chap4.pdf` 原本处于待解析状态，
保留原文件，但不能将它们描述为已建库。傅里叶测试可直接选择上面的已建库副本。

## 测试与复现

本次在 Spark 的另一个全新项目目录恢复快照，验证了 7 份原文、5 份就绪索引、
28 张图片访问和已有会话读取。使用真实本地模型对多模态材料提问，得到 `Q=76`，
引用和重排正常；解析器调用为 0，63 个解析产物的哈希未变化。
后端 110 项回归、前端 lint/build 及 4 项回答显示测试通过。
这验证的是现有数据迁移复用；两份原本未解析的 PDF 不在“无需解析即可提问”的范围内。

恢复工具回归不依赖 GPU 或模型：

```bash
python3 -m unittest discover -s tests -p handoff_data_test.py -v
```

后端环境就绪后：

```bash
.venv/bin/python -m pytest tests -q
.venv/bin/python scripts/smoke_memory_e2e.py
.venv/bin/python scripts/smoke_quiz_e2e.py
.venv/bin/python scripts/smoke_local_llm.py
.venv/bin/python scripts/smoke_local_rerank.py
```

真实模型出题测试复用已有学习回答，在临时数据库中生成题目，不重建知识库：

```bash
.venv/bin/python scripts/smoke_quiz_live.py \
  --conversation-id e771c606-9896-4c6a-83a2-1abaab974f9a \
  --types single multi judge fill calc --count 5
```

题型枚举以 `backend/schemas.py` 为准。`smoke_quiz_e2e.py` 是固定输入业务回归，
真实模型质量记录见 `reports/local/quiz-stability/`。历史报告也保留失败样本，
不能把“报告存在”当作测试通过。上传/建库型脚本如 `smoke_local_multimodal.py` 和
`smoke_local_rag_e2e.py` 会创建新文档、重新解析；仅在需要验证建库链路时运行。

前端检查：

```bash
cd frontend
npm ci
npm run lint
npm run build
node --test tests/answerDisplay.test.mjs
```

## 后续更新数据快照

等待正在进行的问答、出题和文档处理完成后，停止后端写入，再导出。
数据导出不包含 `.env` 或 `app_data/deployment/` 历史部署备份。

```bash
systemctl --user stop rag-backend
trap 'systemctl --user start rag-backend' EXIT
.venv/bin/python scripts/handoff_data.py export /tmp/runtime-data-new.zip --backend-stopped
systemctl --user start rag-backend
trap - EXIT
```

文件需使用新名字，工具不会覆盖既有快照。导出必须与代码版本一同标记，
保留最新测试报告；通过恢复工具迁移数据，不要只复制 SQLite 或只复制向量文件。
