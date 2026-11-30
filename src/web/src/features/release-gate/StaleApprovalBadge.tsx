import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { Link } from "react-router-dom";
import { releaseApi } from "../../api/m4";
import { useT4 } from "../../i18n_m4";
import { useUi } from "../../store/ui";

/**
 * 顶栏的「旧批准已失效」提示：批准后只要关联产物再改一个字节，下一次轮询即亮起，
 * 点击直达该批次的核定与发布页。没有批准或批准仍有效时不显示任何东西。
 */
export function StaleApprovalBadge() {
  const t4 = useT4();
  const wid = useUi((state) => state.lastWorkspace);
  const status = useQuery({
    queryKey: ["release-status", wid, "all"],
    queryFn: () => releaseApi.status(wid as string),
    enabled: Boolean(wid),
    refetchInterval: 60000,
    retry: false,
  });
  const stale = (status.data?.targets ?? []).filter((item) => item.stale);
  if (!stale.length) return null;
  return (
    <Link to={`/release/${wid}`} data-testid="stale-approval">
      <span className="badge badge-red inline-flex items-center gap-1">
        <AlertTriangle size={11} /> {t4("release.staleBadge")}：{stale.map((item) => item.key).join("、")}
      </span>
    </Link>
  );
}
