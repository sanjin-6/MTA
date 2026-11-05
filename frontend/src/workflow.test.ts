import { describe, expect, it } from "vitest";

import {
  buildTranscript,
  clampPlaybackTime,
  evidenceContext,
  filterTranscriptSegments,
  filterRcmObjectives,
  formatClipTimestamp,
  formatNumberedText,
  formatReferenceWithSources,
  formatReviewColumns,
  formatSourceQuoteSnippets,
  getRcmExportValidationIssues,
  formatTimestamp,
  isRcmDefectAssessmentPending,
  isRcmEvidenceOverrideConfirmed,
  rcmPendingLabel,
  summarizeRcm,
} from "./workflow";
import type { RCMObjective, RCMRowAnalysis, TranscriptSegment } from "./types";

const segments: TranscriptSegment[] = [
  { start: 12.4, end: 15.9, speaker_id: "Speaker 0", text: "  请提供审批记录。 " },
  { start: 60, end: 63, speaker_id: "Speaker 1", text: " " },
];

describe("transcript workflow", () => {
  it("formats precise hour, minute, and second timestamps", () => {
    expect(formatTimestamp(3661.9)).toBe("01:01:01");
  });

  it("formats clip timestamps and filters transcript segments by recording", () => {
    const transcript: TranscriptSegment[] = [
      { ...segments[0], source_id: "recording-1" },
      { ...segments[1], source_id: "recording-2" },
    ];

    expect(formatClipTimestamp(195)).toBe("03:15");
    expect(formatClipTimestamp(3661)).toBe("01:01:01");
    expect(filterTranscriptSegments(transcript, "recording-2")).toEqual([
      { segment: transcript[1], index: 1 },
    ]);
    expect(filterTranscriptSegments(transcript, null)).toHaveLength(2);
  });

  describe("RCM overview", () => {
    const objectives: RCMObjective[] = [
      { objective_no: "B1", control_objective: "资金审批", key_procedure: "月度复核", worksheet_row: 2 },
      { objective_no: "B2", control_objective: "付款授权", key_procedure: "审批检查", worksheet_row: 3 },
      { objective_no: "B3", control_objective: "职责分离", key_procedure: "权限检查", worksheet_row: 4 },
      { objective_no: "B4", control_objective: "银行对账", key_procedure: "及时对账", worksheet_row: 5 },
    ];
    const results: RCMRowAnalysis[] = [
      {
        objective_no: "B1",
        conclusion_status: "effective",
        current_control_activities: "每月复核",
        control_frequency: "每月",
        walkthrough_document: "",
        control_gap: "",
        deficiency: "",
        is_deficiency: false,
        reference: "",
        evidence: [],
      },
      {
        objective_no: "B2",
        current_control_activities: "未经审批付款",
        control_frequency: "每笔付款",
        walkthrough_document: "",
        control_gap: "缺少审批",
        deficiency: "付款未经授权",
        is_deficiency: true,
        reference: "",
        evidence: [],
      },
      {
        objective_no: "B3",
        current_control_activities: "",
        control_frequency: "",
        walkthrough_document: "",
        control_gap: "",
        deficiency: "",
        is_deficiency: false,
        reference: "",
        evidence: [],
        validation_warning: "没有可用证据",
      },
      {
        objective_no: "B4",
        current_control_activities: "访谈说明进行银行对账",
        control_frequency: "",
        walkthrough_document: "访谈说明对账流程",
        control_gap: "",
        deficiency: "",
        is_deficiency: false,
        reference: "",
        evidence: [{
          source_id: "recording-1",
          source_name: "访谈录音.wav",
          start: 10,
          end: 12,
          quote: "进行银行对账",
        }],
      },
    ];

    it("blocks export only for classified findings with unresolved validation warnings", () => {
      const flagged = [
        { ...results[1], validation_warning: "引文与逐字稿不匹配" },
        results[2],
      ];
      expect(getRcmExportValidationIssues(flagged).map((item) => item.objective_no)).toEqual(["B2"]);
      expect(getRcmExportValidationIssues([
        { ...flagged[0], manual_review_override: true, manual_review_note: "已核对原始访谈" },
      ])).toEqual([]);
    });

    it("summarizes diagnosed, compliant, risk, and pending control objectives", () => {
      expect(summarizeRcm(objectives, results)).toEqual({
        total: 4,
        diagnosed: 3,
        compliant: 1,
        risks: 1,
        awaiting: 1,
        awaitingCompleteFacts: 0,
        pending: 1,
        blocked: 1,
        overridden: 0,
        notMentioned: 0,
      });
    });

    it("treats complete facts without a conclusion as pending and labels them clearly", () => {
      const undecided: RCMRowAnalysis = {
        ...results[0],
        conclusion_status: null,
        is_insufficient_evidence: true,
      };

      expect(isRcmDefectAssessmentPending(undecided)).toBe(true);
      expect(rcmPendingLabel(undecided)).toBe("事实齐全，待定性（需人工判定）");
      expect(rcmPendingLabel(results[3])).toBe("待判断（频率未提及）");
      expect(summarizeRcm(objectives, [undecided, results[1], results[2], results[3]]).awaitingCompleteFacts).toBe(1);
    });

    it("counts manually confirmed objectives separately from unresolved ones", () => {
      const confirmed: RCMRowAnalysis[] = [
        results[0],
        results[1],
        results[3],
        { ...results[2], manual_review_override: true, manual_review_note: "已回听录音确认证据" },
      ];

      const summary = summarizeRcm(objectives, confirmed);

      expect(summary.diagnosed).toBe(3);
      expect(summary.blocked).toBe(0);
      expect(summary.overridden).toBe(1);
      expect(summary.pending).toBe(1);
      expect(summary.notMentioned).toBe(0);
    });

    it("counts objectives without any diagnosis as not mentioned", () => {
      const summary = summarizeRcm(objectives, results.slice(0, 2));

      expect(summary.notMentioned).toBe(2);
      expect(summary.blocked).toBe(0);
    });

    it("only treats an override with a reviewer note as confirmed", () => {
      expect(isRcmEvidenceOverrideConfirmed({
        ...results[2],
        manual_review_override: true,
        manual_review_note: "   ",
      })).toBe(false);
      expect(isRcmEvidenceOverrideConfirmed({
        ...results[2],
        manual_review_override: true,
        manual_review_note: "已回听录音确认证据充分",
      })).toBe(true);
    });

    it("filters control objectives by searchable fields and status", () => {
      expect(filterRcmObjectives(objectives, results, "月度", "compliant").map((item) => item.objective_no))
        .toEqual(["B1"]);
      expect(filterRcmObjectives(objectives, results, "", "risk").map((item) => item.objective_no))
        .toEqual(["B2"]);
      expect(filterRcmObjectives(objectives, results, "", "pending").map((item) => item.objective_no))
        .toEqual(["B3"]);
      expect(filterRcmObjectives(objectives, results, "", "unassessed").map((item) => item.objective_no))
        .toEqual(["B4"]);
      expect(isRcmDefectAssessmentPending(results[3])).toBe(true);
      const evidenceResults: RCMRowAnalysis[] = [{
        ...results[0],
        evidence: [{
          source_id: "recording-1",
          source_name: "访谈录音.wav",
          start: 1,
          end: 2,
          speaker: "财务经理",
          quote: "每月执行复核",
        }],
      }];
      expect(filterRcmObjectives(objectives, evidenceResults, "财务经理", "all").map((item) => item.objective_no))
        .toEqual(["B1"]);
    });

    it("uses explicit diagnosis statuses and keeps insufficient evidence unassessed", () => {
      const diagnosisResults: RCMRowAnalysis[] = [
        {
          ...results[0],
          conclusion_status: "effective",
          is_ai_inferred: true,
        },
        {
          ...results[1],
          conclusion_status: "deficient",
          is_ai_inferred: false,
          is_deficiency: true,
        },
        {
          ...results[2],
          conclusion_status: null,
          is_insufficient_evidence: true,
          source_quote_snippets: ["相關但含糊的訪談原話"],
        },
      ];
      expect(summarizeRcm(objectives.slice(0, 3), diagnosisResults)).toEqual({
        total: 3,
        diagnosed: 3,
        compliant: 1,
        risks: 1,
        awaiting: 0,
        awaitingCompleteFacts: 0,
        pending: 0,
        blocked: 1,
        overridden: 0,
        notMentioned: 0,
      });
      expect(filterRcmObjectives(objectives, diagnosisResults, "", "unassessed").map(
        (item) => item.objective_no,
      )).toEqual(["B3"]);
    });
  });

  it("keeps evidence playback within the dialogue context interval", () => {
    expect(clampPlaybackTime(35, 41, 88)).toBe(41);
    expect(clampPlaybackTime(63, 41, 88)).toBe(63);
    expect(clampPlaybackTime(95, 41, 88)).toBe(88);
  });

  it("keeps direct evidence playback within the cited clip interval", () => {
    expect(clampPlaybackTime(19, 22, 27)).toBe(22);
    expect(clampPlaybackTime(24, 22, 27)).toBe(24);
    expect(clampPlaybackTime(31, 22, 27)).toBe(27);
  });

  it("builds evidence lines with mapped speaker names and ignores blank segments", () => {
    expect(buildTranscript(segments, { "Speaker 0": "审计师" })).toBe(
      "[00:00:12-00:00:15] 审计师: 请提供审批记录。",
    );
  });

  it("includes explicitly selected speaker roles in evidence-grounded transcripts", () => {
    const transcript = buildTranscript(
      [{ ...segments[0], source_id: "recording-1", source_name: "interview.wav" }],
      { "Speaker 0": "李经理" },
      true,
      { "Speaker 0": "interviewee" },
    );

    expect(transcript).toContain("李经理（被访谈人）: 请提供审批记录。");
  });

  it("adds recording identifiers for evidence-grounded analysis prompts", () => {
    expect(buildTranscript([
      { ...segments[0], source_id: "recording-1", source_name: "interview.wav" },
    ], {}, true)).toContain("[source_id=recording-1; file=interview.wav]");
  });

  it("expands an evidence citation to include the surrounding dialogue turns", () => {
    const conversation: TranscriptSegment[] = [
      { start: 0, end: 1, speaker_id: "A", source_id: "r1", text: "前一问" },
      { start: 1, end: 2, speaker_id: "B", source_id: "r1", text: "前一答" },
      { start: 2, end: 3, speaker_id: "A", source_id: "r1", text: "引用问题" },
      { start: 3, end: 4, speaker_id: "B", source_id: "r1", text: "引用回答" },
      { start: 4, end: 5, speaker_id: "A", source_id: "r1", text: "后一问" },
      { start: 5, end: 6, speaker_id: "B", source_id: "r1", text: "后一答" },
    ];

    expect(evidenceContext(conversation, "r1", 2, 4)?.dialogue.map((item) => item.text)).toEqual(
      ["前一问", "前一答", "引用问题", "引用回答", "后一问", "后一答"],
    );
    expect(evidenceContext(conversation, "r1", 9, 10)).toBeNull();
  });
});

