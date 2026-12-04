import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useUi } from "../store/ui";
import { LanguageToggle } from "./LanguageToggle";

describe("LanguageToggle", () => {
  beforeEach(() => {
    useUi.setState({ lang: "zh" });
  });

  it("shows both languages and highlights the current one", () => {
    render(<LanguageToggle />);
    const zh = screen.getByTestId("lang-zh");
    const en = screen.getByTestId("lang-en");
    expect(zh.textContent).toBe("中文");
    expect(en.textContent).toBe("English");
    expect(zh.getAttribute("aria-pressed")).toBe("true");
    expect(en.getAttribute("aria-pressed")).toBe("false");
    expect(zh.className).toContain("lang-option");
    expect(screen.getByRole("group", { name: "界面语言" })).toBeTruthy();
  });

  it("switches the interface language without toggling back accidentally", () => {
    render(<LanguageToggle />);
    fireEvent.click(screen.getByTestId("lang-en"));
    expect(useUi.getState().lang).toBe("en");
    expect(screen.getByTestId("lang-en").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("lang-zh").getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(screen.getByTestId("lang-zh"));
    expect(useUi.getState().lang).toBe("zh");
    expect(screen.getByTestId("lang-zh").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("lang-en").getAttribute("aria-pressed")).toBe("false");
  });

  it("syncs the document language with the selected interface language", () => {
    render(<LanguageToggle />);
    expect(document.documentElement.lang).toBe("zh-CN");
    fireEvent.click(screen.getByTestId("lang-en"));
    expect(document.documentElement.lang).toBe("en");
    fireEvent.click(screen.getByTestId("lang-zh"));
    expect(document.documentElement.lang).toBe("zh-CN");
  });

  it("prevents pointer focus loss for both language options", () => {
    const onBlur = vi.fn();
    render(
      <>
        <textarea aria-label="editor" onBlur={onBlur} />
        <LanguageToggle />
      </>,
    );
    const editor = screen.getByLabelText("editor");
    editor.focus();

    for (const testId of ["lang-zh", "lang-en"]) {
      const button = screen.getByTestId(testId);
      const mousedown = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
      button.dispatchEvent(mousedown);
      expect(mousedown.defaultPrevented).toBe(true);
      fireEvent.click(button);
      expect(document.activeElement).toBe(editor);
    }
    expect(onBlur).not.toHaveBeenCalled();
  });
});