import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Circle,
  FileSpreadsheet,
  History,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";

import type {
  RCMAnalysisJob,
  RCMObjective,
  RCMRootAnalysis,
  RCMRowAnalysis,
} from "../types";

export default function StepThreeRcm({
  rcmFile,
  historicalRcmFile,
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
  onPrevious,
  onNext,
}: {
  rcmFile: File | null;
  historicalRcmFile: File | null;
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
  onPrevious: () => void;
  onNext: () => void;
}) {
  const results = analysis?.results ?? [];
  const hasClassification = (result: RCMRowAnalysis) => Boolean(
    result.current_control_activities ||
    result.control_frequency ||
    result.walkthrough_document ||
    result.control_gap ||
    result.deficiency ||
    result.reference ||
    result.updated_status ||
    result.change_type ||
    result.is_deficiency,
  );
  const classifiedResults = results.filter(hasClassification);
  const defects = classifiedResults.filter((result) => result.is_deficiency).length;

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

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-blue-700">ANALYSIS STATUS</p>
            <h2 className="mt-1 font-bold text-slate-900">诊断概览</h2>
          </div>
          <span className="text-xs text-slate-500">{objectives.length} 项控制目标 · {classifiedResults.length} 项已归类</span>
        </div>
        {objectives.length ? (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-left text-sm">
              <thead><tr className="bg-slate-100 text-xs text-slate-600"><th className="px-3 py-2">目标编号</th><th className="px-3 py-2">控制目标</th><th className="px-3 py-2">诊断状态</th><th className="px-3 py-2">结果</th></tr></thead>
              <tbody>
                {objectives.map((objective) => {
                  const result = results.find((item) => item.objective_no === objective.objective_no);
                  return (
                    <tr key={objective.objective_no} className="border-t border-slate-200">
                      <td className="px-3 py-2 font-semibold text-blue-800">{objective.objective_no}</td>
                      <td className="px-3 py-2 text-slate-700">{objective.control_objective}</td>
                      <td className={`px-3 py-2 ${result?.validation_warning ? "font-semibold text-rose-700" : ""}`}>
                        {result?.validation_warning ? "证据校验未通过" : result && hasClassification(result) ? "已归类" : analysis ? "无证据，未归类" : "待诊断"}
                      </td>
                      <td className="px-3 py-2">
                        {result?.validation_warning
                          ? <span className="text-xs font-semibold text-rose-700">{result.validation_warning}</span>
                          : result && hasClassification(result)
                          ? <span className={`inline-flex items-center gap-1.5 text-xs font-semibold ${result.is_deficiency ? "text-rose-700" : "text-emerald-700"}`}>{result.is_deficiency ? <AlertTriangle size={13} /> : <CheckCircle2 size={13} />}{result.is_deficiency ? "识别到缺陷" : "未识别到明确缺陷"}</span>
                          : <Circle size={14} className="text-slate-300" />}
                      </td>
                    </tr>
                  );
                })}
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
            <span>已归类 <strong className="text-slate-900">{classifiedResults.length}</strong> 项</span>
            <span>识别到缺陷 <strong className="text-rose-700">{defects}</strong> 项</span>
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

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />上一步</button>
        <button type="button" onClick={onNext} disabled={!analysis || analyzing || exporting} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">下一步：结果溯源<ArrowRight size={16} /></button>
      </div>
    </div>
  );
}
