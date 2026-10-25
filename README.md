# MTA 智能审计工作台

MTA 使用 **React 19 + TypeScript + Tailwind CSS** 单页工作台和 **FastAPI** 本地后端，支持：

1. 一次选择或分批添加多段 MP3/WAV/M4A 访谈录音；每段音频分别转录，并保留其独立时间戳和来源标识。
2. 后端以异步任务逐段将标准化音频上传至讯飞 LFASR 公有云，等待转写及说话人角色分离结果，并通过 SSE 推送进度。
3. 在录音来源切换器中播放对应音频，逐句校对转录文本，并映射每段录音内的说话人身份。
4. 转录完成后再单独上传并读取 `.xlsx` RCM 工作簿；可以重新上传上一轮导出的 Excel，让新访谈结果在工作簿中追加而不覆盖先前分析。
5. 按 RCM 控制目标生成走访记录和缺陷分析，诊断以异步任务运行并实时显示阶段和用时；长逐字稿和大量控制目标会自动分批分析，再合并各批结果及录音证据。独立溯源页允许编辑或删除结论；悬停结论可查看全部关联录音的对话上下文并播放对应时间段。表格页仅展示保留的归类结果，可直接导出 Excel，无需逐项确认。

FFmpeg 在本机将音频标准化为 16 kHz 单声道 WAV；标准化后的完整音频随后上传至讯飞 LFASR 公有云进行异步转写和说话人角色分离。LFASR 返回的文本、说话人和毫秒时间戳会作为同一片段映射至逐字稿。使用 AI 术语校对或 RCM 分析时，逐字稿文本会发送至所配置的 Qwen 或 OpenAI 兼容服务；默认 Qwen 文本模型为 Qwen3.5-Plus。RCM 工作簿不会发送给 LLM 服务。上传前请确认已获准将录音与逐字稿发送到所配置的云服务，并核实服务地域、隐私和数据保留要求。讯飞文档注明角色分离功能仍属测试效果，所有 AI 结果及说话人编号都需要审计人员核验。
若已登记声纹，MTA 会从每位 LFASR 说话人的最长片段中截取最多 12 秒，发送至讯飞声纹 1:N 接口查询一个候选身份。候选姓名和相似度不会自动覆盖逐字稿中的匿名说话人编号，必须由审计人员确认。录音与声纹样本属于敏感生物识别信息；仅登记取得本人授权的样本，并在使用前确认组织政策、适用法律和讯飞服务条款允许该用途。讯飞 LFASR 与声纹服务分别处理数据；删除 MTA 档案会同步请求删除讯飞侧对应特征。

修改录音、RCM 工作簿、逐字稿或说话人映射后，旧的 RCM 分析会失效。导出仅写入保留的结论；删除的结论不会覆盖或清除工作簿中已有的内容。开始新一轮访谈时，请重新上传上一轮导出的 Excel；系统识别工作簿中的导出历史并将本轮结果追加为新的访谈批次。分析证据以录音来源 ID 和录音内时间范围绑定；独立溯源页会尽量提供引用前后的对话轮次供回听。

## 环境准备

需要 Python 3.10 或更新版本、Node.js 20.19+（建议安装 LTS）和可在 FastAPI 进程 `PATH` 中调用的 FFmpeg。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

配置讯飞开放平台的 LFASR 服务凭证：

```powershell
$env:XFYUN_APP_ID = "your-iflytek-app-id"
$env:XFYUN_API_SECRET = "your-iflytek-lfasr-secret"
$env:XFYUN_VOICEPRINT_API_KEY = "your-iflytek-voiceprint-api-key"
$env:XFYUN_VOICEPRINT_API_SECRET = "your-iflytek-voiceprint-api-secret"
```

LFASR 角色分离通过 `has_seperate=true` 和 `role_type=1` 开启。`XFYUN_SPEAKER_NUMBER` 可设置说话人数（`0` 表示盲分，允许范围 `0-10`，默认 `2`；已知人数时建议按访谈情况配置）。讯飞建议每片 10 MB 上传，并将任务进度轮询间隔设为 20 秒；应用按此执行。服务支持最长 5 小时、500 MB 的音频。`XFYUN_LFASR_BASE_URL` 可覆盖接口地址，但必须使用 HTTPS。角色分离准确度依赖录音质量，讯飞文档注明该功能仍属测试效果，不应视为真实身份验证。FFmpeg 还用于网页中的音频片段播放。安装或修改 FFmpeg 环境变量后，请重启 FastAPI。

