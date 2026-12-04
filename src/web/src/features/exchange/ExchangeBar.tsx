import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileInput, FileUp } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../../api/client";
import {
  exchangeApi,
  type ExchangeFile, type SheetImportReport, type WordImportReport,
} from "../../api/m4";
import { Badge, Button, Modal, Spinner, useToast } from "../../components/ui";
import { useT4 } from "../../i18n_m4";

/** 一条待处置的外部提案（Word 改稿 / 批注，或审核表批注 / 改稿），统一成列表项。 */
interface Item {
  key: string;
  source: "word" | "sheet";
  importId: string;
  id: string;
  blockId: string;
  kind: string;
  conflict: boolean;
  summary: string;
  baseText: string;
  newText: string;
  commentText: string;
  parts: number;
  locKey: string;
}

function itemsOf(word: WordImportReport[], sheet: SheetImportReport[]): Item[] {
  const out: Item[] = [];
  for (const report of word) {
    for (const p of report.proposals) {
      out.push({
        key: "word:" + report.import_id + ":" + p.id, source: "word", importId: report.import_id, id: p.id,
        blockId: p.block_id ?? "", kind: p.kind, conflict: p.conflict, summary: p.summary,
        baseText: p.current_text || p.base_text, newText: p.new_text,
        commentText: p.comments.map((c) => c.text).join("\n"), parts: p.parts.length, locKey: "",
      });
    }
  }
  for (const report of sheet) {
    for (const p of report.proposals) {
      out.push({
        key: "sheet:" + report.import_id + ":" + p.id, source: "sheet", importId: report.import_id, id: p.id,
        blockId: p.block_id, kind: p.kind, conflict: p.conflict, summary: p.text.slice(0, 80),
        baseText: "", newText: p.kind === "replace" ? p.text : "", commentText: p.text, parts: 1, locKey: p.loc_key,
      });
    }
  }
  return out;
}

function ReportLine({ report }: { report: WordImportReport | SheetImportReport | null }) {
  const t4 = useT4();
  if (!report) return null;
  const isWord = "matched" in report;
  return (
    <div className="text-[11px] text-[var(--text-secondary)]" data-testid="exchange-report">
      <div className="font-mono">{report.filename}</div>
      <div>
        {isWord
          ? t4("exchange.reportWord", {
            rows: (report as WordImportReport).rows, matched: (report as WordImportReport).matched,
            unmatched: (report as WordImportReport).unmatched, split: (report as WordImportReport).split_rows,
          })
          : t4("exchange.reportSheet", {
            rows: report.rows, accepted: (report as SheetImportReport).accepted_rows,
            rejected: (report as SheetImportReport).rejected_rows, unread: (report as SheetImportReport).unread_rows,
          })}
      </div>
      {report.warnings.length ? (
        <ul className="mt-1 list-disc pl-4 text-[var(--warning-text)]">
          {report.warnings.slice(0, 8).map((warning, index) => <li key={index}>{warning}</li>)}
          {report.warnings.length > 8 ? <li>…</li> : null}
        </ul>
      ) : null}
      {!("matched" in report) && (report as SheetImportReport).rejected.length ? (
        <ul className="mt-1 list-disc pl-4 text-[var(--danger-text)]">
          {(report as SheetImportReport).rejected.slice(0, 8).map((row, index) => (
            <li key={index}>{t4("exchange.rejectedRows")}：{row.loc_key ?? ""} {row.reason ?? ""}</li>
          ))}
        </ul>
      ) : null}
      {!("matched" in report) && (report as SheetImportReport).rejected_all ? (
        <div className="mt-1 text-[var(--danger-text)]">{t4("exchange.sheetRejected")}</div>
      ) : null}
    </div>
  );
}

/**
 * 外部校对往返（WBS 5.1 / 5.2 / 5.3）：导出带修订与批注的对照 Word、导出审核表；
 * 导回外部改好的 Word / 填好的审核表，外部改动只生成提案，由负责人逐条处置。
 */
