import { afterEach, describe, expect, it, vi } from "vitest";

import { previewRCM } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("API connection errors", () => {
  it("explains when the backend cannot be reached during an upload request", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const file = new File(["workbook"], "controls.xlsx");

    await expect(previewRCM(file)).rejects.toThrow(
      "无法连接到 MTA 后端。请确认后端已启动，并检查前端 API 代理端口。",
    );
  });
});
