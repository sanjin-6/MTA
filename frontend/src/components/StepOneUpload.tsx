import {
  Activity,
  ArrowRight,
  AudioLines,
  Check,
  Circle,
  FileAudio2,
  FileSpreadsheet,
  LoaderCircle,
  Play,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import type { RCMObjective, TranscriptionJob } from "../types";
import VoiceprintManager from "./VoiceprintManager";

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function useObjectUrl(file: File | null) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!file) {
      setUrl("");
      return;
    }
    const nextUrl = URL.createObjectURL(file);
    setUrl(nextUrl);
    return () => URL.revokeObjectURL(nextUrl);
  }, [file]);
  return url;
}

function UploadCard({
  title,
  description,
  file,
  accept,
  icon,
  onFile,
}: {
  title: string;
  description: string;
  file: File | null;
  accept: string;
  icon: ReactNode;
  onFile: (file: File) => void;
}) {
  const [dragging, setDragging] = useState(false);
  return (
    <label
      className={`flex min-h-52 cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-5 py-6 text-center transition-colors ${
        dragging ? "border-blue-400 bg-blue-50" : file ? "border-emerald-200 bg-emerald-50/60" : "border-slate-300 bg-slate-50 hover:border-blue-300 hover:bg-blue-50/50"
      }`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        const candidate = event.dataTransfer.files[0];
        if (candidate) onFile(candidate);
      }}
    >
      <input
        className="sr-only"
        type="file"
        accept={accept}
        onChange={(event) => {
          const candidate = event.currentTarget.files?.[0];
          if (candidate) onFile(candidate);
          event.currentTarget.value = "";
        }}
      />
      <span className={`mb-3 grid h-12 w-12 place-items-center rounded-xl ${file ? "bg-emerald-100 text-emerald-700" : "bg-white text-blue-600 shadow-sm"}`}>
        {file ? <Check size={22} /> : icon}
      </span>
      <strong className="text-sm font-semibold text-slate-800">{file ? file.name : title}</strong>
      <span className="mt-1 text-xs leading-5 text-slate-500">{file ? `${formatBytes(file.size)} · 已就绪` : description}</span>
      <span className="mt-3 inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700">
        <UploadCloud size={14} /> {file ? "点击更换文件" : "浏览或拖放文件"}
      </span>
    </label>
  );
}

const progressStages = [
  { threshold: 10, title: "音频预处理", detail: "FFmpeg · 16 kHz 单声道" },
  { threshold: 35, title: "上传访谈音频", detail: "讯飞 LFASR" },
  { threshold: 60, title: "云端转写与说话人分离", detail: "讯飞 LFASR" },
  { threshold: 90, title: "整理带时间戳逐字稿", detail: "准备校对" },
];

