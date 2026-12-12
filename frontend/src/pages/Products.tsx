import { useState } from "react";
import { api, media, patch, taka } from "../api";
import { usePoll } from "../usePoll";

interface Product {
  id: number; sku: string; name: string; name_bn: string; price: number; regular_price: number | null;
  stock: number; colors: string[]; image: string | null; category: string; warranty: string;
}

export default function Products() {
  const { data, refresh } = usePoll(() => api<Product[]>("/api/admin/products"), 15000);
  return (
    <div className="page">
      <header className="page-head">
        <h1>Products</h1>
        <p className="muted small">Price and stock changes apply to the AI immediately. Descriptions live in data/shop/products.json.</p>
      </header>
      <div className="product-grid">
        {data?.map((p) => <ProductCard key={p.id} p={p} onSaved={refresh} />)}
      </div>
    </div>
  );
}

function ProductCard({ p, onSaved }: { p: Product; onSaved: () => void }) {
  const [price, setPrice] = useState(p.price);
  const [stock, setStock] = useState(p.stock);
  const dirty = price !== p.price || stock !== p.stock;
  return (
    <article className="card product">
      <div className="product-img">{p.image ? <img src={media(p.image)} alt={p.name} /> : <span className="muted">no image</span>}</div>
      <div className="product-body">
        <span className="muted small">{p.sku} · {p.category}</span>
        <h3>{p.name}</h3>
        <span className="muted small bn">{p.name_bn}</span>
        <div className="price-row"><strong>{taka(p.price)}</strong>{p.regular_price && <s className="muted">{taka(p.regular_price)}</s>}</div>
        <div className="small muted">{p.colors.join(" · ")} · {p.warranty}</div>
        <div className="edit-row">
          <label>Price<input type="number" value={price} onChange={(e) => setPrice(Number(e.target.value))} /></label>
          <label>Stock<input type="number" value={stock} onChange={(e) => setStock(Number(e.target.value))} /></label>
        </div>
        {stock <= 5 && <span className="chip warn">Low stock</span>}
        <button className="primary small" disabled={!dirty}
          onClick={async () => { await patch(`/api/admin/products/${p.id}`, { price, stock }); onSaved(); }}>Save</button>
      </div>
    </article>
  );
}
