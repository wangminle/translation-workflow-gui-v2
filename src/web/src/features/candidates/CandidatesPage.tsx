import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, BookMarked } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { Badge, Button, EmptyState, Spinner, useToast } from "../../components/ui";
import { decodeRoutePart, unitPath } from "../../lib/route";
import { BorrowModal } from "../workspace/Inspector";
import { useT } from "../../i18n";

export function CandidatesPage() {
  const t = useT();
  const toast = useToast();
  const { wid = "", "*": wildcard = "" } = useParams();
  const unitId = wildcard ? decodeRoutePart(wildcard) : "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["candidates", wid, unitId],
    queryFn: () => api.candidates(wid, unitId, true),
    enabled: Boolean(wid && unitId),
  });
  const report = query.data;
  const [borrowTarget, setBorrowTarget] = useState<{ blockId: string; candidate: string } | null>(null);
  const unitQ = useQuery({
    queryKey: ["unit", wid, unitId],
    queryFn: () => api.unit(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const draftsQ = useQuery({
    queryKey: ["drafts", wid, unitId],
    queryFn: () => api.drafts(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const borrowBlock = unitQ.data?.blocks.find((block) => block.id === borrowTarget?.blockId);
  const targetText = borrowBlock
    ? (draftsQ.data?.find((draft) => draft.block_id === borrowBlock.id)?.text ?? borrowBlock.en)
    : "";

  return (
    <div className="mx-auto w-full max-w-[1200px] overflow-auto p-5 scroll-thin">
      <div className="mb-3 flex items-center gap-2">
        <Link className="btn btn-ghost btn-sm" to={unitPath("w", wid, unitId)}><ArrowLeft size={13} /></Link>
        <h1 className="serif text-[18px] font-semibold">{t("candidates.title")}</h1>
        <span className="text-[11px] text-[var(--text-muted)]">{unitId}</span>
      </div>
      <div className="mb-2 text-[11px] text-[var(--warning-text)]">{t("candidates.warning")}</div>

      {query.isLoading ? <Spinner label={t("common.loading")} /> : null}
      {report ? (
        <>
          <div className={"grid gap-3 " + (report.cards.length > 1 ? "md:grid-cols-3" : "")}>
            {report.cards.map((card) => (
              <div key={card.candidate} className={"card p-4 " + (card.selected ? "ring-2 ring-[var(--focus-ring)]" : "")}>
                <div className="flex items-center gap-2">
                  <span className="serif text-[16px] font-semibold">{card.label}</span>
                  {card.selected ? <Badge tone="green">{t("candidates.selected")}</Badge> : null}
                  <span className="ml-auto text-[10px] text-[var(--text-muted)]">{card.step4_path.split("/").slice(-1)[0]}</span>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2 text-center">
                  <div className="rounded bg-[var(--surface-muted)] py-1">
                    <div className="text-[18px] font-semibold">{card.score}</div>
                    <div className="text-[9px] text-[var(--text-muted)]">{t("inspector.score")}</div>
                  </div>
                  <div className="rounded bg-[var(--surface-muted)] py-1">
                    <div className="text-[18px] font-semibold text-[var(--danger-text)]">{card.redline_hits}</div>
                    <div className="text-[9px] text-[var(--text-muted)]">{t("inspector.redlines")}</div>
                  </div>
                </div>
                <div className="mt-2 text-[10px] text-[var(--text-muted)]">{card.reason}</div>
                <Button className="mt-2 w-full justify-center" variant={card.selected ? "default" : "primary"}
                  disabled={!card.selectable || card.selected || query.isFetching}
                  onClick={async () => {
                    try {
                      await api.selectCandidate(wid, unitId, card.candidate, "候选对比页人工选定");
                      toast.push(t("candidates.selected"), "ok");
                      queryClient.invalidateQueries({ queryKey: ["candidates", wid, unitId] });
                      queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
                    } catch (error) {
                      toast.push((error as Error).message, "error");
                    }
                  }}>
                  <BookMarked size={12} /> {t("candidates.select")}
                </Button>
              </div>
            ))}
          </div>

          {report.blocks.length ? (
            <div className="card mt-4 overflow-auto">
              <table className="w-full border-collapse text-[11px]">
                <thead>
                  <tr className="bg-[var(--surface-muted)] text-left text-[var(--text-secondary)]">
                    <th className="border border-[var(--line)] p-1.5">中文</th>
                    {report.cards.map((card) => (
                      <th key={card.candidate} className="border border-[var(--line)] p-1.5">{card.label}</th>
                    ))}
                    <th className="border border-[var(--line)] p-1.5" />
                  </tr>
                </thead>
                <tbody>
                  {report.blocks.map((block) => (
                    <tr key={block.block_id}>
                      <td className="border border-[var(--line)] bg-[var(--source)] p-1.5 align-top">{block.cn}</td>
                      {report.cards.map((card) => (
                        <td key={card.candidate} className="border border-[var(--line)] p-1.5 align-top serif">
                          {block.texts[card.candidate] || "—"}
                        </td>
                      ))}
                      <td className="border border-[var(--line)] p-1.5 align-top">
                        {report.cards.filter((card) => !card.selected).map((card) => (
                          <button key={card.candidate} className="btn btn-sm mb-1 w-full"
                            onClick={() => setBorrowTarget({ blockId: block.block_id, candidate: card.candidate })}>
                            {t("candidates.borrow")} {card.label}
                          </button>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <EmptyState text={t("candidates.empty")} />}
        </>
      ) : null}
      {borrowTarget && borrowBlock ? (
        <BorrowModal open wid={wid} unitId={unitId} block={borrowBlock}
          row={report?.blocks.find((block) => block.block_id === borrowTarget.blockId)}
          candidate={borrowTarget.candidate} targetText={targetText}
          onClose={() => setBorrowTarget(null)}
          onDone={() => {
            queryClient.invalidateQueries({ queryKey: ["drafts", wid, unitId] });
            queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
            navigate(unitPath("w", wid, unitId, borrowTarget.blockId));
          }} />
      ) : null}
    </div>
  );
}
