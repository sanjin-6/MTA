import {
  AlertTriangle,
  AudioLines,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  Clock3,
  FileSpreadsheet,
  History,
  Headphones,
  ExternalLink,
  LoaderCircle,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { useRef, useState } from "react";

import type {
  AudioSourceUrl,
  RCMAnalysisJob,
  RCMObjective,
  RCMRootAnalysis,
  RCMRowAnalysis,
} from "../types";
import {
  filterRcmObjectives,
  formatTimestamp,
  hasRcmClassification,
  isRcmDefectAssessmentPending,
  rcmPendingLabel,
  summarizeRcm,
  type RcmStatusFilter,
} from "../workflow";

function EvidenceItem({
  evidence,
  audioSources,
  speakerNames,
}: {
  evidence: RCMRowAnalysis["evidence"][number];
  audioSources: AudioSourceUrl[];
  speakerNames: Record<string, string>;
}) {
  const source = audioSources.find((item) => item.source_id === evidence.source_id);
  const [playing, setPlaying] = useState(false);
  const [playError, setPlayError] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);

  const beginPlayback = (audio: HTMLAudioElement) => {
    audio.currentTime = evidence.start;
    void audio.play().then(() => setPlaying(true)).catch(() => {
      setPlaying(false);
      setPlayError("录音无法播放，请检查浏览器权限或音频格式。");
    });
  };

  const playEvidence = () => {
    const audio = audioRef.current;
    if (!audio || !source) return;
    setPlayError("");
    if (playing) {
      audio.pause();
      setPlaying(false);
      return;
    }
    if (audio.readyState < HTMLMediaElement.HAVE_METADATA) {
      audio.addEventListener("loadedmetadata", () => beginPlayback(audio), { once: true });
      audio.load();
    } else {
      beginPlayback(audio);
    }
  };

  const start = formatTimestamp(evidence.start).slice(3);
  const end = formatTimestamp(evidence.end).slice(3);
  const speaker = evidence.speaker
    ? speakerNames[evidence.speaker] || evidence.speaker
    : "未标注说话人";

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 break-all text-xs font-semibold text-blue-800">
            <AudioLines size={14} className="shrink-0" />
            {source?.file.name || evidence.source_name || evidence.source_id}
          </p>
          <p className="mt-1 flex items-center gap-1 text-[11px] text-slate-500">
            <Clock3 size={12} /> {start} - {end} · {speaker}
          </p>
          <blockquote className="mt-2 border-l-2 border-blue-200 pl-2 text-xs leading-5 text-slate-700">
            {evidence.quote ? `“${evidence.quote}”` : "未提供引用原文"}
          </blockquote>
          {playError && <p role="alert" className="mt-1 text-[11px] text-rose-700">{playError}</p>}
        </div>
        {source ? (
          <>
            <button
              type="button"
              onClick={playEvidence}
              aria-label={`${playing ? "暂停" : "试听"} ${source.file.name} ${start}-${end}`}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-800 hover:bg-blue-100"
            >
              {playing ? <Pause size={13} /> : <Play size={13} />}
              {playing ? "暂停" : "试听"}
            </button>
            <audio
              ref={audioRef}
              preload="metadata"
              src={source.url}
              className="sr-only"
              onTimeUpdate={(event) => {
                if (event.currentTarget.currentTime >= evidence.end) {
                  event.currentTarget.pause();
                  setPlaying(false);
                }
              }}
              onEnded={() => setPlaying(false)}
            />
          </>
        ) : (
          <span className="text-[11px] text-slate-400">当前录音未载入</span>
        )}
      </div>
    </div>
  );
}

