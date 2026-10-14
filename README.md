# MTA 智能审计工作台

MTA 使用 **React 19 + TypeScript + Tailwind CSS** 单页工作台和 **FastAPI** 本地后端，支持：

1. 上传 MP3/WAV/M4A 访谈录音与 `.xlsx` RCM 工作簿。
2. 后端以异步任务运行 FunASR，并通过 SSE 推送 FFmpeg 预处理、模型推理和转录阶段。
3. 使用波形时间轴定位音频片段，逐句校对转录文本，并全局映射说话人身份。
4. 可选择调用已配置的 LLM 进行术语与识别错误校对；校对时会在浏览器再次提示，只有文本可能被修改，时间戳和说话人由后端校验并保持不变。
5. 按 RCM 控制目标生成走访记录和缺陷分析，允许审计人员编辑并逐项确认后，回填导出原始 Excel 工作簿。

录音由本机的 FunASR CPU 模型识别，不发送给 LLM。使用 AI 术语校对或 RCM 分析时，逐字稿文本会发送至所配置的 OpenAI 或阿里云百炼兼容服务；RCM 工作簿和原始录音不会发送到该服务。所有 AI 结果都需要审计人员核验。

修改录音、RCM 工作簿、逐字稿或说话人映射后，旧的 RCM 分析会失效。Excel 导出只有在每个控制目标都由审计人员确认后才可执行。

## 环境准备

需要 Python 3.10 或更新版本、Node.js 20.19+（建议安装 LTS）和可在 FastAPI 进程 `PATH` 中调用的 FFmpeg。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

语音模型从本机加载并强制使用 CPU 推理（不使用 AMD GPU）：

| 模型 | 默认目录 |
| --- | --- |
| SenseVoice | `D:\models\SenseVoice` |
| FSMN-VAD | `D:\models\fsmn-vad` |
| CAM++（说话人） | `D:\models\campplus` |

如模型目录不同，可在启动 API 前覆盖 `AUDIT_ASR_MODEL`、`AUDIT_VAD_MODEL`、`AUDIT_SPEAKER_MODEL` 环境变量。安装可选 ASR 依赖：

```powershell
python -m pip install -r requirements-asr.txt
```

ASR 前的音频预处理以及音频片段播放需要 FFmpeg。安装或修改 FFmpeg 环境变量后，请重启 FastAPI。

## 配置 LLM

默认提供商由 `AUDIT_LLM_PROVIDER` 控制。使用百炼通义千问 Max 时，在启动 FastAPI 的 PowerShell 窗口中设置：

```powershell
$env:AUDIT_LLM_PROVIDER = "qwen"
$env:DASHSCOPE_API_KEY = "your-dashscope-api-key"
$env:QWEN_MODEL = "qwen-max"
```

百炼兼容 API 地址默认使用中国内地 `https://dashscope.aliyuncs.com/compatible-mode/v1`。如使用其他地域或业务空间专属地址，可设置 `DASHSCOPE_BASE_URL`；API Key 必须与所选地域匹配。切换到 OpenAI 时，设置 `AUDIT_LLM_PROVIDER` 为 `openai` 并配置 `OPENAI_API_KEY`；可选使用 `OPENAI_MODEL` 和 `OPENAI_BASE_URL`。API Key 只从环境变量读取，不要写入或提交到仓库文件。修改配置后重启 FastAPI。

## 本地开发启动

在两个 PowerShell 窗口中从仓库根目录启动。

窗口一（后端）：

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8001
```

窗口二（前端）：

```powershell
Set-Location .\frontend
npm ci
npm run dev
```

打开 Vite 显示的本地地址（默认 `http://127.0.0.1:5173`）。前端开发服务器会将 API 与 SSE 请求代理到 `http://127.0.0.1:8001`。使用 8001 是为了避免与机器上可能已运行的旧版 MTA API（通常占用 8000）冲突；前端需连接包含 `/jobs/transcription` 路由的当前 FastAPI 服务。

## 构建与单服务运行

在 `frontend` 目录安装依赖并构建，然后回到仓库根目录启动 FastAPI。FastAPI 会从 `frontend/dist` 提供 SPA：

```powershell
Set-Location .\frontend
npm ci
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

打开 `http://127.0.0.1:8001`。未生成 `frontend/dist` 时，API `/` 会明确提示先构建前端。

## API 与工作簿说明

- `POST /jobs/transcription` 创建异步语音转录任务；通过 `GET /jobs/{job_id}/events` 接收 SSE 进度，通过 `GET /jobs/{job_id}` 查询当前状态。
- `POST /transcript/correct` 可选地校对逐字稿文本。接口拒绝模型更改片段数量、说话人或时间戳。
- RCM 解析查找工作簿中的 `Control objective` 和 `Key Procedure` 表头。
- 导出按工作簿布局回填 H（走访记录）、I（控制差距）、J（缺陷）和 K（引用），保留其余原始工作簿结构；缺陷单元格会添加淡红色标记。
- RCM 目标缺失、重复或分析结果不完整时不会导出部分底稿。

旧 Streamlit 页面文件保留用于兼容和回退；新的 React 工作台是推荐使用界面。

## 测试与构建

在仓库根目录运行 Python 测试：

```powershell
.\.venv\Scripts\python.exe -m pytest
```

在 `frontend` 目录运行前端单元测试和生产构建：

```powershell
npm test
npm run build
```
