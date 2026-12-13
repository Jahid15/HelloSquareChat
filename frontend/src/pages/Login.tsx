import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, auth, post } from "../api";

export default function Login() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const nav = useNavigate();

  // Open demo (server has ADMIN_LOGIN=false): go straight to the dashboard.
  useEffect(() => {
    api<{ login?: boolean }>("/api/health")
      .then(async (h) => {
        if (h.login === false) {
          const { token } = await post<{ token: string }>("/api/login", { password: "" });
          auth.set(token);
          nav("/", { replace: true });
        }
      })
      .catch(() => {});
  }, [nav]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const { token } = await post<{ token: string }>("/api/login", { password });
      auth.set(token);
      nav("/");
    } catch {
      setError("Wrong password");
    }
  }

  return (
    <div className="login-wrap">
      <form className="card login" onSubmit={submit}>
        <span className="logo big">HS</span>
        <h1>HelloSquareChat support desk</h1>
        <p className="muted">Sign in to manage conversations, orders and customers.</p>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="primary" type="submit">Sign in</button>
        <a className="muted small" href="/chat">Open the customer test chat →</a>
      </form>
    </div>
  );
}
