import type { RCMObjective, RCMRowAnalysis, TranscriptSegment } from "./types";

export type RcmStatusFilter = "all" | "diagnosed" | "compliant" | "risk" | "unassessed" | "pending";

export function hasRcmClassification(result: RCMRowAnalysis): boolean {
  return Boolean(
    result.current_control_activities ||
    result.control_frequency ||
    result.walkthrough_document ||
    result.control_gap ||
    result.deficiency ||
    result.reference ||
    result.updated_status ||
    result.change_type ||
    result.conclusion_status != null ||
    result.is_insufficient_evidence ||
    (result.source_quote_snippets?.length ?? 0) > 0 ||
    result.is_deficiency,
  );
}

export function getRcmExportValidationIssues(results: RCMRowAnalysis[]): RCMRowAnalysis[] {
  return results.filter((result) => Boolean(result.validation_warning && hasRcmClassification(result) && !isRcmEvidenceOverrideConfirmed(result)));
}

export function isRcmEvidenceOverrideConfirmed(result: RCMRowAnalysis): boolean {
  return Boolean(result.manual_review_override && (result.manual_review_note ?? "").trim());
}

export function summarizeRcm(
  objectives: RCMObjective[],
  results: RCMRowAnalysis[],
) {
  const byId = new Map(results.map((result) => [result.objective_no, result]));
  let diagnosed = 0;
  let compliant = 0;
  let risks = 0;
  let awaiting = 0;
  let awaitingCompleteFacts = 0;
  let blocked = 0;
  let overridden = 0;
  let notMentioned = 0;
  for (const objective of objectives) {
    const result = byId.get(objective.objective_no);
    if (result && hasRcmClassification(result)) {
      diagnosed += 1;
      if (result.validation_warning && !result.manual_review_override) {
        // 未通过校验的行保留事实供人工复核，但不计入合规/风险/待判断。
      } else if (result.conclusion_status === "deficient" || result.is_deficiency) risks += 1;
      else if (isRcmDefectAssessmentPending(result)) {
        awaiting += 1;
        if (hasRcmActivityAndFrequency(result)) awaitingCompleteFacts += 1;
      } else compliant += 1;
    } else if (!result?.validation_warning) {
      notMentioned += 1;
    }
    if (result?.validation_warning) {
      if (result.manual_review_override) overridden += 1;
      else blocked += 1;
    }
  }
  return {
    total: objectives.length,
    diagnosed,
    compliant,
    risks,
    awaiting,
    awaitingCompleteFacts,
    pending: objectives.length - diagnosed,
    blocked,
    overridden,
    notMentioned,
  };
}

export function isRcmDefectAssessmentPending(result: RCMRowAnalysis): boolean {
  if (result.conclusion_status === "effective" || result.conclusion_status === "deficient") {
    return false;
  }
  if (result.is_insufficient_evidence) return true;
  return Boolean(
    hasRcmClassification(result) &&
    !result.is_deficiency &&
    !(result.updated_status ?? "").trim() &&
    (!(result.control_frequency ?? "").trim() || hasRcmActivityAndFrequency(result)),
  );
}

export function hasRcmActivityAndFrequency(result: RCMRowAnalysis): boolean {
  return Boolean(
    (result.current_control_activities ?? "").trim() &&
    (result.control_frequency ?? "").trim(),
  );
}

export function rcmPendingLabel(result: RCMRowAnalysis): string {
  if (hasRcmActivityAndFrequency(result)) return "事实齐全，待定性（需人工判定）";
  return result.is_insufficient_evidence ? "待判断（仅涉及活动或频率之一）" : "待判断（频率未提及）";
}

export function filterRcmObjectives(
  objectives: RCMObjective[],
  results: RCMRowAnalysis[],
  query: string,
  status: RcmStatusFilter,
): RCMObjective[] {
  const byId = new Map(results.map((result) => [result.objective_no, result]));
  const normalizedQuery = query.trim().toLocaleLowerCase();
  return objectives.filter((objective) => {
    const result = byId.get(objective.objective_no);
    const matchesQuery = !normalizedQuery || [
      objective.objective_no,
      objective.control_objective,
      objective.key_procedure,
      result?.current_control_activities ?? "",
      result?.control_gap ?? "",
      result?.deficiency ?? "",
      result?.change_type ?? "",
      result?.validation_warning ?? "",
      ...(result?.evidence ?? []).flatMap((evidence) => [
        evidence.source_name ?? "",
        evidence.speaker ?? "",
        evidence.quote ?? "",
      ]),
    ].some((value) => value.toLocaleLowerCase().includes(normalizedQuery));
    if (!matchesQuery) return false;
    const classified = result ? hasRcmClassification(result) : false;
    switch (status) {
      case "diagnosed":
        return Boolean(result && classified);
      case "compliant":
        return Boolean(result && classified && (
          result.conclusion_status === "effective" ||
          (result.conclusion_status == null && !result.is_deficiency && !isRcmDefectAssessmentPending(result))
        ));
      case "risk":
        return Boolean(result && classified && (
          result.conclusion_status === "deficient" || result.is_deficiency
        ));
      case "unassessed":
        return Boolean(result && classified && isRcmDefectAssessmentPending(result));
      case "pending":
        return !result || !classified;
      default:
        return true;
    }
  });
}

