import { describe, expect, it } from "vitest";
import { translate } from "./i18n";

const samples = ["app.title", "workspace.confirm", "inspector.opinions", "wizard.start", "checkup.title"];

describe("i18n", () => {
  it("has zh and en for every sampled key", () => {
    for (const key of samples) {
      expect(translate("zh", key)).not.toBe(key);
      expect(translate("en", key)).not.toBe(key);
    }
  });
  it("falls back to the key for unknown entries", () => {
    expect(translate("zh", "nope.key")).toBe("nope.key");
  });
});
