import { afterEach, describe, expect, it, vi } from "vitest";

import { analyzeRCMWithProgress, previewRCM } from "./api";
import { apiRoutes } from "./apiRoutes";
import type { RCMAnalysisJob, RCMRootAnalysis } from "./types";

class MockEventSource {
  static instance: MockEventSource | undefined;
  listeners = new Map<string, (event: MessageEvent<string>) => void>();
  onerror: (() => void) | null = null;
  closed = false;

  constructor(readonly url: string) {
    MockEventSource.instance = this;
  }

  addEventListener(type: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(type, listener);
  }

  close() {
    this.closed = true;
  }

  emit(type: string, payload: RCMAnalysisJob) {
    this.listeners.get(type)?.({ data: JSON.stringify(payload) } as MessageEvent<string>);
  }
}

const analysis: RCMRootAnalysis = { results: [] };

function job(status: RCMAnalysisJob["status"], overrides = {}): RCMAnalysisJob {
  return {
    job_id: "job/1",
    status,
    progress: status === "completed" ? 100 : 35,
    stage: status,
    message: status === "completed" ? "诊断完成" : "模型分析中",
    ...(status === "completed" ? { analysis } : {}),
    ...overrides,
  };
}

afterEach(() => {
  MockEventSource.instance = undefined;
  vi.unstubAllGlobals();
});

describe("API connection errors", () => {
  it("proxies voiceprint API requests to the backend", () => {
    expect(apiRoutes).toContain("/voiceprints");
    expect(apiRoutes).toContain("/jobs");
  });

  it("explains when the backend cannot be reached during an upload request", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const file = new File(["workbook"], "controls.xlsx");

    await expect(previewRCM(file)).rejects.toThrow(
      "无法连接到 MTA 后端。请确认后端已启动，并检查前端 API 代理端口。",
    );
  });

  it("submits and resolves an RCM analysis job from SSE progress", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => job("queued"),
    });
    vi.stubGlobal("fetch", fetchMock);
    const updates: RCMAnalysisJob[] = [];
    const file = new File(["workbook"], "controls.xlsx");

    const result = analyzeRCMWithProgress(file, "访谈逐字稿", (update) => updates.push(update));
    await vi.waitFor(() => expect(MockEventSource.instance).toBeDefined());
    MockEventSource.instance!.emit("progress", job("completed"));

    await expect(result).resolves.toEqual(analysis);
    expect(fetchMock).toHaveBeenCalledWith(
      "/jobs/rcm-analysis",
      expect.objectContaining({ method: "POST" }),
    );
    expect(MockEventSource.instance?.url).toBe("/jobs/rcm-analysis/job%2F1/events");
    expect(MockEventSource.instance?.closed).toBe(true);
    expect(updates.at(-1)?.status).toBe("completed");
  });

  it("publishes partial batch results before the RCM job completes", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      json: async () => job("queued"),
    }));
    const updates: RCMAnalysisJob[] = [];
    const result = analyzeRCMWithProgress(
      new File(["workbook"], "controls.xlsx"),
      "访谈逐字稿",
      (update) => updates.push(update),
    );
    await vi.waitFor(() => expect(MockEventSource.instance).toBeDefined());
    MockEventSource.instance!.emit("progress", job("running", {
      batch_results: [{
        objective_no: "1",
        rcm_id: "1",
        historical_status: "",
        updated_status: "",
        change_type: "",
        current_control_activities: "访谈中的控制活动",
        control_frequency: "",
        walkthrough_document: "",
        control_gap: "",
        deficiency: "",
        is_deficiency: false,
        reference: "",
        evidence: [],
      }],
    }));

    await vi.waitFor(() => expect(updates[0]?.analysis?.results[0]?.objective_no).toBe("1"));
    MockEventSource.instance!.emit("progress", job("completed"));

    await expect(result).resolves.toEqual(analysis);
  });

  it("falls back to status polling when the RCM SSE connection drops", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => job("queued") })
      .mockResolvedValueOnce({ ok: true, json: async () => job("completed") });
    vi.stubGlobal("fetch", fetchMock);
    const updates: RCMAnalysisJob[] = [];

    const result = analyzeRCMWithProgress(
      new File(["workbook"], "controls.xlsx"),
      "访谈逐字稿",
      (update) => updates.push(update),
    );
    await vi.waitFor(() => expect(MockEventSource.instance).toBeDefined());
    MockEventSource.instance!.onerror?.();

    await expect(result).resolves.toEqual(analysis);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toBe("/jobs/rcm-analysis/job%2F1");
    expect(updates.at(-1)?.status).toBe("completed");
  });

  it("rejects an RCM job failure with the backend error", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      json: async () => job("queued"),
    }));
    const result = analyzeRCMWithProgress(
      new File(["workbook"], "controls.xlsx"),
      "访谈逐字稿",
      () => {},
    );
    await vi.waitFor(() => expect(MockEventSource.instance).toBeDefined());
    MockEventSource.instance!.emit(
      "progress",
      job("failed", { error: "模型服务超过 180 秒未响应" }),
    );

    await expect(result).rejects.toThrow("模型服务超过 180 秒未响应");
    expect(MockEventSource.instance?.closed).toBe(true);
  });
});
