export type Row = Record<string, any>;
export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) {
    super(message);
  }
}

function errorMessage(value: any): string {
  if (value && typeof value === "object" && typeof value.message === "string") return value.message;
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(errorMessage).join(" ");
  if (value && typeof value === "object")
    return Object.entries(value)
      .map(
        ([key, val]) =>
          (key === "detail" || key === "non_field_errors" ? "" : key + ": ") +
          errorMessage(val),
      )
      .join(" ");
  return "Не удалось выполнить запрос.";
}
export async function api(
  path: string,
  method = "GET",
  body?: any,
): Promise<any> {
  const headers: Record<string, string> = {};
  if (method !== "GET") {
    const s = await fetch("/api/session/", {
      credentials: "same-origin",
      cache: "no-store",
    }).then((r) => r.json());
    headers["X-CSRFToken"] = s.csrf;
    if (!(body instanceof FormData))
      headers["Content-Type"] = "application/json";
    if (path.includes("/operations/"))
      headers["Idempotency-Key"] = crypto.randomUUID();
  }
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    body:
      body instanceof FormData
        ? body
        : body === undefined
          ? undefined
          : JSON.stringify(body),
  });
  if (res.status === 204) return null;
  if (res.ok && res.headers.get("content-type")?.startsWith("text/csv")) return res.blob();
  const data = await res
    .json()
    .catch(() => ({ detail: "Сервер временно недоступен." }));
  if (!res.ok) {
    throw new ApiError(
      typeof data?.detail === "string" ? data.detail : errorMessage(data),
      res.status,
      typeof data?.code === "string" ? data.code : undefined,
    );
  }
  return data;
}
export const list = (v: any): Row[] =>
  Array.isArray(v) ? v : v?.results || [];
export const labels: Record<string, string> = {
  draft: "Черновик",
  review: "На проверке",
  approved: "Утверждена",
  archived: "В архиве",
  available: "Доступен",
  issued: "Выдан",
  service: "На обслуживании",
  retired: "Списан",
  pending: "На рассмотрении",
  rejected: "Отклонена",
  active: "Активно",
  ready: "Готов",
};
export const date = (v: string) =>
  v
    ? new Date(v).toLocaleString("ru-RU", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "—";
