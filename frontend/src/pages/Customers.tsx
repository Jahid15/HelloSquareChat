import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, Channel, taka } from "../api";
import { usePoll } from "../usePoll";

interface Row {
  id: number; name: string | null; phone: string | null; channel: Channel; district: string | null;
  tags: string[]; orders: number; spent: number; conversation_id: number | null; created_at: string;
}

interface Report { id: number; phone: string; reason: string | null; created_at: string }
interface Check { phone: string; reported: boolean; reasons: string[] }

/** Numbers reported for refusing parcels or fake orders: the bot asks them to pay in advance. */
function FraudReports() {
  const { data, refresh: reload } = usePoll(() => api<Report[]>("/api/admin/fraud-reports"), 30000);
  const [phone, setPhone] = useState("");
  const [reason, setReason] = useState("");
  const [check, setCheck] = useState<Check | null>(null);
  const [err, setErr] = useState("");

  const run = async (fn: () => Promise<void>) => {
    setErr("");
    try { await fn(); } catch (e) { setErr((e as Error).message); }
  };
  const add = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api("/api/admin/fraud-reports", { method: "POST", body: JSON.stringify({ phone, reason }) });
      setPhone(""); setReason(""); setCheck(null); reload();
    });
  };
  const test = () => run(async () => setCheck(await api<Check>(`/api/admin/fraud-check?phone=${encodeURIComponent(phone)}`)));
  const remove = (id: number) => run(async () => {
    await api(`/api/admin/fraud-reports/${id}`, { method: "DELETE" });
    reload();
  });

  return (
    <details className="card extra" style={{ marginBottom: "1rem" }}>
      <summary><strong>Fraud check</strong> <span className="muted small">
        ({data?.length ?? 0} reported numbers; they must pay in advance. Returned orders count too.)</span></summary>
      <form onSubmit={add} style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
        <input placeholder="01XXXXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} required />
        <input placeholder="Reason (e.g. refused parcel 12 Dec)" value={reason} onChange={(e) => setReason(e.target.value)}
          style={{ flex: 1, minWidth: "12rem" }} />
        <button type="button" className="ghost" onClick={test} disabled={!phone}>Check number</button>
        <button type="submit">Report number</button>
      </form>
      {err && <p className="danger small">{err}</p>}
      {check && <p className={check.reported ? "danger small" : "muted small"}>
        {check.phone}: {check.reported ? `reported. ${check.reasons.join("; ")}` : "no reports, cash on delivery is fine."}</p>}
      {!!data?.length && <table className="table" style={{ marginTop: "0.75rem" }}>
        <thead><tr><th>Phone</th><th>Reason</th><th>Reported</th><th /></tr></thead>
        <tbody>{data.map((r) => (
          <tr key={r.id}>
            <td data-label="Phone">{r.phone}</td>
            <td data-label="Reason">{r.reason ?? "—"}</td>
            <td data-label="Reported">{new Date(r.created_at).toLocaleDateString("en-GB")}</td>
            <td data-label=""><button className="ghost" onClick={() => remove(r.id)}>Remove</button></td>
          </tr>))}</tbody>
      </table>}
    </details>
  );
}

export default function Customers() {
  const { data } = usePoll(() => api<Row[]>("/api/admin/customers"), 10000);
  const [q, setQ] = useState("");
  const rows = (data ?? []).filter((r) =>
    !q || [r.name, r.phone, r.district].some((v) => v?.toLowerCase().includes(q.toLowerCase())));

  return (
    <div className="page">
      <header className="page-head">
        <h1>Customers</h1>
        <input className="search" placeholder="Search name, phone, district" value={q} onChange={(e) => setQ(e.target.value)} />
      </header>
      <FraudReports />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr><th>Customer</th><th>Channel</th><th>Phone</th><th>District</th><th>Orders</th><th>Spent</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td data-label="Customer"><strong>{r.name ?? `Customer #${r.id}`}</strong>
                  <div className="muted small">since {new Date(r.created_at).toLocaleDateString("en-GB")}</div></td>
                <td data-label="Channel"><span className={`chip ${r.channel}`}>{r.channel}</span></td>
                <td data-label="Phone">{r.phone ?? "—"}</td>
                <td data-label="District">{r.district ?? "—"}</td>
                <td data-label="Orders">{r.orders}</td>
                <td data-label="Spent">{taka(r.spent)}</td>
                <td data-label="">{r.conversation_id && <Link className="ghost" to={`/inbox/${r.conversation_id}`}>Open chat</Link>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p className="muted">No customers yet.</p>}
    </div>
  );
}
