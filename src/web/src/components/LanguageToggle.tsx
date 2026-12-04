import { Languages } from "lucide-react";
import { useEffect } from "react";
import { useT } from "../i18n";
import { useUi } from "../store/ui";

/** 界面语言切换：两段式开关，选中项高亮，避免把「当前语言」和「点击目标」混为一谈。 */
export function LanguageToggle() {
  const t = useT();
  const { lang, setLang } = useUi();
  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);
  return (
    <div className="lang-switch">
      <Languages size={13} aria-hidden="true" className="lang-switch-icon" />
      <div className="lang-toggle" role="group" aria-label={t("nav.langGroup")}>
        <button
          type="button"
          className="lang-option"
          data-testid="lang-zh"
          aria-pressed={lang === "zh"}
          onPointerDown={(event) => {
            if (event.pointerType === "pen") event.preventDefault();
          }}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => setLang("zh")}
        >
          {t("nav.langZh")}
        </button>
        <button
          type="button"
          className="lang-option"
          data-testid="lang-en"
          aria-pressed={lang === "en"}
          onPointerDown={(event) => {
            if (event.pointerType === "pen") event.preventDefault();
          }}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => setLang("en")}
        >
          {t("nav.langEn")}
        </button>
      </div>
    </div>
  );
}