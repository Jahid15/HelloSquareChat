import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ORDER_STATUSES, Order, patch, taka } from "../api";
import { usePoll } from "../usePoll";

export default function Orders() {
  const [status, setStatus] = useState("");
  const { data, refresh } = usePoll(() => api<Order[]>(`/api/admin/orders${status ? `?status=${status}` : ""}`), 6000, [status]);

  async function change(o: Order, s: string) {
    if (s === "cancelled" && !confirm(`Cancel order ${o.code}? Stock will be returned.`)) return;
    await patch(`/api/admin/orders/${o.id}`, { status: s });
    refresh();
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>Orders</h1>
        <div className="filters">
          {["", ...ORDER_STATUSES].map((s) => (
            <button key={s} className={`pill ${status === s ? "active" : ""}`} onClick={() => setStatus(s)}>{s || "All"}</button>
          ))}
        </div>
      </header>
      {!data?.length && <p className="muted">No orders yet. The AI creates them when a customer confirms in chat.</p>}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr><th>Order</th><th>Customer</th><th>Items</th><th>Total</th><th>Payment</th><th>Status</th><th>Placed</th></tr>
          </thead>
          <tbody>
            {data?.map((o) => (
              <tr key={o.id}>
                <td data-label="Order"><strong>{o.code}</strong><div className="muted small">by {o.created_by}</div></td>
                <td data-label="Customer">
                  {o.customer_name}<div className="muted small">{o.phone}</div>
                  <div className="muted small addr">{o.address}</div>
                </td>
                <td data-label="Items">{o.items.map((i, k) => <div key={k}>{i.qty}× {i.name} <span className="muted">({i.variant ?? i.color})</span></div>)}</td>
                <td data-label="Total">
                  <strong>{taka(o.total)}</strong>
                  <div className="muted small">incl. delivery {taka(o.delivery_charge)} · {o.delivery_zone.replace("_", " ")}</div>
                </td>
                <td data-label="Payment">{o.payment_method.toUpperCase()}</td>
                <td data-label="Status">
                  <select className={`st-${o.status}`} value={o.status} onChange={(e) => change(o, e.target.value)}>
                    {ORDER_STATUSES.map((s) => <option key={s}>{s}</option>)}
                  </select>
                </td>
                <td data-label="Placed">{new Date(o.created_at).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Tip: open a customer from <Link to="/customers">Customers</Link> to see their chat.</p>
    </div>
  );
}
