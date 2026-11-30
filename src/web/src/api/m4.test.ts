import { afterEach, describe, expect, it, vi } from "vitest";

import { releaseApi } from "./m4";

function mockFetch() {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, approval: {}, report: {}, files: [] }),
    } as unknown as Response;
  });
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("releaseApi", () => {
  it("把 target 作为查询参数发送，而不是塞进 JSON body", async () => {
    const calls = mockFetch();
    await releaseApi.approve("w1", "卷一", {
      approver: "甲", basis: "逐段复核完成", acknowledgements: [{ id: "w-1", reason: "已知悉" }],
    });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain("/workspaces/w1/release/approve?target=");
    expect(calls[0].url).toContain(encodeURIComponent("卷一"));
    const body = JSON.parse(String(calls[0].init?.body));
    expect(body.target).toBeUndefined();
    expect(body.approver).toBe("甲");
  });

  it("导出同样走 target 查询参数", async () => {
    const calls = mockFetch();
    await releaseApi.export("w1", "卷二", { path: "/tmp/稿.md" });
    expect(calls[0].url).toContain("/workspaces/w1/release/export?target=");
    expect(calls[0].url).toContain(encodeURIComponent("卷二"));
    const body = JSON.parse(String(calls[0].init?.body));
    expect(body.target).toBeUndefined();
    expect(body.path).toBe("/tmp/稿.md");
  });
});
