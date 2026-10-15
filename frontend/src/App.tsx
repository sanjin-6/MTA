import { AlertCircle, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { analyzeRCM, correctTranscript, exportWorkpaper, previewRCM, transcribeWithProgress } from "./api";
import { demoAnalysis, demoObjectives, demoSegments, demoSpeakerNames } from "./demoData";
import StepFourExport from "./components/StepFourExport";
import StepHeader from "./components/StepHeader";
import StepOneUpload from "./components/StepOneUpload";
import StepThreeRcm from "./components/StepThreeRcm";
import StepTwoTranscript from "./components/StepTwoTranscript";
import { useAuditStore } from "./store";
import type { RCMRowAnalysis } from "./types";
import { allFindingsConfirmed, buildTranscript } from "./workflow";

const AUDIO_LIMIT = 500 * 1024 * 1024;
const RCM_LIMIT = 50 * 1024 * 1024;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "发生了未知错误，请检查服务状态后重试。";
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character] ?? character);
}

export default function App() {
  const {
    currentStep,
    demoMode,
    audioFile,
    rcmFile,
    objectives,
    segments,
    speakerNames,
    speakerMatches,
    analysis,
    confirmedObjectiveNos,
    job,
    error,
    setCurrentStep,
    setDemoMode,
    setAudioFile,
    setRCMFile,
    setObjectives,
    setSegments,
    setSpeakerName,
    setSpeakerMatches,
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
  const [exportNotice, setExportNotice] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const [audioUrl, setAudioUrl] = useState("");

  const working = job?.status === "queued" || job?.status === "running";
  const readyToExport = allFindingsConfirmed(analysis, confirmedObjectiveNos);
  const disabled = working || correcting || analyzing || exporting;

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

  useEffect(() => {
    if (!audioFile) {
      setAudioUrl("");
      return;
    }
    const nextUrl = URL.createObjectURL(audioFile);
    setAudioUrl(nextUrl);
    return () => URL.revokeObjectURL(nextUrl);
  }, [audioFile]);

  const clearDemoData = () => {
    setDemoMode(false);
    setObjectives([]);
    setSegments([]);
    setSpeakerMatches([]);
    setAnalysis(null);
    setJob(null);
    setCorrectionNotice("");
    setExportNotice("");
  };

  const onAudioFile = (file: File) => {
    if (file.size > AUDIO_LIMIT) {
      setError("音频文件不能超过 500 MB。");
      return;
    }
    if (!/\.(mp3|wav|m4a)$/i.test(file.name)) {
      setError("请上传 MP3、WAV 或 M4A 音频。");
      return;
    }
    if (demoMode) clearDemoData();
    setError(null);
    setCorrectionNotice("");
    setAudioFile(file);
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
    if (demoMode) clearDemoData();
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
      if (!result.objectives.length) setError("工作簿中未找到可用的 RCM 控制目标，请检查文件格式。");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoadingRCM(false);
    }
  };

  const startTranscription = async () => {
    if (!audioFile || !rcmFile || !objectives.length) return;
    const authorized = window.confirm(
      "转录会将标准化后的完整访谈录音上传至讯飞 LFASR 公有云。如果已登记声纹，还会将每位说话人的一个最长片段（最多 12 秒）发送至讯飞声纹服务查询候选身份。请确认你已获准将录音和相关声纹信息用于云端处理。",
    );
    if (!authorized) return;
    setError(null);
    setSegments([]);
    setJob({
      job_id: "",
      status: "queued",
      progress: 0,
      message: "正在上传音频",
    });
    try {
      const transcript = await transcribeWithProgress(audioFile, setJob);
      if (!transcript.segments.length) {
        throw new Error("语音识别未返回有效逐字稿。请检查录音内容后重试。");
      }
      setSegments(transcript.segments);
      setSpeakerMatches(transcript.speaker_matches ?? []);
      setJob({
        job_id: useAuditStore.getState().job?.job_id ?? "",
        status: "completed",
        progress: 100,
        message: "转录完成，正在进入校对",
        segments: transcript.segments,
      });
      setCurrentStep(2);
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
    if (demoMode) return;
    if (!rcmFile || !objectives.length) {
      setError("请先返回第一步上传并读取 RCM 工作簿。");
      setCurrentStep(1);
      return;
    }
    if (!segments.length) {
      setError("尚无可分析的逐字稿，请先完成音频转录。");
      setCurrentStep(1);
      return;
    }
    const transcript = buildTranscript(segments, speakerNames);
    if (!transcript) {
      setError("逐字稿为空，请先校对识别文本。");
      return;
    }
    const authorized = window.confirm(
      "RCM 分析会将校对后的逐字稿文本发送给已配置的 LLM 服务，不会发送原始录音或工作簿。注意：转录阶段的完整音频已发送至讯飞 LFASR 公有云。请确认你已获准将这些内容用于云端处理。",
    );
    if (!authorized) return;
    setAnalyzing(true);
    setError(null);
    setExportNotice("");
    try {
      setAnalysis(await analyzeRCM(rcmFile, transcript));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setAnalyzing(false);
    }
  };

  const runTranscriptCorrection = async () => {
    if (!segments.length || demoMode) return;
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

  const downloadDemoWorkpaper = () => {
    if (!analysis) return;
    const rows = analysis.results.map((result) =>
      `<tr><td>${escapeHtml(result.objective_no)}</td><td>${escapeHtml(result.walkthrough_document)}</td><td>${escapeHtml(result.is_deficiency ? result.deficiency : "未识别到明确缺陷")}</td></tr>`,
    ).join("");
    const content = `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Demo 审计底稿（示例）</title><style>body{font:14px/1.7 Arial,sans-serif;max-width:900px;margin:40px auto;color:#1e293b}h1{text-align:center}table{border-collapse:collapse;width:100%}td,th{border:1px solid #cbd5e1;padding:8px;text-align:left}.warning{padding:12px;background:#fffbeb;color:#92400e}</style><div class="warning">演示数据 · 非真实审计结果 · 不得用于正式审计</div><h1>2026年度现金及资金管理业务穿行测试底稿</h1><p>访谈对象：财务经理 李经理；访谈记录：${segments.length} 条；RCM 控制目标：${analysis.results.length} 项。</p><table><thead><tr><th>目标</th><th>审计底稿摘要</th><th>缺陷定性</th></tr></thead><tbody>${rows}</tbody></table><p>本示例为界面演示内容，不构成审计意见或真实审计证据。</p></html>`;
    const url = URL.createObjectURL(new Blob([content], { type: "text/html;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "audit_workpaper_demo_example.html";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadWorkpaper = async () => {
    if (!analysis) return;
    setExporting(true);
    setError(null);
    setExportNotice("");
    try {
      if (demoMode) {
        downloadDemoWorkpaper();
        setExportNotice("演示 HTML 底稿已下载。该文件标注为示例，不含真实审计数据。");
      } else if (rcmFile && readyToExport) {
        await exportWorkpaper(rcmFile, analysis);
        setExportNotice("Excel 审计底稿已导出。请确认文件保存在浏览器下载目录。");
      } else {
        setError("请完成全部控制目标复核后再导出正式底稿。");
      }
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setExporting(false);
    }
  };

  const loadDemo = () => {
    setError(null);
    setAudioFile(null);
    setRCMFile(null);
    setDemoMode(true);
    setObjectives(demoObjectives);
    setSegments(demoSegments);
    setAnalysis(demoAnalysis);
    for (const [speakerId, name] of Object.entries(demoSpeakerNames)) {
      setSpeakerName(speakerId, name);
    }
    setJob({
      job_id: "demo",
      status: "completed",
      progress: 100,
      message: "演示转录已就绪",
    });
    setCorrectionNotice("");
    setExportNotice("");
    setCurrentStep(2);
  };

  const seekAudio = useCallback((seconds: number) => {
    const player = audioRef.current;
    if (!player) return;
    player.currentTime = seconds;
    void player.play();
  }, []);

  const updateFinding = (objectiveNo: string, update: Partial<RCMRowAnalysis>) => {
    updateAnalysis(objectiveNo, update);
    setExportNotice("");
  };

  return (
    <div className="min-h-screen bg-slate-100 text-slate-800">
      <StepHeader apiOnline={apiOnline} />
      <main className="mx-auto max-w-7xl px-5 py-7 sm:px-8 sm:py-9">
        {error && (
          <div role="alert" className="mb-5 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm leading-5 text-rose-800">
            <AlertCircle size={17} className="mt-0.5 shrink-0" />
            <span>{error}</span>
            <button type="button" aria-label="关闭错误提示" onClick={() => setError(null)} className="ml-auto px-1 text-lg leading-4 text-rose-700">×</button>
          </div>
        )}
        {currentStep === 1 && (
          <StepOneUpload
            audioFile={audioFile}
            rcmFile={rcmFile}
            objectives={objectives}
            job={job}
            loadingRCM={loadingRCM}
            working={working}
            apiOnline={apiOnline}
            demoMode={demoMode}
            onAudioFile={onAudioFile}
            onRCMFile={onRCMFile}
            onReadRCM={() => void readRCM()}
            onStart={() => demoMode ? setCurrentStep(2) : void startTranscription()}
            onLoadDemo={loadDemo}
          />
        )}
        {currentStep === 2 && (
          <StepTwoTranscript
            audioFile={audioFile}
            audioUrl={audioUrl}
            audioElementRef={audioRef}
            segments={segments}
            speakerNames={speakerNames}
            speakerMatches={speakerMatches}
            disabled={disabled}
            correctionDisabled={demoMode}
            correcting={correcting}
            correctionNotice={correctionNotice}
            onSpeakerChange={(speakerId, name) => {
              setSpeakerName(speakerId, name);
              setCorrectionNotice("");
              setExportNotice("");
            }}
            onEdit={(index, text) => {
              setCorrectionNotice("");
              setExportNotice("");
              editSegment(index, text);
            }}
            onCorrect={() => void runTranscriptCorrection()}
            onSeek={seekAudio}
            onPrevious={() => setCurrentStep(1)}
            onNext={() => {
              setError(null);
              setCurrentStep(3);
            }}
          />
        )}
        {currentStep === 3 && (
          <StepThreeRcm
            objectives={objectives}
            analysis={analysis}
            confirmedObjectiveNos={confirmedObjectiveNos}
            demoMode={demoMode}
            analyzing={analyzing}
            exporting={exporting}
            onAnalyze={() => void analyze()}
            onUpdate={updateFinding}
            onToggleConfirm={(objectiveNo) => {
              toggleConfirmed(objectiveNo);
              setExportNotice("");
            }}
            onPrevious={() => setCurrentStep(2)}
            onNext={() => {
              setError(null);
              setCurrentStep(4);
            }}
          />
        )}
        {currentStep === 4 && (
          <StepFourExport
            audioFile={audioFile}
            rcmFile={rcmFile}
            objectives={objectives}
            segments={segments}
            speakerNames={speakerNames}
            analysis={analysis}
            demoMode={demoMode}
            exporting={exporting}
            readyToExport={readyToExport}
            exportNotice={exportNotice}
            onExport={() => void downloadWorkpaper()}
            onPrevious={() => setCurrentStep(3)}
          />
        )}
        <footer className="mt-10 flex flex-col items-center justify-between gap-2 border-t border-slate-200 pt-5 text-xs text-slate-500 sm:flex-row">
          <span className="flex items-center gap-1.5"><ShieldCheck size={14} />AI 结果需复核 · 完整录音发送至讯飞 LFASR 云端转写</span>
          <span>MTA · AuditVoice Pro</span>
        </footer>
      </main>
    </div>
  );
}