MTA 的“登记声纹身份”可为每个人上传经授权的样本；样本会转换为 16 kHz 单声道 MP3 后发送到讯飞声纹服务（音频 Base64 最大 4 MB）。LFASR 使用 `XFYUN_APP_ID` / `XFYUN_API_SECRET`；声纹能力的 API Key 和 API Secret 单独使用 `XFYUN_VOICEPRINT_API_KEY` / `XFYUN_VOICEPRINT_API_SECRET`。声纹 App ID 默认沿用 `XFYUN_APP_ID`，也可通过 `XFYUN_VOICEPRINT_APP_ID` 单独设置。声纹资料姓名和讯飞 feature ID 保存在本机 SQLite：Windows 默认 `%LOCALAPPDATA%\MTA\voiceprints.sqlite3`；可用 `XFYUN_VOICEPRINT_DB_PATH` 指定位置。音频声纹特征保存在讯飞服务端，删除档案时 MTA 会先请求删除云端特征。

## 配置 LLM

默认提供商由 `AUDIT_LLM_PROVIDER` 控制。使用阿里云百炼 Qwen3.5-Plus 时，在启动 FastAPI 的 PowerShell 窗口中设置：

```powershell
$env:AUDIT_LLM_PROVIDER = "qwen"
$env:DASHSCOPE_API_KEY = "your-dashscope-api-key"
$env:QWEN_MODEL = "qwen3.5-plus"
```

百炼兼容 API 地址默认使用中国内地 `https://dashscope.aliyuncs.com/compatible-mode/v1`。如使用其他地域或业务空间专属地址，可设置 `DASHSCOPE_BASE_URL`；API Key 必须与所选地域匹配。切换文本分析到 OpenAI 时，设置 `AUDIT_LLM_PROVIDER` 为 `openai` 并配置 `OPENAI_API_KEY`；可选使用 `OPENAI_MODEL` 和 `OPENAI_BASE_URL`。无论选用哪种文本分析服务，音频转写都需要讯飞 `XFYUN_APP_ID` 和 `XFYUN_API_SECRET`。所有密钥只从环境变量读取，不要写入或提交到仓库文件。修改配置后重启 FastAPI。

## FFmpeg 安装与检查

MTA 依赖 FFmpeg 进行音频标准化和录音片段播放。请先从 FFmpeg 官方下载页面获取 Windows 版本并安装，或使用组织批准的软件包管理器安装；将 FFmpeg 的 `bin` 目录添加到 `PATH`。重新打开 PowerShell 后运行以下命令，确认系统能够找到程序：

```powershell
ffmpeg -version
```

命令无法识别时，请检查 `PATH` 是否指向包含 `ffmpeg.exe` 的目录，并重启终端及 FastAPI 服务。FFmpeg 的下载渠道和安装包可能随时间变化，下载时请使用可信来源。

## 配置项速查

所有密钥都应通过环境变量配置，不要提交到仓库。以下命令只对当前 PowerShell 会话生效；关闭窗口后需要重新设置，或按组织安全规范配置为用户环境变量。

| 环境变量 | 必需条件 | 用途 / 默认值 |
| --- | --- | --- |
| `XFYUN_APP_ID` | 使用讯飞转录时必需 | LFASR 应用 ID；声纹 App ID 默认沿用此值 |
| `XFYUN_API_SECRET` | 使用讯飞转录时必需 | LFASR API Secret |
| `XFYUN_VOICEPRINT_API_KEY` | 使用声纹功能时必需 | 声纹服务 API Key |
| `XFYUN_VOICEPRINT_API_SECRET` | 使用声纹功能时必需 | 声纹服务 API Secret |
| `XFYUN_VOICEPRINT_APP_ID` | 可选 | 单独指定声纹服务 App ID |
| `XFYUN_SPEAKER_NUMBER` | 可选 | 预期说话人数，默认 `2`；`0` 表示盲分，范围 `0-10` |
| `XFYUN_LFASR_BASE_URL` | 可选 | 覆盖 LFASR 服务地址；必须使用 HTTPS |
| `XFYUN_VOICEPRINT_DB_PATH` | 可选 | 指定本机声纹档案 SQLite 数据库路径 |
| `AUDIT_LLM_PROVIDER` | 使用 AI 校对或 RCM 分析时必需 | `qwen` 或 `openai`；Qwen 配置示例中使用 `qwen` |
| `DASHSCOPE_API_KEY` | 使用 Qwen 时必需 | 阿里云百炼 API Key |
| `DASHSCOPE_BASE_URL` | 可选 | Qwen 兼容 API 地址；默认中国内地地址见上文 |
| `QWEN_MODEL` | 可选 | Qwen 模型名；示例为 `qwen3.5-plus` |
| `OPENAI_API_KEY` | 使用 OpenAI 时必需 | OpenAI API Key |
| `OPENAI_MODEL` | 可选 | OpenAI 模型名，由服务端/账户支持情况决定 |
| `OPENAI_BASE_URL` | 可选 | OpenAI 兼容 API 地址 |
| `LLM_TIMEOUT_SECONDS` | 可选 | 模型请求超时秒数，默认 `180` |
| `LLM_CONNECTION_RETRY_ATTEMPTS` | 可选 | 连接失败重试次数，默认 `2` |
| `LLM_STREAM_RETRY_ATTEMPTS` | 可选 | 流式响应重试次数，默认 `2` |
| `RCM_ANALYSIS_CONCURRENCY` | 可选 | RCM 分析并发数，默认 `4` |
| `ASR_CONCURRENCY` | 可选 | 转录并发数，默认 `3` |

