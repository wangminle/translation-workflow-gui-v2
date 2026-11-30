import { decodeRoutePart, unitPath } from "./route";

describe("route helpers", () => {
  it("keeps literal percent input usable and encodes path separators individually", () => {
    expect(decodeRoutePart("100%")).toBe("100%");
    expect(decodeRoutePart("卷一/%E5%86%85%E5%BF%83")).toBe("卷一/内心");
    expect(unitPath("w", "batch#1", "卷一/A?#%", "U01-P0001"))
      .toBe("/w/batch%231/%E5%8D%B7%E4%B8%80/A%3F%23%25?block=U01-P0001");
  });
});
