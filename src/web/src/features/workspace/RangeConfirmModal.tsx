import { useState } from "react";
import type { Block } from "../../api/types";
import { Badge, Button, Modal } from "../../components/ui";
import { useT } from "../../i18n";

export function RangeConfirmModal({
  open, blocks, onClose, onConfirm,
}: {
  open: boolean;
  blocks: Block[];
  onClose: () => void;
  onConfirm: (ids: string[], seenTexts: Record<string, string>) => Promise<void>;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  return (
    <Modal open={open} onOpenChange={(value) => { if (!value) onClose(); }} width={720}
      title={t("range.title")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button variant="primary" disabled={!blocks.length || busy} onClick={async () => {
            setBusy(true);
            try {
              await onConfirm(blocks.map((block) => block.id),
                              Object.fromEntries(blocks.map((block) => [block.id, block.en])));
            } finally {
              setBusy(false);
            }
          }}>{t("range.confirm")}</Button>
        </>
      }>
      <div className="mb-2 text-[11px] text-[var(--text-secondary)]">{t("range.hint")}</div>
      {blocks.length ? (
        <div className="max-h-[52vh] overflow-auto scroll-thin">
          {blocks.map((block) => (
            <div key={block.id} className="border-b border-[var(--line)] py-1.5 text-[11px]">
              <div className="flex items-center gap-2">
                <Badge tone="plain">{block.id}</Badge>
                <span className="truncate text-[var(--text-secondary)]">{(block.cn || "").slice(0, 40)}</span>
                <span className="ml-auto font-mono text-[9px] text-[var(--text-muted)]">
                  {block.fingerprint.slice(0, 12)}
                </span>
              </div>
              <div className="serif mt-0.5 truncate">
                {(block.en || "").slice(0, 90)}
              </div>
            </div>
          ))}
        </div>
      ) : <div className="p-4 text-center text-[12px] text-[var(--text-muted)]">{t("workspace.emptyFilter")}</div>}
    </Modal>
  );
}
