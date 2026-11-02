import type {
  RCMObjective,
  RCMAnalysisJob,
  RCMRootAnalysis,
  TranscriptionJob,
  TranscriptSegment,
  TranscriptResponse,
  VoiceprintProfile,
} from "./types";

async function fetchResponse(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(path, init);
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error("无法连接到 MTA 后端。请确认后端已启动，并检查前端 API 代理端口。");
    }
    throw error;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetchResponse(path, init);
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    try {
      const payload: unknown = await response.json();
      if (
        typeof payload === "object" &&
        payload !== null &&
        "detail" in payload &&
        typeof payload.detail === "string"
      ) {
        message = payload.detail;
      }
    } catch {
      // Keep the HTTP status message when the response is not JSON.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function previewRCM(file: File): Promise<{ objectives: RCMObjective[] }> {
  const body = new FormData();
  body.append("file", file);
  return request("/rcm/preview", { method: "POST", body });
}

export function listVoiceprints(): Promise<VoiceprintProfile[]> {
  return request("/voiceprints");
}

export function registerVoiceprint(
  displayName: string,
  file: File,
): Promise<VoiceprintProfile> {
  const body = new FormData();
  body.append("display_name", displayName);
  body.append("file", file);
  return request("/voiceprints", { method: "POST", body });
}

export async function deleteVoiceprint(featureId: string): Promise<void> {
  const response = await fetchResponse(`/voiceprints/${encodeURIComponent(featureId)}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    let message = `删除声纹档案失败（HTTP ${response.status}）`;
    try {
      const payload: unknown = await response.json();
      if (
        typeof payload === "object" &&
        payload !== null &&
        "detail" in payload &&
        typeof payload.detail === "string"
      ) {
        message = payload.detail;
      }
    } catch {
      // Keep the HTTP status message when the response is not JSON.
    }
    throw new Error(message);
  }
}

export function correctTranscript(
  segments: TranscriptSegment[],
): Promise<TranscriptResponse> {
  return request("/transcript/correct", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ segments }),
  });
}

export async function transcribeWithProgress(
  file: File,
  onProgress: (job: TranscriptionJob) => void,
): Promise<TranscriptResponse> {
  const body = new FormData();
  body.append("file", file);
  const job = await request<TranscriptionJob>("/jobs/transcription", {
    method: "POST",
    body,
  });

  return new Promise((resolve, reject) => {
    const events = new EventSource(`/jobs/${encodeURIComponent(job.job_id)}/events`);
    let settled = false;
    const finish = (callback: () => void) => {
      if (settled) return;
      settled = true;
      events.close();
      callback();
    };

    events.addEventListener("progress", (event: MessageEvent<string>) => {
      const update = JSON.parse(event.data) as TranscriptionJob;
      onProgress(update);
      if (update.status === "completed") {
        finish(() => resolve({
          segments: update.segments ?? [],
          speaker_matches: update.speaker_matches ?? [],
        }));
      } else if (update.status === "failed") {
        finish(() => reject(new Error(update.error || update.message)));
      }
    });

    events.onerror = () => {
      if (settled) return;
      events.close();
      void request<TranscriptionJob>(`/jobs/${encodeURIComponent(job.job_id)}`)
        .then((latest) => {
          onProgress(latest);
          if (latest.status === "completed") {
            finish(() => resolve({
              segments: latest.segments ?? [],
              speaker_matches: latest.speaker_matches ?? [],
            }));
          } else {
            finish(() =>
              reject(new Error(latest.error || "与转录进度服务的连接中断，请重试。")),
            );
          }
        })
        .catch((error: unknown) => {
          finish(() =>
            reject(error instanceof Error ? error : new Error("读取转录任务状态失败。")),
          );
        });
    };
  });
}

export async function analyzeRCMWithProgress(
  file: File | null,
  transcript: string,
  onProgress: (job: RCMAnalysisJob) => void,
  historicalRcmFile?: File | null,
): Promise<RCMRootAnalysis> {
  const body = new FormData();
  if (file) body.append("file", file);
  if (historicalRcmFile) body.append("historical_rcm_file", historicalRcmFile);
  body.append("transcript", transcript);
  const job = await request<RCMAnalysisJob>("/jobs/rcm-analysis", {
    method: "POST",
    body,
  });

  return new Promise((resolve, reject) => {
    const events = new EventSource(
      `/jobs/rcm-analysis/${encodeURIComponent(job.job_id)}/events`,
    );
    let settled = false;
    let polling = false;
    let pollTimer: number | undefined;
    const partialResults = new Map<string, RCMRootAnalysis["results"][number]>();

    const finish = (callback: () => void) => {
      if (settled) return;
      settled = true;
      events.close();
      if (pollTimer !== undefined) window.clearTimeout(pollTimer);
      callback();
    };
    const applyUpdate = (update: RCMAnalysisJob) => {
      for (const result of update.analysis?.results ?? []) {
        partialResults.set(result.objective_no, result);
      }
      for (const result of update.batch_results ?? []) {
        partialResults.set(result.objective_no, result);
      }
      onProgress({
        ...update,
        analysis: update.analysis
          ? { results: [...partialResults.values()] }
          : partialResults.size
            ? { results: [...partialResults.values()] }
            : null,
      });
      if (update.status === "completed") {
        const analysis = update.analysis;
        if (!analysis) {
          finish(() => reject(new Error("RCM 诊断任务完成，但没有返回分析结果。")));
        } else {
          finish(() => resolve(analysis));
        }
      } else if (update.status === "failed") {
        finish(() => reject(new Error(update.error || update.message)));
      }
    };

    events.addEventListener("progress", (event: MessageEvent<string>) => {
      try {
        applyUpdate(JSON.parse(event.data) as RCMAnalysisJob);
      } catch (error) {
        finish(() => reject(
          error instanceof Error ? error : new Error("读取 RCM 诊断进度失败。"),
        ));
      }
    });

    const pollStatus = async () => {
      if (settled || polling) return;
      polling = true;
      try {
        const latest = await request<RCMAnalysisJob>(
          `/jobs/rcm-analysis/${encodeURIComponent(job.job_id)}`,
        );
        applyUpdate(latest);
      } catch (error) {
        finish(() => reject(
          error instanceof Error ? error : new Error("读取 RCM 诊断任务状态失败。"),
        ));
      } finally {
        polling = false;
        if (!settled) pollTimer = window.setTimeout(() => void pollStatus(), 1000);
      }
    };

    events.onerror = () => {
      if (settled) return;
      events.close();
      void pollStatus();
    };
  });
}

export async function exportWorkpaper(
  file: File,
  analysis: RCMRootAnalysis,
  transcript: string,
): Promise<number> {
  const body = new FormData();
  body.append("file", file);
  body.append("analysis", JSON.stringify(analysis));
  body.append("transcript", transcript);
  const response = await fetchResponse("/export", { method: "POST", body });
  if (!response.ok) {
    let message = `底稿导出失败（HTTP ${response.status}）`;
    try {
      const payload: unknown = await response.json();
      if (
        typeof payload === "object" &&
        payload !== null &&
        "detail" in payload &&
        typeof payload.detail === "string"
      ) {
        message = payload.detail;
      }
    } catch {
      // Keep the HTTP status message when the response is not JSON.
    }
    throw new Error(message);
  }

  const downloadUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = downloadUrl;
  link.download = "audit_workpaper.xlsx";
  link.click();
  URL.revokeObjectURL(downloadUrl);
  const pendingCount = Number(response.headers.get("X-Pending-Review-Count") ?? "0");
  return Number.isFinite(pendingCount) ? pendingCount : 0;
}
