import {
  AlertCircle,
  ArrowRight,
  AudioLines,
  Check,
  CheckCircle2,
  Circle,
  Download,
  FileAudio2,
  FileSpreadsheet,
  Headphones,
  LoaderCircle,
  Mic2,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Square,
  UsersRound,
} from "lucide-react";
import WaveSurfer from "wavesurfer.js";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { analyzeRCM, correctTranscript, exportWorkpaper, previewRCM, transcribeWithProgress } from "./api";
import { useAuditStore } from "./store";
import type { RCMRowAnalysis, TranscriptSegment } from "./types";
import { allFindingsConfirmed, buildTranscript, formatTimestamp } from "./workflow";

const AUDIO_LIMIT = 500 * 1024 * 1024;
const RCM_LIMIT = 50 * 1024 * 1024;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "发生了未知错误，请检查服务状态后重试。";
}

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function UploadDropzone({
  file,
  accept,
  caption,
  icon,
  disabled = false,
  onFile,
}: {
  file: File | null;
  accept: string;
  caption: string;
  icon: ReactNode;
  disabled?: boolean;
  onFile: (file: File) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const acceptFile = (candidate?: File) => {
    if (candidate) onFile(candidate);
  };

  return (
    <div
      className={`dropzone ${dragging ? "dropzone-active" : ""} ${disabled ? "dropzone-disabled" : ""}`}
      onDragOver={(event) => {
        event.preventDefault();
        if (disabled) return;
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        if (disabled) return;
        acceptFile(event.dataTransfer.files[0]);
      }}
    >
      <input
        ref={inputRef}
        className="sr-only"
        type="file"
        accept={accept}
        disabled={disabled}
        onChange={(event) => {
          acceptFile(event.target.files?.[0]);
          event.currentTarget.value = "";
        }}
      />
      <div className="dropzone-icon">{icon}</div>
      {file ? (
        <>
          <span className="file-name" title={file.name}>{file.name}</span>
          <span className="file-meta">{formatBytes(file.size)} · 已就绪</span>
          <button className="quiet-button" type="button" disabled={disabled} onClick={() => inputRef.current?.click()}>
            更换文件
          </button>
        </>
      ) : (
        <>
          <strong>拖放文件到此处，或 <button className="text-button" type="button" disabled={disabled} onClick={() => inputRef.current?.click()}>浏览文件</button></strong>
          <span className="file-meta">{caption}</span>
        </>
      )}
    </div>
  );
}

function WaveformPlayer({
  audioFile,
  onTimeChange,
  onSeekRef,
}: {
  audioFile: File | null;
  onTimeChange: (seconds: number) => void;
  onSeekRef: (seek: ((start: number) => void) | null) => void;
}) {
  const waveformRef = useRef<HTMLDivElement>(null);
  const playerRef = useRef<WaveSurfer | null>(null);
  const [duration, setDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setDuration(0);
    setCurrentTime(0);
    setPlaying(false);
    setReady(false);
    onTimeChange(0);
    onSeekRef(null);
    if (!audioFile || !waveformRef.current) return;

    const audioUrl = URL.createObjectURL(audioFile);
    const player = WaveSurfer.create({
      container: waveformRef.current,
      height: 54,
      waveColor: "#a9b8cc",
      progressColor: "#2864e8",
      cursorColor: "#1649bd",
      cursorWidth: 2,
      barWidth: 2,
      barGap: 2,
      barRadius: 3,
      normalize: true,
    });
    playerRef.current = player;
    player.on("ready", (audioDuration) => {
      setDuration(audioDuration);
      setReady(true);
    });
    player.on("timeupdate", (seconds) => {
      setCurrentTime(seconds);
      onTimeChange(seconds);
    });
    player.on("play", () => setPlaying(true));
    player.on("pause", () => setPlaying(false));
    void player.load(audioUrl);
    const seekTo = (seconds: number) => {
      player.setTime(seconds);
      void player.play();
    };
    onSeekRef(seekTo);

    return () => {
      onSeekRef(null);
      player.destroy();
      URL.revokeObjectURL(audioUrl);
      playerRef.current = null;
    };
  }, [audioFile, onSeekRef, onTimeChange]);

  return (
    <div className="player-shell">
      <button
        className="play-button"
        type="button"
        aria-label={playing ? "暂停录音" : "播放录音"}
        disabled={!ready}
        onClick={() => {
          if (playerRef.current) void playerRef.current.playPause();
        }}
      >
        {playing ? <Square size={15} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
      </button>
      <div className="wave-column">
        <div ref={waveformRef} className="waveform" />
        <div className="player-time">
          <span>{ready ? formatTimestamp(currentTime) : audioFile ? "正在载入波形…" : "00:00:00"}</span>
          <span>{formatTimestamp(duration)}</span>
        </div>
      </div>
      <div className="player-hint"><Headphones size={15} /> 点击逐字稿定位</div>
    </div>
  );
}

function TranscriptRow({
  segment,
  index,
  speakerName,
  selected,
  active,
  disabled,
  onEdit,
  onSeek,
}: {
  segment: TranscriptSegment;
  index: number;
  speakerName: string;
  selected: boolean;
  active: boolean;
  disabled: boolean;
  onEdit: (index: number, text: string) => void;
  onSeek: (seconds: number) => void;
}) {
  return (
    <article className={`transcript-row ${active ? "transcript-active" : ""} ${selected ? "transcript-selected" : ""}`}>
      <button
        type="button"
        className="timestamp-button"
        onClick={() => onSeek(segment.start)}
        title="跳转到此处录音"
      >
        <Play size={12} fill="currentColor" />
        {formatTimestamp(segment.start)}
      </button>
      <div className="transcript-content">
        <span className="speaker-pill">{speakerName}</span>
        <textarea
          aria-label={`${speakerName}在${formatTimestamp(segment.start)}的转录文本`}
          rows={Math.min(4, Math.max(1, Math.ceil(segment.text.length / 56)))}
          value={segment.text}
          disabled={disabled}
          onChange={(event) => onEdit(index, event.target.value)}
        />
      </div>
      <span className="segment-end">{formatTimestamp(segment.end)}</span>
    </article>
  );
}

function ResultCard({
  result,
  confirmed,
  disabled,
  onUpdate,
  onToggleConfirm,
}: {
  result: RCMRowAnalysis;
  confirmed: boolean;
  disabled: boolean;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
  onToggleConfirm: (objectiveNo: string) => void;
}) {
  const severityClass = result.is_deficiency ? "finding-risk" : "finding-ok";
  return (
    <article className={`finding-card ${severityClass}`}>
      <div className="finding-heading">
        <div>
          <span className="finding-id">控制目标 {result.objective_no}</span>
          <span className={`status-chip ${result.is_deficiency ? "status-risk" : "status-ok"}`}>
            {result.is_deficiency ? <AlertCircle size={13} /> : <CheckCircle2 size={13} />}
            {result.is_deficiency ? "识别到缺陷" : "未识别到明确缺陷"}
          </span>
        </div>
        <label className="deficiency-toggle">
          <input
            type="checkbox"
            checked={result.is_deficiency}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { is_deficiency: event.target.checked })}
          />
          <span>缺陷</span>
        </label>
      </div>
      <div className="finding-fields">
        <label>
          <span>实际控制活动</span>
          <textarea
            value={result.current_control_activities}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { current_control_activities: event.target.value })}
          />
        </label>
        <label>
          <span>控制频率</span>
          <input
            value={result.control_frequency}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { control_frequency: event.target.value })}
          />
        </label>
        <label>
          <span>走访记录</span>
          <textarea
            value={result.walkthrough_document}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { walkthrough_document: event.target.value })}
          />
        </label>
        <label>
          <span>控制差距</span>
          <textarea
            value={result.control_gap}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { control_gap: event.target.value })}
          />
        </label>
        <label>
          <span>缺陷描述</span>
          <textarea
            value={result.deficiency}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { deficiency: event.target.value })}
          />
        </label>
        <label>
          <span>访谈引用 / 时间戳</span>
          <textarea
            value={result.reference}
            disabled={disabled}
            onChange={(event) => onUpdate(result.objective_no, { reference: event.target.value })}
          />
        </label>
      </div>
      <div className="finding-footer">
        <span>结论需审计人员复核，AI 内容不替代审计判断。</span>
        <button
          className={confirmed ? "confirm-button confirmed" : "confirm-button"}
          type="button"
          disabled={disabled}
          onClick={() => onToggleConfirm(result.objective_no)}
        >
          {confirmed ? <Check size={15} /> : <Circle size={15} />}
          {confirmed ? "已复核" : "确认此项"}
        </button>
      </div>
    </article>
  );
}