## 使用流程

1. 在“上传”步骤添加一段或多段 MP3、WAV 或 M4A 录音；每个音频文件最大 500 MB。也可以加载内置演示数据熟悉界面，演示结果不是实际审计结论。
2. 上传录音前，确认已获准将完整录音发送至讯飞 LFASR 云服务。开始转录后，等待任务完成。
3. 在逐字稿步骤切换录音来源、播放音频并逐句校对；可编辑文本、映射说话人姓名，也可选择 AI 术语校对。AI 校对会把逐字稿发送给已配置的 LLM 服务，结果仍需人工复核。
4. 在 RCM 步骤上传 `.xlsx` 工作簿并读取控制目标。可选上传历史 RCM 底稿（`.xlsx` 或 `.csv`）；它用于辅助分析，不替代待导出的 RCM 工作簿。
5. 启动分析前确认逐字稿和/或历史底稿可以发送给已配置的 LLM 服务。查看分析结论及证据溯源，必要时编辑或删除结论；每条新归类都需要可回溯的录音证据。
6. 在导出步骤下载 Excel 工作底稿。新一轮访谈请以之前导出的工作簿为基础重新上传，系统会追加新的访谈批次；已删除的分析结论不会清除原工作簿已有内容。

## 常见问题

- **页面显示后端离线或请求失败**：确认 FastAPI 正在运行，并且开发环境后端端口为 `8001`；前端开发服务器默认代理到该端口。
- **根路径提示前端资源未构建**：这是单服务运行模式的提示。进入 `frontend` 运行 `npm ci` 和 `npm run build`，再启动 FastAPI。
- **提示找不到 FFmpeg**：运行 `ffmpeg -version` 检查安装和 `PATH`；更新环境变量后重新打开终端并重启 FastAPI。
- **讯飞或模型服务报配置/认证错误**：确认对应环境变量已设置在启动 FastAPI 的同一个 PowerShell 会话中，检查密钥、服务地域与 API 地址，然后重启服务。
- **工作簿无法读取或没有控制目标**：确认文件是 `.xlsx`，且包含控制目标列；控制目标编号需唯一。历史底稿支持 `.xlsx` 或 `.csv`。
- **无法导出分析结果**：检查每条结论的录音证据及时间范围，按界面提示修正证据警告后重新分析或导出。
- **上传失败或文件过大**：录音上限为 500 MB，RCM 工作簿及历史底稿上限为 50 MB；仅支持上述文件格式。

## 部署与访问安全

