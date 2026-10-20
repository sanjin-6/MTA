import {
  ArrowLeft,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  LoaderCircle,
  Play,
  Printer,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { useRef, useState } from "react";

import type {
  AudioSourceUrl,
  EvidenceReference,
  RCMObjective,
  RCMRootAnalysis,
  TranscriptSegment,
} from "../types";
import { evidenceContext, formatTimestamp } from "../workflow";

function EvidencePlayback({
  evidence,
  audioSources,
  segments,
  speakerNames,
}: {
  evidence: EvidenceReference;
  audioSources: AudioSourceUrl[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const pendingPlayback = useRef(false);
  const [hovered, setHovered] = useState(false);
  const [playError, setPlayError] = useState("");
  const source = audioSources.find((item) => item.source_id === evidence.source_id);
  const context = evidenceContext(segments, evidence.source_id, evidence.start, evidence.end);
  if (!source || !context) return null;

  const playEvidence = () => {
    const audio = audioRef.current;
    if (!audio) return;
    setPlayError("");
    if (audio.readyState < HTMLMediaElement.HAVE_METADATA) {
      pendingPlayback.current = true;
      audio.load();
      return;
    }
    audio.currentTime = context.start;
    void audio.play().catch(() => setPlayError("浏览器无法播放此录音，请检查音频格式或浏览器权限。"));
  };

  return (
    <div
      className="group relative"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setHovered(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setHovered(false);
      }}
    >
      <span className="inline-flex items-center gap-1 rounded-md bg-blue-50 px-2 py-1 text-left text-[11px] font-semibold text-blue-800">
        <Play size={11} fill="currentColor" />
        {source.file.name} · {formatTimestamp(evidence.start)}
      </span>
      {hovered && (
        <div className="mt-2 w-full min-w-64 rounded-xl border border-slate-200 bg-white p-4 text-left shadow-xl">
          <p className="text-xs font-bold text-slate-800">录音证据 · {source.file.name}</p>
          <p className="mt-1 text-[11px] text-slate-500">
            引用 {formatTimestamp(evidence.start)}–{formatTimestamp(evidence.end)} · 播放上下文 {formatTimestamp(context.start)}–{formatTimestamp(context.end)}
          </p>
          <div className="mt-3 max-h-44 space-y-2 overflow-y-auto border-y border-slate-100 py-2">
            {context.dialogue.map((segment, index) => (
              <p key={`${segment.start}-${index}`} className="text-xs leading-5 text-slate-700">
                <span className="font-mono text-[10px] text-slate-400">{formatTimestamp(segment.start)}</span>{" "}
                <strong>{speakerNames[segment.speaker_id] || segment.speaker_label || segment.speaker_id}：</strong>
                {segment.text}
              </p>
            ))}
          </div>
          <audio
            ref={audioRef}
            controls
            preload="none"
            src={source.url}
            onLoadedMetadata={(event) => {
              if (!pendingPlayback.current) return;
              pendingPlayback.current = false;
              event.currentTarget.currentTime = context.start;
              void event.currentTarget.play().catch(() => setPlayError("浏览器无法播放此录音，请检查音频格式或浏览器权限。"));
            }}
            onTimeUpdate={(event) => {
              if (event.currentTarget.currentTime >= context.end) event.currentTarget.pause();
            }}
            className="mt-3 h-8 w-full"
            aria-label={`播放 ${source.file.name} 中的访谈证据`}
          />
          <button type="button" onClick={playEvidence} className="mt-2 text-xs font-semibold text-blue-700 hover:underline">
            播放所选对话上下文
          </button>
          {playError && <p role="alert" className="mt-2 text-xs text-rose-700">{playError}</p>}
        </div>
      )}
    </div>
  );
}

export default function StepFourExport({
  audioSources,
  rcmFile,
  objectives,
  segments,
  speakerNames,
  analysis,
  demoMode,
  exporting,
  readyToExport,
  exportNotice,
  onExport,
  onPrevious,
  onNewRound,
}: {
  audioSources: AudioSourceUrl[];
  rcmFile: File | null;
  objectives: RCMObjective[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  analysis: RCMRootAnalysis | null;
  demoMode: boolean;
  exporting: boolean;
  readyToExport: boolean;
  exportNotice: string;
  onExport: () => void;
  onPrevious: () => void;
  onNewRound: () => void;
}) {
  const results = analysis?.results ?? [];
  const deficiencies = results.filter((result) => result.is_deficiency);
  const sourceName = demoMode
    ? "2026_财务现金管理访谈_李经理.mp3"
    : audioSources.map((source) => source.file.name).join("、") || "未提供";
  const matrixName = demoMode ? "3.RCM_20260716.xlsx" : rcmFile?.name || "未提供";
  const objectiveName = objectives[0]?.control_objective || "现金及资金管理";
  const summary = demoMode
    ? "本次访谈对象为财务经理李经理，主要就现金及资金管理流程（Key Procedure B1-B3）进行穿行测试。通过本地语音转写及 RCM 矩阵对齐，共梳理控制目标 6 项，发现内控缺陷 2 处。"
    : `本次访谈逐字稿共 ${segments.length} 条记录，已对齐 ${results.length} 项 RCM 控制目标，识别到 ${deficiencies.length} 项待审计人员复核的缺陷。`;

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 04 · WORKPAPER EXPORT</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">穿行底稿预览与导出</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">查看本轮完整归类内容与可回听证据。导出后开始新一轮，并在 RCM 步骤重新上传导出的 Excel，即可将新分析追加为下一批次。</p>
        </div>
        <button type="button" onClick={onExport} disabled={exporting || !analysis || (!demoMode && !readyToExport)} className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50">
          {exporting ? <LoaderCircle className="animate-spin" size={16} /> : demoMode ? <Download size={16} /> : <FileSpreadsheet size={16} />}
          {exporting ? "正在准备文件…" : demoMode ? "一键模拟导出底稿" : "导出复核后的 Excel 底稿"}
        </button>
      </div>

      {!demoMode && !readyToExport && analysis && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-900">
          <ShieldCheck size={17} className="mt-0.5 shrink-0" />
          请在 RCM 缺陷诊断步骤完成全部 {results.length} 项结论复核后导出，避免未经确认的分析结果进入底稿。
        </div>
      )}
      {demoMode && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-900">
          <FileText size={17} className="mt-0.5 shrink-0" />
          当前为静态演示数据。导出的 HTML 文件仅用于界面演示，不是正式审计报告，也不包含真实访谈证据。
        </div>
      )}
      {exportNotice && <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"><CheckCircle2 size={17} />{exportNotice}</div>}

      <article className="mx-auto max-w-4xl rounded-sm border border-slate-300 bg-white shadow-lg print:shadow-none">
        <div className="border-b-4 border-slate-800 px-7 py-7 sm:px-12 sm:py-10">
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.2em] text-slate-500"><ShieldCheck size={16} />MTA · INTERNAL AUDIT</div>
            <span className="rounded border border-slate-300 px-2.5 py-1 text-[10px] font-semibold text-slate-500">底稿索引：RCM-B-01</span>
          </div>
          <h2 className="mt-8 text-center text-xl font-bold leading-8 text-slate-900 sm:text-2xl">2026年度现金及资金管理业务<br className="sm:hidden" />穿行测试底稿</h2>
          <p className="mt-2 text-center text-xs text-slate-500">WALKTHROUGH TESTING WORKPAPER</p>
          <div className="mt-7 grid gap-x-8 gap-y-3 border-y border-slate-200 py-4 text-xs sm:grid-cols-2">
            <p><span className="inline-block w-20 font-semibold text-slate-500">审计项目</span>年度内部控制审计</p>
            <p><span className="inline-block w-20 font-semibold text-slate-500">被审计领域</span>现金及资金管理</p>
            <p className="min-w-0"><span className="inline-block w-20 font-semibold text-slate-500">访谈录音</span><span className="break-all">{sourceName}</span></p>
            <p className="min-w-0"><span className="inline-block w-20 font-semibold text-slate-500">RCM 矩阵</span><span className="break-all">{matrixName}</span></p>
            <p><span className="inline-block w-20 font-semibold text-slate-500">审计对象</span>{demoMode ? "财务经理 李经理" : "访谈对象（请审计人员确认）"}</p>
            <p><span className="inline-block w-20 font-semibold text-slate-500">底稿日期</span>2026 年 7 月 16 日</p>
          </div>
        </div>
        <div className="space-y-7 px-7 py-7 sm:px-12 sm:py-9">
          <section>
            <h3 className="border-b border-slate-300 pb-2 text-sm font-bold text-slate-900">一、审计目标与范围</h3>
            <p className="mt-3 text-xs leading-6 text-slate-700">评估现金及资金管理相关关键控制的设计与执行情况，通过访谈及流程穿行程序，识别控制执行中的异常、差异和潜在内控缺陷。本次主要关注：{objectiveName}。</p>
          </section>
          <section>
            <h3 className="border-b border-slate-300 pb-2 text-sm font-bold text-slate-900">二、访谈及穿行测试摘要</h3>
            <p className="mt-3 text-xs leading-6 text-slate-700">{summary}</p>
            <p className="mt-2 text-[11px] leading-5 text-slate-500">访谈逐字稿：{segments.length} 条记录 · 说话人映射：{Object.values(speakerNames).join("、") || "未配置"}</p>
          </section>
          <section>
            <h3 className="border-b border-slate-300 pb-2 text-sm font-bold text-slate-900">三、RCM 控制执行与缺陷识别</h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[1250px] border-collapse text-left text-[11px] leading-5">
                <thead><tr className="bg-slate-100 text-slate-700"><th className="border border-slate-300 px-2 py-2">目标编号</th><th className="border border-slate-300 px-2 py-2">控制目标</th><th className="border border-slate-300 px-2 py-2">实际控制活动</th><th className="border border-slate-300 px-2 py-2">控制频率</th><th className="border border-slate-300 px-2 py-2">走访记录</th><th className="border border-slate-300 px-2 py-2">控制差距</th><th className="border border-slate-300 px-2 py-2">缺陷识别</th><th className="border border-slate-300 px-2 py-2">证据来源</th></tr></thead>
                <tbody>
                  {results.length ? results.map((result) => (
                    <tr key={result.objective_no} className="align-top">
                      <td className="border border-slate-300 px-2 py-2 font-semibold">{result.objective_no}</td>
                      <td className="border border-slate-300 px-2 py-2">{objectives.find((objective) => objective.objective_no === result.objective_no)?.control_objective}</td>
                      <td className="border border-slate-300 px-2 py-2">{result.current_control_activities}</td>
                      <td className="border border-slate-300 px-2 py-2">{result.control_frequency}</td>
                      <td className="border border-slate-300 px-2 py-2">{result.walkthrough_document}</td>
                      <td className="border border-slate-300 px-2 py-2">{result.control_gap}</td>
                      <td className={`border border-slate-300 px-2 py-2 font-medium ${result.is_deficiency ? "text-rose-800" : "text-emerald-800"}`}>{result.is_deficiency ? result.deficiency : "未识别到明确缺陷"}</td>
                      <td className="border border-slate-300 px-2 py-2">
                        <div className="space-y-1.5">
                          {(result.evidence ?? []).map((evidence, index) => (
                            <EvidencePlayback
                              key={`${evidence.source_id}-${evidence.start}-${index}`}
                              evidence={evidence}
                              audioSources={audioSources}
                              segments={segments}
                              speakerNames={speakerNames}
                            />
                          ))}
                          {!result.evidence?.length && <span className="text-slate-400">{result.reference || "无引用"}</span>}
                        </div>
                      </td>
                    </tr>
                  )) : (
                    <tr><td colSpan={8} className="border border-slate-300 px-3 py-4 text-center text-slate-500">尚无已复核的 RCM 分析结果</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section>
            <h3 className="border-b border-slate-300 pb-2 text-sm font-bold text-slate-900">四、审计结论</h3>
            {demoMode ? (
              <p className="mt-3 text-xs leading-6 text-slate-700">本模块总体内部控制基本健全，但在资金日常划转执行及银行对账留痕环节存在控制瑕疵。建议向管理层沟通发现并督促责任部门制定整改计划。本段为 Demo 示例，非正式审计意见。</p>
            ) : (
              <p className="mt-3 rounded border border-dashed border-slate-300 px-3 py-3 text-xs leading-6 text-slate-500">请审计人员结合补充证据、控制测试及缺陷重要性评估，独立填写最终审计结论。AI 分析摘要不构成审计意见。</p>
            )}
          </section>
          <div className="grid gap-8 border-t border-slate-200 pt-5 text-xs text-slate-600 sm:grid-cols-2">
            <p>编制人：________________　日期：____________</p>
            <p>复核人：________________　日期：____________</p>
          </div>
        </div>
        <footer className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-7 py-3 text-[10px] text-slate-400 sm:px-12"><span>MTA 智能审计工作台 · 受控审计资料</span><span>{demoMode ? "演示副本 · 不用于正式审计" : "内部使用"}</span></footer>
      </article>

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />返回 RCM 诊断</button>
        <div className="flex flex-col gap-2 sm:flex-row">
          {!demoMode && <button type="button" onClick={onNewRound} className="inline-flex items-center justify-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-4 py-2.5 text-sm font-semibold text-blue-800 hover:bg-blue-100"><RotateCcw size={15} />开始新一轮访谈</button>}
          <button type="button" onClick={() => window.print()} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><Printer size={15} />打印 / 另存为 PDF</button>
        </div>
      </div>
    </div>
  );
}
