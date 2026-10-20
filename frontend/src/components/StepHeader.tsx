import {
  Check,
  ClipboardCheck,
  FileAudio2,
  FileSpreadsheet,
  FileText,
  ShieldCheck,
} from "lucide-react";

import { useAuditStore } from "../store";

const steps = [
  { number: 1, title: "访谈录音", detail: "上传一段或多段录音", Icon: FileAudio2 },
  { number: 2, title: "转录校对", detail: "确认逐字稿与来源", Icon: ClipboardCheck },
  { number: 3, title: "诊断 RCM", detail: "导入矩阵并分析", Icon: FileSpreadsheet },
  { number: 4, title: "结果溯源", detail: "对话上下文与录音", Icon: FileText },
  { number: 5, title: "表格导出", detail: "预览并导出结果", Icon: FileSpreadsheet },
];

export default function StepHeader({
  apiOnline,
}: {
  apiOnline: boolean | null;
}) {
  const { currentStep, demoMode, setCurrentStep } = useAuditStore();

  return (
    <>
      <header className="bg-slate-800 text-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-4 sm:px-8">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-500 p-2"><ShieldCheck size={22} /></div>
            <div>
              <div className="text-lg font-bold leading-tight tracking-wide">AuditVoice <span className="text-blue-300">Pro</span></div>
              <div className="text-xs text-slate-300">内控审计智能工作台</div>
            </div>
          </div>
          <div className="flex items-center gap-3 text-xs">
            {demoMode && <span className="rounded-full border border-amber-300/40 bg-amber-400/10 px-3 py-1.5 font-medium text-amber-200">演示数据 · 非真实审计结果</span>}
            <span className="hidden items-center gap-2 rounded-full border border-slate-600 px-3 py-1.5 text-slate-200 sm:inline-flex">
              <span className={`h-2 w-2 rounded-full ${apiOnline === false ? "bg-rose-400" : apiOnline ? "bg-emerald-400" : "bg-slate-400"}`} />
              {apiOnline === null ? "正在连接" : apiOnline ? "本地服务已连接" : "后端不可用"}
            </span>
            <span className="hidden rounded-full bg-slate-700 px-3 py-1.5 text-slate-200 md:inline-flex">审计项目 · 现金及资金管理</span>
          </div>
        </div>
      </header>

      <nav aria-label="审计工作流步骤" className="border-b border-slate-200 bg-white">
        <div className="mx-auto grid max-w-7xl grid-cols-2 gap-2 px-5 py-4 sm:grid-cols-5 sm:px-8">
          {steps.map(({ number, title, detail, Icon }) => {
            const active = currentStep === number;
            const complete = currentStep > number;
            return (
              <button
                key={number}
                type="button"
                aria-current={active ? "step" : undefined}
                onClick={() => setCurrentStep(number)}
                className={`group flex min-h-16 items-center gap-3 rounded-xl border px-3 py-3 text-left transition-colors sm:px-4 ${
                  active
                    ? "border-blue-200 bg-blue-50 shadow-sm"
                    : "border-transparent bg-slate-50 hover:border-slate-200 hover:bg-white"
                }`}
              >
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full ${
                  active ? "bg-blue-600 text-white" : complete ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-600"
                }`}>
                  {complete ? <Check size={17} /> : active ? <Icon size={17} /> : <span className="text-sm font-bold">{number}</span>}
                </span>
                <span className="min-w-0">
                  <span className={`block truncate text-xs font-semibold sm:text-sm ${active ? "text-blue-800" : "text-slate-700"}`}>{number}. {title}</span>
                  <span className="mt-0.5 hidden text-xs text-slate-500 sm:block">{detail}</span>
                </span>
              </button>
            );
          })}
        </div>
      </nav>
    </>
  );
}
