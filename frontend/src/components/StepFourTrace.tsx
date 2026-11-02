import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Headphones,
  Pause,
  Play,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import EvidenceOverrideControl from "./EvidenceOverrideControl";
import type {
  AudioSourceUrl,
  EvidenceReference,
  RCMObjective,
  RCMRootAnalysis,
  RCMRowAnalysis,
  TranscriptSegment,
} from "../types";
import {
  clampPlaybackTime,
  evidenceContext,
  formatTimestamp,
  hasRcmClassification,
  isRcmDefectAssessmentPending,
  rcmPendingLabel,
} from "../workflow";

function changeTypeClass(changeType: string | undefined): string {
  if (changeType === "新增缺陷") return "text-rose-700 bg-rose-50 border-rose-200";
  if (changeType === "状态修正") return "text-amber-700 bg-amber-50 border-amber-200";
  return "text-slate-600 bg-slate-50 border-slate-200";
}

function untraceableReason(result: RCMRowAnalysis | undefined): string {
  if (!result) return "本轮访谈未涉及";
  if (result.is_insufficient_evidence) return "待判断，无录音引用";
  if (hasRcmClassification(result)) return "已归类，但无可回溯录音证据";
  return "本轮访谈未涉及";
}

function pendingFieldHints(result: RCMRowAnalysis): { activities?: string; frequency?: string } {
  const hasActivities = Boolean((result.current_control_activities ?? "").trim());
  const hasFrequency = Boolean((result.control_frequency ?? "").trim());
  if (!result.evidence.length || (hasActivities && hasFrequency)) return {};
  if (!hasActivities && hasFrequency) {
    return { activities: "本轮访谈只涉及控制频率，未抽到控制活动；补充后即可判定合规或缺陷。" };
  }
  if (hasActivities && !hasFrequency) {
    return { frequency: "本轮访谈只涉及控制活动，未提及频率；补充后即可判定合规或缺陷。" };
  }
  return { activities: "本轮未抽到控制活动；可依据上方证据人工补写，系统不会自动推断。" };
}

