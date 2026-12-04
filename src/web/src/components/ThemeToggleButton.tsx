import { Moon, Sun } from "lucide-react";
import { useT } from "../i18n";
import { toggleTheme, useTheme } from "../lib/theme";
import { Tip } from "./ui";

export function ThemeToggleButton() {
  const t = useT();
  const theme = useTheme();
  const isNight = theme === "night";
  const label = t("nav.nightTheme");
  const hint = isNight ? t("nav.themeHintNight") : t("nav.themeHintLight");

  return (
    <Tip label={hint}>
      <button
        type="button"
        className="btn btn-theme-toggle"
        aria-label={label}
        aria-pressed={isNight}
        data-testid="theme-toggle"
        onPointerDown={(event) => {
          if (event.pointerType === "pen") {
            event.preventDefault();
          }
        }}
        onMouseDown={(event) => {
          // 指针点击（含触控合成 mousedown）时阻止焦点转移，保留正在编辑的编辑器/输入框焦点，避免触发额外失焦保存。
          event.preventDefault();
        }}
        onClick={() => toggleTheme()}
      >
        {isNight ? (
          <Moon size={14} aria-hidden="true" data-testid="theme-icon-moon" />
        ) : (
          <Sun size={14} aria-hidden="true" data-testid="theme-icon-sun" />
        )}
      </button>
    </Tip>
  );
}