export function ExchangeBar({ wid, unitId, readonly, onJump, onChanged }: {
  wid: string; unitId: string; readonly: boolean;
  onJump: (blockId: string) => void; onChanged: () => void;
}) {
  const t4 = useT4();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [files, setFiles] = useState<ExchangeFile[]>([]);
  const [lastReport, setLastReport] = useState<WordImportReport | SheetImportReport | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);
  const wordInput = useRef<HTMLInputElement>(null);
  const sheetInput = useRef<HTMLInputElement>(null);

  const wordQ = useQuery({
    queryKey: ["exchange-word-imports", wid, unitId],
    queryFn: () => exchangeApi.word.list(wid, unitId), refetchInterval: 10000,
  });
  const sheetQ = useQuery({
    queryKey: ["exchange-sheet-imports", wid, unitId],
    queryFn: () => exchangeApi.sheet.list(wid, unitId), refetchInterval: 10000,
  });
  const items = useMemo(() => itemsOf(wordQ.data ?? [], sheetQ.data ?? []), [wordQ.data, sheetQ.data]);

  useEffect(() => {
    setFiles([]); setLastReport(null); setReviewOpen(false);
  }, [wid, unitId]);

  const refreshImports = () => {
    queryClient.invalidateQueries({ queryKey: ["exchange-word-imports", wid, unitId] });
    queryClient.invalidateQueries({ queryKey: ["exchange-sheet-imports", wid, unitId] });
  };

  const exportWord = useMutation({
    mutationFn: () => exchangeApi.word.export(wid, unitId),
    onSuccess: (data) => {
      setFiles([data.file]);
      toast.push(t4("exchange.wordExported", { ins: data.insertions, del: data.deletions, c: data.comments }), "ok");
    },
    onError: (error: Error) => toast.push(error.message, "error"),
  });
  const exportSheet = useMutation({
    mutationFn: () => exchangeApi.sheet.export(wid, unitId),
    onSuccess: (data) => {
      setFiles(data.files);
      toast.push(t4("toast.exported"), "ok");
    },
    onError: (error: Error) => toast.push(error.message, "error"),
  });
  const importWord = useMutation({
    mutationFn: (file: File) => exchangeApi.word.import(wid, unitId, file),
    onSuccess: (report) => {
      setLastReport(report); refreshImports();
      toast.push(t4("exchange.imported", { n: report.proposals.length }), report.proposals.length ? "ok" : "info");
      if (report.proposals.length) setReviewOpen(true);
    },
    onError: (error: Error) => toast.push(error.message, "error"),
  });
  const importSheet = useMutation({
    mutationFn: (file: File) => exchangeApi.sheet.import(wid, unitId, file),
    onSuccess: (report) => {
      setLastReport(report); refreshImports();
      toast.push(t4("exchange.imported", { n: report.proposals.length }), report.proposals.length ? "ok" : "info");
      if (report.proposals.length) setReviewOpen(true);
    },
    onError: (error: Error) => {
      if (error instanceof ApiError && error.code === "SHEET_PRODUCT_REQUIRED") toast.push(t4("exchange.needProduct"), "error");
      else toast.push(error.message, "error");
    },
  });

  const onPick = (mutation: { mutate: (file: File) => void }) =>
    (event: React.ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      if (file) mutation.mutate(file);
      event.target.value = "";
    };

  const busy = exportWord.isPending || exportSheet.isPending || importWord.isPending || importSheet.isPending;
  const jump = (blockId: string) => { setReviewOpen(false); onJump(blockId); };

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--line)] bg-[var(--canvas)] px-3 py-1.5 text-[11px]"
        data-testid="exchange-bar">
        <span className="font-semibold text-[var(--text)]">{t4("exchange.title")}</span>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => exportWord.mutate()}
          title={t4("exchange.wordExportHint")} data-testid="exchange-export-word">
          <FileUp size={12} /> {t4("exchange.wordExport")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => exportSheet.mutate()}
          title={t4("exchange.sheetExport")} data-testid="exchange-export-sheet">
          <Download size={12} /> {t4("exchange.sheetExport")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy || readonly} onClick={() => wordInput.current?.click()}
          title={t4("exchange.wordImportHint")} data-testid="exchange-import-word">
          <FileInput size={12} /> {t4("exchange.wordImport")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy || readonly} onClick={() => sheetInput.current?.click()}
          title={t4("exchange.sheetProductHint")} data-testid="exchange-import-sheet">
          <FileInput size={12} /> {t4("exchange.sheetImport")}
        </Button>
        <input ref={wordInput} type="file" accept=".docx" className="hidden" data-testid="exchange-word-file"
          onChange={onPick(importWord)} />
        <input ref={sheetInput} type="file" accept=".xlsx" className="hidden" data-testid="exchange-sheet-file"
          onChange={onPick(importSheet)} />
        {busy ? <Spinner /> : null}
        {items.length ? (
          <>
            <Badge tone="amber">{t4("exchange.pendingCount", { n: items.length })}</Badge>
            <Button size="sm" variant="primary" onClick={() => setReviewOpen(true)} data-testid="exchange-review-open">
              {t4("exchange.reviewOpen")}
            </Button>
          </>
        ) : null}
        {files.length ? (
          <span className="flex flex-wrap items-center gap-1">
            <span className="text-[var(--text-muted)]">{t4("exchange.files")}：</span>
            {files.map((file) => (
              <a key={file.path} className="btn btn-sm" href={api.exportDownloadUrl(file.path)} data-testid="exchange-file">
                {file.name}
              </a>
            ))}
          </span>
        ) : null}
      </div>
      {lastReport ? (
        <div className="border-b border-[var(--line-subtle)] bg-[var(--surface-muted)] px-3 py-1.5">
          <ReportLine report={lastReport} />
        </div>
      ) : null}

      <Modal open={reviewOpen} onOpenChange={setReviewOpen} width={860} title={t4("exchange.review")}
        footer={<Button variant="ghost" onClick={() => setReviewOpen(false)}>{t4("exchange.cancel")}</Button>}>
        {items.length ? (
          <div className="flex flex-col gap-2">
            {items.map((item) => (
              <ProposalCard key={item.key} item={item} wid={wid} unitId={unitId} onJump={jump}
                onDone={() => { refreshImports(); onChanged(); }} />
            ))}
          </div>
        ) : (
          <div className="text-[12px] text-[var(--text-muted)]">{t4("exchange.noProposals")}</div>
        )}
      </Modal>
    </>
  );
}

