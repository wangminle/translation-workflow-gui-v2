import { useQuery } from "@tanstack/react-query";
import { aiApi } from "../../api/m4";
import { useUi } from "../../store/ui";

/** AI 入口的出现条件：人工标记过、有被拦补丁、或句级对齐待核验（WBS 4.1 主动性纪律）。 */
export function useAiEntry(wid: string, unitId: string, block: { id: string; align_status: string;
  opinions: { apply_result: string }[] } | null) {
  const marks = useQuery({
    queryKey: ["marks", wid, unitId],
    queryFn: () => aiApi.marks.list(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const marked = Boolean(block && (marks.data ?? []).some((mark) => mark.block_id === block.id));
  const guard = Boolean(block && block.opinions.some((op) => op.apply_result === "guard_rejected"));
  return { marked, guard, pendingAlign: Boolean(block && block.align_status === "pending"),
    entry: marked || guard || Boolean(block && block.align_status === "pending"), marks: marks.data ?? [] };
}

export function useOpenAiTab() {
  const setInspectorTab = useUi((state) => state.setInspectorTab);
  return () => setInspectorTab("ai");
}