export function formatTimestamp(seconds: number): string {
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const remainingSeconds = value % 60;
  return [hours, minutes, remainingSeconds]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
}

export function filterTranscriptSegments(
  segments: TranscriptSegment[],
  sourceId: string | null,
): Array<{ segment: TranscriptSegment; index: number }> {
  return segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) => !sourceId || segment.source_id === sourceId);
}

export function formatClipTimestamp(seconds: number): string {
  const timestamp = formatTimestamp(seconds);
  return timestamp.startsWith("00:") ? timestamp.slice(3) : timestamp;
}

const REFERENCE_INTERVAL_MERGE_GAP_SECONDS = 60;
const REFERENCE_DISPLAY_PADDING_SECONDS = 15;

// 镜像后端 _reference_with_sources：只输出系统根据证据合并后的“录音名：时间段”。
export function formatReferenceWithSources(result: RCMRowAnalysis): string {
  const rangesBySource = new Map<string, Array<[number, number]>>();
  const namesBySource = new Map<string, string>();
  for (const evidence of result.evidence) {
    let start = evidence.start;
    let end = evidence.end;
    if (start > end) [start, end] = [end, start];
    const key = evidence.source_id || evidence.source_name || "录音";
    const list = rangesBySource.get(key) ?? [];
    list.push([start, end]);
    rangesBySource.set(key, list);
    if (evidence.source_name && !namesBySource.has(key)) {
      namesBySource.set(key, evidence.source_name);
    }
  }
  const lines: string[] = [];
  for (const [key, spans] of rangesBySource) {
    spans.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const merged: Array<[number, number]> = [];
    for (const [start, end] of spans) {
      const last = merged[merged.length - 1];
      if (last && start <= last[1] + REFERENCE_INTERVAL_MERGE_GAP_SECONDS) {
        last[1] = Math.max(last[1], end);
      } else {
        merged.push([start, end]);
      }
    }
    const name = namesBySource.get(key) || (key === "录音" ? "录音" : `录音[${key}]`);
    const ranges = merged
      .map(
        ([start, end]) =>
          `${formatTimestamp(Math.max(0, start - REFERENCE_DISPLAY_PADDING_SECONDS))}–${formatTimestamp(end + REFERENCE_DISPLAY_PADDING_SECONDS)}`,
      )
      .join("；");
    lines.push(`${name}：${ranges}`);
  }
  return lines.join("\n");
}

// 镜像后端 _numbered_text：按行拆分、逐行去重、统一编号。
export function formatActivityReferences(result: RCMRowAnalysis): string {
  const points = result.activity_points ?? [];
  if (!points.length) return formatNumberedText(result.current_control_activities);
  const evidenceById = new Map(
    result.evidence
      .filter((evidence) => Boolean(evidence.evidence_id))
      .map((evidence) => [evidence.evidence_id as string, evidence]),
  );
  return points.map((point) => {
    const references = formatReferenceWithSources({
      ...result,
      evidence: point.evidence_ids
        .map((evidenceId) => evidenceById.get(evidenceId))
        .filter((evidence): evidence is NonNullable<typeof evidence> => Boolean(evidence)),
    });
    return references ? `${point.text} [${references}]` : point.text;
  }).join("\\n");
}

export function formatNumberedText(text: string): string {
  const items: string[] = [];
  for (const line of (text || "").split("\n")) {
    const trimmed = line.trim();
    if (trimmed && !items.includes(trimmed)) items.push(trimmed);
  }
  if (!items.length) return "";
  return items.map((item, index) => `${index + 1}. ${item}`).join("\n");
}