function EvidenceContextCard({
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
  const context = evidenceContext(segments, evidence.source_id, evidence.start, evidence.end);
  const audioRef = useRef<HTMLAudioElement>(null);
  const shouldPlay = useRef(false);
  const playbackRange = useRef({ start: context?.start ?? evidence.start, end: context?.end ?? evidence.end });
  const source = audioSources.find((item) => item.source_id === evidence.source_id);
  const [playError, setPlayError] = useState("");
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackTime, setPlaybackTime] = useState(context?.start ?? evidence.start);
  const sourceLabel = source?.file.name || evidence.source_name || evidence.source_id;

  const startPlayback = async () => {
    if (!audioRef.current || !context) return;
    const audio = audioRef.current;
    const { start, end } = playbackRange.current;
    audio.currentTime = clampPlaybackTime(audio.currentTime, start, end);
    if (audio.currentTime >= end) audio.currentTime = start;
    try {
      await audio.play();
      setIsPlaying(true);
    } catch {
      setIsPlaying(false);
      setPlayError("浏览器无法播放此录音，请检查音频格式或浏览器权限。");
    }
  };

  const playRange = (start: number, end: number) => {
    if (!audioRef.current || !source || !context) return;
    setPlayError("");
    playbackRange.current = { start, end };
    if (audioRef.current.readyState < HTMLMediaElement.HAVE_METADATA) {
      shouldPlay.current = true;
      audioRef.current.load();
      return;
    }
    audioRef.current.currentTime = start;
    void startPlayback();
  };

  return (
    <article className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="break-all text-xs font-bold text-slate-800">{sourceLabel}</p>
          <p className="mt-1 text-[11px] text-slate-500">
            证据时间{" "}
            {source && context ? (
              <button
                type="button"
                onClick={() => playRange(evidence.start, evidence.end)}
                className="font-mono font-semibold text-blue-700 underline decoration-blue-300 underline-offset-2 hover:text-blue-900 focus:outline-none focus:ring-2 focus:ring-blue-200"
                aria-label={`播放证据片段 ${formatTimestamp(evidence.start)} 至 ${formatTimestamp(evidence.end)}`}
              >
                {formatTimestamp(evidence.start)}–{formatTimestamp(evidence.end)}
              </button>
            ) : (
              <span>{formatTimestamp(evidence.start)}–{formatTimestamp(evidence.end)}</span>
            )}
            {context && ` · 对话上下文 ${formatTimestamp(context.start)}–${formatTimestamp(context.end)}`}
          </p>
          {(evidence.speaker || evidence.quote) && (
            <p className="mt-1 text-[11px] leading-4 text-slate-600">
              {evidence.speaker && <strong className="font-semibold text-slate-700">{evidence.speaker}：</strong>}
              {evidence.quote || ""}
            </p>
          )}
        </div>
        {source && context ? (
          <button
            type="button"
            onClick={() => {
              if (isPlaying) {
                audioRef.current?.pause();
                setIsPlaying(false);
              } else {
                playRange(context.start, context.end);
              }
            }}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-800 hover:bg-blue-100"
          >
            {isPlaying ? <Pause size={13} fill="currentColor" /> : <Play size={13} fill="currentColor" />}
            {isPlaying ? "暂停上下文" : "播放上下文"}
          </button>
        ) : (
          <span className="text-[11px] text-slate-500">无可播放录音或对话上下文</span>
        )}
      </div>

      {context && (
        <div className="mt-3 max-h-64 space-y-2 overflow-y-auto border-y border-slate-100 py-3">
          {context.dialogue.map((segment, index) => (
            <p key={`${segment.source_id}-${segment.start}-${index}`} className="text-xs leading-5 text-slate-700">
              <span className="font-mono text-[10px] text-slate-400">{formatTimestamp(segment.start)}</span>{" "}
              <strong>{speakerNames[segment.speaker_id] || segment.speaker_label || segment.speaker_id}：</strong>
              {segment.text}
            </p>
          ))}
        </div>
      )}

      {source && context && (
        <audio
          ref={audioRef}
          preload="metadata"
          src={source.url}
          onLoadedMetadata={(event) => {
            if (!shouldPlay.current) return;
            shouldPlay.current = false;
            event.currentTarget.currentTime = playbackRange.current.start;
            void startPlayback();
          }}
          onSeeking={(event) => {
            const { start, end } = playbackRange.current;
            const boundedTime = clampPlaybackTime(event.currentTarget.currentTime, start, end);
            if (event.currentTarget.currentTime !== boundedTime) event.currentTarget.currentTime = boundedTime;
          }}
          onTimeUpdate={(event) => {
            const currentTime = event.currentTarget.currentTime;
            setPlaybackTime(clampPlaybackTime(currentTime, context.start, context.end));
            if (currentTime >= playbackRange.current.end) {
              event.currentTarget.pause();
              event.currentTarget.currentTime = playbackRange.current.end;
              setPlaybackTime(playbackRange.current.end);
              setIsPlaying(false);
            }
          }}
          onPause={() => setIsPlaying(false)}
          onPlay={() => setIsPlaying(true)}
          className="hidden"
          aria-label={`播放 ${sourceLabel} 的相关对话`}
        />
      )}
      {source && context && (
        <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500" aria-live="off">
          <span>{formatTimestamp(playbackTime)}</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full rounded-full bg-blue-500"
              style={{
                width: `${Math.max(0, Math.min(100, ((playbackTime - context.start) / (context.end - context.start || 1)) * 100))}%`,
              }}
            />
          </div>
          <span>{formatTimestamp(context.end)}</span>
        </div>
      )}
      {playError && <p role="alert" className="mt-2 text-xs text-rose-700">{playError}</p>}
    </article>
  );
}