README 中的启动命令绑定 `127.0.0.1`，表示服务仅供运行它的本机访问，适合本地开发或单机使用。不要仅为了方便就改为 `0.0.0.0` 并暴露到公网：项目没有在此文档中提供生产级身份认证、访问控制或传输加密配置。若需供其他用户访问，请先由部署负责人配置 HTTPS、身份认证、网络访问限制、密钥管理、日志与数据保留策略，并评估录音、逐字稿和声纹数据的合规要求；不要将真实密钥或客户数据放入 GitHub。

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
- `POST /jobs/rcm-analysis` 创建异步 RCM 诊断任务；通过 `GET /jobs/rcm-analysis/{job_id}/events` 接收 SSE 进度，通过 `GET /jobs/rcm-analysis/{job_id}` 查询状态。前端在 SSE 断开时自动改为轮询，避免诊断仍在运行时丢失结果。
- RCM 分析会按每段最多约 3000 个逐字稿字符、每批最多 4 个控制目标拆分请求，并在分段间保留最多 2 行对话上下文。每个含可回溯录音证据且不少于 800 字符的访谈片段会先由模型整理语义事实，并为每项事实附原文引用；后端校验摘要引用后，再将摘要和原始逐字稿共同交给 RCM 分析。语义整理按片段并发执行，与后续批次分析共用同一并发上限。摘要仅用于辅助理解和定位，最终归类及证据仍须依据原始逐字稿；同一片段的摘要由该片段所有控制目标批次复用。批次结果通过分析任务 SSE 逐批推送，前端可在任务完成前增量显示；后端以有界并发限制模型请求，默认最多 4 个并发请求。进程内 LRU 缓存最多保存 2048 条已校验结果，分析指纹包含逐字稿片段、控制目标 ID/内容、历史底稿内容和流程版本；服务重启后缓存清空。
- 分析提示会附带当前片段的说话人清单（`<speaker_roster>`，仅多说话人时生成），并要求区分提问方与被审计对象：提问、假设或引导语不得作为控制活动执行证据，只有被审计对象陈述的事实才构成证据。
- 后端强制要求每条新归类内容都有可播放录音证据：来源和时间范围须对应逐字稿，引用文本须能在该来源、时间区间的转录文本中匹配。匹配先做归一化子串校验；短于 6 字符或明显不相似的引用仍会被拒绝，长度达到 6 字符时允许 0.9 以上的字符覆盖率差异，以容忍 ASR 的轻微错字和多余虚词。校验失败时模型最多纠正一次；仍无效的目标会清空归类并返回逐目标 `validation_warning`，其他有效批次继续合并。若 deficient 结论缺少 `control_gap`，后端会用 `defects_identified` 回填，保证导出时缺陷与控制差距一致。导出接口会再次校验证据，工作簿写入器也拒绝没有原话引用的归类。无录音时不生成风险归类，仅可保留明确标示的历史状态。模型服务超时、连接失败等其他错误仍会明确报告。Qwen 使用流式响应并在后端汇总 JSON。
- 可用环境变量调整模型调用预算：`LLM_TIMEOUT_SECONDS`（默认 180 秒）、`LLM_CONNECTION_RETRY_ATTEMPTS`（默认 2）、`LLM_STREAM_RETRY_ATTEMPTS`（默认 2）、`RCM_ANALYSIS_CONCURRENCY`（默认 4）。连接错误按 1 秒、2 秒递增等待后重试。
- 转录任务先使用 FFmpeg 标准化音频，然后调用讯飞 LFASR 异步接口；讯飞任务可能需要较长时间，后端按 20 秒间隔轮询，最长等待 5 小时。多段录音的转录任务通过 `ASR_CONCURRENCY`（默认 3）控制并发上限。
- 可在第一步登记/删除声纹档案；启用档案后，对每位说话人最长的一个片段（最多 12 秒）调用讯飞 `searchFea` 1:N 查询。候选仅作辅助，需人工确认后才映射姓名。
- `POST /transcript/correct` 可选地校对逐字稿文本。接口拒绝模型更改片段数量、说话人或时间戳。
- RCM 解析读取 `Control objective No.`（若无则从目标文字提取编号）、`Control objective` 和 `Key Procedure`；编号支持 `1.1`、`RC-007-1`、`A.1.2`、`10.2.1`、`CO-1` 及中文序号（如 `三`）等形式，无法识别编号时才回退使用整段文字。诊断状态为 `effective`、`deficient` 或空值，并分别标记 AI 自主推断与证据不足。模型可依据与目标相关的录音事实及 RCM 明确要求进行有证据支撑的逻辑推断，但不得仅凭目标本身、沉默、外部标准或未提及内容推断；信息不足时留空状态并保留原话，完全未提及时不产生归类。所有状态结论和证据不足项均须回溯到原始逐字稿，后端校验引用及其时间范围。
- 每个 RCM 控制目标编号必须唯一。上传工作簿如有重复编号，解析错误会列出工作表名称和冲突行号；请修正编号后重新上传，系统不会自动合并或跳过重复目标，以免分析和导出映射到错误行。
- 对含有对应表头的工作簿，导出按列名分别回填 `Current Control Activities`、`Frequency of control activities`、`Walkthrough document`、控制差距、`Deficiency` 和 `Reference`；旧模板仍兼容 H-K 合并/分列布局。缺陷单元格会添加淡红色标记。
- RCM 目标重复或分析结果引用未知目标时不会导出；允许只导出保留的分析结论，未包含的目标行及其已有工作簿内容保持不变。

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
