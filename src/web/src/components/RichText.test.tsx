import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RichText } from "./RichText";

describe("RichText", () => {
  it("renders marks as styled spans while preserving the text", () => {
    const { container } = render(
      <RichText text="hello world" marks={[{ start: 0, end: 5, className: "redline" }]} />,
    );
    expect(container.textContent).toBe("hello world");
    expect(container.querySelector(".redline")?.textContent).toBe("hello");
  });

  it("renders plain text without marks", () => {
    const { container } = render(<RichText text="plain" marks={[]} />);
    expect(container.textContent).toBe("plain");
    expect(container.querySelector("span")).toBeTruthy();
  });
});
