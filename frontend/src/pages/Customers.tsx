import { useState } from "react";
import { Link } from "react-router-dom";
import { api, Channel, taka } from "../api";
import { usePoll } from "../usePoll";

interface Row {
  id: number; name: string | null; phone: string | null; channel: Channel; district: string | null;
  tags: string[]; orders: number; spent: number; conversation_id: number | null; created_at: string;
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
