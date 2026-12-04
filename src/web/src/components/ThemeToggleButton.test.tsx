import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { __resetThemeForTest, initTheme } from "../lib/theme";
import { useUi } from "../store/ui";
import { ThemeToggleButton } from "./ThemeToggleButton";
import { TooltipProvider } from "./ui";

describe("ThemeToggleButton", () => {
  beforeEach(() => {
    window.localStorage.clear();
    __resetThemeForTest();
    initTheme();
    useUi.setState({ lang: "zh" });
  });

  it("renders a native button with stable bilingual accessible name and aria-pressed", () => {
    const { rerender } = render(
      <TooltipProvider>
        <ThemeToggleButton />
      </TooltipProvider>,
    );
    const button = screen.getByRole("button", { name: "夜读主题" });
    expect(button.tagName).toBe("BUTTON");
    expect(button.getAttribute("type")).toBe("button");
    expect(button.getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByTestId("theme-icon-sun")).toBeTruthy();
    expect(screen.queryByTestId("theme-icon-moon")).toBeNull();

    fireEvent.click(button);
    expect(button.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("theme-icon-moon")).toBeTruthy();
    expect(screen.queryByTestId("theme-icon-sun")).toBeNull();
    expect(button.getAttribute("aria-label")).toBe("夜读主题");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");

    act(() => {
      useUi.setState({ lang: "en" });
    });
    rerender(
      <TooltipProvider>
        <ThemeToggleButton />
      </TooltipProvider>,
    );
    expect(screen.getByRole("button", { name: "Night theme" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("prevents mousedown default so an active editor does not lose focus on pointer click", () => {
    const onBlur = vi.fn();
    render(
      <TooltipProvider>
        <textarea aria-label="editor" onBlur={onBlur} />
        <ThemeToggleButton />
      </TooltipProvider>,
    );
    const editor = screen.getByLabelText("editor");
    editor.focus();
    expect(document.activeElement).toBe(editor);

    const button = screen.getByTestId("theme-toggle");
    const mousedown = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
    button.dispatchEvent(mousedown);
    expect(mousedown.defaultPrevented).toBe(true);

    fireEvent.click(button);
    expect(document.activeElement).toBe(editor);
    expect(onBlur).not.toHaveBeenCalled();
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
  });

  it("updates only itself without re-rendering sibling business components", () => {
    let siblingRenders = 0;
    function Sibling() {
      siblingRenders += 1;
      return <div data-testid="sibling">business</div>;
    }
    render(
      <TooltipProvider>
        <Sibling />
        <ThemeToggleButton />
      </TooltipProvider>,
    );
    expect(siblingRenders).toBe(1);
    fireEvent.click(screen.getByTestId("theme-toggle"));
    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(siblingRenders).toBe(1);
  });
});