function snippetKey(text: string): string {
  return (text || "").replace(/[\s。．.；;，,、：:！!？?"'“”‘’]+/g, "");
}

// 镜像后端 _source_quote_snippets：逐条去重并编号。
export function formatSourceQuoteSnippets(result: RCMRowAnalysis): string {
  const snippets: string[] = [];
  const seen = new Set<string>();
  for (const snippet of result.source_quote_snippets ?? []) {
    const text = snippet.trim();
    const key = snippetKey(text);
    if (text && key && !seen.has(key)) {
      seen.add(key);
      snippets.push(text);
    }
  }
  if (!snippets.length) return "";
  return snippets.map((snippet, index) => `${index + 1}. 「${snippet}」`).join("\n");
}

// 镜像后端导出：复核状态/问题/建议三列。
export function formatReviewColumns(result: RCMRowAnalysis): {
  status: string;
  issue: string;
  suggestion: string;
  tone: "pending" | "released" | "";
} {
  if (isRcmEvidenceOverrideConfirmed(result)) {
    return {
      status: "已放行",
      issue: "",
      suggestion: (result.manual_review_note ?? "").trim(),
      tone: "released",
    };
  }
  const labels: string[] = [];
  const warning = result.validation_warning ?? "";
  if (warning.includes("导出校验未通过") || warning.includes("控制频率")) {
    labels.push(warning);
  }
  const missingEvidence = !result.evidence.length
    || result.evidence.some((evidence) => !(evidence.quote ?? "").trim());
  if (missingEvidence && !labels.includes("缺少可回听的录音证据")) {
    labels.push("缺少可回听的录音证据");
  }
  if (!labels.length) {
    return { status: "", issue: "", suggestion: "", tone: "" };
  }
  return {
    status: "待人工复核",
    issue: labels.join("；"),
    suggestion: "回听录音或核对逐字稿后补全结论，或标记证据充足放行后重新导出。",
    tone: "pending",
  };
}

export function clampPlaybackTime(seconds: number, start: number, end: number): number {
  return Math.min(end, Math.max(start, seconds));
}

export function buildTranscript(
  segments: TranscriptSegment[],
  speakerNames: Record<string, string>,
  includeSourceMetadata = false,
  speakerRoles: Record<string, "interviewer" | "interviewee"> = {},
): string {
  return segments
    .filter((segment) => segment.text.trim().length > 0)
    .map((segment) => {
      const speaker =
        speakerNames[segment.speaker_id]?.trim() ||
        segment.speaker_label ||
        segment.speaker_id;
      const role = speakerRoles[segment.speaker_id];
      const speakerWithRole = role
        ? `${speaker}（${role === "interviewer" ? "访谈人" : "被访谈人"}）`
        : speaker;
      const sourceName = (segment.source_name ?? "unknown").replace(/[\r\n\];]/g, "_");
      const source = includeSourceMetadata && segment.source_id
        ? `[source_id=${segment.source_id}; file=${sourceName}] `
        : "";
      return `${source}[${formatTimestamp(segment.start)}-${formatTimestamp(segment.end)}] ${speakerWithRole}: ${segment.text.trim()}`;
    })
    .join("\n");
}

export function evidenceContext(
  segments: TranscriptSegment[],
  sourceId: string,
  start: number,
  end: number,
): { start: number; end: number; dialogue: TranscriptSegment[] } | null {
  const sourceSegments = segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) => segment.source_id === sourceId)
    .sort((left, right) => left.segment.start - right.segment.start);
  if (!sourceSegments.length) return null;

  const turns: Array<{ start: number; end: number; segments: TranscriptSegment[] }> = [];
  for (const { segment } of sourceSegments) {
    const currentTurn = turns.at(-1);
    if (currentTurn?.segments[0].speaker_id === segment.speaker_id) {
      currentTurn.end = segment.end;
      currentTurn.segments.push(segment);
    } else {
      turns.push({ start: segment.start, end: segment.end, segments: [segment] });
    }
  }

  const firstEvidenceTurn = turns.findIndex(
    (turn) => turn.end >= start && turn.start <= end,
  );
  if (firstEvidenceTurn < 0) return null;
  const lastEvidenceTurn = turns.reduce(
    (last, turn, index) => turn.end >= start && turn.start <= end ? index : last,
    firstEvidenceTurn,
  );
  const firstContextTurn = Math.max(0, firstEvidenceTurn - 2);
  const lastContextTurn = Math.min(turns.length - 1, lastEvidenceTurn + 2);
  const dialogue = turns
    .slice(firstContextTurn, lastContextTurn + 1)
    .flatMap((turn) => turn.segments);

  return {
    start: turns[firstContextTurn].start,
    end: turns[lastContextTurn].end,
    dialogue,
  };
}
