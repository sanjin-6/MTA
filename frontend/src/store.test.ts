import { beforeEach, describe, expect, it } from "vitest";

import { useAuditStore } from "./store";
import type { RCMRootAnalysis, TranscriptSegment } from "./types";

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
    },
  ],
};

function resetStore() {
  const state = useAuditStore.getState();
  state.setAudioFile(null);
  state.setRCMFile(null);
  state.setObjectives([]);
  state.setSegments([]);
  state.setJob(null);
  state.setAnalysis(null);
  state.setError(null);
}

describe("audit workbench state", () => {
  beforeEach(resetStore);

  it("invalidates findings and confirmations when an auditor edits transcript text", () => {
    const store = useAuditStore.getState();
    store.setSegments(segments);
    store.setAnalysis(analysis);
    store.toggleConfirmed("1");

    useAuditStore.getState().editSegment(0, "已校对的访谈内容");

    expect(useAuditStore.getState().segments[0].text).toBe("已校对的访谈内容");
    expect(useAuditStore.getState().analysis).toBeNull();
    expect(useAuditStore.getState().confirmedObjectiveNos).toEqual([]);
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

  it("requires the edited finding to be confirmed again", () => {
    const store = useAuditStore.getState();
    store.setAnalysis(analysis);
    store.toggleConfirmed("1");

    useAuditStore.getState().updateAnalysis("1", { control_gap: "发现新的差距" });

    expect(useAuditStore.getState().analysis?.results[0].control_gap).toBe("发现新的差距");
    expect(useAuditStore.getState().confirmedObjectiveNos).toEqual([]);
  });
});