function EvidenceChain({
  result,
  audioSources,
  speakerNames,
}: {
  result?: RCMRowAnalysis;
  audioSources: AudioSourceUrl[];
  speakerNames: Record<string, string>;
}) {
  const [expanded, setExpanded] = useState(false);
  const evidence = result?.evidence ?? [];
  if (!evidence.length) {
    return (
      <span className={result?.validation_warning ? "text-xs font-semibold text-rose-700" : "text-xs text-slate-400"}>
        {result?.validation_warning || "暂无可播放录音证据"}
      </span>
    );
  }

  const sourceCount = new Set(evidence.map((item) => item.source_id)).size;
  return (
    <div className="min-w-[260px] space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-800">
          <Headphones size={12} /> 命中 {sourceCount} 段录音 / {evidence.length} 处对话
        </span>
        {evidence.length > 1 && (
          <button
            type="button"
            onClick={() => setExpanded((value) => !value)}
            aria-expanded={expanded}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:text-blue-900"
          >
            {expanded ? "收起" : `展开全部 (${evidence.length})`}
            {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
          </button>
        )}
      </div>
      <EvidenceItem
        evidence={evidence[0]}
        audioSources={audioSources}
        speakerNames={speakerNames}
      />
      {expanded && evidence.slice(1).map((item, index) => (
        <EvidenceItem
          key={`${item.source_id}-${item.start}-${item.end}-${index}`}
          evidence={item}
          audioSources={audioSources}
          speakerNames={speakerNames}
        />
      ))}
    </div>
  );
}

export default function StepThreeRcm({
  rcmFile,
  historicalRcmFile,
  audioSources,
  speakerNames,
  objectives,
  analysis,
  demoMode,
  analyzing,
  analysisJob,
  analysisElapsedSeconds,
  exporting,
  loadingRCM,
  onRCMFile,
  onHistoricalRcmFile,
  onReadRCM,
  onAnalyze,
  onViewTrace,
}: {
  rcmFile: File | null;
  historicalRcmFile: File | null;
  audioSources: AudioSourceUrl[];
  speakerNames: Record<string, string>;
  objectives: RCMObjective[];
  analysis: RCMRootAnalysis | null;
  demoMode: boolean;
  analyzing: boolean;
  analysisJob: RCMAnalysisJob | null;
  analysisElapsedSeconds: number;
  exporting: boolean;
  loadingRCM: boolean;
  onRCMFile: (file: File) => void;
  onHistoricalRcmFile: (file: File | null) => void;
  onReadRCM: () => void;
  onAnalyze: () => void;
  onViewTrace: (objectiveNo: string) => void;
}) {
  const results = analysis?.results ?? [];
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<RcmStatusFilter>("all");
  const summary = summarizeRcm(objectives, results);
  const coveredObjectives = new Set(results.filter((result) => result.evidence.length > 0).map((result) => result.objective_no)).size;
  const resultById = new Map(results.map((result) => [result.objective_no, result]));
  const visibleObjectives = filterRcmObjectives(
    objectives.filter((objective) => {
      if (!analysis) return true;
      const result = resultById.get(objective.objective_no);
      return Boolean(result?.evidence.length || result?.validation_warning);
    }),
    results,
    searchQuery,
    statusFilter,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 03 · RCM ANALYSIS</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">绑定并诊断 RCM</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">上传控制矩阵并启动自动归类。可仅上传新音频、同时上传历史底稿执行增量更新，或仅上传历史底稿进行复核。完成后可在独立溯源页检查对话上下文与证据。</p>
        </div>
        <button
          type="button"
          onClick={onAnalyze}
          disabled={demoMode || analyzing || exporting || (!objectives.length && !historicalRcmFile)}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {analyzing ? <LoaderCircle className="animate-spin" size={16} /> : analysis ? <RefreshCw size={15} /> : <Sparkles size={16} />}
          {analyzing ? "正在诊断 RCM…" : demoMode ? "演示结果不可重新分析" : analysis ? "重新分析" : "开始 RCM 诊断"}
        </button>
      </div>

      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6" aria-label="RCM 诊断关键指标">
        {[
          { label: "总控制目标数", value: summary.total, icon: FileSpreadsheet, tone: "text-slate-900", tile: "bg-slate-100 text-slate-600" },
          { label: "已诊断完成", value: `${summary.diagnosed} / ${summary.total}`, icon: CheckCircle2, tone: "text-blue-700", tile: "bg-blue-50 text-blue-700" },
          { label: "合规有效数", value: summary.compliant, icon: CheckCircle2, tone: "text-emerald-700", tile: "bg-emerald-50 text-emerald-700" },
          { label: "存在缺陷 / 风险数", value: summary.risks, icon: AlertTriangle, tone: "text-rose-700", tile: "bg-rose-50 text-rose-700" },
          {
            label: "未形成结论",
            value: summary.blocked,
            icon: Clock3,
            tone: summary.blocked ? "text-amber-700" : "text-slate-600",
            tile: "bg-amber-50 text-amber-700",
            note: summary.overridden ? `已人工确认证据充足 ${summary.overridden} 项` : "证据未通过校验，可人工复核",
          },
          {
            label: "访谈涉及 / 未涉及",
            value: analysis ? `${coveredObjectives} / ${summary.notMentioned}` : "—",
            icon: Headphones,
            tone: "text-indigo-700",
            tile: "bg-indigo-50 text-indigo-700",
            note: analysis
              ? summary.awaiting
                ? summary.awaitingCompleteFacts
                  ? `其中待判断 ${summary.awaiting} 项（含 ${summary.awaitingCompleteFacts} 项事实齐全待定性）`
                  : `其中待判断 ${summary.awaiting} 项（仅涉及活动或频率之一）`
                : "按本轮诊断结果统计"
              : "待诊断",
          },
        ].map(({ label, value, icon: Icon, tone, tile, note }) => (
          <article key={label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-500">{label}</span>
              <span className={`grid h-8 w-8 place-items-center rounded-lg ${tile}`}><Icon size={16} /></span>
            </div>
            <p className={`mt-2 text-2xl font-bold tabular-nums ${tone}`}>{value}</p>
            {note && <p className="mt-1 text-[11px] leading-4 text-slate-500">{note}</p>}
          </article>
        ))}
      </section>

      {!!results.filter((result) => result.evidence_review_warning).length && (
        <section role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <h2 className="font-bold">录音证据归属提示</h2>
          <p className="mt-1 text-xs leading-5">同一段录音被多个控制目标引用时，系统按关联性自动归属给其中一个目标（并列时取编号在前者），无需人工确认。</p>
          <ul className="mt-2 space-y-1 text-xs">
            {results.filter((result) => result.evidence_review_warning).map((result) => (
              <li key={result.objective_no}>控制目标 {result.objective_no}：{result.evidence_review_warning}</li>
            ))}
          </ul>
        </section>
      )}

      {!!results.filter((result) => result.validation_warning && !result.manual_review_override).length && (
        <section role="status" className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-sm text-amber-900">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="font-bold">结论未通过校验 · {summary.blocked} 项</h2>
            <p className="text-xs leading-5 text-amber-800/90">相关结论已清空、事实与证据保留，导出时按“事实照写、结论留空”处理并列入待复核清单；可在溯源页人工复核后标记证据充足再导出。</p>
          </div>
          <ul className="mt-2 flex flex-wrap gap-2 text-xs">
            {results.filter((result) => result.validation_warning && !result.manual_review_override).map((result) => (
              <li key={result.objective_no}>
                <button
                  type="button"
                  onClick={() => onViewTrace(result.objective_no)}
                  className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-white px-2 py-1 font-semibold text-amber-900 hover:bg-amber-100"
                >
                  <ExternalLink size={12} />目标 {result.objective_no}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {!!summary.overridden && (
        <section role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900">
          <strong>已人工确认证据充足：{summary.overridden} 项。</strong>
          <span className="ml-1 text-emerald-800/90">这些目标将随本轮结果导出，复核说明会写入工作簿的隐藏复核记录页。</span>
        </section>
      )}

      {analyzing && analysisJob && (
        <section className="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-sm" aria-live="polite" aria-label="RCM 诊断进度">
          <div className="flex items-center gap-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-blue-600 text-white">
              <LoaderCircle className="animate-spin" size={20} />
            </span>
            <div className="min-w-0">
              <h2 className="font-bold text-slate-900">RCM 诊断进行中</h2>
              <p className="mt-0.5 text-sm text-slate-600">{analysisJob.message}</p>
            </div>
            <span className="ml-auto shrink-0 text-sm font-bold text-blue-700">
              {Math.floor(analysisElapsedSeconds / 60)}:{String(analysisElapsedSeconds % 60).padStart(2, "0")}
            </span>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-blue-100">
            <div className="h-full rounded-full bg-blue-600 transition-all duration-500" style={{ width: `${Math.max(analysisJob.progress, 8)}%` }} />
          </div>
          <p className="mt-3 text-xs leading-5 text-slate-600">
            {analysisJob.stage === "model"
              ? "模型正在分析访谈片段；单次请求最长等待 180 秒，超时会显示具体批次和错误。"
              : "正在准备任务，完成后可进入结果溯源页。"}
          </p>
        </section>
      )}
      {!analyzing && analysisJob?.status === "failed" && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm leading-5 text-rose-800">
          <strong>RCM 诊断未完成：</strong>{analysisJob.error || analysisJob.message}
        </div>
      )}
      {!analyzing && analysisJob?.status === "completed" && !!analysisJob.warnings?.length && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-900">
          <strong>诊断已完成，但部分结论因缺少可播放证据而未采用：</strong>
          <ul className="mt-1 list-inside list-disc">
            {analysisJob.warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
          <p className="mt-1">请在溯源页复核这些控制目标；未采用的内容不会作为诊断结论导出。</p>
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
          <label className="min-w-0 flex-1">
            <span className="flex items-center gap-2 text-sm font-bold text-slate-900"><FileSpreadsheet size={18} className="text-blue-700" />RCM 控制矩阵工作簿</span>
            <input
              type="file"
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              disabled={loadingRCM || analyzing || exporting}
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                if (file) onRCMFile(file);
                event.currentTarget.value = "";
              }}
              className="mt-3 block w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-blue-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-blue-800"
            />
            <span className="mt-1 block break-all text-xs text-slate-500">{rcmFile?.name ?? "选择 .xlsx 文件；继续上一轮时可选择已导出的 Excel。"}</span>
          </label>
          <button
            type="button"
            onClick={onReadRCM}
            disabled={!rcmFile || loadingRCM || analyzing || exporting}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loadingRCM ? <LoaderCircle className="animate-spin" size={15} /> : <FileSpreadsheet size={15} />}
            {loadingRCM ? "正在解析工作簿…" : objectives.length ? `已读取 ${objectives.length} 个目标` : "读取控制目标"}
          </button>
        </div>
        {objectives.length > 0 && (
          <div className="mt-4 overflow-hidden rounded-xl border border-slate-200">
            <div className="grid grid-cols-[90px_1fr] bg-slate-100 px-4 py-2.5 text-xs font-semibold text-slate-600"><span>目标编号</span><span>控制目标</span></div>
            {objectives.map((objective) => (
              <div key={objective.objective_no} className="grid grid-cols-[90px_1fr] border-t border-slate-100 px-4 py-3 text-sm">
                <span className="font-bold text-blue-800">{objective.objective_no}</span><span className="text-slate-700">{objective.control_objective}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <label className="flex flex-col gap-2">
          <span className="flex items-center gap-2 text-sm font-bold text-slate-900"><History size={18} className="text-violet-700" />【可选】历史已归类好的 RCM 底稿表格</span>
          <input
            type="file"
            accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv"
            disabled={analyzing || exporting}
            onChange={(event) => {
              const file = event.currentTarget.files?.[0] ?? null;
              onHistoricalRcmFile(file);
              event.currentTarget.value = "";
            }}
            className="mt-1 block w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-violet-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-violet-800"
          />
          <span className="break-all text-xs text-slate-500">
            {historicalRcmFile
              ? `已选择：${historicalRcmFile.name}`
              : "支持 .xlsx / .csv。上传后，若同时提供新访谈逐字稿将执行增量更新与重新归类；若未提供逐字稿将执行历史底稿复核。"}
          </span>
          {historicalRcmFile && (
            <button
              type="button"
              onClick={() => onHistoricalRcmFile(null)}
              disabled={analyzing || exporting}
              className="self-start text-xs font-semibold text-rose-600 hover:underline disabled:opacity-50"
            >
              移除历史底稿
            </button>
          )}
        </label>
      </section>

      <section className="hidden" aria-hidden="true">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-blue-700">ANALYSIS STATUS</p>
            <h2 className="mt-1 font-bold text-slate-900">诊断概览</h2>
          </div>
          <span className="text-xs text-slate-500">{summary.total} 项控制目标 · {summary.diagnosed} 项已诊断</span>
        </div>
        <div className="mt-4 flex flex-col gap-3 sm:flex-row">
          <label className="relative min-w-0 flex-1">
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="搜索编号、控制目标或诊断内容"
              aria-label="搜索控制目标"
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
            />
          </label>
          <label className="flex items-center gap-2 text-xs font-semibold text-slate-600">
            状态筛选
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value as RcmStatusFilter)}
              aria-label="按诊断状态筛选"
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal text-slate-700 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
            >
              <option value="all">全部状态</option>
              <option value="diagnosed">已诊断</option>
              <option value="compliant">合规有效</option>
              <option value="risk">存在缺陷 / 风险</option>
              <option value="unassessed">待判断（仅涉及活动或频率之一）</option>
              <option value="pending">待诊断</option>
            </select>
          </label>
        </div>
        {objectives.length ? (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[1000px] border-collapse text-left text-sm">
              <thead>
                <tr className="bg-slate-100 text-xs text-slate-600">
                  <th className="px-3 py-3">编号</th>
                  <th className="min-w-56 px-3 py-3">控制目标详情</th>
                  <th className="min-w-[360px] px-3 py-3">关联证据链（多音频溯源）</th>
                  <th className="px-3 py-3">变更</th>
                  <th className="px-3 py-3">审计结论</th>
                  <th className="px-3 py-3">复核操作</th>
                </tr>
              </thead>
              <tbody>
                {visibleObjectives.map((objective) => {
                  const result = resultById.get(objective.objective_no);
                  const classified = result ? hasRcmClassification(result) : false;
                  return (
                  <tr key={objective.objective_no} className="border-t border-slate-200 align-top hover:bg-slate-50/70">
                      <td className="px-3 py-4 font-bold text-blue-800">{objective.objective_no}</td>
                      <td className="px-3 py-4">
                        <p className="font-semibold leading-5 text-slate-800">{objective.control_objective}</p>
                        {objective.category && (
                          <p className="mt-1 inline-flex rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-semibold text-indigo-800">大类：{objective.category}</p>
                        )}
                        {objective.key_procedure && <p className="mt-1 text-xs leading-5 text-slate-500">{objective.key_procedure}</p>}
                      </td>
                      <td className="px-3 py-3">
                        <EvidenceChain result={result} audioSources={audioSources} speakerNames={speakerNames} />
                      </td>
                      <td className="px-3 py-4">
                        {result?.change_type === "新增缺陷" && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-purple-200 bg-purple-50 px-2 py-1 text-[11px] font-bold text-purple-800">
                            <Sparkles size={12} />新增风险
                          </span>
                        )}
                        {result?.change_type === "状态修正" && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-bold text-amber-800">
                            <AlertTriangle size={12} />状态修正
                          </span>
                        )}
                        {!result?.change_type && <span className="text-xs text-slate-300">—</span>}
                      </td>
                      <td className="px-3 py-4">
                        {result?.validation_warning ? (
                          <span className="inline-flex max-w-44 items-start gap-1 rounded-full bg-amber-50 px-2 py-1 text-[11px] font-semibold leading-4 text-amber-800">
                            <AlertTriangle size={13} className="mt-0.5 shrink-0" />无有效证据
                          </span>
                        ) : result && classified && isRcmDefectAssessmentPending(result) ? (
                          <span className="inline-flex max-w-48 items-center gap-1 rounded-full bg-amber-50 px-2 py-1 text-[11px] font-semibold leading-4 text-amber-800">
                            <Clock3 size={13} className="shrink-0" />
                            {rcmPendingLabel(result)}
                          </span>
                        ) : result && classified ? (
                          <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] font-bold ${result.is_deficiency ? "bg-rose-50 text-rose-700" : "bg-emerald-50 text-emerald-700"}`}>
                            {result.is_deficiency ? <AlertTriangle size={13} /> : <CheckCircle2 size={13} />}
                            {result.is_deficiency ? "存在缺陷" : "有效"}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-1 text-[11px] font-semibold text-slate-500">
                            <Circle size={12} />{analysis ? "无证据，未归类" : "待诊断"}
                          </span>
                        )}
                        {result?.evidence_review_warning && (
                          <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800">
                            <AlertTriangle size={13} />证据归属提示
                          </span>
                        )}
                        {result?.is_ai_inferred && (
                          <span className="ml-1 inline-flex rounded-full bg-violet-50 px-2 py-1 text-[11px] font-semibold text-violet-700">
                            AI 推断
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-4">
                        {result ? (
                          <button
                            type="button"
                            onClick={() => onViewTrace(objective.objective_no)}
                            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-blue-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-blue-700 shadow-sm transition hover:border-blue-300 hover:bg-blue-50 focus:outline-none focus:ring-2 focus:ring-blue-200"
                            aria-label={`查看控制目标 ${objective.objective_no} 的证据溯源`}
                          >
                            <ExternalLink size={13} />查看证据溯源
                          </button>
                        ) : (
                          <span className="text-xs text-slate-400">诊断后可复核</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {!visibleObjectives.length && (
                  <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">没有符合搜索和状态筛选条件的控制目标。</td></tr>
                )}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-4 rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-900">
            {historicalRcmFile
              ? "尚未读取控制目标。将基于上传的历史底稿进行复核，控制目标由后端解析。"
              : "尚未绑定 RCM 控制目标，请先上传并读取工作簿。"}
          </p>
        )}
        {analysis && (
          <div className="mt-4 flex flex-wrap gap-5 border-t border-slate-100 pt-4 text-sm">
            <span>已归类 <strong className="text-slate-900">{summary.diagnosed}</strong> 项</span>
            <span>识别到缺陷 <strong className="text-rose-700">{summary.risks}</strong> 项</span>
            <span className="text-slate-500">AI 结果为分析建议，可在溯源页编辑或删除，无需逐项确认。</span>
          </div>
        )}
      </section>

      {analysis && !results.length && (
        <section className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          所有归类结论均已删除。你仍可查看溯源页，或导出不含本轮新增归类内容的工作簿。
        </section>
      )}
      {!analysis && (
        <section className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-12 text-center shadow-sm">
          <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-slate-100 text-slate-500"><ShieldAlert size={22} /></span>
          <h2 className="mt-3 font-semibold text-slate-800">尚未生成 RCM 诊断结果</h2>
          <p className="mx-auto mt-1 max-w-lg text-sm leading-6 text-slate-500">确认 RCM 目标与访谈逐字稿后，开始分析。校对后的访谈文本将发送至已配置的 LLM 服务；原始录音和 RCM 工作簿不会发送给该分析服务。</p>
        </section>
      )}

    </div>
  );
}
