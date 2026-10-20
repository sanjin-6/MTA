import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Circle,
  ClipboardCheck,
  FileSpreadsheet,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import type {
  RCMAnalysisJob,
  RCMObjective,
  RCMRootAnalysis,
  RCMRowAnalysis,
} from "../types";

function FindingCard({
  result,
  objective,
  demoMode,
  confirmed,
  disabled,
  onUpdate,
  onToggleConfirm,
}: {
  result: RCMRowAnalysis;
  objective?: RCMObjective;
  demoMode: boolean;
  confirmed: boolean;
  disabled: boolean;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
  onToggleConfirm: (objectiveNo: string) => void;
}) {
  const medium = result.is_deficiency && demoMode && result.objective_no === "B3";
  const frame = !result.is_deficiency
    ? "border-emerald-200 bg-white"
    : medium
      ? "border-amber-300 bg-amber-50/30"
      : "border-rose-300 bg-rose-50/30";
  const badge = !result.is_deficiency
    ? "bg-emerald-100 text-emerald-800"
    : medium
      ? "bg-amber-100 text-amber-900"
      : "bg-rose-100 text-rose-800";

  return (
    <article className={`overflow-hidden rounded-xl border-2 shadow-sm ${frame}`}>
      <div className="flex flex-col justify-between gap-3 border-b border-slate-200/70 px-4 py-4 sm:flex-row sm:items-start sm:px-5">
        <div className="flex min-w-0 gap-3">
          <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-lg ${badge}`}>
            {!result.is_deficiency ? <ShieldCheck size={19} /> : medium ? <AlertTriangle size={19} /> : <ShieldAlert size={19} />}
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-500">控制目标 {result.objective_no}</span>
              <span className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${badge}`}>
                {!result.is_deficiency ? "未识别到明确缺陷" : "识别到缺陷"}
              </span>
              {confirmed && <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2 py-1 text-[11px] font-semibold text-blue-800"><Check size={12} />已复核</span>}
            </div>
            <h3 className="mt-1.5 text-sm font-bold leading-6 text-slate-900">{objective?.control_objective || `RCM 控制目标 ${result.objective_no}`}</h3>
            {objective?.key_procedure && <p className="mt-1 text-xs leading-5 text-slate-500">关键程序：{objective.key_procedure}</p>}
          </div>
        </div>
        <button
          type="button"
          aria-pressed={confirmed}
          disabled={disabled}
          onClick={() => onToggleConfirm(result.objective_no)}
          className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${confirmed ? "border border-blue-200 bg-blue-50 text-blue-800" : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}
        >
          {confirmed ? <CheckCircle2 size={14} /> : <Circle size={14} />}
          {confirmed ? "复核完成" : "确认复核"}
        </button>
      </div>
      <div className="grid gap-x-7 gap-y-4 px-4 py-4 sm:grid-cols-2 sm:px-5">
        <label className="block">
          <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">实际控制活动</span>
          <textarea value={result.current_control_activities} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { current_control_activities: event.target.value })} rows={2} className="mt-1.5 w-full resize-y rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50" />
        </label>
        <label className="block">
          <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">控制频率</span>
          <input value={result.control_frequency} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { control_frequency: event.target.value })} className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50" />
        </label>
        <label className="block">
          <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">审计底稿摘要</span>
          <textarea value={result.walkthrough_document} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { walkthrough_document: event.target.value })} rows={3} className="mt-1.5 w-full resize-y rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50" />
        </label>
        <div className={`rounded-lg border p-3 ${!result.is_deficiency ? "border-emerald-100 bg-emerald-50/70" : medium ? "border-amber-200 bg-amber-50" : "border-rose-200 bg-rose-50"}`}>
          <span className={`text-[11px] font-bold uppercase tracking-wide ${!result.is_deficiency ? "text-emerald-800" : medium ? "text-amber-900" : "text-rose-800"}`}>控制差距与缺陷定性</span>
          <label className="mt-1.5 block">
            <span className="sr-only">控制差距</span>
            <textarea value={result.control_gap} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { control_gap: event.target.value })} rows={2} className="w-full resize-y rounded border border-transparent bg-white/80 px-2 py-1.5 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 disabled:bg-white/50" />
          </label>
          <label className="mt-2 block">
            <span className="sr-only">缺陷描述</span>
            <textarea value={result.deficiency} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { deficiency: event.target.value })} rows={2} className="w-full resize-y rounded border border-transparent bg-white/80 px-2 py-1.5 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 disabled:bg-white/50" />
          </label>
          <label className="mt-2 flex items-center gap-2 text-xs font-semibold text-slate-700">
            <input type="checkbox" checked={result.is_deficiency} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { is_deficiency: event.target.checked })} className="rounded border-slate-300 text-blue-600 focus:ring-blue-500" />
            标记为内控缺陷
          </label>
        </div>
        <div className="flex items-start gap-2 text-xs leading-5 text-slate-600 sm:col-span-2">
          <span className="shrink-0 font-semibold text-slate-500">访谈引用：</span>
          <textarea aria-label={`${result.objective_no}访谈引用`} value={result.reference} disabled={disabled} onChange={(event) => onUpdate(result.objective_no, { reference: event.target.value })} rows={1} className="min-w-0 flex-1 resize-y rounded border border-transparent bg-transparent px-1 py-0.5 outline-none focus:border-blue-200 focus:bg-white disabled:cursor-default" />
        </div>
      </div>
    </article>
  );
}