function TraceableConclusion({
  label,
  value,
  evidence,
  audioSources,
  segments,
  speakerNames,
  hint,
  onChange,
}: {
  label: string;
  value: string;
  evidence: EvidenceReference[];
  audioSources: AudioSourceUrl[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  hint?: string;
  onChange: (value: string) => void;
}) {
  const [hovered, setHovered] = useState(false);
  const hideTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);
  const canTrace = evidence.length > 0;

  useEffect(() => () => {
    if (hideTimeout.current) clearTimeout(hideTimeout.current);
  }, []);

  const keepOpen = () => {
    if (hideTimeout.current) clearTimeout(hideTimeout.current);
    hideTimeout.current = null;
  };
  const scheduleClose = () => {
    if (hideTimeout.current) clearTimeout(hideTimeout.current);
    hideTimeout.current = setTimeout(() => setHovered(false), 250);
  };

  return (
    <div
      className="relative min-w-0"
      onMouseEnter={() => {
        keepOpen();
        if (canTrace) setHovered(true);
      }}
      onMouseLeave={scheduleClose}
      onFocus={() => {
        keepOpen();
        if (canTrace) setHovered(true);
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) scheduleClose();
      }}
    >
      <label className="block">
        <span className="flex items-center justify-between gap-2 text-[11px] font-bold uppercase tracking-wide text-slate-500">
          {label}
          {canTrace && <span className="normal-case tracking-normal text-blue-700">悬停查看 {evidence.length} 条来源</span>}
        </span>
        <textarea
          aria-label={`${label}结论`}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={Math.min(5, Math.max(2, value.split("\n").length))}
          className="mt-1.5 w-full resize-y rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-700 outline-none focus:border-blue-300 focus:ring-2 focus:ring-blue-100"
        />
        {hint && <span className="mt-1 block text-[11px] leading-4 text-amber-700">{hint}</span>}
      </label>
      {hovered && canTrace && (
        <div
          className="absolute left-0 top-full z-30 w-[min(42rem,calc(100vw-3rem))] pt-2"
          onMouseEnter={keepOpen}
          onMouseLeave={scheduleClose}
          onFocus={keepOpen}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) scheduleClose();
          }}
        >
          <div className="max-h-[min(70vh,36rem)] overflow-y-auto rounded-xl border border-blue-200 bg-blue-50 p-3 shadow-2xl">
            <div className="mb-2 flex items-center gap-2 text-xs font-bold text-slate-800">
              <Headphones size={14} className="text-blue-700" />
              结论依据 · {evidence.length} 条录音证据及完整对话上下文
            </div>
            <div className="space-y-3">
              {evidence.map((item, index) => (
                <EvidenceContextCard
                  key={`${item.source_id}-${item.start}-${item.end}-${index}`}
                  evidence={item}
                  audioSources={audioSources}
                  segments={segments}
                  speakerNames={speakerNames}
                />
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function StepFourTrace({
  audioSources,
  objectives,
  segments,
  speakerNames,
  analysis,
  focusObjectiveNo,
  onUpdate,
  onDelete,
  onPrevious,
  onNext,
}: {
  audioSources: AudioSourceUrl[];
  objectives: RCMObjective[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  analysis: RCMRootAnalysis | null;
  focusObjectiveNo: string | null;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
  onDelete: (objectiveNo: string) => void;
  onPrevious: () => void;
  onNext: () => void;
}) {
  const results = (analysis?.results ?? []).filter((result) => result.evidence.length > 0 || result.validation_warning);
  const resultById = new Map((analysis?.results ?? []).map((result) => [result.objective_no, result]));
  const untraceableObjectives = objectives.filter(
    (objective) => !results.some((result) => result.objective_no === objective.objective_no),
  );
  const cardRefs = useRef(new Map<string, HTMLElement>());
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [highlightedObjectiveNo, setHighlightedObjectiveNo] = useState<string | null>(null);
  const [expandedWarnings, setExpandedWarnings] = useState<Set<string>>(new Set());
  const [showUntraceable, setShowUntraceable] = useState(false);

  useEffect(() => {
    if (!focusObjectiveNo) return;
    const card = cardRefs.current.get(focusObjectiveNo);
    if (!card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.focus({ preventScroll: true });
    setHighlightedObjectiveNo(focusObjectiveNo);
    if (highlightTimer.current) clearTimeout(highlightTimer.current);
    highlightTimer.current = setTimeout(() => {
      setHighlightedObjectiveNo(null);
      highlightTimer.current = null;
    }, 2200);
  }, [focusObjectiveNo]);

  useEffect(() => () => {
    if (highlightTimer.current) clearTimeout(highlightTimer.current);
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-700">RCM FINDINGS & EVIDENCE</p>
        <h2 className="mt-2 text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">诊断结论与访谈依据</h2>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
          悬停任意归类结论查看它关联的全部录音来源和前后完整对话上下文；可直接试听对应时间段。结论可编辑，也可删除不需要的整条控制目标，不要求逐项确认。本轮没有录音证据的目标不在上方逐条展示，可在页面底部展开查看。
        </p>
      </div>

      {results.length ? results.map((result) => {
        const objective = objectives.find((item) => item.objective_no === result.objective_no);
        const hints = pendingFieldHints(result);
        return (
          <article
            key={result.objective_no}
            ref={(element) => {
              if (element) cardRefs.current.set(result.objective_no, element);
              else cardRefs.current.delete(result.objective_no);
            }}
            tabIndex={-1}
            aria-label={`控制目标 ${result.objective_no} 证据溯源复核`}
            className={`overflow-visible rounded-2xl border bg-white shadow-sm transition-all duration-500 ${
              highlightedObjectiveNo === result.objective_no
                ? "border-blue-400 ring-4 ring-blue-200 shadow-lg"
                : "border-slate-200"
            }`}
          >
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold uppercase tracking-wide text-slate-500">控制目标 {result.objective_no}</span>
                  <span className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${
                    result.is_deficiency
                      ? "bg-rose-100 text-rose-800"
                      : result.validation_warning && !result.manual_review_override
                        ? "bg-amber-100 text-amber-800"
                        : isRcmDefectAssessmentPending(result)
                          ? "bg-amber-100 text-amber-800"
                          : "bg-emerald-100 text-emerald-800"
                  }`}>
                    {result.is_deficiency
                      ? "识别到缺陷"
                      : result.validation_warning && !result.manual_review_override
                        ? "本轮未形成结论"
                        : isRcmDefectAssessmentPending(result)
                          ? rcmPendingLabel(result)
                          : result.conclusion_status === "effective"
                            ? "判定有效"
                            : "未识别到明确缺陷"}
                  </span>
                  {result.is_ai_inferred && (
                    <span className="rounded-full bg-violet-50 px-2.5 py-1 text-[11px] font-bold text-violet-700">
                      AI 推断
                    </span>
                  )}
                </div>
                <h2 className="mt-2 text-sm font-bold leading-6 text-slate-900">{objective?.control_objective || `RCM 控制目标 ${result.objective_no}`}</h2>
                {objective?.key_procedure && <p className="mt-1 text-xs text-slate-500">关键程序：{objective.key_procedure}</p>}
                {(result.historical_status || result.updated_status || result.change_type) && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                    {result.change_type && (
                      <span className={`inline-flex rounded-md border px-2 py-0.5 text-[11px] font-bold ${changeTypeClass(result.change_type)}`}>{result.change_type}</span>
                    )}
                    {(result.historical_status || result.updated_status) && (
                      <span className="text-slate-600">
                        {result.historical_status ? `历史状态：${result.historical_status}` : ""}
                        {result.historical_status && result.updated_status ? " → " : ""}
                        {result.updated_status ? `更新后：${result.updated_status}` : ""}
                      </span>
                    )}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => onDelete(result.objective_no)}
                aria-label={`删除控制目标 ${result.objective_no} 的归类结论`}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                <Trash2 size={14} />删除此条结论
              </button>
            </div>
            {result.evidence_review_warning && (
              <div role="status" className="mx-5 mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
                <strong>录音证据归属提示：</strong> {result.evidence_review_warning}
                <p className="mt-1">同一段录音被多个控制目标引用时，系统已按关联性自动归属，无需人工确认；此处仅记录归属结果。</p>
              </div>
            )}
            {result.validation_warning && (
              <div className="mx-5 mt-4 rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2 text-xs text-amber-900">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span className="inline-flex items-center gap-1 font-bold">
                    <AlertTriangle size={13} />未通过证据校验
                  </span>
                  <span className="text-amber-800/90">本条结论未通过录音证据校验，已清空结论</span>
                  <button
                    type="button"
                    onClick={() => setExpandedWarnings((current) => {
                      const next = new Set(current);
                      if (next.has(result.objective_no)) next.delete(result.objective_no);
                      else next.add(result.objective_no);
                      return next;
                    })}
                    aria-expanded={expandedWarnings.has(result.objective_no)}
                    className="font-semibold text-amber-900 underline decoration-amber-400 underline-offset-2 hover:text-amber-950"
                  >
                    {expandedWarnings.has(result.objective_no) ? "收起说明" : "查看说明"}
                  </button>
                  <span className="ml-auto flex items-center gap-2">
                    <EvidenceOverrideControl result={result} onUpdate={onUpdate} />
                  </span>
                </div>
                {expandedWarnings.has(result.objective_no) && (
                  <p className="mt-2 leading-5">
                    {result.validation_warning}。已抽取的控制活动、频率、走访记录与证据会保留并按“事实照写、结论留空”导出，不影响其他目标；如已人工回听录音或核对逐字稿，可补全结论后点击“标记证据充足”放行导出，复核说明会写入工作簿的隐藏复核记录页。
                  </p>
                )}
              </div>
            )}
            <div className="grid gap-4 px-5 py-5 md:grid-cols-3">
              <TraceableConclusion label="实际控制活动" value={result.current_control_activities} evidence={result.evidence} audioSources={audioSources} segments={segments} speakerNames={speakerNames} hint={hints.activities} onChange={(value) => onUpdate(result.objective_no, { current_control_activities: value })} />
              <TraceableConclusion label="控制活动频率" value={result.control_frequency} evidence={result.evidence} audioSources={audioSources} segments={segments} speakerNames={speakerNames} hint={hints.frequency} onChange={(value) => onUpdate(result.objective_no, { control_frequency: value })} />
              <TraceableConclusion label="是否为缺陷" value={result.is_deficiency ? result.deficiency || "是，存在缺陷" : result.validation_warning && !result.manual_review_override ? "" : isRcmDefectAssessmentPending(result) ? rcmPendingLabel(result) : "否，未识别到缺陷"} evidence={result.evidence} audioSources={audioSources} segments={segments} speakerNames={speakerNames} onChange={(value) => onUpdate(result.objective_no, { deficiency: value, is_deficiency: Boolean(value.trim() && value.trim() !== "无" && value.trim() !== "否，未识别到缺陷") })} />
            </div>
          </article>
        );
      }) : (
        <section className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-12 text-center">
          <h2 className="font-semibold text-slate-800">当前没有可溯源的归类结论</h2>
          <p className="mt-2 text-sm text-slate-500">可返回 RCM 诊断步骤重新分析，或继续查看表格导出页面。</p>
        </section>
      )}

      {untraceableObjectives.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
          <button
            type="button"
            onClick={() => setShowUntraceable((value) => !value)}
            aria-expanded={showUntraceable}
            className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left"
          >
            <span>
              <span className="text-sm font-bold text-slate-800">没有可溯源内容的控制目标 · {untraceableObjectives.length} 项</span>
              <span className="mt-1 block text-xs font-normal text-slate-500">
                这些目标本轮没有录音证据或校验告警，因此不在上方逐条展示；导出时不会写入本轮新增内容，也不会删除原有内容。
              </span>
            </span>
            <span className="shrink-0 text-xs font-semibold text-blue-700">{showUntraceable ? "收起" : "展开查看"}</span>
          </button>
          {showUntraceable && (
            <ul className="space-y-2 border-t border-slate-100 px-5 py-4">
              {untraceableObjectives.map((objective) => (
                <li key={objective.objective_no} className="flex flex-wrap items-start gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs">
                  <span className="shrink-0 font-bold text-blue-800">{objective.objective_no}</span>
                  <span className="min-w-0 flex-1 leading-5 text-slate-700">{objective.control_objective}</span>
                  <span className="shrink-0 font-semibold text-slate-500">
                    {untraceableReason(resultById.get(objective.objective_no))}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <div className="flex flex-col-reverse justify-between gap-3 sm:flex-row">
        <button type="button" onClick={onPrevious} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft size={16} />返回诊断</button>
        <button type="button" onClick={onNext} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700">下一步：表格导出<ArrowRight size={16} /></button>
      </div>
    </div>
  );
}
