import {
  ArrowRight,
  AudioLines,
  Check,
  Circle,
  FileAudio2,
  LoaderCircle,
  Play,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import type { AudioSource, TranscriptionJob } from "../types";
import VoiceprintManager from "./VoiceprintManager";

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function UploadCard({
  title,
  description,
  files,
  accept,
  icon,
  onFiles,
}: {
  title: string;
  description: string;
  files: File[];
  accept: string;
  icon: ReactNode;
  onFiles: (files: File[]) => void;
}) {
  const [dragging, setDragging] = useState(false);
  return (
    <label
      className={`flex min-h-52 cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-5 py-6 text-center transition-colors ${
        dragging ? "border-blue-400 bg-blue-50" : files.length ? "border-emerald-200 bg-emerald-50/60" : "border-slate-300 bg-slate-50 hover:border-blue-300 hover:bg-blue-50/50"
      }`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        const candidates = Array.from(event.dataTransfer.files);
        if (candidates.length) onFiles(candidates);
      }}
    >
      <input
        className="sr-only"
        type="file"
        multiple
        accept={accept}
        onChange={(event) => {
          const candidates = Array.from(event.currentTarget.files ?? []);
          if (candidates.length) onFiles(candidates);
          event.currentTarget.value = "";
        }}
      />
      <span className={`mb-3 grid h-12 w-12 place-items-center rounded-xl ${files.length ? "bg-emerald-100 text-emerald-700" : "bg-white text-blue-600 shadow-sm"}`}>
        {files.length ? <Check size={22} /> : icon}
      </span>
      <strong className="text-sm font-semibold text-slate-800">{title}</strong>
      <span className="mt-1 text-xs leading-5 text-slate-500">{files.length ? `已选择 ${files.length} 段录音 · ${formatBytes(files.reduce((total, file) => total + file.size, 0))}` : description}</span>
      <span className="mt-3 inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700">
        <UploadCloud size={14} /> {files.length ? "继续添加或拖放录音" : "选择多个文件或拖放录音"}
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
  audioSources,
  job,
  working,
  apiOnline,
  demoMode,
  onAudioFiles,
  onRemoveAudio,
  onStart,
  onLoadDemo,
}: {
  audioSources: AudioSource[];
  job: TranscriptionJob | null;
  working: boolean;
  apiOnline: boolean | null;
  demoMode: boolean;
  onAudioFiles: (files: File[]) => void;
  onRemoveAudio: (sourceId: string) => void;
  onStart: () => void;
  onLoadDemo: () => void;
}) {
  const audioFiles = audioSources.map((source) => source.file);
  const progress = job?.progress ?? 0;
  const currentStage = progressStages.reduce(
    (activeStage, stage, index) => progress >= stage.threshold ? index : activeStage,
    -1,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 01 · INTERVIEW AUDIO</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">上传访谈录音</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">可一次选择多段访谈录音并逐段完成转录、说话人分离与校对。RCM 工作簿将在转录完成后单独绑定。</p>
        </div>
        <button type="button" onClick={onLoadDemo} className="self-start rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100 sm:self-auto">
          载入 Demo 示例
        </button>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="mb-5 flex items-center gap-2">
          <AudioLines size={18} className="text-blue-700" />
          <h2 className="font-bold text-slate-900">访谈录音</h2>
          <span className="ml-auto text-xs text-slate-500">MP3 / WAV / M4A · 单段最大 500 MB</span>
        </div>
        {demoMode ? (
          <div className="grid gap-4 sm:grid-cols-2">
            {[
              { icon: <FileAudio2 size={20} />, title: "2026_财务现金管理访谈_李经理.mp3", detail: "静态示例音频 · 不含实际录音" },
            ].map((item) => (
              <div key={item.title} className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-white text-amber-700">{item.icon}</span>
                <span className="min-w-0"><strong className="block break-all text-xs font-semibold text-slate-800">{item.title}</strong><span className="mt-1 block text-xs text-amber-800">{item.detail}</span></span>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid gap-5">
            <UploadCard
              title="上传一段或多段访谈录音"
              description="可多选或分批添加访谈原始音频"
              files={audioFiles}
              accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
              icon={<FileAudio2 size={23} />}
              onFiles={onAudioFiles}
            />
          </div>
        )}
        {!demoMode && audioSources.length > 0 && (
          <ul className="mt-4 divide-y divide-slate-200 rounded-xl border border-slate-200">
            {audioSources.map(({ source_id, file }, index) => (
              <li key={source_id} className="flex items-center gap-3 px-4 py-3">
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-blue-50 text-blue-700"><Play size={14} fill="currentColor" /></span>
                <span className="min-w-0 flex-1"><strong className="block truncate text-sm text-slate-800">{index + 1}. {file.name}</strong><span className="text-xs text-slate-500">{formatBytes(file.size)}</span></span>
                <button type="button" onClick={() => onRemoveAudio(source_id)} disabled={working} className="text-xs font-semibold text-rose-700 hover:text-rose-900 disabled:opacity-50">移除</button>
              </li>
            ))}
          </ul>
        )}
        {!demoMode && (
          <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
            标准化后的完整访谈音频会上传至讯飞 LFASR 公有云进行转写和说话人分离；若登记了声纹，每位说话人的最长片段（最多 12 秒）也会发送至讯飞声纹服务查询候选身份。转写文本会发送至配置的 Qwen3.5-Plus 或 OpenAI 服务进行 RCM 分析。请仅上传已获准用于这些云端处理的录音、声纹样本与文本。
          </p>
        )}
      </section>

      {!demoMode && <VoiceprintManager />}

      {working && job && (
        <section className="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-sm sm:p-7" aria-live="polite">
          <div className="flex items-center gap-3">
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-blue-600 text-white"><LoaderCircle className="animate-spin" size={20} /></span>
            <div>
              <h2 className="font-bold text-slate-900">正在转录访谈录音</h2>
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
          <p className="font-semibold">录音已就绪，开始转录</p>
          <p className="mt-1 text-xs text-slate-300">{demoMode ? "使用已加载的静态演示数据继续向导" : `共 ${audioSources.length} 段录音 · 转录后再绑定 RCM 工作簿`}</p>
        </div>
        <button
          type="button"
          onClick={onStart}
          disabled={(!demoMode && (!audioSources.length || apiOnline === false)) || working}
          className="inline-flex min-w-52 items-center justify-center gap-2 rounded-lg bg-blue-500 px-5 py-3 text-sm font-bold text-white shadow-sm transition-colors hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {working ? <LoaderCircle className="animate-spin" size={17} /> : <Sparkles size={17} />}
          {working ? "正在转录…" : demoMode ? "继续 Demo 演示" : "开始转录"}
          {!working && <ArrowRight size={16} />}
        </button>
      </div>
    </div>
  );
}
