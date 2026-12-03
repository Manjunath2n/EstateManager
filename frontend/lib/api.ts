export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export async function j(path: string, init?: RequestInit) {
  const r = await fetch(API + path, init);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r.json();
}
export const post = (p: string) => j(p, { method: "POST" });
export const inr = (n: number) => "₹" + Number(n || 0).toLocaleString("en-IN");
