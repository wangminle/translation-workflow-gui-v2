/**
 * 审计链 / JSONL 镜像状态（WBS 3.13）：底部真相条常驻提示。
 *
 * 只有断链或镜像不一致时才用红色高亮；正常时保持安静的「链完整」文字。
 */
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Badge } from "../../components/ui";
import { useT } from "../../i18n";

export function AuditIntegrityBadge() {
  const t = useT();
  const integrity = useQuery({
    queryKey: ["audit-integrity"],
    queryFn: api.auditIntegrity,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
  const data = integrity.data;
  if (!data) return null;
  const chainOk = data.ok;
  const mirrorOk = data.mirror?.ok ?? true;
  const hint = !chainOk
    ? `first_break: ${JSON.stringify(data.first_break)}`
    : !mirrorOk ? `mirror: ${JSON.stringify(data.mirror?.first_issue)}` : "";
  return (
    <>
      <span className="truth-sep">|</span>
      <span className="inline-flex items-center gap-1" data-testid="audit-integrity" title={hint}>
        <span>{t("truth.audit")}：</span>
        {chainOk && mirrorOk ? (
          <span>{t("truth.auditOk")}</span>
        ) : !chainOk ? (
          <Badge tone="red">{t("truth.auditBroken")}</Badge>
        ) : (
          <Badge tone="red">{t("truth.auditMirrorBroken")}</Badge>
        )}
      </span>
    </>
  );
}