describe("export preview formatting mirrors the workbook", () => {
  const baseResult: RCMRowAnalysis = {
    objective_no: "1",
    current_control_activities: "",
    control_frequency: "",
    walkthrough_document: "",
    control_gap: "",
    deficiency: "",
    is_deficiency: false,
    reference: "",
    evidence: [],
  };

  it("numbers control activity lines and drops duplicates", () => {
    expect(formatNumberedText("第一项\n第二项\n第一项")).toBe("1. 第一项\n2. 第二项");
    expect(formatNumberedText("只有一项")).toBe("1. 只有一项");
    expect(formatNumberedText("")).toBe("");
  });

  it("numbers and dedupes source quote snippets", () => {
    expect(formatSourceQuoteSnippets({
      ...baseResult,
      source_quote_snippets: ["原话一", "原话二", "原话一"],
    })).toBe("1. 「原话一」\n2. 「原话二」");
  });

  it("merges evidence ranges per source into HH:MM:SS spans", () => {
    const reference = formatReferenceWithSources({
      ...baseResult,
      evidence: [
        { source_id: "r1", source_name: "访谈.wav", start: 2, end: 4 },
        { source_id: "r1", source_name: "访谈.wav", start: 5, end: 8 },
        { source_id: "r1", source_name: "访谈.wav", start: 200, end: 210 },
      ],
    });
    expect(reference).toBe("访谈.wav：00:00:00–00:00:23；00:03:05–00:03:45");
  });

  it("marks rows with missing evidence as pending review", () => {
    const review = formatReviewColumns({ ...baseResult });
    expect(review.status).toBe("待人工复核");
    expect(review.issue).toContain("缺少可回听的录音证据");
    expect(review.tone).toBe("pending");
  });

  it("marks overridden rows as released", () => {
    const review = formatReviewColumns({
      ...baseResult,
      manual_review_override: true,
      manual_review_note: "已回听确认",
    });
    expect(review.status).toBe("已放行");
    expect(review.suggestion).toBe("已回听确认");
    expect(review.tone).toBe("released");
  });

  it("leaves status empty when evidence is present and no warning", () => {
    const review = formatReviewColumns({
      ...baseResult,
      evidence: [{ source_id: "r1", start: 1, end: 2, quote: "原话" }],
    });
    expect(review.status).toBe("");
  });
});