export default function StepThreeRcm({
  rcmFile,
  objectives,
  analysis,
  confirmedObjectiveNos,
  demoMode,
  analyzing,
  analysisJob,
  analysisElapsedSeconds,
  exporting,
  loadingRCM,
  onRCMFile,
  onReadRCM,
  onAnalyze,
  onUpdate,
  onToggleConfirm,
  onPrevious,
  onNext,
}: {
  rcmFile: File | null;
  objectives: RCMObjective[];
  analysis: RCMRootAnalysis | null;
  confirmedObjectiveNos: string[];
  demoMode: boolean;
  analyzing: boolean;
  analysisJob: RCMAnalysisJob | null;
  analysisElapsedSeconds: number;
  exporting: boolean;
  loadingRCM: boolean;
  onRCMFile: (file: File) => void;
  onReadRCM: () => void;
  onAnalyze: () => void;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
  onToggleConfirm: (objectiveNo: string) => void;
  onPrevious: () => void;
  onNext: () => void;
}) {
  const results = analysis?.results ?? [];
  const defects = results.filter((result) => result.is_deficiency).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 03 · RCM BINDING & ANALYSIS</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">绑定 RCM 并分析风险矩阵</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">转录与校对完成后再上传 RCM 工作簿。也可上传上一轮导出的 Excel，新的访谈分析将追加到已有底稿。</p>
        </div>
        <button type="button" onClick={onAnalyze} disabled={demoMode || analyzing || exporting || !objectives.length} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">
          {analyzing ? <LoaderCircle className="animate-spin" size={16} /> : analysis ? <RefreshCw size={15} /> : <Sparkles size={16} />}
          {analyzing ? "正在诊断 RCM…" : demoMode ? "演示结果不可重新分析" : analysis ? "重新分析" : "开始 RCM 缺陷诊断"}
        </button>
      </div>

      {analyzing && analysisJob && (
        <section
          className="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-sm"
          aria-live="polite"
          aria-label="RCM 诊断进度"
        >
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
            <div
              className="h-full rounded-full bg-blue-600 transition-all duration-500"
              style={{ width: `${Math.max(analysisJob.progress, 8)}%` }}
            />
          </div>
          <p className="mt-3 text-xs leading-5 text-slate-600">
            {analysisJob.stage === "model"
              ? "模型正在处理访谈文本，当前阶段可能暂时没有百分比变化；单次请求最长等待 180 秒，超时会显示具体错误。"
              : "正在准备任务，完成后会自动展示诊断结果。"}
          </p>
        </section>
      )}
      {!analyzing && analysisJob?.status === "failed" && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm leading-5 text-rose-800">
          <strong>RCM 诊断未完成：</strong>{analysisJob.error || analysisJob.message}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
          <label className="min-w-0 flex-1">
            <span className="flex items-center gap-2 text-sm font-bold text-slate-900"><FileSpreadsheet size={18} className="text-blue-700" />RCM 控制矩阵工作簿</span>
            <input
              type="file"
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                if (file) onRCMFile(file);
                event.currentTarget.value = "";
              }}
              className="mt-3 block w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-blue-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-blue-800"
            />
            <span className="mt-1 block break-all text-xs text-slate-500">{rcmFile?.name ?? "选择 .xlsx 文件；如继续上一轮，请选择上一轮导出的 Excel 底稿。"}</span>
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

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-blue-700">CONTROL OBJECTIVES</p>
            <h2 className="mt-1 font-bold text-slate-900">控制目标概览</h2>
          </div>
          <span className="text-xs text-slate-500">{objectives.length} 项绑定 · {results.length} 项已诊断</span>
        </div>
        {objectives.length ? (
          <div className="mt-4 flex flex-wrap gap-2">
            {objectives.map((objective) => {
              const result = results.find((item) => item.objective_no === objective.objective_no);
              return (
                <span key={objective.objective_no} className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${result?.is_deficiency ? "border-rose-200 bg-rose-50 text-rose-800" : result ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-50 text-slate-600"}`}>
                  {result ? result.is_deficiency ? <AlertTriangle size={13} /> : <CheckCircle2 size={13} /> : <Circle size={12} />}
                  {objective.objective_no}
                </span>
              );
            })}
          </div>
        ) : (
          <p className="mt-4 rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-900">尚未绑定 RCM 控制目标，请返回第一步上传并读取工作簿。</p>
        )}
      </section>

      {analysis && (
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><p className="text-xs text-slate-500">已诊断控制目标</p><p className="mt-1 text-2xl font-bold text-slate-900">{results.length}<span className="ml-1 text-sm font-medium text-slate-500">项</span></p></div>
          <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-4 shadow-sm"><p className="text-xs text-rose-800">识别到内控缺陷</p><p className="mt-1 text-2xl font-bold text-rose-800">{defects}<span className="ml-1 text-sm font-medium">项</span></p></div>
          <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 shadow-sm"><p className="text-xs text-blue-800">审计人员复核进度</p><p className="mt-1 text-2xl font-bold text-blue-800">{confirmedObjectiveNos.length}<span className="mx-1 text-sm font-medium">/</span>{results.length}<span className="ml-1 text-sm font-medium">项</span></p></div>
        </div>
      )}

      {results.length ? (
        <div className="space-y-4">
          {results.map((result) => (
            <FindingCard
              key={result.objective_no}
              result={result}
              objective={objectives.find((item) => item.objective_no === result.objective_no)}
              demoMode={demoMode}
              confirmed={confirmedObjectiveNos.includes(result.objective_no)}
              disabled={analyzing || exporting}
              onUpdate={onUpdate}
              onToggleConfirm={onToggleConfirm}
            />
          ))}
          <div className="flex items-start gap-2 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-xs leading-5 text-blue-900">
            <ClipboardCheck size={15} className="mt-0.5 shrink-0" />
            AI 内容仅为审计分析建议；导出前请逐项复核，审计结论须由审计人员独立判断。
          </div>
        </div>
      ) : (
        <section className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-12 text-center shadow-sm">
          <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-slate-100 text-slate-500"><ShieldAlert size={22} /></span>
          <h2 className="mt-3 font-semibold text-slate-800">尚未生成 RCM 诊断结果</h2>
          <p className="mx-auto mt-1 max-w-lg text-sm leading-6 text-slate-500">确认 RCM 目标与访谈逐字稿后，开始分析。校对后的访谈文本将发送至已配置的 LLM 服务；原始录音和 RCM 工作簿不会发送给该分析服务。完整访谈音频已在转录阶段发送至讯飞 LFASR 公有云。</p>
        </section>
      )}

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />上一步</button>
        <button type="button" onClick={onNext} disabled={!analysis || !results.length || analyzing || exporting} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">下一步：底稿导出<ArrowRight size={16} /></button>
      </div>
    </div>
  );
}