export default function App() {
  const {
    audioFile,
    rcmFile,
    objectives,
    segments,
    speakerNames,
    analysis,
    confirmedObjectiveNos,
    job,
    error,
    setAudioFile,
    setRCMFile,
    setObjectives,
    setSegments,
    setSpeakerName,
    editSegment,
    setJob,
    setAnalysis,
    updateAnalysis,
    toggleConfirmed,
    setError,
  } = useAuditStore();
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [loadingRCM, setLoadingRCM] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [correctionNotice, setCorrectionNotice] = useState("");
  const [currentTime, setCurrentTime] = useState(0);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const seekRef = useRef<((start: number) => void) | null>(null);
  const speakerIds = Array.from(new Set(segments.map((segment) => segment.speaker_id))).sort();
  const readyToExport = allFindingsConfirmed(analysis, confirmedObjectiveNos);
  const resultsById = new Map(analysis?.results.map((result) => [result.objective_no, result]) ?? []);
  const working = job?.status === "queued" || job?.status === "running";

  const updateWaveTime = useCallback((seconds: number) => setCurrentTime(seconds), []);
  const registerSeek = useCallback((seek: ((start: number) => void) | null) => {
    seekRef.current = seek;
  }, []);

  useEffect(() => {
    let mounted = true;
    void fetch("/health")
      .then((response) => {
        if (mounted) setApiOnline(response.ok);
      })
      .catch(() => {
        if (mounted) setApiOnline(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const onAudioFile = (file: File) => {
    if (file.size > AUDIO_LIMIT) {
      setError("音频文件不能超过 500 MB。");
      return;
    }
    if (!/\.(mp3|wav|m4a)$/i.test(file.name)) {
      setError("请上传 MP3、WAV 或 M4A 音频。");
      return;
    }
    setError(null);
    setCorrectionNotice("");
    setAudioFile(file);
    setSelectedIndex(null);
  };

  const onRCMFile = (file: File) => {
    if (file.size > RCM_LIMIT) {
      setError("RCM 工作簿不能超过 50 MB。");
      return;
    }
    if (!/\.xlsx$/i.test(file.name)) {
      setError("请上传 .xlsx 格式的 RCM 工作簿。");
      return;
    }
    setError(null);
    setCorrectionNotice("");
    setRCMFile(file);
  };

  const readRCM = async () => {
    if (!rcmFile) return;
    setLoadingRCM(true);
    setError(null);
    try {
      const result = await previewRCM(rcmFile);
      setObjectives(result.objectives);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoadingRCM(false);
    }
  };

  const startTranscription = async () => {
    if (!audioFile) return;
    setError(null);
    setSegments([]);
    setSelectedIndex(null);
    setJob({
      job_id: "",
      status: "queued",
      progress: 0,
      message: "正在上传音频",
    });
    try {
      const transcript = await transcribeWithProgress(audioFile, (update) => setJob(update));
      setSegments(transcript.segments);
      setSelectedIndex(null);
      setJob({
        job_id: useAuditStore.getState().job?.job_id ?? "",
        status: "completed",
        progress: 100,
        message: "转录完成",
        segments: transcript.segments,
      });
    } catch (caught) {
      const message = errorMessage(caught);
      setError(message);
      setJob({
        job_id: useAuditStore.getState().job?.job_id ?? "",
        status: "failed",
        progress: useAuditStore.getState().job?.progress ?? 0,
        message: "转录失败",
        error: message,
      });
    }
  };

  const analyze = async () => {
    if (!rcmFile || !segments.length) return;
    const transcript = buildTranscript(segments, speakerNames);
    if (!transcript) {
      setError("逐字稿为空，请先校对识别文本。");
      return;
    }
    const authorized = window.confirm(
      "RCM 分析会将校对后的逐字稿文本发送给已配置的 LLM 服务，不会发送原始录音或工作簿。请确认你已获准处理这段访谈内容。",
    );
    if (!authorized) return;
    setAnalyzing(true);
    setError(null);
    try {
      setAnalysis(await analyzeRCM(rcmFile, transcript));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setAnalyzing(false);
    }
  };

  const runTranscriptCorrection = async () => {
    if (!segments.length) return;
    const authorized = window.confirm(
      "AI 术语校对会把当前逐字稿发送给已配置的模型服务，仅修正明确的识别错误和标点，不应新增事实。请确认你已获准处理这段访谈内容。",
    );
    if (!authorized) return;
    setCorrecting(true);
    setError(null);
    setCorrectionNotice("");
    try {
      const corrected = await correctTranscript(segments);
      setSegments(corrected.segments);
      setCorrectionNotice("AI 校对建议已应用到逐字稿，请逐句核对后再分析。时间戳与说话人保持不变。");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setCorrecting(false);
    }
  };

  const downloadWorkpaper = async () => {
    if (!rcmFile || !analysis || !readyToExport) return;
    setExporting(true);
    setError(null);
    try {
      await exportWorkpaper(rcmFile, analysis);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <div className="brand-mark"><ShieldCheck size={21} /></div>
          <div>
            <strong>MTA</strong>
            <span>智能审计工作台</span>
          </div>
        </div>
        <div className="topbar-right">
          <span className={`connection-status ${apiOnline === false ? "connection-down" : ""}`}>
            <span className="connection-dot" />
            {apiOnline === null ? "正在连接后端" : apiOnline ? "本地后端已连接" : "后端不可用"}
          </span>
          <span className="privacy-label"><ShieldCheck size={14} /> 本地转录 · 分析仅提交文本</span>
        </div>
      </header>

      <main className="workspace">
        <aside className="control-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">AUDIT PROJECT</span>
              <h1>访谈项目</h1>
            </div>
            <span className="project-avatar">审</span>
          </div>
          <section className="sidebar-section">
            <div className="section-title"><Mic2 size={16} />访谈录音</div>
            <UploadDropzone
              file={audioFile}
              accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
              caption="MP3 / WAV / M4A · 最大 500 MB"
              icon={<FileAudio2 size={21} />}
              disabled={working || correcting || analyzing || exporting}
              onFile={onAudioFile}
            />
            <button
              className="primary-button full-width"
              type="button"
              disabled={!audioFile || working || correcting || analyzing || exporting || apiOnline === false}
              onClick={() => void startTranscription()}
            >
              {working ? <LoaderCircle className="spin" size={17} /> : <Sparkles size={17} />}
              {working ? "正在进行智能转录" : segments.length ? "重新运行转录" : "开始智能转录"}
              {!working && <ArrowRight size={16} />}
            </button>
            {job && (
              <div className={`job-progress ${job.status === "failed" ? "job-failed" : ""}`}>
                <div className="progress-caption">
                  <span>{job.message}</span>
                  <strong>{job.progress}%</strong>
                </div>
                <div className="progress-track"><span style={{ width: `${job.progress}%` }} /></div>
                {job.error && <p>{job.error}</p>}
              </div>
            )}
          </section>

          <section className="sidebar-section">
            <div className="section-title"><FileSpreadsheet size={16} />RCM 工作簿</div>
            <UploadDropzone
              file={rcmFile}
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              caption="Excel 工作簿 · 最大 50 MB"
              icon={<FileSpreadsheet size={21} />}
              disabled={loadingRCM || analyzing || exporting}
              onFile={onRCMFile}
            />
            <button
              className="secondary-button full-width"
              type="button"
              disabled={!rcmFile || loadingRCM || analyzing || exporting || apiOnline === false}
              onClick={() => void readRCM()}
            >
              {loadingRCM ? <LoaderCircle className="spin" size={16} /> : <RotateCcw size={15} />}
              {loadingRCM ? "正在读取控制目标…" : objectives.length ? `已读取 ${objectives.length} 个控制目标` : "读取 RCM 控制目标"}
            </button>
            {objectives.length > 0 && (
              <div className="rcm-mini-table">
                {objectives.map((objective) => {
                  const finding = resultsById.get(objective.objective_no);
                  return (
                    <div className="rcm-mini-row" key={objective.objective_no}>
                      <span className="objective-tag">{objective.objective_no}</span>
                      <span className="objective-title" title={objective.control_objective}>{objective.control_objective}</span>
                      {finding ? (
                        finding.is_deficiency
                          ? <AlertCircle className="matrix-risk" size={15} />
                          : <CheckCircle2 className="matrix-ok" size={15} />
                      ) : <Circle className="matrix-pending" size={13} />}
                    </div>
                  );
                })}
              </div>
            )}
            {!rcmFile && <p className="helper-copy">导入 RCM 后，可按控制目标生成分析结果并回填原工作簿。</p>}
          </section>

          <section className="sidebar-section step-list">
            <div className="section-title"><AudioLines size={16} />工作流程</div>
            <div className={`workflow-step ${audioFile ? "workflow-ready" : ""}`}>
              <span>{audioFile ? <Check size={13} /> : "1"}</span>
              <div><strong>上传访谈材料</strong><small>录音与控制矩阵</small></div>
            </div>
            <div className={`workflow-step ${segments.length ? "workflow-ready" : ""}`}>
              <span>{segments.length ? <Check size={13} /> : "2"}</span>
              <div><strong>校对转录内容</strong><small>说话人映射与时间轴</small></div>
            </div>
            <div className={`workflow-step ${analysis ? "workflow-ready" : ""}`}>
              <span>{analysis ? <Check size={13} /> : "3"}</span>
              <div><strong>分析并复核 RCM</strong><small>逐项确认审计判断</small></div>
            </div>
          </section>
          <div className="sidebar-footnote"><ShieldCheck size={14} />AI 结果须由审计人员复核</div>
        </aside>

        <section className="main-panel">
          <div className="page-heading">
            <div>
              <span className="eyebrow">INTERVIEW REVIEW</span>
              <h2>访谈与控制矩阵</h2>
              <p>音频时间轴、逐字稿与审计底稿同屏联动</p>
            </div>
            <div className="page-heading-badges">
              <span className="subtle-badge"><UsersRound size={14} />{speakerIds.length} 位说话人</span>
              <span className="subtle-badge"><FileSpreadsheet size={14} />{objectives.length} 个控制目标</span>
            </div>
          </div>

          {error && (
            <div className="error-banner" role="alert">
              <AlertCircle size={18} />
              <span>{error}</span>
              <button type="button" aria-label="关闭错误提示" onClick={() => setError(null)}>×</button>
            </div>
          )}

          <section className="surface-card transcript-card">
            <div className="card-heading">
              <div>
                <span className="card-kicker">01 · TRANSCRIPT & SPEAKERS</span>
                <h3>智能转录时间轴</h3>
              </div>
              <span className="recording-status">
                <span className={audioFile ? "recording-dot" : "recording-dot dot-empty"} />
                {audioFile ? audioFile.name : "尚未添加访谈录音"}
              </span>
            </div>
            <WaveformPlayer
              audioFile={audioFile}
              onTimeChange={updateWaveTime}
              onSeekRef={registerSeek}
            />
            {correctionNotice && <div className="success-banner"><CheckCircle2 size={15} />{correctionNotice}</div>}
            {speakerIds.length > 0 && (
              <div className="speaker-mapping">
                <div className="mapping-label"><UsersRound size={15} />说话人身份映射</div>
                <div className="speaker-inputs">
                  {speakerIds.map((speakerId, index) => (
                    <label className="speaker-input" key={speakerId}>
                      <span className={`speaker-dot speaker-color-${index % 4}`} />
                      <span className="speaker-source">{speakerId}</span>
                      <input
                        aria-label={`${speakerId}身份名称`}
                        value={speakerNames[speakerId] ?? speakerId}
                        disabled={working || correcting || analyzing || exporting}
                        onChange={(event) => setSpeakerName(speakerId, event.target.value)}
                      />
                    </label>
                  ))}
                </div>
              </div>
            )}
            <div className="transcript-header">
              <div><span>逐字稿校对</span><small>{segments.length ? `${segments.length} 条语音片段` : "运行转录后显示识别内容"}</small></div>
              <div className="transcript-actions">
                {segments.length > 0 && <span className="transcript-hint">点击时间戳播放对应访谈片段</span>}
                {segments.length > 0 && (
                  <button
                    className="correction-button"
                    type="button"
                    disabled={correcting || working || analyzing || exporting || apiOnline === false}
                    onClick={() => void runTranscriptCorrection()}
                  >
                    {correcting ? <LoaderCircle className="spin" size={14} /> : <Sparkles size={14} />}
                    {correcting ? "正在校对…" : "AI 术语校对"}
                  </button>
                )}
              </div>
            </div>
            {segments.length > 0 ? (
              <div className="transcript-list">
                {segments.map((segment, index) => {
                  const active = currentTime >= segment.start && currentTime <= segment.end;
                  return (
                    <TranscriptRow
                      key={`${segment.speaker_id}-${segment.start}-${index}`}
                      segment={segment}
                      index={index}
                      speakerName={speakerNames[segment.speaker_id] || segment.speaker_id}
                      selected={selectedIndex === index}
                      active={active}
                      disabled={working || correcting || analyzing || exporting}
                      onEdit={(index, text) => {
                        setCorrectionNotice("");
                        editSegment(index, text);
                      }}
                      onSeek={(seconds) => {
                        setSelectedIndex(index);
                        seekRef.current?.(seconds);
                      }}
                    />
                  );
                })}
              </div>
            ) : (
              <div className="empty-state transcript-empty">
                <div className="empty-icon"><AudioLines size={23} /></div>
                <strong>{audioFile ? "录音已就绪，开始转录以查看对话" : "先添加一段访谈录音"}</strong>
                <span>转录后可编辑文本、映射说话人，并点击时间戳定位原音频。</span>
              </div>
            )}
            <div className="card-note"><ShieldCheck size={14} />逐字稿修改或说话人映射变更后，旧分析结果会自动清除。</div>
          </section>

          <section className="surface-card workpaper-section">
            <div className="workpaper-heading">
              <div>
                <span className="card-kicker">02 · FINDINGS & WORKPAPER</span>
                <h3>RCM 对齐与走访底稿</h3>
              </div>
              <button
                className="primary-button"
                type="button"
                disabled={!rcmFile || objectives.length === 0 || segments.length === 0 || loadingRCM || analyzing || working || correcting || exporting || apiOnline === false}
                onClick={() => void analyze()}
              >
                {analyzing ? <LoaderCircle className="spin" size={16} /> : <Sparkles size={16} />}
                {analyzing ? "正在分析控制目标…" : analysis ? "重新分析" : "开始 RCM 分析"}
              </button>
            </div>
            <p className="workpaper-intro">分析会向已配置的 LLM 提交逐字稿文本，不发送原始录音或工作簿。可逐项编辑建议并复核后导出。</p>
            {analysis ? (
              <>
                <div className="analysis-summary">
                  <span><strong>{analysis.results.length}</strong> 个控制目标已分析</span>
                  <span className="summary-divider" />
                  <span><strong>{analysis.results.filter((result) => result.is_deficiency).length}</strong> 项识别为存在缺陷</span>
                  <span className="summary-review">{confirmedObjectiveNos.length}/{analysis.results.length} 项已复核</span>
                </div>
                <div className="finding-list">
                  {analysis.results.map((result) => (
                    <ResultCard
                      key={result.objective_no}
                      result={result}
                      confirmed={confirmedObjectiveNos.includes(result.objective_no)}
                      disabled={analyzing || exporting}
                      onUpdate={updateAnalysis}
                      onToggleConfirm={toggleConfirmed}
                    />
                  ))}
                </div>
                <div className="export-bar">
                  <div>
                    <strong>{readyToExport ? "所有控制目标已复核" : "请完成逐项复核后导出"}</strong>
                    <span>{readyToExport ? "已准备好回填原始 RCM 工作簿。" : `尚有 ${analysis.results.length - confirmedObjectiveNos.length} 项待确认。`}</span>
                  </div>
                  <button
                    className="primary-button export-button"
                    type="button"
                    disabled={!readyToExport || exporting || !rcmFile}
                    onClick={() => void downloadWorkpaper()}
                  >
                    {exporting ? <LoaderCircle className="spin" size={16} /> : <Download size={16} />}
                    {exporting ? "正在生成底稿…" : "确认并导出 Excel"}
                  </button>
                </div>
              </>
            ) : (
              <div className="empty-state workpaper-empty">
                <div className="empty-icon"><FileSpreadsheet size={23} /></div>
                <strong>准备生成结构化走访底稿</strong>
                <span>请先读取 RCM 工作簿并完成访谈转录校对，再开始控制目标分析。</span>
                <div className="prerequisite-list">
                  <span className={rcmFile && objectives.length ? "prerequisite-ready" : ""}>
                    {rcmFile && objectives.length ? <CheckCircle2 size={14} /> : <Circle size={14} />}
                    RCM 工作簿
                  </span>
                  <span className={segments.length ? "prerequisite-ready" : ""}>
                    {segments.length ? <CheckCircle2 size={14} /> : <Circle size={14} />}
                    已校对逐字稿
                  </span>
                </div>
              </div>
            )}
          </section>

          <footer className="workspace-footer">
            <span>MTA · 内部审计访谈智能化工作台</span>
            <span>人工复核后导出 · 保持原 RCM 工作簿结构</span>
          </footer>
        </section>
      </main>
    </div>
  );
}
