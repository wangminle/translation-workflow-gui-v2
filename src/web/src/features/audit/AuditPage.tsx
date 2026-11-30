import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import { Badge, EmptyState, Spinner } from "../../components/ui";
import { useT } from "../../i18n";

export function AuditPage() {
  const t = useT();
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const query = useQuery({
    queryKey: ["audit", action, actor],
    queryFn: () => api.audit({ action, actor, limit: "300" }),
  });
  return (
    <div className="mx-auto w-full max-w-[1100px] overflow-auto p-5 scroll-thin">
      <h1 className="serif text-[18px] font-semibold">{t("audit.title")}</h1>
      <div className="mt-2 flex gap-2">
        <input className="input w-[220px]" placeholder={t("audit.action")} value={action}
          onChange={(event) => setAction(event.target.value)} />
        <input className="input w-[180px]" placeholder={t("audit.actor")} value={actor}
          onChange={(event) => setActor(event.target.value)} />
      </div>
      {query.isLoading ? <div className="mt-3"><Spinner label={t("common.loading")} /></div> : null}
      <div className="card mt-3">
        {query.data?.length ? (
          <table className="w-full border-collapse text-[11px]">
            <thead>
              <tr className="bg-[#f4ebd8] text-left">
                <th className="border border-[#d9cdb6] p-1.5">{t("audit.time")}</th>
                <th className="border border-[#d9cdb6] p-1.5">{t("audit.actor")}</th>
                <th className="border border-[#d9cdb6] p-1.5">{t("audit.action")}</th>
                <th className="border border-[#d9cdb6] p-1.5">{t("audit.target")}</th>
                <th className="border border-[#d9cdb6] p-1.5">detail</th>
              </tr>
            </thead>
            <tbody>
              {query.data.map((row) => (
                <tr key={row.id}>
                  <td className="border border-[#e4dac6] p-1.5 whitespace-nowrap">{row.ts}</td>
                  <td className="border border-[#e4dac6] p-1.5">{row.actor}</td>
                  <td className="border border-[#e4dac6] p-1.5"><Badge tone="plain">{row.action}</Badge></td>
                  <td className="border border-[#e4dac6] p-1.5 font-mono text-[10px]">
                    {[row.workspace_id, row.unit_id, row.block_id].filter(Boolean).join(" / ")}
                  </td>
                  <td className="border border-[#e4dac6] p-1.5">
                    <code className="text-[10px]">{JSON.stringify(row.detail)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <EmptyState text={t("audit.empty")} />}
      </div>
    </div>
  );
}
