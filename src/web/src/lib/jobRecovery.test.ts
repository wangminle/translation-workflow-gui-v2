import { isTerminalJobStatus, shouldForgetJobError } from "./jobRecovery";

describe("job recovery", () => {
  it("clears recovery state only for a missing job, never a transient failure", () => {
    expect(shouldForgetJobError({ status: 404 })).toBe(true);
    expect(shouldForgetJobError({ status: 503 })).toBe(false);
    expect(shouldForgetJobError(new Error("offline"))).toBe(false);
  });

  it("recognizes completed jobs so a later wizard entry starts fresh", () => {
    expect(isTerminalJobStatus("succeeded")).toBe(true);
    expect(isTerminalJobStatus("failed")).toBe(true);
    expect(isTerminalJobStatus("interrupted")).toBe(true);
    expect(isTerminalJobStatus("running")).toBe(false);
    expect(isTerminalJobStatus("queued")).toBe(false);
  });
});