export default function StepOneUpload({
  audioFile,
  rcmFile,
  objectives,
  job,
  loadingRCM,
  working,
  apiOnline,
  demoMode,
  onAudioFile,
  onRCMFile,
  onReadRCM,
  onStart,
  onLoadDemo,
}: {
  audioFile: File | null;
  rcmFile: File | null;
  objectives: RCMObjective[];
  job: TranscriptionJob | null;
  loadingRCM: boolean;
  working: boolean;
  apiOnline: boolean | null;
  demoMode: boolean;
  onAudioFile: (file: File) => void;
  onRCMFile: (file: File) => void;
  onReadRCM: () => void;
  onStart: () => void;
  onLoadDemo: () => void;
}) {
  const audioUrl = useObjectUrl(audioFile);
  const progress = job?.progress ?? 0;
  const currentStage = progressStages.reduce(
    (activeStage, stage, index) => progress >= stage.threshold ? index : activeStage,
    -1,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 01 · PROJECT MATERIALS</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">文件与 RCM 绑定</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">上传访谈录音和控制矩阵工作簿；讯飞 LFASR 云端转写录音并进行说话人分离，再将带说话人和时间戳的逐字稿交由配置的 LLM（默认 Qwen3.5-Plus）分析。</p>
        </div>
        <button type="button" onClick={onLoadDemo} className="self-start rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100 sm:self-auto">
          载入 Demo 示例
        </button>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="mb-5 flex items-center gap-2">
          <AudioLines size={18} className="text-blue-700" />
          <h2 className="font-bold text-slate-900">访谈材料上传</h2>
          <span className="ml-auto text-xs text-slate-500">MP3 / WAV / M4A · 最大 500 MB</span>
        </div>
        {demoMode ? (
          <div className="grid gap-4 sm:grid-cols-2">
            {[
              { icon: <FileAudio2 size={20} />, title: "2026_财务现金管理访谈_李经理.mp3", detail: "静态示例音频 · 不含实际录音" },
              { icon: <FileSpreadsheet size={20} />, title: "3.RCM_20260716.xlsx", detail: `${objectives.length} 项演示控制目标 · 非真实工作簿` },
            ].map((item) => (
              <div key={item.title} className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-white text-amber-700">{item.icon}</span>
                <span className="min-w-0"><strong className="block break-all text-xs font-semibold text-slate-800">{item.title}</strong><span className="mt-1 block text-xs text-amber-800">{item.detail}</span></span>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid gap-5 md:grid-cols-2">
            <UploadCard
              title="上传访谈录音"
              description="访谈原始音频 · MP3、WAV 或 M4A"
              file={audioFile}
              accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
              icon={<FileAudio2 size={23} />}
              onFile={onAudioFile}
            />
            <UploadCard
              title="绑定 RCM 控制矩阵"
              description="Excel 工作簿 · .xlsx · 最大 50 MB"
              file={rcmFile}
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              icon={<FileSpreadsheet size={23} />}
              onFile={onRCMFile}
            />
          </div>
        )}
        {audioFile && audioUrl && (
          <div className="mt-4 flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:flex-row sm:items-center">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-blue-100 text-blue-700"><Play size={17} fill="currentColor" /></span>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-800">{audioFile.name}</p>
                <p className="text-xs text-slate-500">{formatBytes(audioFile.size)} · 原始音频</p>
              </div>
            </div>
            <audio className="h-9 w-full sm:max-w-xs" controls src={audioUrl} aria-label="预览访谈录音" />
          </div>
        )}
        {!demoMode && (
          <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
            标准化后的完整访谈音频会上传至讯飞 LFASR 公有云进行转写和说话人分离；若登记了声纹，每位说话人的最长片段（最多 12 秒）也会发送至讯飞声纹服务查询候选身份。转写文本会发送至配置的 Qwen3.5-Plus 或 OpenAI 服务进行 RCM 分析。请仅上传已获准用于这些云端处理的录音、声纹样本与文本。
          </p>
        )}
      </section>

      {!demoMode && <VoiceprintManager />}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div className="flex items-center gap-2">
            <FileSpreadsheet size={18} className="text-blue-700" />
            <h2 className="font-bold text-slate-900">RCM 矩阵绑定详情</h2>
          </div>
          <button
            type="button"
            onClick={onReadRCM}
            disabled={!rcmFile || loadingRCM || apiOnline === false}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loadingRCM ? <LoaderCircle className="animate-spin" size={15} /> : <Activity size={15} />}
            {loadingRCM ? "正在解析工作簿…" : objectives.length ? `已读取 ${objectives.length} 个控制目标` : "读取 RCM 工作簿"}
          </button>
        </div>
        {objectives.length > 0 ? (
          <div className="mt-4 overflow-hidden rounded-xl border border-slate-200">
            <div className="grid grid-cols-[80px_1fr] bg-slate-100 px-4 py-2.5 text-xs font-semibold text-slate-600">
              <span>目标编号</span><span>控制目标</span>
            </div>
            {objectives.map((objective) => (
              <div key={objective.objective_no} className="grid grid-cols-[80px_1fr] border-t border-slate-100 px-4 py-3 text-sm">
                <span className="font-bold text-blue-800">{objective.objective_no}</span>
                <span className="text-slate-700">{objective.control_objective}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-5 text-center text-sm text-slate-500">
            {rcmFile ? "读取 RCM 工作簿后，将在此展示矩阵控制目标。" : "上传 .xlsx 工作簿以查看控制目标绑定详情。"}
          </div>
        )}
      </section>

      {working && job && (
        <section className="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-sm sm:p-7" aria-live="polite">
          <div className="flex items-center gap-3">
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-blue-600 text-white"><LoaderCircle className="animate-spin" size={20} /></span>
            <div>
              <h2 className="font-bold text-slate-900">正在进行智能分析</h2>
              <p className="mt-0.5 text-sm text-slate-600">{job.message}</p>
            </div>
            <span className="ml-auto text-xl font-bold text-blue-700">{progress}%</span>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-blue-100">
            <div className="h-full rounded-full bg-blue-600 transition-all duration-500" style={{ width: `${progress}%` }} />
          </div>
          <div className="mt-5 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {progressStages.map((stage, index) => {
              const complete = currentStage > index || job.status === "completed";
              const active = currentStage === index && working;
              return (
                <div key={stage.title} className={`flex items-center gap-2 rounded-lg border px-3 py-2.5 ${complete ? "border-emerald-200 bg-emerald-50" : active ? "border-blue-200 bg-white" : "border-slate-200 bg-white/60"}`}>
                  <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full ${complete ? "bg-emerald-100 text-emerald-700" : active ? "bg-blue-100 text-blue-700" : "bg-slate-100 text-slate-400"}`}>
                    {complete ? <Check size={13} /> : active ? <LoaderCircle className="animate-spin" size={13} /> : <Circle size={12} />}
                  </span>
                  <span><span className="block text-xs font-semibold text-slate-800">{stage.title}</span><span className="text-[10px] text-slate-500">{stage.detail}</span></span>
                </div>
              );
            })}
          </div>
        </section>
      )}
      {job?.status === "failed" && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{job.error || job.message}</div>
      )}

      <div className="flex flex-col items-center justify-between gap-4 rounded-2xl bg-slate-800 px-5 py-5 text-white shadow-sm sm:flex-row sm:px-7">
        <div>
          <p className="font-semibold">材料已就绪，开始智能分析</p>
          <p className="mt-1 text-xs text-slate-300">{demoMode ? "使用已加载的静态演示数据继续向导" : "讯飞 LFASR 云端转写与说话人分离 · 完成后自动进入校对"}</p>
        </div>
        <button
          type="button"
          onClick={onStart}
          disabled={(!demoMode && (!audioFile || !rcmFile || objectives.length === 0 || apiOnline === false)) || working || loadingRCM}
          className="inline-flex min-w-52 items-center justify-center gap-2 rounded-lg bg-blue-500 px-5 py-3 text-sm font-bold text-white shadow-sm transition-colors hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {working ? <LoaderCircle className="animate-spin" size={17} /> : <Sparkles size={17} />}
          {working ? "正在智能分析…" : demoMode ? "继续 Demo 演示" : "开始智能分析"}
          {!working && <ArrowRight size={16} />}
        </button>
      </div>
    </div>
  );
}
