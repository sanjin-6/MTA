# 内控审计访谈智能化工具（MVP）

基于 Streamlit、FastAPI、FunASR、OpenAI Structured Outputs 与 openpyxl 的内控审计访谈工作流：

1. 上传 MP3/WAV/M4A 录音与 `.xlsx` RCM 工作簿。
2. FFmpeg 先将上传录音统一转换为 16 kHz、单声道、16-bit PCM WAV，再由本地 FunASR 识别和分离说话人；支持全局重命名、逐字稿校对及提取播放选中的访谈音频片段。
3. 通过 OpenAI GPT-4o 或阿里云百炼通义千问 Max 对照控制目标生成走访记录、控制频率、控制差距、缺陷及带时间戳的访谈引用。
4. 将分析结果回填至原工作簿 H/K 列，保持其余工作簿结构和样式，并为缺陷单元格添加淡红色高亮。

修改访谈逐字稿或更换 RCM/录音后，先前的分析结果和导出文件会失效，需重新分析后再导出。导出工作簿由用户在“导出底稿”页显式触发，避免页面刷新时重复生成。

## 环境准备

需要 Python 3.10 或更新版本。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

语音转写使用可选的 FunASR、PyTorch 与 torchaudio CPU 依赖。默认从本地 `D:\models` 加载模型，并强制使用 CPU 推理（不使用 AMD GPU）：

| 模型 | 默认目录 |
| --- | --- |
| SenseVoice | `D:\models\SenseVoice` |
| FSMN-VAD | `D:\models\fsmn-vad` |
| CAM++（说话人） | `D:\models\campplus` |

如模型目录不同，可在启动 API 前覆盖 `AUDIT_ASR_MODEL`、`AUDIT_VAD_MODEL`、`AUDIT_SPEAKER_MODEL` 环境变量。安装 FunASR 依赖：

```powershell
python -m pip install -r requirements-asr.txt
```

ASR 前预处理和片段提取都需要在运行 FastAPI 的进程 `PATH` 中能找到 `ffmpeg.exe`。刚修改 FFmpeg 环境变量后，请重启 API 服务。

默认使用 OpenAI GPT-4o。配置百炼通义千问 Max 时，将以下变量设置在启动 FastAPI 的 PowerShell 窗口中：

```powershell
$env:AUDIT_LLM_PROVIDER = "qwen"
$env:DASHSCOPE_API_KEY = "your-dashscope-api-key"
$env:QWEN_MODEL = "qwen-max"
```

百炼兼容 API 地址默认使用中国内地 `https://dashscope.aliyuncs.com/compatible-mode/v1`。如使用其他地域或业务空间专属地址，可设置 `DASHSCOPE_BASE_URL`；API Key 必须与所选地域匹配。可切回 OpenAI：设置 `AUDIT_LLM_PROVIDER` 为 `openai`，配置 `OPENAI_API_KEY`；可选用 `OPENAI_MODEL` 和 `OPENAI_BASE_URL` 指定模型和兼容 API 地址。API Key 只从环境变量读取，不应写入仓库文件。修改模型配置后重启 FastAPI。

## 启动

在两个 PowerShell 窗口中从项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Streamlit 默认连接 `http://127.0.0.1:8000`。如 API 部署在其他地址，可在启动 Streamlit 前设置 `AUDIT_API_URL`。

RCM 解析会在工作簿中查找 `Control objective` 表头，并读取可选的 `Key Procedure` 列。导出按技术方案要求写入 H（走访记录）、I（控制差距）、J（缺陷）及 K（引用）；目标编号从其列值的开头提取。缺少目标编号、目标重复或模型返回目标不完整时会显示错误，不会导出部分分析结果。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest
```
