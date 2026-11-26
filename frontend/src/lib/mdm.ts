type RecordData = Record<string, any>;

export function rebaseEditFields(
  original: RecordData,
  draft: RecordData,
  latest: RecordData,
) {
  const values = { ...latest };
  const conflicts: RecordData = {};
  const comparable = (value: unknown) =>
    JSON.stringify(Array.isArray(value) ? [...value].sort() : value);
  for (const key of Object.keys(original)) {
    const saved = comparable(original[key]);
    const mine = comparable(draft[key]);
    const current = comparable(latest[key]);
    if (mine === saved || mine === current) continue;
    values[key] = draft[key];
    if (current !== saved) conflicts[key] = latest[key];
  }
  return { values, conflicts };
}

export function catalogQuery(filters: {
  page: number;
  query: string;
  state: string;
  collection: string;
  clearance: string;
}): string {
  const query = new URLSearchParams({ page: String(filters.page) });
  for (const [key, value] of Object.entries({
    q: filters.query.trim(),
    state: filters.state,
    collection: filters.collection,
    clearance: filters.clearance,
  })) {
    if (value !== "") query.set(key, value);
  }
  return query.toString();
}
export type RevisionChange = {
  path: string;
  label: string;
  from: string;
  to: string;
};
const fieldLabels: Record<string, string> = {
  title: "Название",
  code: "Мастер-код",
  category: "Категория",
  clearance: "Допуск",
  embargo_until: "Эмбарго",
  "data.description": "Описание",
  "data.color": "Цвет",
  "data.year": "Год",
  "data.materials": "Материалы",
  "data.rights": "Права использования",
};
export function revisionChanges(
  before: RecordData,
  after: RecordData,
  names: Record<string, string> = {},
): RevisionChange[] {
  const result: RevisionChange[] = [];
  const display = (value: any): string => {
    if (value === undefined || value === null || value === "") return "—";
    if (typeof value === "boolean") return value ? "Да" : "Нет";
    if (Array.isArray(value)) return value.map(display).join(", ") || "—";
    return names[String(value)] || String(value);
  };
  const visit = (path: string, from: any, to: any) => {
    const object = (v: any) =>
      v !== null && typeof v === "object" && !Array.isArray(v);
    if (object(from) || object(to)) {
      for (const key of [
        ...new Set([...Object.keys(from || {}), ...Object.keys(to || {})]),
      ].sort()) {
        visit(path ? `${path}.${key}` : key, from?.[key], to?.[key]);
      }
    } else if (JSON.stringify(from ?? null) !== JSON.stringify(to ?? null)) {
      result.push({
        path,
        label:
          names[path] ||
          fieldLabels[path] ||
          path.replace(/^data\.custom\./, ""),
        from: display(from),
        to: display(to),
      });
    }
  };
  for (const key of [
    "category",
    "clearance",
    "code",
    "data",
    "embargo_until",
    "title",
  ])
    visit(key, before[key], after[key]);
  return result;
}
