import { useMutation } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useEffect, useState } from "react";
import { api, API_BASE } from "../../api/client";
import type { ExportResult } from "../../api/types";
import { Button, Modal, Spinner, useToast } from "../../components/ui";
import { useT } from "../../i18n";

const KINDS = [
  "final_md", "revision_md", "comment_md", "paragraph_json",
  "bilingual_docx", "checklist_xlsx", "checklist_md",
];

export function ExportModal({
  wid, unitId, open, onOpenChange,
}: {
  wid: string;
  unitId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  const toast = useToast();
  const [kinds, setKinds] = useState<string[]>(KINDS);
  const [result, setResult] = useState<ExportResult | null>(null);
  const mutation = useMutation({
    mutationFn: () => api.exportL0(wid, kinds, [unitId]),
    onSuccess: (data) => {
      setResult(data);
      toast.push(t("toast.exported"), "ok");
    },
    onError: (error: Error) => toast.push(error.message, "error"),
  });
  useEffect(() => {
    setResult(null);
    mutation.reset();
  }, [wid, unitId]);

  return (
    <Modal open={open} onOpenChange={onOpenChange} width={720} title={t("export.title")}
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>{t("common.close")}</Button>
          <Button variant="primary" disabled={!kinds.length || mutation.isPending}
            onClick={() => mutation.mutate()}>
            {mutation.isPending ? <Spinner /> : t("export.run")}
          </Button>
        </>
      }>
      <div className="mb-2 text-[11px] text-[var(--text-secondary)]">{t("export.hint")}</div>
      <div className="grid grid-cols-2 gap-1.5">
        {KINDS.map((kind) => (
          <label key={kind} className="flex cursor-pointer items-center gap-2 rounded border border-[var(--line)] px-2 py-1.5 text-[12px]">
            <input type="checkbox" checked={kinds.includes(kind)}
              onChange={(event) => setKinds((current) =>
                event.target.checked ? [...current, kind] : current.filter((k) => k !== kind))} />
            {t("export." + kind)}
          </label>
        ))}
      </div>
      <div className="mt-3 flex justify-end">
        <a className="btn btn-sm" href={API_BASE + "/workspaces/" + wid + "/drafts/export"}>
          导出草稿包（zip）
        </a>
      </div>
      {result ? (
        <div className="mt-4">
          <div className="mb-1 text-[11px] font-semibold">{t("export.files")}</div>
          <div className="rounded border border-[var(--line)]">
            {result.files.map((file) => (
              <div key={file.path} className="flex items-center gap-2 border-b border-[var(--line-subtle)] px-2 py-1.5 text-[11px] last:border-b-0">
                <span className="truncate">{file.name}</span>
                <span className="ml-auto text-[var(--text-muted)]">{file.bytes} B</span>
                <a className="btn btn-sm" href={api.exportDownloadUrl(file.path)}>
                  <Download size={11} /> {t("export.download")}
                </a>
              </div>
            ))}
          </div>
          <div className="mt-1 break-all text-[10px] text-[var(--text-muted)]">{result.export_dir}</div>
        </div>
      ) : null}
    </Modal>
  );
}
