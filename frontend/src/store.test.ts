import { beforeEach, describe, expect, it } from "vitest";

import { demoAnalysis, demoSegments } from "./demoData";
import { useAuditStore } from "./store";
import type { RCMRootAnalysis, TranscriptSegment } from "./types";
import { buildTranscript } from "./workflow";

const segments: TranscriptSegment[] = [
  { start: 1, end: 2, speaker_id: "Speaker 0", text: "原始访谈内容" },
];

const analysis: RCMRootAnalysis = {
  results: [
    {
      objective_no: "1",
      current_control_activities: "月度复核",
      control_frequency: "每月",
      walkthrough_document: "访谈确认每月复核",
      control_gap: "无",
      deficiency: "无",
      is_deficiency: false,
      reference: "00:00:01",
      evidence: [],
    },
  ],
};

function resetStore() {
  const state = useAuditStore.getState();
  state.setDemoMode(false);
  state.setCurrentStep(1);
  state.setAudioSources([]);
  state.setRCMFile(null);
  state.setObjectives([]);
  state.setSegments([]);
  state.setJob(null);
  state.setAnalysis(null);
  state.setError(null);
}

describe("audit workbench state", () => {
  beforeEach(resetStore);

  it("invalidates findings when an auditor edits transcript text", () => {
    const store = useAuditStore.getState();
    store.setSegments(segments);
    store.setAnalysis(analysis);

    useAuditStore.getState().editSegment(0, "已校对的访谈内容");

    expect(useAuditStore.getState().segments[0].text).toBe("已校对的访谈内容");
    expect(useAuditStore.getState().analysis).toBeNull();
  });

  it("preserves speaker mapping when applying corrected transcript text", () => {
    const store = useAuditStore.getState();
    store.setSegments(segments);
    store.setSpeakerName("Speaker 0", "审计师");

    useAuditStore.getState().setSegments([
      { ...segments[0], text: "术语校对后的内容" },
    ]);

    expect(useAuditStore.getState().speakerNames["Speaker 0"]).toBe("审计师");
  });

  it("stores speaker roles and invalidates analysis when a role changes", () => {
    const store = useAuditStore.getState();
    store.setSegments(segments);
    store.setAnalysis(analysis);

    useAuditStore.getState().setSpeakerRole("Speaker 0", "interviewee");

    expect(useAuditStore.getState().speakerRoles["Speaker 0"]).toBe("interviewee");
    expect(useAuditStore.getState().analysis).toBeNull();
    useAuditStore.getState().setSpeakerRole("Speaker 0", null);
    expect(useAuditStore.getState().speakerRoles["Speaker 0"]).toBeUndefined();
  });

  it("clears speaker identity candidates when replacing or loading audio", () => {
    const store = useAuditStore.getState();
    store.setSpeakerMatches([
      {
        speaker_id: "Speaker 0",
        candidate_name: "王经理",
        score: 0.9,
      },
    ]);

    useAuditStore.getState().setAudioSources([]);

    expect(useAuditStore.getState().speakerMatches).toEqual([]);
  });

  it("updates a finding without requiring a confirmation state", () => {
    const store = useAuditStore.getState();
    store.setAnalysis(analysis);

    useAuditStore.getState().updateAnalysis("1", { control_gap: "发现新的差距" });

    expect(useAuditStore.getState().analysis?.results[0].control_gap).toBe("发现新的差距");
  });

  it("preserves the defect narrative when the deficiency flag changes", () => {
    const store = useAuditStore.getState();
    store.setAnalysis({
      results: [{ ...analysis.results[0], deficiency: "审批记录缺少复核签字" }],
    });

    useAuditStore.getState().updateAnalysis("1", { is_deficiency: true });
    expect(useAuditStore.getState().analysis?.results[0]).toMatchObject({
      deficiency: "审批记录缺少复核签字",
      is_deficiency: true,
    });

    useAuditStore.getState().updateAnalysis("1", { is_deficiency: false });
    expect(useAuditStore.getState().analysis?.results[0]).toMatchObject({
      deficiency: "审批记录缺少复核签字",
      is_deficiency: false,
    });
  });

  it("removes only the selected analysis result", () => {
    const store = useAuditStore.getState();
    store.setAnalysis({
      results: [
        ...analysis.results,
        { ...analysis.results[0], objective_no: "2" },
      ],
    });

    useAuditStore.getState().removeAnalysisResult("1");

    expect(useAuditStore.getState().analysis?.results.map((result) => result.objective_no)).toEqual(["2"]);
  });

  it("tracks all five selectable wizard steps", () => {
    useAuditStore.getState().setCurrentStep(5);

    expect(useAuditStore.getState().currentStep).toBe(5);
  });

  it("keeps multiple source recordings and prevents colliding speaker identities", () => {
    const store = useAuditStore.getState();
    store.setAudioSources([
      { source_id: "a", file: new File(["a"], "one.wav") },
      { source_id: "b", file: new File(["b"], "two.wav") },
    ]);
    store.setSegments([
      { ...segments[0], source_id: "a", source_name: "one.wav" },
      {
        ...segments[0],
        source_id: "b",
        source_name: "two.wav",
        speaker_id: "b:Speaker 0",
        speaker_label: "Speaker 0",
      },
    ]);

    const state = useAuditStore.getState();
    expect(state.audioSources).toHaveLength(2);
    expect(Object.keys(state.speakerNames)).toEqual(["Speaker 0", "b:Speaker 0"]);
    expect(state.speakerNames["b:Speaker 0"]).toBe("Speaker 0");
  });

  it("keeps clearly labeled demo findings available while speaker names update transcript output", () => {
    const store = useAuditStore.getState();
    store.setDemoMode(true);
    store.setSegments(demoSegments);
    store.setAnalysis(demoAnalysis);

    useAuditStore.getState().setSpeakerName("Speaker 1", "资金主管-王明");

    const state = useAuditStore.getState();
    expect(state.speakerNames["Speaker 1"]).toBe("资金主管-王明");
    expect(buildTranscript(state.segments, state.speakerNames)).toContain("资金主管-王明:");
    expect(state.analysis?.results.filter((result) => result.is_deficiency).map((result) => result.objective_no)).toEqual(["B2", "B3"]);
  });
});
