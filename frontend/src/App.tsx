import { AlertCircle, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { analyzeRCMWithProgress, correctTranscript, exportWorkpaper, previewRCM, transcribeWithProgress } from "./api";
import { demoAnalysis, demoObjectives, demoSegments, demoSpeakerNames } from "./demoData";
import StepFourTrace from "./components/StepFourTrace";
import StepFourExport from "./components/StepFourExport";
import StepHeader from "./components/StepHeader";
import StepOneUpload from "./components/StepOneUpload";
import StepThreeRcm from "./components/StepThreeRcm";
import StepTwoTranscript from "./components/StepTwoTranscript";
import { useAuditStore } from "./store";
import type {
  AudioSourceUrl,
  RCMAnalysisJob,
  RCMRowAnalysis,
  TranscriptSegment,
} from "./types";
import { buildTranscript, getRcmExportValidationIssues, isRcmDefectAssessmentPending, rcmPendingLabel } from "./workflow";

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
    audioSources,
    rcmFile,
    historicalRcmFile,
    objectives,
    segments,
    speakerNames,
    speakerRoles,
    speakerMatches,
    analysis,
    job,
    error,
    setCurrentStep,
    setDemoMode,
    setAudioSources,
    removeAudioSource,
    startNewRound,
    setRCMFile,
    setHistoricalRcmFile,
    setObjectives,
    setSegments,
    setSpeakerName,
    setSpeakerRole,
    setSpeakerMatches,
    editSegment,
    setJob,
    setAnalysis,
    updateAnalysis,
    removeAnalysisResult,
    setError,
  } = useAuditStore();
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [loadingRCM, setLoadingRCM] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisJob, setAnalysisJob] = useState<RCMAnalysisJob | null>(null);
  const [analysisStartedAt, setAnalysisStartedAt] = useState<number | null>(null);
  const [analysisElapsedSeconds, setAnalysisElapsedSeconds] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [correctionNotice, setCorrectionNotice] = useState("");
  const [exportNotice, setExportNotice] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const [audioSourceUrls, setAudioSourceUrls] = useState<AudioSourceUrl[]>([]);
  const [activeAudioSourceId, setActiveAudioSourceId] = useState<string | null>(null);
  const [pendingSeek, setPendingSeek] = useState<{ sourceId: string; seconds: number } | null>(null);
  const [traceObjectiveNo, setTraceObjectiveNo] = useState<string | null>(null);

  const working = job?.status === "queued" || job?.status === "running";
  const disabled = working || correcting || analyzing || exporting;

  useEffect(() => {
    if (!analyzing || analysisStartedAt === null) return;
    const updateElapsed = () =>
      setAnalysisElapsedSeconds(Math.floor((Date.now() - analysisStartedAt) / 1000));
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 1000);
    return () => window.clearInterval(timer);
  }, [analyzing, analysisStartedAt]);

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
    const sources = audioSources.map((source) => ({
      ...source,
      url: URL.createObjectURL(source.file),
    }));
    setAudioSourceUrls(sources);
    setActiveAudioSourceId((current) =>
      current && sources.some((source) => source.source_id === current)
        ? current
        : sources[0]?.source_id ?? null,
    );
    return () => sources.forEach((source) => URL.revokeObjectURL(source.url));
  }, [audioSources]);

  useEffect(() => {
    if (!pendingSeek || activeAudioSourceId !== pendingSeek.sourceId) return;
    const player = audioRef.current;
    const source = audioSourceUrls.find((item) => item.source_id === pendingSeek.sourceId);
    if (!player || !source) return;

    const seekAndPlay = () => {
      player.currentTime = pendingSeek.seconds;
      void player.play();
      setPendingSeek(null);
    };
    if (player.currentSrc === source.url && player.readyState >= HTMLMediaElement.HAVE_METADATA) {
      seekAndPlay();
      return;
    }
    player.addEventListener("loadedmetadata", seekAndPlay, { once: true });
    return () => player.removeEventListener("loadedmetadata", seekAndPlay);
  }, [activeAudioSourceId, audioSourceUrls, pendingSeek]);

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

  const onAudioFiles = (files: File[]) => {
    const invalidFile = files.find(
      (file) => file.size > AUDIO_LIMIT || !/\.(mp3|wav|m4a)$/i.test(file.name),
    );
    if (invalidFile) {
      setError(
        invalidFile.size > AUDIO_LIMIT
          ? `音频文件 ${invalidFile.name} 不能超过 500 MB。`
          : `文件 ${invalidFile.name} 不是 MP3、WAV 或 M4A 音频。`,
      );
      return;
    }
    if (demoMode) clearDemoData();
    setError(null);
    setCorrectionNotice("");
    const additions = files.map((file) => ({
      source_id: crypto.randomUUID(),
      file,
    }));
    setAudioSources([...useAuditStore.getState().audioSources, ...additions]);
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

  const onHistoricalRcmFile = (file: File | null) => {
    if (file === null) {
      setHistoricalRcmFile(null);
      setError(null);
      return;
    }
    if (file.size > RCM_LIMIT) {
      setError("历史 RCM 底稿不能超过 50 MB。");
      return;
    }
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      setError("历史 RCM 底稿仅支持 .xlsx 或 .csv 文件。");
      return;
    }
    setError(null);
    setCorrectionNotice("");
    setHistoricalRcmFile(file);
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
    if (!audioSources.length) return;
    const authorized = window.confirm(
      `转录会依次将 ${audioSources.length} 段标准化后的完整访谈录音上传至讯飞 LFASR 公有云。如果已登记声纹，还会将每位说话人的一个最长片段（最多 12 秒）发送至讯飞声纹服务查询候选身份。请确认你已获准将录音和相关声纹信息用于云端处理。`,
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
      const allSegments: TranscriptSegment[] = [];
      const allSpeakerMatches = [];
      for (const [index, source] of audioSources.entries()) {
        const transcript = await transcribeWithProgress(source.file, (update) => {
          setJob({
            ...update,
            progress: Math.round(((index + update.progress / 100) / audioSources.length) * 100),
            message: `第 ${index + 1}/${audioSources.length} 段 · ${source.file.name} · ${update.message}`,
          });
        });
        if (!transcript.segments.length) {
          throw new Error(`录音 ${source.file.name} 未返回有效逐字稿。请检查录音内容后重试。`);
        }
        allSegments.push(...transcript.segments.map((segment) => ({
          ...segment,
          source_id: source.source_id,
          source_name: source.file.name,
          speaker_label: segment.speaker_id,
          speaker_id: `${source.source_id}:${segment.speaker_id}`,
        })));
        allSpeakerMatches.push(...(transcript.speaker_matches ?? []).map((match) => ({
          ...match,
          speaker_id: `${source.source_id}:${match.speaker_id}`,
        })));
      }
      setSegments(allSegments);
      setSpeakerMatches(allSpeakerMatches);
      setJob({
        job_id: useAuditStore.getState().job?.job_id ?? "",
        status: "completed",
        progress: 100,
        message: "所有录音转录完成，正在进入校对",
        segments: allSegments,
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
    const hasTranscript = segments.some((segment) => segment.text.trim().length > 0);
    if (!objectives.length && !historicalRcmFile) {
      setError("请先上传并读取 RCM 工作簿，或上传历史 RCM 底稿表格。");
      setCurrentStep(3);
      return;
    }
    if (!historicalRcmFile && !hasTranscript) {
      setError("尚无可分析的逐字稿，请先完成音频转录，或上传历史 RCM 底稿表格。");
      setCurrentStep(2);
      return;
    }
    const transcript = hasTranscript ? buildTranscript(segments, speakerNames, true, speakerRoles) : "";
    const authorized = window.confirm(
      historicalRcmFile
        ? "RCM 分析会将校对后的逐字稿文本（如有）与历史 RCM 底稿的结构化数据发送给已配置的 LLM 服务，不会发送原始录音或工作簿原文件。请确认你已获准将这些内容用于云端处理。"
        : "RCM 分析会将校对后的逐字稿文本发送给已配置的 LLM 服务，不会发送原始录音或工作簿。注意：转录阶段的完整音频已发送至讯飞 LFASR 公有云。请确认你已获准将这些内容用于云端处理。",
    );
    if (!authorized) return;
    setAnalyzing(true);
    setAnalysisStartedAt(Date.now());
    setAnalysisElapsedSeconds(0);
    setAnalysisJob({
      job_id: "",
      status: "queued",
      progress: 0,
      stage: "queued",
      message: "正在提交 RCM 诊断任务",
    });
    setError(null);
    setExportNotice("");
    try {
      setAnalysis(
        await analyzeRCMWithProgress(
          rcmFile,
          transcript,
          (update) => {
            setAnalysisJob(update);
            if (update.analysis) setAnalysis(update.analysis);
          },
          historicalRcmFile,
        ),
      );
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setAnalyzing(false);
      setAnalysisStartedAt(null);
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
      `<tr><td>${escapeHtml(result.objective_no)}</td><td>${escapeHtml(objectives.find((objective) => objective.objective_no === result.objective_no)?.control_objective ?? "")}</td><td>${escapeHtml(result.current_control_activities)}</td><td>${escapeHtml(result.control_frequency)}</td><td>${escapeHtml(result.walkthrough_document)}</td><td>${escapeHtml(result.control_gap)}</td><td>${escapeHtml(result.is_deficiency ? result.deficiency : isRcmDefectAssessmentPending(result) ? rcmPendingLabel(result) : "未识别到明确缺陷")}</td><td>${escapeHtml(result.reference)}</td></tr>`,
    ).join("");
    const content = `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>RCM 归类结果表格（示例）</title><style>body{font:14px/1.7 Arial,sans-serif;margin:24px;color:#1e293b}.warning{padding:12px;background:#fffbeb;color:#92400e;margin-bottom:16px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #cbd5e1;padding:8px;text-align:left;vertical-align:top}</style><div class="warning">演示数据 · 非真实审计结果 · 不得用于正式审计</div><table><thead><tr><th>目标编号</th><th>控制目标</th><th>实际控制活动</th><th>控制频率</th><th>走访记录</th><th>控制差距</th><th>缺陷识别</th><th>证据来源</th></tr></thead><tbody>${rows}</tbody></table></html>`;
    const url = URL.createObjectURL(new Blob([content], { type: "text/html;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "audit_workpaper_demo_example.html";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadWorkpaper = async () => {
    if (!analysis) return;
    const validationIssues = getRcmExportValidationIssues(analysis.results);
    const pendingNote = validationIssues.length
      ? `控制目标 ${validationIssues.map((result) => result.objective_no).join("、")} 未通过证据校验：已按事实导出、结论留空，并列在"待复核清单"页。`
      : "";
    setExporting(true);
    setError(null);
    setExportNotice("");
    try {
      if (demoMode) {
        downloadDemoWorkpaper();
        setExportNotice("演示 HTML 底稿已下载。该文件标注为示例，不含真实审计数据。");
      } else if (rcmFile) {
        const pendingCount = await exportWorkpaper(
          rcmFile,
          analysis,
          buildTranscript(segments, speakerNames, true),
        );
        const backendNote = pendingCount
          ? `${pendingCount} 项未通过导出校验：已按事实写入、结论留空，并列在"待复核清单"页。`
          : "";
        setExportNotice(
          ["Excel 表格已导出。请确认文件保存在浏览器下载目录。", pendingNote, backendNote]
            .filter(Boolean)
            .join(" "),
        );
      } else {
        setError("请先上传并读取 RCM 工作簿后再导出。");
      }
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setExporting(false);
    }
  };

  const loadDemo = () => {
    setError(null);
    setAudioSources([]);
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

  const seekAudio = useCallback((seconds: number, sourceId: string) => {
    setActiveAudioSourceId(sourceId);
    setPendingSeek({ sourceId, seconds });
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
            audioSources={audioSources}
            job={job}
            working={working}
            apiOnline={apiOnline}
            demoMode={demoMode}
            onAudioFiles={onAudioFiles}
            onRemoveAudio={removeAudioSource}
            onStart={() => demoMode ? setCurrentStep(2) : void startTranscription()}
            onLoadDemo={loadDemo}
          />
        )}
        {currentStep === 2 && (
          <StepTwoTranscript
            audioSources={audioSourceUrls}
            activeAudioSourceId={activeAudioSourceId}
            audioElementRef={audioRef}
            segments={segments}
            speakerNames={speakerNames}
            speakerRoles={speakerRoles}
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
            onSpeakerRoleChange={(speakerId, role) => {
              setSpeakerRole(speakerId, role);
              setCorrectionNotice("");
              setExportNotice("");
            }}
            onEdit={(index, text) => {
              setCorrectionNotice("");
              setExportNotice("");
              editSegment(index, text);
            }}
            onCorrect={() => void runTranscriptCorrection()}
            onSourceChange={setActiveAudioSourceId}
            onSeek={seekAudio}
            onPrevious={() => setCurrentStep(1)}
            onNext={() => {
              setError(null);
              setCurrentStep(3);
            }}
          />
        )}
        {currentStep === 3 && (
          <>
          <StepThreeRcm
            rcmFile={rcmFile}
            historicalRcmFile={historicalRcmFile}
            audioSources={audioSourceUrls}
            speakerNames={speakerNames}
            objectives={objectives}
            analysis={analysis}
            demoMode={demoMode}
            analyzing={analyzing}
            analysisJob={analysisJob}
            analysisElapsedSeconds={analysisElapsedSeconds}
            exporting={exporting}
            loadingRCM={loadingRCM}
            onRCMFile={onRCMFile}
            onHistoricalRcmFile={onHistoricalRcmFile}
            onReadRCM={() => void readRCM()}
            onAnalyze={() => void analyze()}
            onViewTrace={(objectiveNo) => setTraceObjectiveNo(objectiveNo)}
          />
          <StepFourTrace
            audioSources={audioSourceUrls}
            objectives={objectives}
            segments={segments}
            speakerNames={speakerNames}
            analysis={analysis}
            focusObjectiveNo={traceObjectiveNo}
            onUpdate={updateFinding}
            onDelete={(objectiveNo) => {
              if (!analysis?.results.some((item) => item.objective_no === objectiveNo)) return;
              const confirmed = window.confirm(`确定删除控制目标 ${objectiveNo} 的归类结论？导出时将不会写入这条新结论。原 Excel 中已有内容会保留。`);
              if (!confirmed) return;
              removeAnalysisResult(objectiveNo);
              setExportNotice("");
            }}
            onPrevious={() => {
              setTraceObjectiveNo(null);
              setCurrentStep(2);
            }}
            onNext={() => {
              setTraceObjectiveNo(null);
              setError(null);
              setCurrentStep(5);
            }}
          />
          </>
        )}
        {currentStep === 5 && (
          <StepFourExport
            objectives={objectives}
            analysis={analysis}
            demoMode={demoMode}
            exporting={exporting}
            exportNotice={exportNotice}
            onExport={() => void downloadWorkpaper()}
            onUpdate={updateFinding}
            onPrevious={() => setCurrentStep(3)}
            onNewRound={() => {
              startNewRound();
              setCurrentStep(1);
              setCorrectionNotice("");
              setExportNotice("");
            }}
          />
        )}
        <footer className="mt-10 flex flex-col items-center justify-between gap-2 border-t border-slate-200 pt-5 text-xs text-slate-500 sm:flex-row">
          <span className="flex items-center gap-1.5"><ShieldCheck size={14} />AI 结果由审计人员判断 · 完整录音发送至讯飞 LFASR 云端转写</span>
          <span>MTA · AuditVoice Pro</span>
        </footer>
      </main>
    </div>
  );
}
