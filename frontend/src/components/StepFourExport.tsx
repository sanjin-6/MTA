import {
  ArrowLeft,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  LoaderCircle,
  Plus,
} from "lucide-react";

import type { RCMObjective, RCMRootAnalysis, RCMRowAnalysis } from "../types";
import {
  formatNumberedText,
  formatReferenceWithSources,
  formatReviewColumns,
  formatSourceQuoteSnippets,
  getRcmExportValidationIssues,
  isRcmDefectAssessmentPending,
  rcmPendingLabel,
} from "../workflow";
import EvidenceOverrideControl from "./EvidenceOverrideControl";

export default function StepFourExport({
  objectives,
  analysis,
  demoMode,
  exporting,
  exportNotice,
  onExport,
  onUpdate,
  onPrevious,
  onNewRound,
}: {
  objectives: RCMObjective[];
  analysis: RCMRootAnalysis | null;
  demoMode: boolean;
  exporting: boolean;
  exportNotice: string;
  onExport: () => void;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
  onPrevious: () => void;
  onNewRound: () => void;
}) {
  const results = analysis?.results ?? [];
  const validationIssues = getRcmExportValidationIssues(results);

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 05 · WORKPAPER EXPORT</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">归类结果表格与导出</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">下载文件将沿用上传的 RCM 工作簿、工作表和原有版式，在对应控制目标行写入本轮保留的结论；若模板没有结论列，会在原表右侧补充必要列。下方预览的列与内容格式（控制活动编号、合并时间段、原话片段编号、复核状态）与导出的 Excel 保持一致。</p>
        </div>
        <button
          type="button"
          onClick={onExport}
          disabled={exporting || !analysis}
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {exporting ? <LoaderCircle className="animate-spin" size={16} /> : demoMode ? <Download size={16} /> : <FileSpreadsheet size={16} />}
          {exporting ? "正在准备文件…" : demoMode ? "下载示例表格" : "导出 Excel 表格"}
        </button>
      </div>

      {demoMode && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-900">
          当前为静态演示数据。导出的 HTML 表格仅用于界面演示，不是正式审计报告，也不包含真实访谈证据。
        </div>
      )}
      {validationIssues.length > 0 && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <strong>以下 {validationIssues.length} 项未通过证据校验：</strong>
          <ul className="mt-2 space-y-2 text-xs leading-5">
            {validationIssues.map((result) => (
              <li key={result.objective_no} className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-white/70 px-2 py-1.5">
                <span className="min-w-0 flex-1 break-words">控制目标 {result.objective_no}：{result.validation_warning}</span>
                <EvidenceOverrideControl result={result} onUpdate={onUpdate} />
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs">导出不会因此中断：这些目标会按“事实写入、结论留空”导出，并在工作簿的“待复核清单”页列出；人工核对录音或逐字稿后可标记证据充足放行，放行记录写入“人工复核记录”页。也可回到“诊断与溯源”删除该条结论或重新诊断，其余目标不受影响。</p>
        </div>
      )}
      {exportNotice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle2 size={17} />{exportNotice}
        </div>
      )}

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="font-bold text-slate-900">RCM 归类结果</h2>
            <p className="mt-1 text-xs text-slate-500">共 {results.length} 项保留结论 · {results.filter((result) => result.is_deficiency).length} 项识别到缺陷</p>
          </div>
          {!results.length && <span className="text-xs text-slate-500">删除的结论不会写入本轮新增内容</span>}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1200px] border-collapse text-left text-xs leading-5">
            <thead>
              <tr className="bg-slate-100 text-slate-700">
                <th className="border-b border-slate-200 px-3 py-3">Control objective No.</th>
                <th className="border-b border-slate-200 px-3 py-3">Control objective</th>
                <th className="border-b border-slate-200 px-3 py-3">Current Control Activities</th>
                <th className="border-b border-slate-200 px-3 py-3">Frequency of control activities</th>
                <th className="border-b border-slate-200 px-3 py-3">Walkthrough document</th>
                <th className="border-b border-slate-200 px-3 py-3">Control gap noted</th>
                <th className="border-b border-slate-200 px-3 py-3">Deficiency</th>
                <th className="border-b border-slate-200 px-3 py-3">Reference</th>
                <th className="border-b border-slate-200 px-3 py-3">Source Quote Snippets</th>
                <th className="border-b border-slate-200 px-3 py-3">Evidence Review Status</th>
                <th className="border-b border-slate-200 px-3 py-3">Evidence Review Issue</th>
                <th className="border-b border-slate-200 px-3 py-3">Review Suggestion</th>
              </tr>
            </thead>
            <tbody>
              {results.length ? results.map((result) => {
                const review = formatReviewColumns(result);
                const reference = formatReferenceWithSources(result);
                const snippets = formatSourceQuoteSnippets(result);
                return (
                <tr key={result.objective_no} className="align-top odd:bg-white even:bg-slate-50/70">
                  <td className="border-b border-slate-100 px-3 py-3 font-bold text-blue-800">{result.objective_no}</td>
                  <td className="border-b border-slate-100 px-3 py-3">{objectives.find((objective) => objective.objective_no === result.objective_no)?.control_objective || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3 whitespace-pre-wrap">{formatNumberedText(result.current_control_activities) || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3">{result.control_frequency || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3 text-slate-400" title="Walkthrough document 由审计员手工填写，不写入 AI 结果">手工填写</td>
                  <td className="border-b border-slate-100 px-3 py-3">{result.control_gap || "—"}</td>
                  <td className={`border-b border-slate-100 px-3 py-3 font-medium ${
                    result.is_deficiency
                      ? "text-rose-800"
                      : result.validation_warning && !result.manual_review_override
                        ? "text-amber-800"
                        : isRcmDefectAssessmentPending(result)
                          ? "text-amber-800"
                          : "text-emerald-800"
                  }`}>
                    {result.is_deficiency
                      ? result.deficiency || "识别到缺陷"
                      : result.validation_warning && !result.manual_review_override
                        ? "本轮未形成结论"
                        : isRcmDefectAssessmentPending(result)
                          ? rcmPendingLabel(result)
                          : result.conclusion_status === "effective"
                            ? "判定有效"
                            : "未识别到明确缺陷"}
                    {result.is_ai_inferred && <span className="ml-1 text-violet-700">（AI 推断）</span>}
                  </td>
                  <td className="border-b border-slate-100 px-3 py-3 whitespace-pre-wrap break-all text-slate-600">{reference || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3 whitespace-pre-wrap break-all text-slate-600">{snippets || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3">
                    {review.status ? (
                      <span className={`inline-flex rounded-md border px-2 py-0.5 text-[11px] font-semibold ${review.tone === "released" ? "text-emerald-700 bg-emerald-50 border-emerald-200" : "text-amber-700 bg-amber-50 border-amber-200"}`}>{review.status}</span>
                    ) : ("—")}
                  </td>
                  <td className="border-b border-slate-100 px-3 py-3 break-words text-slate-600">{review.issue || "—"}</td>
                  <td className="border-b border-slate-100 px-3 py-3 break-words text-slate-500">{review.suggestion || "—"}</td>
                </tr>
                );
              }) : (
                <tr><td colSpan={12} className="px-4 py-12 text-center text-sm text-slate-500">当前没有保留的归类结论。可导出原工作簿，保留其中已有内容。</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />返回结果溯源</button>
        <button type="button" onClick={onNewRound} className="inline-flex items-center justify-center gap-2 rounded-lg border border-blue-200 bg-white px-4 py-2.5 text-sm font-semibold text-blue-800 hover:bg-blue-50"><Plus size={16} />开始新一轮分析</button>
      </div>
    </div>
  );
}