function ProposalCard({ item, wid, unitId, onJump, onDone }: {
  item: Item; wid: string; unitId: string; onJump: (blockId: string) => void; onDone: () => void;
}) {
  const t4 = useT4();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const isComment = item.kind === "comment" || item.kind === "move_request" || item.kind === "note";
  const prefill = isComment ? item.commentText : item.newText;

  const decide = async (action: "accept" | "reject" | "edit", body?: { text?: string }) => {
    setBusy(true);
    try {
      const apiSet = item.source === "word" ? exchangeApi.word : exchangeApi.sheet;
      await apiSet.decide(wid, unitId, item.importId, item.id, action === "edit"
        ? { action: "accept", text: body?.text ?? text } : { action });
      toast.push(action === "reject" ? t4("exchange.reject") + " ✓" : t4("exchange.accept") + " ✓", "ok");
      onDone();
    } catch (error) {
      if (error instanceof ApiError && ["WORD_IMPORT_CONFLICT", "SHEET_IMPORT_CONFLICT"].includes(error.code)) {
        toast.push(error.message, "error");
        setText(prefill); setEditing(true);
      } else toast.push((error as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded border border-[var(--line)] bg-[var(--surface)] px-3 py-2 text-[11px]" data-testid="exchange-proposal">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={item.source === "word" ? "blue" : "purple"}>
          {item.source === "word" ? t4("exchange.fromWord") : t4("exchange.fromSheet")}
        </Badge>
        <Badge tone="plain">{t4("exchange.kind." + item.kind)}</Badge>
        <button className="font-mono text-[var(--success-text)] underline-offset-2 hover:underline"
          onClick={() => item.blockId && onJump(item.blockId)} data-testid="exchange-proposal-block">
          {item.blockId || "—"}
        </button>
        {item.locKey ? <span className="font-mono text-[var(--text-muted)]">{item.locKey}</span> : null}
        {item.conflict ? <Badge tone="red" title={t4("exchange.conflictHint")}>{t4("exchange.conflict")}</Badge> : null}
        {item.parts > 1 ? <span className="text-[var(--text-muted)]">{t4("exchange.parts", { n: item.parts })}</span> : null}
        <span className="ml-auto text-[var(--text-muted)]">{item.summary}</span>
      </div>
      {!isComment ? (
        <div className="mt-1.5 grid grid-cols-2 gap-2">
          <div>
            <div className="mb-0.5 font-semibold text-[var(--danger-text)]">{t4("exchange.base")}</div>
            <div className="whitespace-pre-wrap rounded bg-[var(--danger-bg)] px-2 py-1 font-mono text-[11px] text-[var(--danger-text)]">
              {item.baseText}
            </div>
          </div>
          <div>
            <div className="mb-0.5 font-semibold text-[var(--success-text)]">{t4("exchange.new")}</div>
            <div className="whitespace-pre-wrap rounded bg-[var(--success-bg)] px-2 py-1 font-mono text-[11px] text-[var(--success-text)]">
              {item.newText}
            </div>
          </div>
        </div>
      ) : (
        <div className="mt-1.5 whitespace-pre-wrap rounded bg-[var(--surface-muted)] px-2 py-1 text-[var(--text-secondary)]">{item.commentText}</div>
      )}
      {item.conflict ? <div className="mt-1 text-[var(--danger-text)]">{t4("exchange.conflictHint")}</div> : null}
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Button size="sm" variant="primary" disabled={busy || item.conflict}
          title={item.conflict ? t4("exchange.acceptBlocked") : undefined}
          onClick={() => decide("accept")} data-testid="exchange-accept">
          {item.kind === "split_merge" ? t4("exchange.mergeSoft") : t4("exchange.accept")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide("reject")} data-testid="exchange-reject">
          {t4("exchange.reject")}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy}
          onClick={() => { setText(prefill); setEditing((current) => !current); }} data-testid="exchange-edit">
          {t4("exchange.acceptEdited")}
        </Button>
        {editing ? (
          <span className="flex w-full flex-col gap-1">
            <textarea className="textarea w-full font-mono text-[11px]" rows={4}
              placeholder={isComment ? t4("exchange.commentText") : undefined} value={text}
              onChange={(event) => setText(event.target.value)} data-testid="exchange-edit-text" />
            <span className="flex gap-1.5">
              <Button size="sm" variant="primary" disabled={busy || !text.trim()} onClick={() => decide("edit")}
                data-testid="exchange-apply">
                {t4("exchange.apply")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>{t4("exchange.cancel")}</Button>
            </span>
          </span>
        ) : null}
      </div>
    </div>
  );
}
