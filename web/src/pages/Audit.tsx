import { ChevronLeft, ChevronRight, Link2, RefreshCw, ScrollText, ShieldCheck, ShieldX } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Card, Chip, Empty, PageHeader, Spinner, useToast } from "../components/ui";
import { api, qs } from "../lib/api";
import { fmtTime } from "../lib/format";

const ACTIONS = [
  "login", "login_failed", "search", "plate_profile", "recognize_image", "upload_video", "review_confirm", "review_correct",
  "erase_event", "watchlist_add", "watchlist_remove", "alert_ack", "camera_upsert", "camera_delete", "stream_start",
  "stream_stop", "user_upsert", "settings_update", "export_csv", "report_repeat_visits", "evaluation_start", "seed_demo",
  "purge_demo", "retention_purge",
];

function tone(action: string): string {
  if (/failed|erase|delete|purge|remove/.test(action)) return "bad";
  if (/export|settings|user_|camera_/.test(action)) return "warn";
  if (/review|ack/.test(action)) return "info";
  if (/login/.test(action)) return "ok";
  return "muted";
}

const PAGE = 50;

export default function Audit() {
  const toast = useToast();
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: any[] } | null>(null);
  const [err, setErr] = useState("");
  const [verify, setVerify] = useState<any | null>(null);
  const [verifying, setVerifying] = useState(false);

  const load = useCallback(() => {
    setErr("");
    api("/audit" + qs({ limit: PAGE, offset, action })).then(setData).catch((e) => setErr(e.message));
  }, [offset, action]);
  useEffect(load, [load]);

  const runVerify = async () => {
    setVerifying(true);
    try { setVerify(await api("/audit/verify")); }
    catch (e: any) { toast({ tone: "bad", title: "Verification failed", body: e.message }); }
    finally { setVerifying(false); }
  };

  const total = data?.total ?? 0;
  const page = Math.floor(offset / PAGE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE));

  return (
    <div>
      <PageHeader icon={ScrollText} title="Audit log"
        subtitle="Logins, searches, exports, reviews, deletions and configuration changes. Each row is chained to the previous one by SHA-256 (REQ-S-05)."
        actions={<button className="btn-primary" onClick={runVerify} disabled={verifying}>{verifying ? <Spinner /> : <Link2 size={16} />}Verify chain</button>} />

      {verify && (
        <div className={`mb-6 flex items-start gap-3 rounded-md border p-4 ${verify.ok ? "border-ok/30 bg-ok/10" : "border-bad/30 bg-bad/10"}`} role="status">
          {verify.ok ? <ShieldCheck className="text-ok shrink-0" /> : <ShieldX className="text-bad shrink-0" />}
          <div className="min-w-0">
            <p className={`font-semibold ${verify.ok ? "text-ok" : "text-bad"}`}>
              {verify.ok ? `Chain intact: ${verify.checked} entries verified` : `Chain broken at entry #${verify.broken_at} (after ${verify.checked} valid entries)`}
            </p>
            {verify.ok ? <p className="text-xs text-muted mt-1 font-mono break-all">head {verify.head}</p>
              : <p className="text-sm text-muted mt-1">A row was modified or deleted outside the application. Preserve the database file and investigate.</p>}
          </div>
        </div>
      )}

      <Card pad={false}>
        <div className="flex flex-wrap items-center gap-3 px-5 py-4 border-b border-line">
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted">Action</span>
            <select className="input !w-auto !py-1.5" value={action} onChange={(e) => { setOffset(0); setAction(e.target.value); }}>
              <option value="">All actions</option>
              {ACTIONS.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </label>
          <span className="text-sm text-muted">{total.toLocaleString()} entries</span>
          <div className="flex-1" />
          <button className="btn-subtle !py-1.5" onClick={load} aria-label="Refresh"><RefreshCw size={15} /></button>
          <div className="flex items-center gap-1">
            <button className="btn-ghost !p-1.5" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} aria-label="Previous page"><ChevronLeft size={16} /></button>
            <span className="text-xs text-muted tabular-nums px-2">{page} / {pages}</span>
            <button className="btn-ghost !p-1.5" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)} aria-label="Next page"><ChevronRight size={16} /></button>
          </div>
        </div>
        {err ? <Empty title="Could not load audit log">{err}</Empty> : !data ? (
          <div className="p-5 space-y-2">{Array.from({ length: 8 }).map((_, i) => <div key={i} className="skeleton h-10" />)}</div>
        ) : data.items.length === 0 ? <Empty title="No entries match this filter">Choose another action, or clear the filter to see every entry.</Empty> : (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
            <table className="table-base">
              <thead><tr><th>#</th><th>Time (IST)</th><th>User</th><th>Action</th><th>Target</th><th>Detail</th><th>Hash</th></tr></thead>
              <tbody>
                {data.items.map((r) => (
                  <tr key={r.id}>
                    <td className="font-mono text-xs text-faint tabular-nums">{r.id}</td>
                    <td className="font-mono text-xs whitespace-nowrap">{fmtTime(r.ts)}</td>
                    <td className="font-medium">{r.username}</td>
                    <td><Chip tone={tone(r.action)}>{r.action}</Chip></td>
                    <td className="font-mono text-xs text-muted max-w-[180px] truncate" title={r.target}>{r.target || "None"}</td>
                    <td className="max-w-[360px]">
                      {r.detail && Object.keys(r.detail).length
                        ? <code className="block font-mono text-[11px] text-muted truncate" title={JSON.stringify(r.detail, null, 2)}>{JSON.stringify(r.detail)}</code>
                        : <span className="text-faint">None</span>}
                    </td>
                    <td className="font-mono text-[11px] text-faint">{r.hash}…</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
