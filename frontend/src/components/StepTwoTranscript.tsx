import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Download,
  Headphones,
  LoaderCircle,
  Mic2,
  Sparkles,
  UserRound,
} from "lucide-react";
import { useState, type RefObject } from "react";

import type { AudioSourceUrl, SpeakerMatch, SpeakerRole, TranscriptSegment } from "../types";
import { downloadTranscriptXlsx } from "../transcriptExport";
import { filterTranscriptSegments, formatTimestamp } from "../workflow";

const speakerOptions: Record<string, string[]> = {
  "Speaker 0": ["审计师-张三", "内部审计主管-王伟", "外部合规顾问-赵芳"],
  "Speaker 1": ["财务经理-李经理", "资金主管-王明", "出纳员-小陈"],
};

export default function StepTwoTranscript({
  audioSources,
  activeAudioSourceId,
  audioElementRef,
  segments,
  speakerNames,
  speakerRoles,
  speakerMatches,
  disabled,
  correctionDisabled,
  correcting,
  correctionNotice,
  onSpeakerChange,
  onSpeakerRoleChange,
  onEdit,
  onCorrect,
  onSourceChange,
  onSeek,
  onPrevious,
  onNext,
}: {
  audioSources: AudioSourceUrl[];
  activeAudioSourceId: string | null;
  audioElementRef: RefObject<HTMLAudioElement | null>;
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  speakerRoles: Record<string, SpeakerRole>;
  speakerMatches: SpeakerMatch[];
  disabled: boolean;
  correctionDisabled: boolean;
  correcting: boolean;
  correctionNotice: string;
  onSpeakerChange: (speakerId: string, name: string) => void;
  onSpeakerRoleChange: (speakerId: string, role: SpeakerRole | null) => void;
  onEdit: (index: number, text: string) => void;
  onCorrect: () => void;
  onSourceChange: (sourceId: string) => void;
  onSeek: (seconds: number, sourceId: string) => void;
  onPrevious: () => void;
  onNext: () => void;
}) {
  const speakerIds = Array.from(new Set(segments.map((segment) => segment.speaker_id))).sort();
  const matchesBySpeaker = new Map(speakerMatches.map((match) => [match.speaker_id, match]));
  const activeSource = audioSources.find((source) => source.source_id === activeAudioSourceId)
    ?? audioSources[0];
  const hasUnassignedSegmentsOnly = segments.length > 0 && segments.every((segment) => !segment.source_id);
  const visibleSegments = filterTranscriptSegments(
    segments,
    hasUnassignedSegmentsOnly && audioSources.length === 1 ? null : activeSource?.source_id ?? null,
  );
  const [downloadError, setDownloadError] = useState("");

  const handleDownload = async () => {
    setDownloadError("");
    try {
      await downloadTranscriptXlsx(segments, audioSources, speakerNames);
    } catch (error) {
      setDownloadError(error instanceof Error ? `逐字稿 Excel 导出失败：${error.message}` : "逐字稿 Excel 导出失败，请稍后重试。");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">STEP 02 · TRANSCRIPT REVIEW</p>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">转录校对</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">核对带时间戳的对话文本，统一映射访谈人与说话人身份；修改内容会同步用于后续 RCM 分析。</p>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div className="flex items-center gap-2">
            <UserRound size={18} className="text-blue-700" />
            <h2 className="font-bold text-slate-900">说话人身份全局映射</h2>
          </div>
          <span className="text-xs text-slate-500">{speakerIds.length} 位说话人 · 修改后全局实时更新</span>
        </div>
        {speakerIds.length ? (
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            {speakerIds.map((speakerId, index) => {
              const options = speakerOptions[speakerId] ?? [];
              const selected = speakerNames[speakerId] || speakerId;
              const candidate = matchesBySpeaker.get(speakerId);
              return (
                <label key={speakerId} className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full ${index % 2 ? "bg-violet-100 text-violet-700" : "bg-blue-100 text-blue-700"}`}>
                    <Mic2 size={17} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs font-medium text-slate-500">{speakerId}</span>
                    <select
                      aria-label={`${speakerId}身份名称`}
                      value={selected}
                      disabled={disabled}
                      onChange={(event) => onSpeakerChange(speakerId, event.target.value)}
                      className="mt-1 w-full rounded-md border-0 bg-transparent p-0 text-sm font-semibold text-slate-800 outline-none focus:ring-2 focus:ring-blue-300"
                    >
                      {!options.includes(selected) && <option value={selected}>{selected}</option>}
                      {options.map((name) => <option key={name} value={name}>{name}</option>)}
                    </select>
                    <select
                      aria-label={`${speakerId}访谈角色`}
                      value={speakerRoles[speakerId] ?? ""}
                      disabled={disabled}
                      onChange={(event) => onSpeakerRoleChange(
                        speakerId,
                        event.target.value ? event.target.value as SpeakerRole : null,
                      )}
                      className="mt-1 w-full rounded-md border border-slate-200 bg-white px-2 py-1.5 text-xs text-slate-700 outline-none focus:ring-2 focus:ring-blue-300"
                    >
                      <option value="">未指定角色</option>
                      <option value="interviewer">访谈人（通常为审计人员）</option>
                      <option value="interviewee">被访谈人（提供控制执行情况）</option>
                    </select>
                    {candidate && (
                      <div className="mt-2 rounded-md border border-violet-200 bg-violet-50 px-2.5 py-2">
                        <p className="text-xs text-violet-900">
                          声纹候选：<strong>{candidate.candidate_name}</strong>
                          <span className="ml-1 text-violet-700">· 相似度 {Math.round(candidate.score * 100)}%</span>
                        </p>
                        {selected !== candidate.candidate_name && (
                          <button
                            type="button"
                            disabled={disabled}
                            onClick={() => onSpeakerChange(speakerId, candidate.candidate_name)}
                            className="mt-1 text-xs font-semibold text-violet-800 underline underline-offset-2 disabled:opacity-50"
                          >
                            确认并绑定此身份
                          </button>
                        )}
                      </div>
                    )}
                  </span>
                </label>
              );
            })}
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-7 text-center text-sm text-slate-500">完成音频转录后，将在这里映射说话人身份。</div>
        )}
      </section>

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-4 sm:flex-row sm:items-center sm:px-7">
          <div>
            <h2 className="font-bold text-slate-900">访谈逐字稿</h2>
            <p className="mt-1 text-xs text-slate-500">
              当前录音共 {visibleSegments.length} 条语音片段 / 全部 {segments.length} 条，来自 {audioSources.length} 段录音 · 点击时间戳定位原始录音
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleDownload()}
              disabled={!segments.length}
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-emerald-200 bg-white px-3.5 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Download size={14} />下载逐字稿 Excel
            </button>
            {audioSources.length > 1 && (
              <label className="text-xs text-slate-500">
                当前录音
                <select
                  aria-label="选择访谈录音"
                  value={activeSource?.source_id ?? ""}
                  onChange={(event) => onSourceChange(event.target.value)}
                  className="ml-2 max-w-52 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700"
                >
                  {audioSources.map((source) => <option key={source.source_id} value={source.source_id}>{source.file.name}</option>)}
                </select>
              </label>
            )}
            <button
              type="button"
              onClick={onCorrect}
              disabled={!segments.length || disabled || correctionDisabled || correcting}
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-blue-200 bg-white px-3.5 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {correcting ? <LoaderCircle className="animate-spin" size={14} /> : <Sparkles size={14} />}
              {correcting ? "正在进行术语校对…" : "AI 术语校对"}
            </button>
          </div>
        </div>
        {activeSource && (
          <div className="border-b border-slate-100 px-5 py-3 sm:px-7">
            <audio ref={audioElementRef} className="h-9 w-full" controls src={activeSource.url} preload="metadata" aria-label={`${activeSource.file.name}访谈录音播放器`} />
          </div>
        )}
        {correctionNotice && (
          <div role="status" className="mx-5 mt-4 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-3 text-xs leading-5 text-emerald-800 sm:mx-7">
            <CheckCircle2 size={15} className="mt-0.5 shrink-0" />{correctionNotice}
          </div>
        )}
        {downloadError && <p role="alert" className="mx-5 mt-4 text-xs text-rose-700 sm:mx-7">{downloadError}</p>}
        {visibleSegments.length ? (
          <div className="divide-y divide-slate-100">
            {visibleSegments.map(({ segment, index }) => {
              const speakerName = speakerNames[segment.speaker_id] || segment.speaker_id;
              const sourceId = segment.source_id || (audioSources.length === 1 ? audioSources[0].source_id : undefined);
              return (
                <article key={`${segment.speaker_id}-${segment.start}-${index}`} className="grid gap-3 px-5 py-4 transition-colors hover:bg-slate-50/70 sm:grid-cols-[100px_1fr] sm:gap-5 sm:px-7">
                  <button
                    type="button"
                    onClick={() => sourceId && onSeek(segment.start, sourceId)}
                    disabled={!sourceId}
                    title="跳转到访谈录音中的此处"
                    className="flex h-fit items-center gap-1.5 text-left font-mono text-xs font-semibold text-blue-700 hover:text-blue-900 disabled:cursor-default disabled:text-slate-400"
                  >
                    <Clock3 size={13} />{formatTimestamp(segment.start)}
                  </button>
                  <div className="min-w-0">
                    <div className="mb-2 flex items-center gap-2">
                      <span className={`grid h-6 w-6 place-items-center rounded-full ${index % 2 ? "bg-violet-100 text-violet-700" : "bg-blue-100 text-blue-700"}`}><UserRound size={12} /></span>
                      <span className="text-xs font-semibold text-slate-700">{speakerName}</span>
                      <span className="text-[11px] text-slate-400">{formatTimestamp(segment.start)} – {formatTimestamp(segment.end)}</span>
                      {segment.source_name && <span className="truncate text-[11px] text-slate-400">{segment.source_name}</span>}
                    </div>
                    <textarea
                      aria-label={`${speakerName}在${formatTimestamp(segment.start)}的转录文本`}
                      rows={Math.max(2, Math.min(4, Math.ceil(segment.text.length / 62)))}
                      value={segment.text}
                      disabled={disabled}
                      onChange={(event) => onEdit(index, event.target.value)}
                      className="w-full resize-y rounded-lg border border-transparent bg-transparent px-2 py-1.5 text-sm leading-6 text-slate-700 outline-none transition focus:border-blue-200 focus:bg-white focus:ring-2 focus:ring-blue-100 disabled:cursor-default"
                    />
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="px-5 py-14 text-center">
            <Headphones size={25} className="mx-auto text-slate-300" />
            <p className="mt-3 text-sm font-semibold text-slate-700">
              {segments.length ? "所选录音暂无转录内容" : "尚无转录内容"}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              {segments.length ? "请切换右上方录音，查看该录音对应的逐字稿。" : "返回第一步上传录音并完成智能转录。"}
            </p>
          </div>
        )}
      </section>

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />上一步</button>
        <button type="button" onClick={onNext} disabled={!segments.length || disabled} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">下一步：RCM 缺陷诊断<ArrowRight size={16} /></button>
      </div>
    </div>
  );
}
