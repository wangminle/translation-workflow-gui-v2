import { useEffect, useState } from "react";
import type { ConflictPayload } from "../../api/types";
import { Button, Modal } from "../../components/ui";
import { useT } from "../../i18n";

export function ConflictModal({
  conflict, onClose, onResolve,
}: {
  conflict: ConflictPayload | null;
  onClose: () => void;
  onResolve: (strategy: "keep_disk" | "keep_draft" | "merged", merged?: string) => Promise<void>;
}) {
  const t = useT();
  const [merged, setMerged] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setMerged(conflict?.draft.text ?? "");
  }, [conflict]);

  const run = async (strategy: "keep_disk" | "keep_draft" | "merged") => {
    setBusy(true);
    try {
      await onResolve(strategy, strategy === "merged" ? merged : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={Boolean(conflict)} kind="conflict" onOpenChange={(open) => { if (!open) onClose(); }}
      width={980} title={t("conflict.title")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button onClick={() => run("keep_disk")} disabled={busy}>{t("conflict.keepDisk")}</Button>
          <Button onClick={() => run("keep_draft")} disabled={busy}>{t("conflict.keepDraft")}</Button>
          <Button variant="primary" onClick={() => run("merged")} disabled={busy}>
            {t("conflict.merged")}
          </Button>
        </>
      }>
      <div className="mb-2 text-[11px] text-[var(--warning-text)]">{t("conflict.hint")}</div>
      <div className="grid grid-cols-3 gap-2">
        <div>
          <div className="mb-1 text-[11px] font-semibold">{t("conflict.base")}</div>
          <textarea className="textarea h-64 font-mono text-[11px]" readOnly
            value={conflict?.base.text ?? ""} />
        </div>
        <div>
          <div className="mb-1 text-[11px] font-semibold">{t("conflict.disk")}</div>
          <textarea className="textarea h-64 font-mono text-[11px]" readOnly
            value={conflict?.disk.text ?? ""} />
        </div>
        <div>
          <div className="mb-1 text-[11px] font-semibold">{t("conflict.draft")}</div>
          <textarea className="textarea h-64 font-mono text-[11px]" value={merged}
            onChange={(event) => setMerged(event.target.value)} />
        </div>
      </div>
    </Modal>
  );
}
