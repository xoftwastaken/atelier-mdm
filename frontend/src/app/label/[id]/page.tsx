"use client";
import { useEffect, useState } from "react";
import { Printer } from "lucide-react";
import { api, Row } from "@/lib/api";

/**
 * Печатная QR-этикетка экземпляра (Ф-09 из отчёта обследования).
 * QR ведёт в рабочее пространство с включённым поиском по инвентарному
 * номеру; не содержит секретов и не даёт доступ.
 */
export default function LabelPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const [id, setId] = useState<string | null>(null);
  const [org, setOrg] = useState<string | null>(null);
  const [label, setLabel] = useState<Row | null>(null);
  const [qr, setQr] = useState<string>("");
  const [err, setErr] = useState("");
  useEffect(() => {
    params.then((p) => {
      setId(p.id);
      const q = new URLSearchParams(window.location.search);
      setOrg(q.get("org"));
    });
  }, [params]);
  useEffect(() => {
    if (!id || !org) return;
    api(`/api/orgs/${org}/instances/${id}/label/`)
      .then((d: Row) => {
        setLabel(d);
        const target = `${window.location.origin}/workspace?org=${org}&tab=inventory&q=${encodeURIComponent(
          d.inventory_no,
        )}`;
        import("qrcode")
          .then((QR) => QR.toDataURL(target, { margin: 1, width: 320 }))
          .then(setQr)
          .catch(() => {});
      })
      .catch((e) => setErr(e.message));
  }, [id, org]);
  if (err)
    return (
      <main className="label-page">
        <div className="notice error" role="alert">
          {err}{" "}
          <a href="/workspace">Открыть рабочее пространство</a>
        </div>
      </main>
    );
  return (
    <main className="label-page">
      {label ? (
        <>
          <div className="label-card" aria-label="Этикетка экземпляра">
            <p className="label-org">{label.org_name}</p>
            <h1 className="label-inventory">{label.inventory_no}</h1>
            <p className="label-item">
              {label.item_title}
              <code> {label.item_code}</code>
            </p>
            {label.size ? <p className="muted">Размер: {label.size}</p> : null}
            {qr && <img src={qr} alt="QR-код со ссылкой на запись" />}
            <p className="label-hint">
              Сканируйте, чтобы открыть экземпляр в системе
            </p>
          </div>
          <button
            className="button dark label-print no-print"
            onClick={() => window.print()}
          >
            <Printer size={18} /> Печать
          </button>
        </>
      ) : (
        <p role="status">Загрузка этикетки…</p>
      )}
    </main>
  );
}
