"use client";
import { useEffect, useState, useRef } from "react";
import Link from "next/link";
import {
  LayoutDashboard,
  Layers3,
  Library,
  Package,
  Users,
  Settings2,
  ShieldCheck,
  ArrowUpRight,
  Plus,
  Search,
  ChevronRight,
  Check,
  Upload,
  Download,
  LogOut,
  Bell,
  Menu,
  X,
  History,
  ImageIcon,
  Box,
  FileSpreadsheet,
  GitMerge,
  ExternalLink,
  MessageSquare,
  Building2,
  KeyRound,
  Shirt,
  ClipboardList,
  CalendarClock,
} from "lucide-react";
import { api, ApiError, list, Row, labels, date } from "@/lib/api";
import GuidedTour, { TourStep } from "@/components/GuidedTour";
import Workbench from "@/components/Workbench";
import AuditLog from "@/components/AuditLog";
import MessageInbox from "@/components/MessageInbox";
import CollectionStructure from "@/components/CollectionStructure";
import MergeReview, { type MergeGroup } from "@/components/MergeReview";
import CatalogImport from "@/components/CatalogImport";
import { InventoryCard, stockActionLabel, type StockAction } from "@/components/InventoryCard";
import RecordReadiness from "@/components/RecordReadiness";
import { catalogQuery, rebaseEditFields, revisionChanges } from "@/lib/mdm";

const WORKSPACE_STEPS: TourStep[] = [
  {
    title: "Рабочее пространство MDM",
    body: "Здесь ведутся мастер-данные коллекции. Разделы меню появляются по вашим правам — вы видите только то, что вам разрешено.",
  },
  {
    selector: "aside select",
    title: "Текущая организация",
    body: "Если вы состоите в нескольких организациях, переключайтесь здесь. Данные каждой организации изолированы.",
  },
  {
    selector: "aside nav",
    title: "Разделы",
    body: "Каталог — мастер-записи и структура. Склад — экземпляры, заявки и отчёты. Команда и доступ — участники и роли. Данные — справочники и атрибуты. Журналы — аудит и жалобы.",
  },
  {
    title: "Как устроен каталог",
    body: "Запись проходит путь: черновик → проверка → утверждение → публикация. Согласовать запись может любой участник с этим правом в коллекции, включая автора.",
  },
  {
    selector: ".filter-bar",
    title: "Фильтры каталога",
    body: "Статусы, коллекция и допуск ограничивают список. Поиск на странице работает вместе с фильтрами.",
  },
  {
    title: "Склад и заявки",
    body: "Экземпляры — физические изделия: выдача, возврат, резерв, QR-этикетка. Заявки — запросы координаторов на изделие. Отчёты — просрочки, резервы и качество данных.",
  },
  {
    title: "Готово!",
    body: "Тур доступен всегда — кнопка «?» в правом нижнем углу. Начните с раздела «Моя работа»: он подскажет следующий шаг для каждой записи.",
  },
];
const revisionLabels: Record<string, string> = {
  edit: "Данные изменены",
  submit: "Отправлено на проверку",
  approve: "Данные утверждены",
  reject: "Возвращено на доработку",
  archive: "Перенесено в архив",
  unarchive: "Восстановлено из архива",
  merge: "Записи объединены",
};
const permissionNames: Record<string, string> = {
  "catalog.read": "Чтение каталога",
  "catalog.edit": "Редактирование",
  "catalog.approve": "Согласование",
  "catalog.archive": "Архивирование и восстановление",
  "catalog.publish": "Публикация",
  "catalog.export": "Экспорт",
  "catalog.import": "Импорт",
  "catalog.merge": "Слияние дублей",
  "inventory.read": "Чтение экземпляров",
  "inventory.request": "Заявка на изделие",
  "inventory.manage": "Движение экземпляров",
  "assets.read": "Просмотр файлов",
  "assets.edit": "Загрузка файлов",
  "assets.download": "Скачивание файлов",
  "roles.manage": "Управление ролями",
  "members.manage": "Управление участниками",
  "settings.manage": "Настройки",
  "audit.read": "Аудит",
  "comments.moderate": "Модерация жалоб",
  "messages.manage": "Ответы на сообщения модного дома",
};
const CLEARANCE_LABELS: Record<
  number,
  { short: string; full: string; description: string }
> = {
  0: {
    short: "Публичный",
    full: "Публичный (0)",
    description: "Данные, не содержащие конфиденциальной информации",
  },
  1: {
    short: "Внутренний",
    full: "Внутренний (1)",
    description: "Рабочие материалы организации",
  },
  2: {
    short: "Конфиденциальный",
    full: "Конфиденциальный (2)",
    description: "Данные до показа, embargo и закрытые материалы",
  },
};
type Field = {
  choicesPlaceholder?: string;
  key: string;
  label: string;
  type?: string;
  options?: { value: string; label: string }[];
  required?: boolean;
  accept?: string;
  initial?: any;
  value?: any;
  conflict?: { value: any };
  permissionsFor?: (data: Row) => string[];
};
type DialogSpec = {
  title: string;
  description?: string;
  fields: Field[];
  save: (d: Row) => any;
  confirmLabel?: string;
  submitLabel?: string;
  readOnly?: boolean;
};
type Dialog = {
  key?: string;
  title: string;
  description?: string;
  fields: Field[];
  save: (data: Row) => Promise<any>;
  confirmLabel?: string;
  submitLabel?: string;
  successMessage?: string;
  onCancel?: () => void;
  refreshDraft?: (data: Row) => Promise<void>;
  readOnly?: boolean;
};
function FormDialog({
  dialog,
  close,
  onDone,
}: {
  dialog: Dialog;
  close: () => void;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [staleDraft, setStaleDraft] = useState(false);
  const [unresolved, setUnresolved] = useState(() =>
    new Set(dialog.fields.filter(field => field.conflict).map(field => field.key)),
  );
  const [data, setData] = useState<Row>(() =>
    Object.fromEntries(
      dialog.fields.map((f) => [
        f.key,
        f.initial ?? (f.type === "checkbox" ? false : ""),
      ]),
    ),
  );
  const cancel = () => {
    dialog.onCancel?.();
    close();
  };
  const resolve = (key: string) => setUnresolved(keys => {
    const next = new Set(keys);
    next.delete(key);
    return next;
  });
  const readDraft = (form: HTMLFormElement | null) => {
    if (!form) return data;
    const values = new FormData(form);
    return {
      ...data,
      ...Object.fromEntries(dialog.fields.filter(field => field.type === "datetime-local")
        .map(field => [field.key, values.get(field.key) || ""])),
    };
  };
  const updateSelect = (key: string, value: string) => {
    const next = { ...data, [key]: value };
    const permissionField = dialog.fields.find(field => field.permissionsFor);
    if (permissionField?.permissionsFor) {
      const allowed = new Set(permissionField.permissionsFor(next));
      next[permissionField.key] = (next[permissionField.key] || []).filter((code: string) => allowed.has(code));
    }
    setData(next);
  };
  return (
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) cancel();
      }}
    >
      <section
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={dialog.title}
        onKeyDown={event => {
          if (event.key === "Escape" && !busy) {
            event.preventDefault();
            event.stopPropagation();
            cancel();
          }
        }}
      >
        <header>
          <h2>{dialog.title}</h2>
          <button onClick={cancel} aria-label="Закрыть" disabled={busy}>
            <X size={20} />
          </button>
        </header>
        {dialog.description && <p className="muted">{dialog.description}</p>}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (dialog.readOnly || busy || staleDraft || unresolved.size) return;
            const draft = readDraft(e.currentTarget);
            setBusy(true);
            setError("");
            try {
              await dialog.save(draft);
              onDone();
              close();
            } catch (e) {
              if (dialog.refreshDraft && e instanceof ApiError && e.code === "stale_version") {
                setStaleDraft(true);
                setError("Карточку изменили, пока вы работали. Сверьте версии. Ваши правки сохранены в форме.");
              } else {
                setError(e instanceof Error ? e.message : "Не удалось сохранить изменения.");
              }
            } finally {
              setBusy(false);
            }
          }}
        >
          {dialog.fields.map((f) => (
            <div
              className={f.type === "checkbox" ? "check-field" : "field"}
              key={f.key}
            >
              {f.type !== "checkbox" && (
                <label htmlFor={`form-${f.key}`}>
                  {f.label}
                  {f.required ? " *" : ""}
                </label>
              )}
              {f.type === "multiselect" ? (
                <div className="permission-grid">
                  {f.options?.map((o) => (
                    <label key={o.value}>
                      <input
                        type="checkbox"
                        checked={(data[f.key] || []).includes(o.value)}
                        onChange={(e) =>
                          setData({
                            ...data,
                            [f.key]: e.target.checked
                              ? [...(data[f.key] || []), o.value]
                              : (data[f.key] || []).filter(
                                  (x: string) => x !== o.value,
                                ),
                          })
                        }
                      />
                      {o.label}
                    </label>
                  ))}
                </div>
              ) : f.type === "permissions" ? (
                <div className="permission-grid">
                  {Object.entries(permissionNames).filter(([code]) => !f.permissionsFor || f.permissionsFor(data).includes(code)).map(([p, n]) => (
                    <label key={p}>
                      <input
                        type="checkbox"
                        checked={(data[f.key] || []).includes(p)}
                        onChange={(e) =>
                          setData({
                            ...data,
                            [f.key]: e.target.checked
                              ? [...(data[f.key] || []), p]
                              : (data[f.key] || []).filter(
                                  (x: string) => x !== p,
                                ),
                          })
                        }
                      />
                      {n}
                    </label>
                  ))}
                </div>
              ) : f.type === "select" ? (
                <select
                  id={`form-${f.key}`}
                  aria-label={f.label}
                  required={f.required}
                  value={data[f.key]}
                  onChange={(e) => updateSelect(f.key, e.target.value)}
                >
                  <option value="">{f.choicesPlaceholder || "Выберите…"}</option>
                  {f.options?.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ) : f.type === "textarea" || f.type === "json" ? (
                <textarea
                  id={`form-${f.key}`}
                  aria-label={f.label}
                  rows={f.type === "json" ? 7 : 3}
                  required={f.required}
                  value={data[f.key]}
                  onChange={(e) =>
                    setData({ ...data, [f.key]: e.target.value })
                  }
                />
              ) : f.type === "file" ? (
                <input
                  id={`form-${f.key}`}
                  aria-label={f.label}
                  required={f.required}
                  type="file"
                  accept={f.accept ?? (f.key === "csv" ? ".csv" : undefined)}
                  onChange={(e) =>
                    setData({ ...data, [f.key]: e.target.files?.[0] })
                  }
                />
              ) : f.type === "diff" ? (
                <div className="diff-list" role="list">
                  {(f.value || []).length ? (
                    (f.value || []).map((d: Row) => (
                      <div className="diff-row" role="listitem" key={d.label}>
                        <span className="diff-label">{d.label}</span>
                        <span className="diff-value from">{d.from || "—"}</span>
                        <span aria-hidden="true" className="diff-arrow">
                          →
                        </span>
                        <span className="diff-value to">{d.to || "—"}</span>
                      </div>
                    ))
                  ) : (
                    <p className="muted">
                      Существенные изменения по сравнению с утверждённой ревизией
                      не найдены.
                    </p>
                  )}
                </div>
              ) : (
                <input
                  id={`form-${f.key}`}
                  aria-label={f.label}
                  type={f.type || "text"}
                  name={f.type === "datetime-local" ? f.key : undefined}
                  required={f.required}
                  checked={f.type === "checkbox" ? data[f.key] : undefined}
                  defaultValue={f.type === "datetime-local" ? f.initial || "" : undefined}
                  value={f.type === "checkbox" || f.type === "datetime-local" ? undefined : data[f.key]}
                  onChange={f.type === "datetime-local" ? undefined : (e) =>
                    setData({
                      ...data,
                      [f.key]:
                        f.type === "checkbox"
                          ? e.target.checked
                          : f.type === "number" && e.target.value !== ""
                            ? Number(e.target.value)
                            : e.target.value,
                    })
                  }
                />
              )}{" "}
              {f.type === "checkbox" && (
                <label htmlFor={`form-${f.key}`}>{f.label}</label>
              )}
              {f.conflict && unresolved.has(f.key) && (
                <div className="notice">
                  <p>В новой версии: {editFieldValue(f, f.conflict.value)}</p>
                  <div className="row-actions">
                    <button type="button" className="button" onClick={() => resolve(f.key)}>
                      Оставить мой вариант
                    </button>
                    <button type="button" className="button" onClick={event => {
                      const value = f.conflict!.value;
                      const input = event.currentTarget.form?.elements.namedItem(f.key);
                      if (f.type === "datetime-local" && input instanceof HTMLInputElement)
                        input.value = value;
                      setData(values => ({ ...values, [f.key]: value }));
                      resolve(f.key);
                    }}>
                      Взять значение из новой версии
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          {unresolved.size > 0 && (
            <p className="muted" role="status">Выберите значения в отмеченных полях. Осталось: {unresolved.size}.</p>
          )}
          {dialog.readOnly ? <div className="modal-actions">
            <button type="button" className="button dark" onClick={close}>Закрыть</button>
          </div> : <div className="modal-actions">
            <button type="button" className="button" onClick={cancel} disabled={busy}>
              Отмена
            </button>
            {staleDraft && dialog.refreshDraft ? (
              <button type="button" className="button dark" disabled={busy} onClick={async event => {
                const draft = readDraft(event.currentTarget.form);
                setBusy(true);
                try {
                  await dialog.refreshDraft!(draft);
                } catch (e) {
                  setError(e instanceof Error ? e.message : "Не удалось загрузить новую версию.");
                } finally {
                  setBusy(false);
                }
              }}>
                {busy ? "Загружаем новую версию…" : "Сверить с новой версией"}
              </button>
            ) : <button
              disabled={busy || unresolved.size > 0}
              className={`button ${dialog.confirmLabel ? "danger" : "dark"}`}
            >
              {busy
                ? "Сохраняем…"
                : dialog.confirmLabel || dialog.submitLabel || (dialog.fields.length ? "Сохранить" : "Готово")}
            </button>}
          </div>}
        </form>
      </section>
    </div>
  );
}
function editFieldValue(field: Field, value: unknown): string {
  const label = (key: unknown) =>
    field.options?.find(option => option.value === key)?.label ?? recordValue(key);
  return Array.isArray(value) ? value.map(label).join(", ") || "—" : label(value);
}

function recordValue(value: unknown): string {
  if (typeof value === "boolean") return value ? "Да" : "Нет";
  if (Array.isArray(value)) return value.length ? value.map(recordValue).join(", ") : "—";
  if (value && typeof value === "object") return JSON.stringify(value);
  return value == null || value === "" ? "—" : String(value);
}

function toLocalDateTime(value?: string) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

const options = (rows: Row[], key = "title") =>
  rows.map((r) => ({ value: r.id, label: r[key] || r.name || r.code }));
export default function Workspace() {
  const [session, setSession] = useState<Row | null>(null),
    [org, setOrg] = useState(""),
    [tab, setTab] = useState(""),
    [rows, setRows] = useState<Row[]>([]),
    [collections, setCollections] = useState<Row[]>([]),
    [taxons, setTaxons] = useState<Row[]>([]),
    [items, setItems] = useState<Row[]>([]),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [loading, setLoading] = useState(true),
    [q, setQ] = useState(""),
    [dialog, setDialog] = useState<Dialog | null>(null),
    [detail, setDetail] = useState<Row | null>(null),
    [assets, setAssets] = useState<Row[]>([]),
    [detailLoading, setDetailLoading] = useState(false),
    [history, setHistory] = useState<Row[]>([]),
    [mobile, setMobile] = useState(false),
    [metrics, setMetrics] = useState<Row>({}),
    [structure, setStructure] = useState<{
      org: string;
      capsules: Row[];
      looks: Row[];
      lookItems: Row[];
      items: Row[];
    }>({ org: "", capsules: [], looks: [], lookItems: [], items: [] }),
    [reportData, setReportData] = useState<Row | null>(null),
    [detailError, setDetailError] = useState(""),
    [moderationData, setModerationData] = useState<{
      comments: Row[];
      publication_reports: Row[];
    } | null>(null),
    [usageData, setUsageData] = useState<{
      taxons: Row;
      fields: Row;
    } | null>(null);
  const [pageNumber, setPageNumber] = useState(1),
    [total, setTotal] = useState(0);
  const [stateFilter, setStateFilter] = useState<string>("");
  const [collectionFilter, setCollectionFilter] = useState<string>("");
  const [clearanceFilter, setClearanceFilter] = useState<string>("");
  const [inventoryStatusFilter, setInventoryStatusFilter] = useState<string>("");
  const [inventoryDetail, setInventoryDetail] = useState<Row | null>(null);
  const [pendingInvites, setPendingInvites] = useState<Row[]>([]);
  const [workRefresh, setWorkRefresh] = useState(0);
  const [readiness, setReadiness] = useState<Row | null>(null);
  const [readinessError, setReadinessError] = useState("");
  const [readinessLoading, setReadinessLoading] = useState(false);
  const [recordSection, setRecordSection] = useState("data");
  const [importCollections, setImportCollections] = useState<Row[] | null>(null);
  const [mergeReview, setMergeReview] = useState<{ groups: MergeGroup[]; names: Record<string, string>; sourceId?: string } | null>(null);
  const [recordUsage, setRecordUsage] = useState<Row | null>(null);
  const [recordUsageError, setRecordUsageError] = useState("");
  const [usageRetry, setUsageRetry] = useState(0);
  const [recordRefs, setRecordRefs] = useState<{ collection: string; names: Record<string, string>; fields: Record<string, string> } | null>(null);
  const [structureFocus, setStructureFocus] = useState({ org: "", capsule: "", look: "" });
  const detailSeq = useRef(0);
  const loadSeq = useRef(0);
  const organization = session?.organizations?.find((o: Row) => o.id === org);
  const perms: string[] = [
    ...(organization?.permissions || []),
    ...(organization?.scoped_permissions || []),
  ];
  const can = (p: string, collection?: string) =>
    organization?.owner ||
    (collection
      ? (organization?.permissions || []).includes(p) ||
        (organization?.scoped_access || []).some(
          (a: Row) => a.collection === collection && a.permissions.includes(p),
        )
      : perms.includes(p));
  const canCreateCollection = Boolean(organization?.permissions?.includes("catalog.edit"));
  const canImport = (organization?.permissions?.includes("catalog.import") && canCreateCollection) ||
    (organization?.scoped_access || []).some((scope: Row) =>
      can("catalog.import", scope.collection) && can("catalog.edit", scope.collection));
  const canExport = organization?.permissions?.includes("catalog.export");
  const canExportInventory = (organization?.permissions?.includes("inventory.manage") &&
    organization?.permissions?.includes("inventory.read")) ||
    (organization?.scoped_access || []).some((scope: Row) =>
      can("inventory.manage", scope.collection) && can("inventory.read", scope.collection));
  const workQueues = [
    ...(can("catalog.edit") || can("assets.edit") ? ["prepare"] : []),
    ...(can("catalog.approve") ? ["review"] : []),
    ...(can("catalog.publish") ? ["publish"] : []),
  ];
  const access: Record<string, string> = {
    overview: "catalog.read",
    catalog: "catalog.read",
    collections: "catalog.read",
    looks: "catalog.read",
    reports: "inventory.manage",
    requests: "inventory.request",
    inventory: "inventory.read",
    team: "members.manage",
    roles: "roles.manage",
    settings: "settings.manage",
    fields: "settings.manage",
    audit: "audit.read",
    moderation: "comments.moderate",
    messages: "messages.manage",
  };
  const canCreate: Record<string, string> = {
    overview: "catalog.edit",
    catalog: "catalog.edit",
    collections: "catalog.edit",
    inventory: "inventory.manage",
    requests: "inventory.request",
    team: "members.manage",
    roles: "roles.manage",
    settings: "settings.manage",
    fields: "settings.manage",
  };
  const orgOnly = ["team", "audit", "moderation", "settings", "fields", "messages"];
  const canOpen = (section: string) => {
    if (section === "requests") return can("inventory.request") || can("inventory.manage");
    if (section === "overview") return can("catalog.read") && workQueues.length > 0;
    if (orgOnly.includes(section)) return Boolean(organization?.permissions?.includes(access[section]));
    return Boolean(access[section] && can(access[section]));
  };
  useEffect(() => {
    if (!organization) return;
    if (!canOpen(tab)) {
      const sections = ["overview", "requests", "audit", "moderation", "inventory", ...Object.keys(access)];
      setTab(sections.find(canOpen) || "none");
    }
  }, [org, session, tab]);
  useEffect(() => {
    if (!organization || !tab) return;
    const url = new URL(window.location.href);
    if (tab === "messages" && canOpen(tab)) {
      url.search = new URLSearchParams({ org, tab }).toString();
    } else if (tab !== "messages" && url.searchParams.get("tab") === "messages") {
      url.search = new URLSearchParams({ org, tab }).toString();
    } else {
      return;
    }
    if (url.href !== window.location.href) window.history.replaceState(window.history.state, "", url);
  }, [org, session, tab]);
  const base = `/api/orgs/${org}/`;
  async function init() {
    try {
      const s = await api("/api/session/");
      setSession(s);
      setOrg((p) => p || s.organizations?.[0]?.id || "");
      // Глубокие ссылки: ?org=<id>&tab=<tab>&q=<поиск> (QR-этикетки, история браузера).
      const params = new URLSearchParams(window.location.search);
      const wantedOrg = params.get("org");
      const orgIsAvailable = s.organizations?.some((o: Row) => o.id === wantedOrg);
      if (wantedOrg && orgIsAvailable) setOrg(wantedOrg);
      const wantedTab = params.get("tab");
      if (wantedTab && access[wantedTab] &&
          (wantedTab !== "messages" || !wantedOrg || orgIsAvailable)) setTab(wantedTab);
      const capsule = params.get("capsule");
      if (wantedTab === "looks" && capsule) {
        setStructureFocus({
          org: s.organizations?.find((o: Row) => o.id === wantedOrg)?.id || s.organizations?.[0]?.id || "",
          capsule,
          look: params.get("look") || "",
        });
      }
      const wantedQ = params.get("q");
      if (wantedQ) setQ(wantedQ);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    init();
  }, []);
  useEffect(() => {
    if (!detail?.id || recordSection !== "usage") return;
    let current = true;
    setRecordUsage(null);
    setRecordUsageError("");
    api(base + `items/${detail.id}/usage/`).then(
      data => { if (current) setRecordUsage({ ...data, id: detail.id }); },
      error => { if (current) setRecordUsageError(error.message); },
    );
    return () => { current = false; };
  }, [base, detail?.id, recordSection, usageRetry]);
  async function load() {
    if (!session) return;
    const seq = ++loadSeq.current;
    const applyRows = (v: Row[]) => {
      if (seq === loadSeq.current) setRows(v);
    };
    setLoading(true);
    setRows([]);
    setError("");
    try {
      if (tab === "applications") {
        applyRows(await api("/api/applications/"));
        return;
      }
      if (tab === "notifications") {
        applyRows(await api("/api/notifications/"));
        return;
      }
      if (!org || (access[tab] && !canOpen(tab))) {
        applyRows([]);
        return;
      }
      const paths: Record<string, string> = {
        catalog: "items/",
        collections: "collections/",
        inventory: "instances/",
        roles: "roles/",
        settings: "taxons/",
        fields: "fields/",
        moderation: "moderation/",
      };
      if (tab === "overview") {
        applyRows([]); setTotal(0); setWorkRefresh(v=>v+1);
      } else if (tab === "team") {
        const [employees, invitations] = await Promise.all([api(base + "members/"), api(base + "invite/")]);
        if (seq === loadSeq.current) {
          applyRows(list(employees));
          setPendingInvites(list(invitations));
          setTotal(list(employees).length);
        }
      } else if (tab === "reports") {
        const data = await api(base + "reports/");
        if (seq === loadSeq.current) {
          setReportData(data);
          applyRows([]);
        }
      } else if (tab === "requests") {
        const data = await api(base + "requests/");
        if (seq === loadSeq.current) {
          applyRows(list(data));
          setTotal(list(data).length);
        }
      } else if (tab === "moderation") {
        const data = await api(base + "moderation/");
        if (seq === loadSeq.current) {
          setModerationData(data);
          applyRows([]);
        }
      } else if (tab === "looks") {
        const [caps, lks, lis, its, colls] = await Promise.all([
          allRows(base + "capsules/"),
          allRows(base + "looks/"),
          allRows(base + "look-items/"),
          allRows(base + "items/"),
          allRows(base + "collections/"),
        ]);
        if (seq === loadSeq.current) {
          const collNames: Record<string, string> = {};
          for (const c of list(colls)) collNames[c.id] = c.title;
          setStructure({
            org,
            capsules: list(caps).map((cap) => ({
              ...cap,
              collection_title: collNames[cap.collection] || null,
            })),
            looks: list(lks),
            lookItems: list(lis),
            items: its.map(item => ({ ...item, collection_title: collNames[item.collection] })),
          });
          applyRows([]);
          setTotal(list(lks).length);
        }
      } else if (paths[tab]) {
        const [result, colls] = await Promise.all([
          api(base + paths[tab] + "?" + (tab === "catalog"
            ? catalogQuery({page:pageNumber,query:q,state:stateFilter,collection:collectionFilter,clearance:clearanceFilter})
            : tab === "inventory"
              ? new URLSearchParams({ page: String(pageNumber), q, status: inventoryStatusFilter }).toString()
              : `page=${pageNumber}`)),
          tab === "catalog"
            ? api(base + "collections/")
            : Promise.resolve(null),
        ]);
        if (seq !== loadSeq.current) return;
        if (colls) setCollections(list(colls));
        if (tab === "settings" || tab === "fields") {
          api(base + "usage/")
            .then((u) => {
              if (seq === loadSeq.current) setUsageData(u);
            })
            .catch(() => {});
        }
        const rows = list(result);
        if (tab === "roles") {
          const [assignments, collections] = await Promise.all([
            canOpen("team") ? api(base + "assignments-list/") : Promise.resolve(null),
            api(base + "roles/scopes/"),
          ]);
          const counts: Record<string, number> = {};
          for (const a of list(assignments))
            counts[a.role_id] = (counts[a.role_id] || 0) + 1;
          const collNames: Record<string, string> = {};
          for (const c of list(collections)) collNames[c.id] = c.title;
          for (const role of rows) {
            role.member_count = assignments ? counts[role.id] || 0 : null;
            role.collection_title = role.collection
              ? collNames[role.collection] || null
              : null;
          }
        }
        applyRows(rows);
        if (seq === loadSeq.current)
          setTotal(result.count || rows.length);
      }
    } catch (e: any) {
      if (seq === loadSeq.current) {
        setError(e.message);
        setRows([]);
      }
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }
  useEffect(() => {
    load();
  }, [org, tab, session, pageNumber, tab === "catalog" || tab === "inventory" ? q : "", stateFilter, collectionFilter, clearanceFilter, inventoryStatusFilter]);
  async function allRows(path: string): Promise<Row[]> {
    const result: Row[] = [];
    for (let page = 1; page <= 334; page++) {
      const d = await api(
        path + (path.includes("?") ? "&" : "?") + "page=" + page,
      );
      result.push(...list(d));
      if (Array.isArray(d) || result.length >= d.count) return result;
    }
    throw new Error("Список слишком большой. Уточните выборку.");
  }
  async function refs() {
    const [c, t] = await Promise.all([
      allRows(base + "collections/"),
      allRows(base + "taxons/"),
    ]);
    setCollections(list(c));
    setTaxons(list(t));
    return { c: list(c), t: list(t) };
  }
  async function run(fn: () => Promise<any>, msg = "Изменения сохранены") {
    setError("");
    try {
      await fn();
      if (msg) {
        setNotice(msg);
        await load();
      }
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function openItem(i: Row, section?: string) {
    if (section) setRecordSection(section);
    const seq = ++detailSeq.current;
    setDetail(i);
    setDetailLoading(true);
    setError("");
    setDetailError("");
    setAssets([]);
    setHistory([]);
    setReadiness(null);
    setReadinessError("");
    setReadinessLoading(true);
    setRecordRefs(null);
    void Promise.allSettled([
      api(base + `collections/${i.collection}/`),
      allRows(base + "taxons/"),
      allRows(base + "fields/"),
    ]).then(([collection, taxons, fields]) => {
      if (seq !== detailSeq.current) return;
      setRecordRefs({
        collection: collection.status === "fulfilled" ? collection.value.title : "",
        names: Object.fromEntries(taxons.status === "fulfilled" ? taxons.value.map(taxon => [taxon.id, taxon.name]) : []),
        fields: Object.fromEntries(fields.status === "fulfilled" ? fields.value.map(field => [field.key, field.label]) : []),
      });
    });
    api(base + `items/${i.id}/readiness/`).then(value => {
      if (seq === detailSeq.current) setReadiness(value);
    }).catch(e => {
      if (seq === detailSeq.current) setReadinessError(e.message);
    }).finally(() => {
      if (seq === detailSeq.current) setReadinessLoading(false);
    });
    try {
      const [a, h] = await Promise.all([
        can("assets.read", i.collection)
          ? api(base + `items/${i.id}/assets/`)
          : Promise.resolve([]),
        api(base + `items/${i.id}/history/`),
      ]);
      if (seq !== detailSeq.current) return;
      setAssets(a);
      setHistory(h);
    } catch (e: any) {
      setError(e.message);
    } finally {
      if (seq === detailSeq.current) setDetailLoading(false);
    }
  }
  function application() {
    setDialog({
      title: "Новое пространство",
      description:
        "Организация станет доступна после одобрения заявки администратором платформы. Самостоятельный дизайнер тоже может создать организацию.",
      fields: [
        { key: "name", label: "Название организации", required: true },
        {
          key: "description",
          label: "Расскажите о себе и коллекциях",
          type: "textarea",
          required: true,
        },
      ],
      save: (d) => api("/api/applications/", "POST", d),
    });
  }
  async function compareItem() {
    if (!detail) return;
    const approved = history.find(row => row.decision === "approve" && row.number === detail.approved_revision + 1);
    const priorUnavailable = detail.approved_revision > 0 && !approved;
    const names = { ...recordRefs?.names };
    for (const [key, label] of Object.entries(recordRefs?.fields || {})) names["data.custom." + key] = label;
    setDialog({
      title: "Изменения мастер-записи",
      description: priorUnavailable
        ? "Последняя утверждённая версия недоступна в истории. Текущие значения можно посмотреть во вкладке «Данные»."
        : approved ? "Сравнение с последними утверждёнными данными." : "Первая проверка. Утверждённой версии ещё нет.",
      fields: priorUnavailable ? [] : [{
        key: "diff", label: "Изменённые поля", type: "diff",
        value: revisionChanges(approved?.data || {}, detail, names),
      }],
      save: async () => {},
      readOnly: true,
    });
  }
  async function reviewDuplicates(item?: Row) {
    const groups: MergeGroup[] = item
      ? [{
          title: item.title,
          candidates: [item, ...(await allRows(base + `items/?collection=${item.collection}`))
            .filter(row => row.id !== item.id && !row.merged_into && row.state !== "archived")],
        }]
      : await api(base + "items/duplicates/");
    const [taxons, fields] = await Promise.all([
      allRows(base + "taxons/"),
      allRows(base + "fields/"),
    ]);
    const names = Object.fromEntries([
      ...taxons.map(taxon => [taxon.id, taxon.name]),
      ...fields.map(field => [`data.custom.${field.key}`, field.label]),
    ]);
    setMergeReview({ groups, names, sourceId: item?.id });
  }
  async function create() {
    if (tab === "applications") {
      application();
      return;
    }
    if (tab === "catalog" || tab === "overview") {
      const { c, t } = await refs();
      const availableCollections = c.filter(x=>!x.archived && can("catalog.edit",x.id));
      if(!availableCollections.length) {setTab("collections");setNotice("Сначала создайте активную коллекцию или попросите владельца предоставить доступ к ней.");return;}
      setDialog({
        title: "Новая мастер-запись",
        description:
          "Начните с идентификации. Фото и остальные обязательные поля потребуются перед согласованием.",
        fields: [
          {
            key: "collection",
            label: "Коллекция",
            type: "select",
            options: options(availableCollections),
            required: true,
          },
          { key: "code", label: "Мастер-код", required: true },
          { key: "title", label: "Название модели", required: true },
          {
            key: "category",
            label: "Категория",
            type: "select",
            options: options(
              t.filter((x) => x.kind === "category"),
              "name",
            ),
          },
          {
            key: "clearance",
            label: "Кто может видеть внутреннюю карточку",
            type: "select",
            options: Object.entries(CLEARANCE_LABELS).filter(([n])=>Number(n)<=organization.clearance).map(([n,v])=>({value:n,label:v.short})),
            initial: Math.min(1, organization.clearance ?? 0),
          },
        ],
        save: async (d) => { const item=await api(base+"items/","POST",{...d,category:d.category||null,clearance:Number(d.clearance),data:{}}); await openItem(item, "data");return item;},
      });
      return;
    }
    if (tab === "collections") {
      setDialog({
        title: "Новая коллекция",
        fields: [
          { key: "title", label: "Название", required: true },
          { key: "season", label: "Сезон" },
          { key: "description", label: "Описание", type: "textarea" },
        ],
        save: (d) => api(base + "collections/", "POST", d),
      });
      return;
    }
    if (tab === "inventory") {
      const { t } = await refs();
      const it = (await allRows(base + "items/")).filter(
        item => !item.merged_into && item.state !== "archived" && can("inventory.manage", item.collection),
      );
      if (!it.length) {
        setError("Для учёта изделия нужна модель, доступная вам для работы. Добавьте модель в каталоге или обратитесь к администратору.");
        return;
      }
      setDialog({
        title: "Добавить изделие на склад",
        description: "Выберите модель из каталога и укажите номер с бирки изделия.",
        fields: [
          {
            key: "item",
            label: "Модель изделия",
            type: "select",
            options: it.map(item => ({ value: item.id, label: `${item.title} · ${item.code}` })),
            required: true,
          },
          { key: "inventory_no", label: "Инвентарный номер", required: true },
          { key: "size", label: "Размер" },
          {
            key: "location",
            label: "Место хранения",
            type: "select",
            options: options(
              t.filter((x) => x.kind === "location" && x.active),
              "name",
            ),
          },
          {
            key: "condition",
            label: "Состояние",
            type: "select",
            options: options(
              t.filter((x) => x.kind === "condition" && x.active),
              "name",
            ),
          },
        ],
        save: (d) =>
          api(base + "instances/", "POST", {
            ...d,
            location: d.location || null,
            condition: d.condition || null,
          }),
      });
      return;
    }
    if (tab === "team") {
      const roleChoices = await memberRoleOptions();
      setDialog({
        title: "Пригласить сотрудника",
        description:
          "Приглашение придёт по email и действует 3 дня. Можно выбрать начальную роль или назначить её после присоединения.",
        fields: [
          {
            key: "email",
            label: "Email сотрудника",
            type: "email",
            required: true,
          },
          {
            key: "role",
            label: "Начальная роль",
            type: "select",
            choicesPlaceholder: "Назначить позже",
            options: roleChoices,
          },
        ],
        save: (d) => api(base + "invite/", "POST", d),
      });
      return;
    }
    if (tab === "requests") return newRequest();
    if (tab === "roles") {
      const scopes = list(await api(base + "roles/scopes/"));
      setDialog({
        title: "Настраиваемая роль",
        description:
          "Права роли ограничены выбранной коллекцией. Пустая коллекция означает полномочия во всей организации. Делегировать больше собственных прав нельзя.",
        fields: [
          { key: "name", label: "Название роли", required: true },
          {
            key: "collection",
            label: "Область действия",
            type: "select",
            required: !organization.owner,
            choicesPlaceholder: organization.owner ? "Вся организация" : "Выберите коллекцию",
            options: options(scopes),
          },
          {
            key: "permissions",
            label: "Полномочия",
            type: "permissions",
            initial: [],
            permissionsFor: draft => rolePermissionOptions(draft.collection),
          },
        ],
        save: (d) =>
          api(base + "roles/", "POST", {
            ...d,
            collection: d.collection || null,
          }),
      });
      return;
    }
    if (tab === "settings") {
      setDialog({
        title: "Значение справочника",
        fields: [
          {
            key: "kind",
            label: "Справочник",
            type: "select",
            required: true,
            options: [
              { value: "category", label: "Категория" },
              { value: "material", label: "Материал" },
              { value: "location", label: "Место хранения" },
              { value: "condition", label: "Состояние" },
            ],
          },
          { key: "name", label: "Название", required: true },
        ],
        save: (d) => api(base + "taxons/", "POST", d),
      });
      return;
    }
    if (tab === "fields") {
      setDialog({
        title: "Настраиваемый атрибут",
        description:
          "Ключ и тип после создания неизменяемы — это сохраняет совместимость мастер-данных.",
        fields: [
          { key: "key", label: "Системный ключ (латиница)", required: true },
          { key: "label", label: "Название поля", required: true },
          {
            key: "type",
            label: "Тип",
            type: "select",
            required: true,
            options: ["text", "number", "boolean", "date", "enum"].map((x) => ({
              value: x,
              label: x,
            })),
          },
          {
            key: "options",
            label: "Варианты enum (JSON-массив строк)",
            type: "json",
            initial: "[]",
          },
          {
            key: "required",
            label: "Обязательно при согласовании",
            type: "checkbox",
          },
        ],
        save: (d) =>
          api(base + "fields/", "POST", {
            ...d,
            options: JSON.parse(d.options),
          }),
      });
      return;
    }
  }
  function rolePermissionOptions(collection?: string) {
    if (!collection && !organization.owner) return [];
    return Object.keys(permissionNames).filter(code => can(code, collection)
      && (!collection || !session?.org_only_permissions?.includes(code)));
  }

  async function memberRoleOptions(memberId?: string) {
    const suffix = memberId ? `?member=${encodeURIComponent(memberId)}` : "";
    const available = list(await api(base + "assignments/role-options/" + suffix));
    return available.map(role => ({
      value: role.id,
      label: role.collection_title ? `${role.name} · ${role.collection_title}` : role.name,
    }));
  }

  async function assignRole(employee: Row) {
    const roleChoices = await memberRoleOptions(employee.id);
    if (!roleChoices.length) {
      setNotice("Для этого сотрудника нет доступных дополнительных ролей.");
      return;
    }
    setDialog({
      title: "Назначить роль",
      description: "У сотрудника может быть несколько ролей. Права всех назначенных ролей складываются.",
      submitLabel: "Назначить",
      successMessage: "Роль назначена.",
      fields: [{ key: "role", label: "Роль", type: "select", options: roleChoices, required: true }],
      save: data => api(base + "assignments/", "POST", { member: employee.id, role: data.role }),
    });
  }

  async function newRequest(instanceId?: string) {
    const instances = await allRows(base + "requests/options/");
    if (instanceId && !instances.some(item => item.id === instanceId))
      throw new Error("Изделие больше недоступно для заявки.");
    if (!instances.length)
      throw new Error("В доступных коллекциях пока нет изделий для заявки.");
    setInventoryDetail(null);
    setDialog({
      title: "Заявка на изделие",
      description: "Заявку рассматривает хранитель. Если он согласует заявку и даты свободны, изделие будет забронировано.",
      submitLabel: "Отправить заявку",
      successMessage: "Заявка отправлена хранителю.",
      fields: [
        {
          key: "instance",
          label: "Изделие",
          type: "select",
          required: true,
          initial: instanceId || "",
          options: instances.map(i => ({
            value: i.id,
            label: [i.item__title, i.inventory_no, i.size && "размер " + i.size, labels[i.status]].filter(Boolean).join(" · "),
          })),
        },
        { key: "purpose", label: "Цель (показ, съёмка, примерка)", type: "textarea", required: true },
        { key: "starts_at", label: "Начало", type: "datetime-local", required: true },
        { key: "ends_at", label: "Конец", type: "datetime-local", required: true },
      ],
      save: async (d) => {
        if (!d.starts_at || !d.ends_at) throw new Error("Укажите начало и конец периода.");
        await api(base + "requests/", "POST", {
          instance: d.instance,
          purpose: d.purpose,
          starts_at: new Date(d.starts_at).toISOString(),
          ends_at: new Date(d.ends_at).toISOString(),
        });
        setTab("requests");
      },
    });
  }

  async function editItem() {
    if (!detail) return;
    const i = detail;
    const [{ t }, fields] = await Promise.all([refs(), allRows(base + "fields/")]);
    showItemEditor(i, t, fields.filter(f => f.active));
  }

  function showItemEditor(i: Row, t: Row[], defs: Row[], previous?: { original: Row; draft: Row }) {
    const localEmbargo = toLocalDateTime(i.embargo_until);
    const fields: Field[] = [
        { key: "title", label: "Название", required: true, initial: i.title },
        { key: "code", label: "Мастер-код", required: true, initial: i.code },
        {
          key: "category",
          label: "Категория",
          type: "select",
          initial: i.category || "",
          options: options(
            t.filter((x) => x.kind === "category"),
            "name",
          ),
        },
        {
          key: "description",
          label: "Описание",
          type: "textarea",
          initial: i.data.description || "",
        },
        { key: "color", label: "Цвет", initial: i.data.color || "" },
        { key: "year", label: "Год создания", type: "number", initial: i.data.year ?? "" },
        { key: "materials", label: "Материалы", type: "multiselect", initial: i.data.materials || [], options: options(t.filter(x => x.kind === "material" && x.active), "name") },
        ...defs.map((f) => ({
          key: "custom_" + f.key,
          label: f.label + (f.required ? " (обязательно перед проверкой)" : ""),
          type:
            f.type === "boolean"
              ? "checkbox"
              : f.type === "enum"
                ? "select"
                : f.type === "number"
                  ? "number"
                  : f.type === "date"
                    ? "date"
                    : "text",
          initial:
            i.data.custom?.[f.key] ?? (f.type === "boolean" ? false : ""),
          options: (f.options || []).map((v: string) => ({
            value: v,
            label: v,
          })),
        })),
        {
          key: "clearance",
          label: "Кто может видеть внутреннюю карточку",
          type: "select",
          options: Object.entries(CLEARANCE_LABELS).filter(([n]) => Number(n) <= organization.clearance).map(([n,v]) => ({value:n,label:v.short})),
          initial: String(i.clearance),
        },
        {
          key: "embargo_until",
          label: "Закрыто для внешних участников до (местное время)",
          type: "datetime-local",
          initial: localEmbargo,
        },
    ];
    const original = Object.fromEntries(fields.map(field => [field.key, field.initial]));
    const rebased = previous && rebaseEditFields(previous.original, previous.draft, original);
    const hasConflicts = rebased && Object.keys(rebased.conflicts).length > 0;
    const publicationNotice = i.state === "approved"
      ? "После правки модель станет черновиком. Опубликованная карточка обновится после нового согласования и публикации."
      : "";
    const reviewNotice = rebased
      ? hasConflicts
        ? "Ваши правки перенесены. В отмеченных полях вы с коллегой ввели разные значения. Проверьте их перед сохранением."
        : "Ваши правки перенесены в новую версию. Проверьте форму и сохраните изменения."
      : "";
    setDialog({
      key: `item-edit-${i.id}-${i.version}`,
      title: "Изменить данные модели",
      description: [reviewNotice, publicationNotice].filter(Boolean).join(" "),
      fields: rebased ? fields.map(field => ({
        ...field,
        initial: rebased.values[field.key],
        conflict: Object.hasOwn(rebased.conflicts, field.key)
          ? { value: rebased.conflicts[field.key] }
          : undefined,
      })) : fields,
      submitLabel: rebased ? "Сохранить после сверки" : undefined,
      refreshDraft: async (draft) => {
        const current = await api(base + `items/${i.id}/`);
        const status = await api(base + `items/${i.id}/readiness/`);
        void openItem(current);
        if (!status.can_edit) {
          throw new Error("Карточка сейчас недоступна для редактирования. Ваш текст остался в форме, его можно скопировать.");
        }
        showItemEditor(current, t, defs, { original, draft });
      },
      save: async (d) => {
        const data = { ...i.data };
        for (const key of ["description", "color", "year", "materials"]) {
          const empty = key === "materials" ? [] : "";
          if (JSON.stringify(d[key]) !== JSON.stringify(i.data[key] ?? empty)) {
            data[key] = key === "year" && d[key] === "" ? null : d[key];
          }
        }
        for (const field of defs) {
          const value = d["custom_" + field.key];
          const previous = i.data.custom?.[field.key] ?? (field.type === "boolean" ? false : "");
          if (value !== previous) {
            data.custom = { ...data.custom };
            if (value === "") delete data.custom[field.key];
            else data.custom[field.key] = value;
          }
        }
        const changes = {
          title: d.title,
          code: d.code,
          category: d.category || null,
          clearance: Number(d.clearance),
          embargo_until: d.embargo_until === localEmbargo ? i.embargo_until : d.embargo_until ? new Date(d.embargo_until).toISOString() : null,
          data,
        };
        if (!revisionChanges(i, changes).length) return;
        const v = await api(base + `items/${i.id}/`, "PATCH", { version: i.version, ...changes });
        await openItem(v);
        return v;
      },
    });
  }

  function structureName(kind: "capsules" | "looks", record: Row) {
    setDialog({
      title: kind === "capsules" ? "Переименовать капсулу" : "Переименовать образ",
      fields: [{ key: "title", label: "Название", initial: record.title, required: true }],
      save: data => api(base + kind + "/" + record.id + "/", "PATCH", data),
    });
  }

  async function newCapsule() {
    const collections = (await allRows(base + "collections/")).filter(
      collection => !collection.archived && can("catalog.edit", collection.id),
    );
    if (!collections.length) {
      setError("Для капсулы нужна активная коллекция с правом редактирования.");
      return;
    }
    setDialog({
      title: "Новая капсула",
      fields: [
        { key: "collection", label: "Коллекция", type: "select", required: true,
          initial: collections.length === 1 ? collections[0].id : "", options: options(collections) },
        { key: "title", label: "Название капсулы", required: true },
      ],
      save: async data => {
        const capsule = await api(base + "capsules/", "POST", data);
        setStructureFocus({ org, capsule: capsule.id, look: "" });
      },
    });
  }

  function newLook(capsule: Row) {
    setDialog({
      title: "Новый образ",
      description: "Капсула «" + capsule.title + "»",
      fields: [{ key: "title", label: "Название образа", required: true }],
      save: async data => {
        const look = await api(base + "looks/", "POST", { ...data, capsule: capsule.id });
        setStructureFocus({ org, capsule: capsule.id, look: look.id });
      },
    });
  }

  function confirmDelete(what: string, path: string, after?: () => void) {
    setDialog({
      title: "Удаление",
      description: `Вы точно хотите удалить «${what}»? Действие необратимо.`,
      fields: [],
      confirmLabel: "Удалить",
      save: async () => {
        await api(path, "DELETE");
        after?.();
      },
    });
  }
  async function workflow(action: string) {
    if (!detail) return;
    const note = "";
    if (action === "reject") {
      setDialog({
        title: "Вернуть на доработку",
        fields: [
          {
            key: "note",
            label: "Что нужно исправить",
            type: "textarea",
            required: true,
          },
        ],
        save: async (d) => {
          const v = await api(
            base + `items/${detail.id}/workflow/reject/`,
            "POST",
            { version: detail.version, note: d.note },
          );
          await openItem(v);
        },
      });
      return;
    }
    setError("");
    setNotice("");
    try {
      const v = await api(
        base + `items/${detail.id}/workflow/${action}/`,
        "POST",
        { version: detail.version, note },
      );
      setDetailError("");
      await openItem(v);
      await load();
    } catch (e: any) {
      setDetailError(e.message);
    }
  }
  async function reloadItem(item: Row) {
    const selection = detailSeq.current;
    try {
      const latest = await api(base + `items/${item.id}/`);
      if (selection !== detailSeq.current) return;
      setDetailError("");
      await openItem(latest);
    } catch (problem) {
      if (selection === detailSeq.current) setDetailError((problem as Error).message);
    }
  }
  function closeItem() {
    detailSeq.current += 1;
    setDetail(null);
  }
  function uploadAsset(item = detail, photoOnly = false) {
    if (!item) return;
    setDialog({
      title: photoOnly ? "Добавить фотографию" : "Добавить материал",
      submitLabel: photoOnly ? "Загрузить фото" : "Загрузить материал",
      description: photoOnly ? "Выберите JPEG, PNG или WebP до 12 МБ." :
        "Фото: JPEG / PNG / WebP до 12 МБ. 3D: автономный GLB 2.0 до 50 МБ без внешних ресурсов и Draco. Фото обязательно для согласования, 3D — по желанию.",
      fields: photoOnly ? [{ key: "file", label: "Фотография", type: "file", accept: "image/jpeg,image/png,image/webp", required: true }] : [
        {
          key: "kind",
          label: "Тип материала",
          type: "select",
          required: true,
          options: [
            { value: "photo", label: "Фотография" },
            { value: "glb", label: "3D-модель GLB" },
            { value: "document", label: "Документ PDF" },
          ],
        },
        { key: "title", label: "Название" },
        {
          key: "asset_id",
          label: "Новая версия существующего материала (необязательно)",
          type: "select",
          options: assets.map((a) => ({
            value: a.id,
            label: `${a.title} · ${a.kind}`,
          })),
        },
        { key: "file", label: "Файл", type: "file", required: true },
      ],
      save: async (d) => {
        const f = new FormData();
        for (const [k, v] of Object.entries(d)) if (v) f.append(k, v as any);
        if (photoOnly) f.set("kind", "photo");
        await api(base + `items/${item.id}/assets/`, "POST", f);
        await openItem(item);
      },
    });
  }
  function publishItem() {
    if (!detail) return;
    const available = assets.flatMap((a) =>
      a.versions
        .filter((v: Row) => v.state === "ready")
        .slice(0, 1)
        .map((v: Row) => ({ ...v, kind: a.kind, title: a.title })),
    );
    setDialog({
      title: "Публикация в общей витрине",
      description:
        "Выберите файлы, которые будут доступны всем посетителям. Добавьте хотя бы одну фотографию. Для 3D используйте отдельную копию для витрины.",
      submitLabel: "Подтвердить публикацию",
      fields: [
        {
          key: "assets",
          label: "Материалы для публичного просмотра",
          type: "multiselect",
          options: available.map((a) => ({
            value: a.id,
            label: `${a.title} · версия ${a.number || 1} · ${a.kind === "photo" ? "Фото" : a.kind === "glb" ? "3D" : "PDF"}`,
          })),
          initial: [],
        },
        {
          key: "scheduled_at",
          label: "Дата публикации (необязательно, ваше местное время)",
          type: "datetime-local",
        },
        {
          key: "allow_download",
          label: "Разрешить скачивание опубликованных исходных файлов",
          type: "checkbox",
          initial: false,
        },
      ],
      save: async (d) => {
        if (!available.some(file => file.kind === "photo" && d.assets.includes(file.id))) {
          throw new Error("Выберите хотя бы одну фотографию для витрины.");
        }
        await api(base + `items/${detail.id}/publish/`, "POST", {
          version: detail.version,
          assets: d.assets,
          allow_download: d.allow_download,
          scheduled_at: d.scheduled_at
            ? new Date(d.scheduled_at).toISOString()
            : null,
        });
        await openItem(detail);
      },
    });
  }
  async function inventoryAction(i: Row, action: StockAction, history: Row) {
    const f: Field[] = [];
    const localDate = (offset: number) => {
      const date = new Date(Date.now() + offset);
      return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16);
    };
    if (action === "issue") {
      const now = Date.now();
      const reservations = list(history.reservations).filter(
        r => r.status === "active" && Date.parse(r.starts_at) <= now && Date.parse(r.ends_at) > now,
      );
      const activeReservation = reservations[0];
      if (reservations.length) {
        f.push({
          key: "reservation",
          label: "Действующий резерв",
          type: "select",
          required: true,
          initial: activeReservation.id,
          options: reservations.map(r => ({
            value: r.id,
            label: (r.user__display_name || r.user__username) + " · до " + date(r.ends_at),
          })),
        });
      }
      f.push(
        {
          key: "recipient", label: "Получатель", required: true,
          initial: activeReservation?.user__display_name || activeReservation?.user__username,
        },
        { key: "purpose", label: "Цель выдачи", required: true },
        {
          key: "due_at",
          label: "Вернуть до",
          type: "datetime-local",
          required: true,
          initial: localDate(activeReservation ? Date.parse(activeReservation.ends_at) - now : 86400000),
        },
      );
    }
    if (action === "return" || action === "move") {
      const taxons = await allRows(base + "taxons/");
      const locations = taxons.filter(x => x.kind === "location" && x.active);
      if (!locations.length) throw new Error("Попросите администратора добавить место хранения в справочник.");
      f.push({
        key: "location",
        label: "Место хранения",
        type: "select",
        options: options(locations, "name"),
        required: true,
        initial: action === "return" && locations.length === 1 ? locations[0].id : "",
      });
      if (action === "return") {
        f.push(
          {
            key: "condition", label: "Состояние при возврате", type: "select",
            choicesPlaceholder: "Оставить прежнее",
            options: options(taxons.filter(x => x.kind === "condition" && x.active), "name"),
          },
          { key: "needs_service", label: "Отправить на обслуживание", type: "checkbox" },
        );
      }
    }
    if (action === "reserve")
      f.push(
        {
          key: "starts_at",
          label: "Забронировать с",
          type: "datetime-local",
          required: true,
          initial: localDate(60000),
        },
        {
          key: "ends_at",
          label: "Забронировать до",
          type: "datetime-local",
          required: true,
          initial: localDate(86400000),
        },
      );
    const title = stockActionLabel(action, i.status);
    const consequences: Partial<Record<StockAction, string>> = {
      retire: "Изделие останется в учёте со статусом «Списан». Выдача и бронирование станут недоступны.",
      restore: "Изделие снова будет доступно на складе.",
      service: i.status === "service" ? "Изделие снова будет доступно на складе." : "Выдача и бронирование приостановятся до окончания обслуживания.",
    };
    const success: Record<StockAction, string> = {
      issue: "Изделие выдано.", return: "Возврат записан.", reserve: "Бронь сохранена.",
      move: "Место хранения обновлено.", service: "Статус обслуживания обновлён.",
      retire: "Изделие списано.", restore: "Изделие возвращено в учёт.",
    };
    setDialog({
      title,
      description: [`${i.item_title || "Изделие"} · № ${i.inventory_no}`, consequences[action]].filter(Boolean).join(". "),
      submitLabel: title,
      confirmLabel: action === "retire" ? title : undefined,
      successMessage: success[action],
      onCancel: () => setInventoryDetail(i),
      fields: f,
      save: (d) =>
        api(
          base +
            `instances/${i.id}/${action === "reserve" ? "reserve" : `operations/${action}`}/`,
          "POST",
          {
            ...d,
            ...(action === "issue" ? { due_at: new Date(d.due_at).toISOString() } : {}),
            ...(action === "reserve" ? {
              starts_at: new Date(d.starts_at).toISOString(),
              ends_at: new Date(d.ends_at).toISOString(),
            } : {}),
            version: i.version,
          },
        ),
    });
    setInventoryDetail(null);
  }
  async function importItems() {
    const choices = (await allRows(base + "collections/")).filter(collection =>
      !collection.archived && can("catalog.import", collection.id) && can("catalog.edit", collection.id),
    );
    if (!choices.length) throw new Error("Для загрузки нужна активная коллекция с правом импорта и редактирования.");
    setImportCollections(choices);
  }
  const navGroups: { title: string; items: { id: string; label: string; icon: any }[] }[] = [
    {
      title: "Каталог",
      items: [
        { id: "overview", label: "Моя работа", icon: LayoutDashboard },
        { id: "catalog", label: "Мастер-каталог", icon: Library },
        { id: "collections", label: "Коллекции", icon: Layers3 },
        { id: "looks", label: "Капсулы и образы", icon: Shirt },
      ],
    },
    {
      title: "Склад",
      items: [
        { id: "inventory", label: "Изделия на складе", icon: Package },
        { id: "requests", label: "Заявки", icon: CalendarClock },
        { id: "reports", label: "Отчёты", icon: ClipboardList },
      ],
    },
    {
      title: "Переписка",
      items: [{ id: "messages", label: "Сообщения модного дома", icon: MessageSquare }],
    },
    {
      title: "Команда и доступ",
      items: [
        { id: "team", label: "Участники", icon: Users },
        { id: "roles", label: "Роли и доступ", icon: ShieldCheck },
      ],
    },
    {
      title: "Данные",
      items: [
        { id: "settings", label: "Справочники", icon: Settings2 },
        { id: "fields", label: "Атрибуты", icon: Settings2 },
      ],
    },
    {
      title: "Журналы",
      items: [
        { id: "audit", label: "Журнал аудита", icon: History },
        { id: "moderation", label: "Жалобы", icon: MessageSquare },
      ],
    },
  ];
  const nav = navGroups
    .map((g) => ({
      title: g.title,
      items: g.items.filter((n) => canOpen(n.id)),
    }))
    .filter((g) => g.items.length);
  const primaryNav = nav.filter(group => ["Каталог", "Склад", "Переписка"].includes(group.title));
  const adminNav = nav.filter(group => !primaryNav.includes(group));
  const renderNavGroup = (group: (typeof nav)[number]) => (
            <div key={group.title} className="nav-group">
              <span className="nav-group-title">{group.title}</span>
              {group.items.map((n) => (
                <button
                  key={n.id}
                  className={tab === n.id ? "active" : ""}
                  aria-current={tab === n.id ? "page" : undefined}
                  onClick={() => {
                    if (tab === n.id) {
                      setMobile(false);
                      return;
                    }
                    setRows([]);
                    setLoading(true);
                    setPageNumber(1);
                    setTotal(0);
                    setTab(n.id);
                    setQ("");
                    setStateFilter("");
                    setCollectionFilter("");
                    setClearanceFilter("");
                    setInventoryStatusFilter("");
                    setMobile(false);
                  }}
                >
                  <n.icon size={18} />
                  {n.label}
                  {n.id === "catalog" && <span className="nav-dot" />}
                </button>
              ))}
            </div>
  );
  const title =
    navGroups
      .flatMap((g) => g.items)
      .find((n) => n.id === tab)?.label || "Доступ к организации";
  const reviewCount = rows.filter((r) => r.state === "review").length;
  const serverSearch = tab === "catalog" || tab === "inventory";
  const filtered = serverSearch
    ? rows
    : rows.filter(r => JSON.stringify(r).toLowerCase().includes(q.toLowerCase()));
  const hasFiles = detail && can("assets.read", detail.collection);
  const canArchive = detail && !detail.merged_into && can("catalog.archive", detail.collection);
  const canDeleteDraft = detail && !detail.merged_into && ["draft", "archived"].includes(detail.state) &&
    can("catalog.edit", detail.collection);
  const canWithdraw = detail && can("catalog.publish", detail.collection) &&
    ["live", "scheduled"].includes(readiness?.publication?.status);
  const canMergeDetail = detail && !detail.merged_into && detail.state !== "review" &&
    can("catalog.merge", detail.collection);
  const canUpdatePublication = readiness?.can_publish && readiness.next_action !== "publish";
  if (!session)
    return (
      <div className="empty">
        {error || "Подключение к рабочему пространству…"}
      </div>
    );
  if (!session.user)
    return (
      <>
        <div className="login-splash">
          <Link href="/" className="wordmark">
            ATELIER / MDM
          </Link>
          <h1>
            Коллекции начинаются
            <br />с доверенных данных.
          </h1>
          <p>
            Войдите, чтобы управлять мастер-записями, командой и цифровыми
            материалами.
          </p>
          <div className="detail-actions">
            <a href={"/accounts/login/?next=" + encodeURIComponent("/workspace" + window.location.search)} className="button dark">
              Войти в систему <ArrowUpRight size={17} />
            </a>
            <a href="/accounts/signup/" className="button">
              Создать аккаунт
            </a>
          </div>
          <Link href="/">Вернуться в публичную витрину →</Link>
        </div>
      </>
    );
  return (
    <div className="workspace">
      <GuidedTour storageKey="atelier.tour.workspace" steps={WORKSPACE_STEPS} autoStart={false} />
      <aside
        className={mobile ? "sidebar open" : "sidebar"}
        role={mobile ? "dialog" : undefined}
        aria-modal={mobile || undefined}
        aria-label="Навигация панели"
      >
        {mobile && (
          <button
            className="menu-close icon-button"
            aria-label="Закрыть меню"
            onClick={() => setMobile(false)}
          >
            <X />
          </button>
        )}
        <Link href="/" className="community-brand">
          <span className="brand-symbol">a</span>
          <strong>atelier.</strong>
        </Link>
        <div className="org-select">
          <label htmlFor="active-organization" className="sr-only">
            Текущая организация
          </label>
          <select
            id="active-organization"
            value={org}
            onChange={(e) => {
              detailSeq.current += 1;
              loadSeq.current += 1;
              setPageNumber(1);
              setQ("");
              setCollectionFilter("");
              setStateFilter("");
              setClearanceFilter("");
              setInventoryStatusFilter("");
              setOrg(e.target.value);
              setReportData(null);
              setModerationData(null);
              setPendingInvites([]);
              setDetail(null);
              setInventoryDetail(null);
            }}
          >
            {session.organizations?.map((o: Row) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
            {!org && <option>Нет организаций</option>}
          </select>
        </div>
        <nav>
          {primaryNav.map(renderNavGroup)}
          {adminNav.length > 0 && (
            <details className="workspace-admin-nav" open={adminNav.some(group => group.items.some(item => item.id === tab))}>
              <summary><Settings2 size={18} /> Управление <ChevronRight size={16} /></summary>
              {adminNav.map(renderNavGroup)}
            </details>
          )}
        </nav>
        <div className="sidebar-bottom">
          <Link href="/account">
            <KeyRound size={18} /> Настройки аккаунта
          </Link>
          {!!session.user.platform_permissions?.length && (
            <Link href="/platform">
              <ShieldCheck size={18} /> Управление сайтом
            </Link>
          )}
          <Link href="/">
            Смотреть коллекции <ExternalLink size={14} />
          </Link>
          <div className="user-block">
            {session.user.avatar_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={session.user.avatar_url}
                alt=""
                className="avatar avatar-photo"
              />
            ) : (
              <div className="avatar">
                {session.user.name?.[0]?.toUpperCase()}
              </div>
            )}
            <div>
              <strong>{session.user.name}</strong>
              <small>{session.user.email}</small>
            </div>
            <a href="/accounts/logout/" title="Выйти">
              <LogOut size={16} />
            </a>
          </div>
        </div>
      </aside>
      <div className="workspace-body">
        <header className="workspace-header">
          <button
            className="mobile-menu"
            onClick={() => setMobile(!mobile)}
            title="Меню"
            aria-label="Открыть меню организации"
          >
            <Menu size={20} />
          </button>
          <span>
            {organization?.name || "Личное пространство"}{" "}
            <ChevronRight size={14} /> <strong>{title}</strong>
          </span>
          <div>
            <button
              title="Уведомления"
              onClick={() => location.assign("/notifications")}
            >
              <Bell size={18} />
            </button>
          </div>
        </header>
        <main className="workspace-main" id="main-content">
          {!session.mfa_required && (
            <div className="dev-warning">
              Демонстрационный режим: MFA для критичных операций отключена. Не
              используйте этот режим на публичном сервере.
            </div>
          )}
          <div className="workspace-title">
            <div>
              <h1>{!org ? "Доступ к организации" : tab === "overview" ? "Моя работа" : title}</h1>
              <p>
                {
                  (
                    {
                      overview:
                        "От первого описания до утверждённой мастер-записи.",
                      catalog:
                        "Найдите модель по названию или коду. В карточке можно посмотреть данные, файлы и историю изменений.",
                      collections:
                        "Структура коллекций без дублирования мастер-данных.",
                      inventory:
                        can("inventory.manage")
                          ? "Найдите изделие по названию или номеру с бирки. Откройте карточку для выдачи, возврата или брони."
                          : "Найдите изделие по названию или номеру с бирки. Откройте карточку, чтобы проверить статус и занятые даты.",
                      roles:
                        "Настраиваемые полномочия с ограничением по коллекциям.",
                      audit: "Найдите назначение роли, изменение допуска или отзыв доступа.",
                      messages: "Входящие от посетителей. Вы отвечаете от имени выбранного модного дома.",
                      settings:
                        "Единые значения вместо разрозненного свободного текста.",
                      fields:
                        "Расширение модели без изменения схемы базы данных.",
                      moderation:
                        "Проверка комментариев после жалобы посетителя.",
                      team: "Приглашения, допуски и отзыв доступа.",
                      looks:
                        "Группируйте образы по капсулам. Образ — комплект моделей для показа, съёмки или витрины.",
                      reports:
                        "Открытые выдачи, просрочки, резервы и качество данных.",
                      requests:
                        can("inventory.manage")
                          ? "Рассмотрите заявки коллег и подтвердите бронь на свободные даты."
                          : "Запросите изделие для показа, съёмки или примерки и следите за решением хранителя.",
                      applications:
                        "Создание организации — после проверки заявки.",
                      notifications:
                        "Новые публикации в коллекциях, на которые вы подписаны.",
                    } as Row
                  )[org ? tab : ""]
                }
              </p>
            </div>
            {tab === "inventory" && canExportInventory && (
              <button className="button" onClick={() => run(async () => {
                const filters = new URLSearchParams({ q, status: inventoryStatusFilter });
                const file = await api(base + "instances/export/?" + filters);
                const url = URL.createObjectURL(file);
                const link = document.createElement("a");
                link.href = url;
                link.download = "inventory.csv";
                link.click();
                window.setTimeout(() => URL.revokeObjectURL(url), 1000);
              }, "Выгрузка остатков готова.")}>
                <Download size={17} /> Скачать остатки CSV
              </button>
            )}
            {[
              "overview",
              "catalog",
              "collections",
              "inventory",
              "requests",
              "team",
              "roles",
              "settings",
              "fields",
              "applications",
            ].includes(tab) &&
              (tab === "collections" ? canCreateCollection : can(canCreate[tab])) && (
                <button className="button dark" onClick={() => run(create, "")}>
                  <Plus size={17} />
                  {tab === "team"
                    ? "Пригласить"
                    : (
                        {
                          overview: "Добавить модель",
                          catalog: "Добавить модель",
                          collections: "Создать коллекцию",
                          inventory: "Добавить изделие",
                          requests: "Новая заявка",
                          roles: "Создать роль",
                          settings: "Добавить значение",
                          fields: "Добавить поле",
                        } as Row
                      )[tab] || "Создать"}
                </button>
              )}
          </div>
          {tab === "catalog" && (
            <div className="filter-bar" role="group" aria-label="Фильтры каталога">
              {[
                ["", "Все"],
                ["draft", "Черновики"],
                ["review", "На согласовании"],
                ["approved", "Утверждённые"],
                ["archived", "Архив"],
              ].map(([value, label]) => (
                <button
                  key={value}
                  className={`filter-chip ${stateFilter === value ? "active" : ""}`}
                  aria-pressed={stateFilter === value}
                  onClick={() => {setStateFilter(value);setPageNumber(1);}}
                >
                  {label}
                  {value === "review" && reviewCount > 0 && (
                    <span className="filter-count">{reviewCount}</span>
                  )}
                </button>
              ))}
              <select
                className="filter-select"
                aria-label="Фильтр по коллекции"
                value={collectionFilter}
                onChange={(e) => {setCollectionFilter(e.target.value);setPageNumber(1);}}
              >
                <option value="">Все коллекции</option>
                {collections.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
              <select
                className="filter-select"
                aria-label="Фильтр по допуску"
                value={clearanceFilter}
                onChange={(e) => {setClearanceFilter(e.target.value);setPageNumber(1);}}
              >
                <option value="">Любой допуск</option>
                {[0, 1, 2].map((c) => (
                  <option key={c} value={String(c)}>
                    {CLEARANCE_LABELS[c].short}
                  </option>
                ))}
              </select>
            </div>
          )}
          {tab === "inventory" && (
            <div className="filter-bar" role="group" aria-label="Фильтр статусов экземпляров">
              {[
                ["", "Все"],
                ["available", "Доступны"],
                ["issued", "Выданы"],
                ["service", "На обслуживании"],
                ["retired", "Списаны"],
              ].map(([value, label]) => (
                <button
                  key={value}
                  className={`filter-chip ${inventoryStatusFilter === value ? "active" : ""}`}
                  aria-pressed={inventoryStatusFilter === value}
                  onClick={() => { setInventoryStatusFilter(value); setPageNumber(1); }}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          {notice && (
            <div className="notice success" role="status">
              {notice}
              <button onClick={() => setNotice("")} aria-label="Закрыть">
                <X size={15} />
              </button>
            </div>
          )}
          {!org && !["applications", "notifications"].includes(tab) ? (
            <div className="empty">
              <Building2 size={42} />
              <h2>У вас пока нет организации</h2>
              <p>
                Уже работаете в модном доме? Попросите владельца отправить
                приглашение на ваш email. Если хотите открыть свою студию,
                подайте заявку.
              </p>
              <div className="detail-actions">
                <Link className="button dark" href="/creator">Подать заявку на организацию <ArrowUpRight size={16} /></Link>
                <Link className="button" href="/">Вернуться в витрину</Link>
              </div>
            </div>
          ) : tab === "none" ? (
            <div className="empty">
              <h2>Вам пока не назначены рабочие права</h2>
              <p>Попросите владельца организации назначить роль для ваших задач.</p>
            </div>
          ) : (
            <>
              {tab === "overview" && <Workbench key={org} org={org} refresh={workRefresh}
                availableQueues={workQueues} canCreateCollection={canCreateCollection} onOpen={item => {
                        void openItem(item, "workflow");
                        if (item.next_action === "upload") uploadAsset(item, true);
                      }} onNavigate={setTab} />}
              {tab === "looks" && (structure.org !== org ? (
                loading && <p className="muted" role="status">Загружаем структуру коллекций…</p>
              ) : (
                <CollectionStructure
                  key={org + ":" + structureFocus.capsule + ":" + structureFocus.look}
                  initialCapsule={structureFocus.org === org ? structureFocus.capsule : ""}
                  initialLook={structureFocus.org === org ? structureFocus.look : ""}
                  capsules={structure.capsules}
                  looks={structure.looks}
                  links={structure.lookItems}
                  items={structure.items}
                  canEdit={collection => can("catalog.edit", collection)}
                  onNewCapsule={() => void run(newCapsule, "")}
                  onNewLook={newLook}
                  onRename={structureName}
                  onDelete={(kind, record) => confirmDelete(record.title, base + kind + "/" + record.id + "/")}
                  onOpen={item => void openItem(item, "data")}
                  onAdd={async (look, item) => {
                    await api(base + "look-items/", "POST", { look: look.id, item: item.id });
                    await load();
                  }}
                  onRemove={async link => {
                    await api(base + "look-items/" + link.id + "/", "DELETE");
                    await load();
                  }}
                />
              ))}
              {tab === "reports" && reportData && (
                <div className="structure-grid">
                  <div className="data-panel">
                    <div className="section-heading">
                      <h2>Открытые выдачи</h2>
                      <span className="muted">
                        {reportData.open_loans?.length
                          ? `всего ${reportData.open_loans.length}, просрочено ${reportData.open_loans.filter((l: Row) => l.overdue).length}`
                          : "все изделия возвращены"}
                      </span>
                    </div>
                    <p className="muted panel-note">
                      Изделия у получателей и срок возврата. Просроченные
                      подсвечены — с ними нужно связаться до выдачи следующим.
                    </p>
                    {reportData.open_loans?.length ? (
                      <table>
                        <thead>
                          <tr>
                            <th>Экземпляр</th>
                            <th>Модель</th>
                            <th>Получатель</th>
                            <th>Вернуть до</th>
                            <th>Состояние</th>
                          </tr>
                        </thead>
                        <tbody>
                          {reportData.open_loans.map((l: Row) => (
                            <tr key={l.id}>
                              <td>
                                <code>{l.instance__inventory_no}</code>
                              </td>
                              <td>{l.instance__item__title}</td>
                              <td>{l.recipient}</td>
                              <td>{date(l.due_at)}</td>
                              <td>
                                <span
                                  className={`badge ${l.overdue ? "draft" : "approved"}`}
                                >
                                  {l.overdue ? "Просрочена" : "В сроке"}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="muted">
                        Все изделия возвращены. Открытых выдач нет.
                      </p>
                    )}
                  </div>
                  <div className="data-panel">
                    <div className="section-heading">
                      <h2>Активные резервы</h2>
                      <span className="muted">
                        {reportData.reservations?.length
                          ? `${reportData.reservations.length} всего`
                          : "активных резервов нет"}
                      </span>
                    </div>
                    <p className="muted panel-note">
                      Забронированные на период изделия. В эти интервалы
                      выдавать их другим нельзя.
                    </p>
                    {reportData.reservations?.length ? (
                      <table>
                        <thead>
                          <tr>
                            <th>Экземпляр</th>
                            <th>Модель</th>
                            <th>Период</th>
                            <th>Кто зарезервировал</th>
                          </tr>
                        </thead>
                        <tbody>
                          {reportData.reservations.map((r: Row) => (
                            <tr key={r.id}>
                              <td>
                                <code>{r.instance__inventory_no}</code>
                              </td>
                              <td>{r.instance__item__title}</td>
                              <td>
                                {date(r.starts_at)} — {date(r.ends_at)}
                              </td>
                              <td>{r.user__username}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="muted">Активных резервов нет.</p>
                    )}
                  </div>
                  <div className="data-panel">
                    <div className="section-heading">
                      <h2>Сводка</h2>
                      <span className="muted">состояние склада и каталога</span>
                    </div>
                    <p className="muted panel-note">
                      Верхний ряд — физические экземпляры по статусам. Нижний —
                      мастер-записи по этапам согласования и качество данных
                      (записи без фото нельзя согласовать и опубликовать).
                    </p>
                    <div className="metrics">
                      {[
                        [
                          "Доступны",
                          reportData.instance_summary?.available ?? 0,
                        ],
                        ["Выданы", reportData.instance_summary?.issued ?? 0],
                        [
                          "На обслуживании",
                          reportData.instance_summary?.maintenance ?? 0,
                        ],
                        ["Списаны", reportData.instance_summary?.retired ?? 0],
                      ].map(([n, v]) => (
                        <div key={n as string}>
                          <span>{n}</span>
                          <strong>{v}</strong>
                        </div>
                      ))}
                    </div>
                    <div className="metrics">
                      {[
                        ["Черновики", reportData.catalog_summary?.draft ?? 0],
                        [
                          "На согласовании",
                          reportData.catalog_summary?.review ?? 0,
                        ],
                        [
                          "Утверждённые",
                          reportData.catalog_summary?.approved ?? 0,
                        ],
                        ["Без фото", reportData.quality?.items_without_photo ?? 0],
                      ].map(([n, v]) => (
                        <div key={n as string}>
                          <span>{n}</span>
                          <strong>{v}</strong>
                        </div>
                      ))}
                    </div>
                    <p className="muted">
                      Данные сформированы {date(reportData.generated_at)}.
                      Отчёты применяют те же ограничения доступа, что и каталог.
                    </p>
                  </div>
                </div>
              )}
              {tab === "moderation" && moderationData && (
                <div className="structure-grid">
                  <div className="notice">
                    Комментарии к публикациям вашего дома модерируете вы:
                    скрыть нарушающее правило или отклонить жалобу. Решение по
                    жалобе на саму публикацию принимает платформа — такие
                    жалобы ниже только для сведения.
                  </div>
                  <div className="data-panel">
                    <div className="section-heading">
                      <h2>Жалобы на комментарии</h2>
                      <span className="muted">
                        {moderationData.comments?.length
                          ? `${moderationData.comments.length} активных`
                          : "активных жалоб нет"}
                      </span>
                    </div>
                    {moderationData.comments?.length ? (
                      <table>
                        <thead>
                          <tr>
                            <th>Комментарий</th>
                            <th>Причина жалобы</th>
                            <th>Решение</th>
                          </tr>
                        </thead>
                        <tbody>
                          {moderationData.comments.map((r) => (
                            <tr key={r.id}>
                              <td>{r.comment__text}</td>
                              <td>{r.reason || "—"}</td>
                              <td>
                                <div className="row-actions">
                                  {!r.comment__hidden && (
                                    <button
                                      className="button small"
                                      onClick={() =>
                                        run(() =>
                                          api(base + "moderation/", "POST", {
                                            id: r.id,
                                            hide: true,
                                          }),
                                        )
                                      }
                                    >
                                      Скрыть комментарий
                                    </button>
                                  )}
                                  <button
                                    className="button small"
                                    onClick={() =>
                                      run(() =>
                                        api(base + "moderation/", "POST", {
                                          id: r.id,
                                          hide: !!r.comment__hidden,
                                        }),
                                      )
                                    }
                                  >
                                    {r.comment__hidden
                                      ? "Скрыт — оставить скрытым"
                                      : "Отклонить жалобу"}
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="muted">
                        Жалоб на комментарии к вашим публикациям нет.
                      </p>
                    )}
                  </div>
                  <div className="data-panel">
                    <div className="section-heading">
                      <h2>Жалобы на публикации</h2>
                      <span className="muted">
                        решение принимает платформа
                      </span>
                    </div>
                    {moderationData.publication_reports?.length ? (
                      <table>
                        <thead>
                          <tr>
                            <th>Публикация</th>
                            <th>Причина</th>
                          </tr>
                        </thead>
                        <tbody>
                          {moderationData.publication_reports.map((r) => (
                            <tr key={r.id}>
                              <td>{r.publication_title || "Публикация"}</td>
                              <td>{r.reason || "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="muted">
                        Жалоб на ваши публикации нет.
                      </p>
                    )}
                  </div>
                </div>
              )}
              {tab === "team" && pendingInvites.length > 0 && (
                <details className="record-other-actions">
                  <summary>Приглашения ожидают принятия ({pendingInvites.length})</summary>
                  <ul>
                    {pendingInvites.map(invite => (
                      <li key={invite.id} className="row-actions">
                        <span>{invite.email} · {invite.role__name || "Роль назначат позже"}
                          {invite.role__collection__title && ` · ${invite.role__collection__title}`}
                          {invite.expires_at && ` · до ${date(invite.expires_at)}`}
                        </span>
                        <button className="button small" onClick={() => setDialog({
                          title: "Отозвать приглашение",
                          description: invite.email + " больше не сможет присоединиться по этой ссылке.",
                          fields: [],
                          confirmLabel: "Отозвать приглашение",
                          successMessage: "Приглашение отозвано.",
                          save: () => api(base + `invite/${invite.id}/revoke/`, "POST"),
                        })}>Отозвать</button>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              {tab === "audit" && canOpen("audit") && <AuditLog key={org} base={base} permissions={permissionNames} />}
              {tab === "messages" && org && canOpen("messages") &&
                <MessageInbox key={org} scope={{ kind: "house", org }} />}
              {tab !== "overview" && tab !== "looks" && tab !== "reports" && tab !== "moderation" && tab !== "audit" && tab !== "messages" && (
              <div className="data-panel">
                <div className="table-toolbar">
                  <label className="search">
                    <Search size={17} />
                    <input
                      value={q}
                      onChange={e => { setQ(e.target.value); if (serverSearch) setPageNumber(1); }}
                      aria-label={tab === "inventory" ? "Поиск изделий на складе" : tab === "catalog" ? "Поиск по всему каталогу" : "Поиск на текущей странице"}
                      placeholder={tab === "inventory" ? "Название или инвентарный номер" : tab === "catalog" ? "Название модели или код" : "Поиск на текущей странице…"}
                    />
                  </label>
                  <div>
                    {tab === "catalog" && (canImport || canExport || can("catalog.merge")) && (
                      <details className="workspace-tools">
                        <summary>Инструменты каталога</summary>
                        <div className="row-actions">
                        <button
                          className="button"
                          hidden={!canImport}
                          onClick={() => run(importItems, "")}
                        >
                          <Upload size={15} />
                          Загрузить из CSV
                        </button>
                        <a
                          hidden={!canExport}
                          className="button"
                          href={base + "export/"}
                        >
                          <Download size={15} />
                          Скачать CSV
                        </a>
                        <button
                          className="button"
                          hidden={!can("catalog.merge")}
                          onClick={() => void run(() => reviewDuplicates(), "")}
                        >
                          <GitMerge size={15} />
                          Найти возможные дубли
                        </button>
                        </div>
                      </details>
                    )}
                    <span className="muted">{filtered.length} на странице</span>
                  </div>
                </div>
                {loading ? (
                  <div className="empty compact">Загружаем данные…</div>
                ) : !filtered.length ? (
                  <div className="empty">
                    <Library size={34} />
                      <h3>{tab === "inventory" ? "Изделия не найдены" : "Пока нет записей"}</h3>
                    <p>
                      {error
                        ? "Доступ к этому разделу ограничен вашей ролью."
                        : tab === "inventory"
                          ? q || inventoryStatusFilter ? "Проверьте номер или название и попробуйте другой статус." : "Здесь появятся изделия, добавленные на склад."
                          : "Создайте первую запись или измените условия поиска."}
                    </p>
                  </div>
                ) : (
                  <div className="table-scroll">
                    <table className={tab === "inventory" ? "inventory-table" : undefined}>
                      <thead>
                        <tr>
                          {["overview", "catalog"].includes(tab) ? (
                            <>
                              <th>Модель изделия</th>
                              <th>Мастер-код</th>
                              <th>Статус</th>
                              <th>Ревизия</th>
                              <th>Допуск</th>
                              <th scope="col"><span className="sr-only">Карточка модели</span></th>
                            </>
                          ) : tab === "inventory" ? (
                            <>
                              <th>Изделие и номер</th>
                              <th className="stock-secondary">Размер</th>
                              <th>Статус</th>
                              <th className="stock-secondary">Где хранится</th>
                              <th scope="col"><span className="sr-only">Карточка изделия</span></th>
                            </>
                          ) : tab === "team" ? (
                            <>
                              <th>Участник</th>
                              <th>Роли</th>
                              <th>Допуск</th>
                              <th>Доступ</th>
                              <th>Управление</th>
                            </>
                          ) : tab === "moderation" ? (
                            <>
                              <th>Комментарий</th>
                              <th>Причина</th>
                              <th>Решение</th>
                            </>
                          ) : tab === "applications" ? (
                            <>
                              <th>Организация</th>
                              <th>Описание</th>
                              <th>Статус</th>
                              <th>Решение</th>
                            </>
                          ) : (
                            <>
                              <th>Название / событие</th>
                              <th>Сведения</th>
                              <th>Состояние</th>
                              <th />
                            </>
                          )}
                        </tr>
                      </thead>
                      <tbody>
                        {filtered.map((r) => (
                          <tr key={r.id}>
                            {["overview", "catalog"].includes(tab) ? (
                              <>
                                <td>
                                  <strong>{r.title}</strong>
                                </td>
                                <td>
                                  <code>{r.code}</code>
                                </td>
                                <td>
                                  <span className={`badge ${r.state}`}>
                                    {labels[r.state] || r.state}
                                  </span>
                                </td>
                                <td>
                                  <code>v{r.version}</code>
                                </td>
                                <td>
                                  {CLEARANCE_LABELS[r.clearance]?.short || "—"}
                                </td>
                                <td>
                                  <button
                                    className="button workspace-open"
                                    aria-label={`Открыть карточку модели «${r.title}»`}
                                    onClick={() => openItem(r, "data")}
                                  >
                                    Открыть карточку <ChevronRight size={16} aria-hidden="true" />
                                  </button>
                                </td>
                              </>
                            ) : tab === "inventory" ? (
                              <>
                                <td>
                                  <strong>{r.item_title || r.inventory_no}</strong>
                                  <div className="muted">№ {r.inventory_no}</div>
                                </td>
                                <td className="stock-secondary">{r.size || "—"}</td>
                                <td><span className={`badge ${r.status}`}>{labels[r.status]}</span></td>
                                <td className="stock-secondary">{r.status === "issued" ? "У получателя" : r.location_name || "Не указано"}</td>
                                <td>
                                  <button className="button workspace-open" onClick={() => setInventoryDetail(r)}
                                    aria-label={`Открыть карточку изделия № ${r.inventory_no}`}>
                                    Открыть карточку <ChevronRight size={16} aria-hidden="true" />
                                  </button>
                                </td>
                              </>
                            ) : tab === "team" ? (
                              <>
                                <td>
                                  <strong>
                                    {r.user__display_name || r.user__username}
                                  </strong>
                                  <small>{r.user__email}</small>
                                </td>
                                <td>
                                  {r.roles?.length ? (
                                    <div className="chip-row">
                                      {r.roles.map((role: Row) => (
                                        <span
                                          key={role.assignment}
                                          className="badge role-chip"
                                        >
                                          {role.name}{role.collection && ` · ${role.collection}`}
                                          {r.can_manage && (
                                              <button
                                                className="chip-remove"
                                                title={`Снять роль «${role.name}»`}
                                                aria-label={`Снять роль «${role.name}»`}
                                                onClick={() =>
                                                  run(() =>
                                                    api(
                                                      base +
                                                        `assignments/${role.assignment}/revoke/`,
                                                      "POST",
                                                    ),
                                                  )
                                                }
                                              >
                                                ×
                                              </button>
                                            )}
                                        </span>
                                      ))}
                                    </div>
                                  ) : (
                                    <small className="muted">
                                      {r.is_owner
                                        ? "Все полномочия владельца"
                                        : "Роли не назначены"}
                                    </small>
                                  )}
                                </td>
                                <td>
                                  {
                                    CLEARANCE_LABELS[r.clearance]?.short ??
                                      r.clearance
                                  }
                                  {r.external ? " · внешний" : ""}
                                </td>
                                <td>
                                  <span className="badge">
                                    {r.is_owner
                                      ? "Владелец"
                                      : !r.active
                                        ? "Доступ приостановлен"
                                        : r.expires_at && Date.parse(r.expires_at) <= Date.now()
                                          ? "Срок истёк"
                                          : "Активен"}
                                  </span>
                                  {r.expires_at ? (
                                    <small className="muted">
                                      до{" "}
                                      {new Date(r.expires_at).toLocaleDateString(
                                        "ru-RU",
                                      )}
                                    </small>
                                  ) : null}
                                </td>
                                <td>
                                  {r.can_manage && (
                                    <>
                                      <button
                                        className="button small"
                                        onClick={() =>
                                          run(() =>
                                            api(base + "members/", "POST", {
                                              id: r.id,
                                              active: !r.active,
                                            }),
                                          )
                                        }
                                      >
                                        {r.active ? "Приостановить доступ" : "Возобновить доступ"}
                                      </button>
                                      <button className="button small" onClick={() => run(() => assignRole(r), "")}>
                                        Назначить роль
                                      </button>
                                      <button
                                        className="button small"
                                        onClick={() =>
                                          setDialog({
                                            title: "Допуск участника",
                                            description:
                                              "Допуск ограничивает видимость записей по классу конфиденциальности (ABAC). Нельзя повысить допуск выше собственного.",
                                            fields: [
                                              {
                                                key: "clearance",
                                                label: "Допуск",
                                                type: "select",
                                                initial: String(r.clearance),
                                                options: [0, 1, 2].filter(c => c <= organization.clearance).map(
                                                  (c) => ({
                                                    value: String(c),
                                                    label: `${CLEARANCE_LABELS[c].full} — ${CLEARANCE_LABELS[c].description}`,
                                                  }),
                                                ),
                                              },
                                              ...(!organization.external ? [{
                                                key: "external",
                                                label:
                                                  "Внешний участник (не видит материалы до окончания эмбарго)",
                                                type: "checkbox",
                                                initial: r.external,
                                              }] : []),
                                              {
                                                key: "expires_at",
                                                label:
                                                  "Доступ до (пусто — бессрочно)",
                                                type: "datetime-local",
                                                initial: toLocalDateTime(r.expires_at),
                                              },
                                            ],
                                            save: (d) =>
                                              api(base + "members/", "POST", {
                                                id: r.id,
                                                clearance: Number(d.clearance),
                                                external: d.external,
                                                expires_at: d.expires_at === toLocalDateTime(r.expires_at)
                                                  ? r.expires_at
                                                  : d.expires_at
                                                  ? new Date(d.expires_at).toISOString()
                                                  : null,
                                              }),
                                          })
                                        }
                                      >
                                        Допуск
                                      </button>
                                    </>
                                  )}
                                </td>
                              </>
                            ) : tab === "moderation" ? (
                              <>
                                <td>{r.comment__text}</td>
                                <td>{r.reason}</td>
                                <td>
                                  <button
                                    className="button small"
                                    onClick={() =>
                                      run(() =>
                                        api(base + "moderation/", "POST", {
                                          id: r.id,
                                          hide: true,
                                        }),
                                      )
                                    }
                                  >
                                    Скрыть
                                  </button>
                                  <button
                                    className="button small"
                                    onClick={() =>
                                      run(() =>
                                        api(base + "moderation/", "POST", {
                                          id: r.id,
                                          hide: false,
                                        }),
                                      )
                                    }
                                  >
                                    Оставить
                                  </button>
                                </td>
                              </>
                            ) : tab === "applications" ? (
                              <>
                                <td>
                                  <strong>{r.name}</strong>
                                </td>
                                <td>{r.description}</td>
                                <td>
                                  <span className="badge">
                                    {labels[r.status] || r.status}
                                  </span>
                                </td>
                                <td>
                                  {session.user.staff &&
                                    r.status === "pending" && (
                                      <>
                                        <button
                                          className="button small"
                                          onClick={() =>
                                            run(async () => {
                                              await api(
                                                `/api/applications/${r.id}/review/`,
                                                "POST",
                                                { decision: "approve" },
                                              );
                                              await init();
                                            })
                                          }
                                        >
                                          Одобрить
                                        </button>
                                        <button
                                          className="button small"
                                          onClick={() =>
                                            run(() =>
                                              api(
                                                `/api/applications/${r.id}/review/`,
                                                "POST",
                                                {
                                                  decision: "reject",
                                                  note: prompt("Причина") || "",
                                                },
                                              ),
                                            )
                                          }
                                        >
                                          Отклонить
                                        </button>
                                      </>
                                    )}
                                </td>
                              </>
                            ) : (
                              <>
                                <td>
                                  <strong>
                                    {tab === "requests"
                                      ? r.instance__inventory_no
                                      : r.title || r.name || r.label || r.text}
                                  </strong>
                                  {tab === "requests" ? (
                                    <small className="muted">
                                      {r.instance__item__title}
                                    </small>
                                  ) : (
                                    r.key && <code>{r.key}</code>
                                  )}
                                </td>
                                <td>
                                  {tab === "requests" ? (
                                    <div className="role-summary">
                                      <span className="perm-tag">
                                        {r.purpose}
                                      </span>
                                      <small className="muted role-meta">
                                        {date(r.starts_at)} — {date(r.ends_at)} ·
                                        просит{" "}
                                        {r.requester__display_name ||
                                          r.requester__username}
                                      </small>
                                      {r.decision_note && (
                                        <small className="muted role-meta">
                                          Решение: {r.decision_note}
                                          {r.decided_by__username
                                            ? ` (${r.decided_by__username})`
                                            : ""}
                                        </small>
                                      )}
                                    </div>
                                  ) : tab === "roles" ? (
                                    <div className="role-summary">
                                      {(r.permissions || []).length ? (
                                        <div className="perm-tags">
                                          {(r.permissions || [])
                                            .map((p: string) => permissionNames[p])
                                            .filter(Boolean)
                                            .map((p: string) => (
                                              <span
                                                key={p}
                                                className="perm-tag"
                                              >
                                                {p}
                                              </span>
                                            ))}
                                        </div>
                                      ) : (
                                        <small className="muted">
                                          Нет полномочий
                                        </small>
                                      )}
                                      <small className="muted role-meta">
                                        {r.collection
                                          ? r.collection_title ? `Только коллекция «${r.collection_title}»` : "Только выбранная коллекция"
                                          : "Вся организация"}
                                        {r.member_count != null && ` · участников: ${r.member_count}`}
                                      </small>
                                    </div>
                                  ) : tab === "settings" || tab === "fields" ? (
                                    <div className="role-summary">
                                      <small className="muted role-meta">
                                        {tab === "settings"
                                          ? {
                                              category:
                                                "Категория — выбирается в карточке модели",
                                              material:
                                                "Материал — состав изделия",
                                              location:
                                                "Место хранения — для экземпляров",
                                              condition:
                                                "Состояние — для экземпляров",
                                            }[r.kind as string] || r.kind
                                          : {
                                              text: "Текст",
                                              number: "Число",
                                              boolean: "Да/нет",
                                              date: "Дата",
                                              enum: "Список значений",
                                            }[r.type as string] || r.type}
                                      </small>
                                      <small className="muted role-meta">
                                        {(() => {
                                          if (!usageData) return "";
                                          const n =
                                            tab === "settings"
                                              ? usageData.taxons?.[r.id]
                                              : usageData.fields?.[r.key];
                                          return n
                                            ? `Используется в ${n} ${n === 1 ? "записи" : "записях"}`
                                            : "Пока не используется в записях";
                                        })()}
                                      </small>
                                    </div>
                                  ) : (
                                    r.season ||
                                      r.kind ||
                                      r.type ||
                                      date(r.created_at)
                                  )}
                                </td>
                                <td>
                                  {tab === "requests" ? (
                                    <span
                                      className={`badge ${
                                        r.status === "approved"
                                          ? "approved"
                                          : r.status === "pending"
                                            ? ""
                                            : "draft"
                                      }`}
                                    >
                                      {
                                        {
                                          pending: "Ожидает решения",
                                          approved: "Согласована",
                                          rejected: "Отклонена держателем",
                                          cancelled: "Отменена заявителем",
                                        }[
                                          r.status as string
                                        ] || r.status
                                      }
                                    </span>
                                  ) : (
                                    <span className="badge">
                                      {r.archived
                                        ? "В архиве"
                                        : r.active === false
                                          ? "Неактивно"
                                          : tab === "notifications"
                                            ? r.read
                                              ? "Прочитано"
                                              : "Новое"
                                            : r.required
                                              ? "Обязательное"
                                              : "Активно"}
                                    </span>
                                  )}
                                </td>
                                <td>
                                  {tab === "requests" && r.status === "pending" && (
                                    <>
                                      {r.can_decide && (
                                        <>
                                          <button
                                            className="button small"
                                            onClick={() =>
                                              setDialog({
                                                title: `Согласовать заявку (${r.instance__inventory_no})`,
                                                description:
                                                  "Будет создан резерв на интервал заявки. Если интервал занят выдачей или другим резервом, согласование не пройдёт.",
                                                fields: [
                                                  {
                                                    key: "note",
                                                    label:
                                                      "Комментарий (необязательно)",
                                                    type: "textarea",
                                                  },
                                                ],
                                                save: (d) =>
                                                  api(
                                                    base +
                                                      `requests/${r.id}/decide/`,
                                                    "POST",
                                                    {
                                                      decision: "approve",
                                                      note: d.note || "",
                                                    },
                                                  ),
                                              })
                                            }
                                          >
                                            Согласовать
                                          </button>
                                          {!r.can_cancel && <button
                                            className="button small"
                                            onClick={() =>
                                              setDialog({
                                                title: `Отклонить заявку (${r.instance__inventory_no})`,
                                                fields: [
                                                  {
                                                    key: "note",
                                                    label:
                                                      "Причина (видна заявителю)",
                                                    type: "textarea",
                                                  },
                                                ],
                                                save: (d) =>
                                                  api(
                                                    base +
                                                      `requests/${r.id}/decide/`,
                                                    "POST",
                                                    {
                                                      decision: "reject",
                                                      note: d.note || "",
                                                    },
                                                  ),
                                              })
                                            }
                                          >
                                            Отклонить
                                          </button>}
                                        </>
                                      )}
                                      {r.can_cancel && (
                                        <button
                                          className="button small"
                                          onClick={() =>
                                            run(() =>
                                              api(
                                                base +
                                                  `requests/${r.id}/decide/`,
                                                "POST",
                                                {
                                                  decision: "reject",
                                                  note: "Отменена заявителем",
                                                },
                                              ),
                                            )
                                          }
                                        >
                                          Отменить
                                        </button>
                                      )}
                                    </>
                                  )}
                                  {tab === "notifications" && (
                                    <button
                                      className="button small"
                                      onClick={() =>
                                        run(() =>
                                          api("/api/notifications/", "POST", {
                                            id: r.id,
                                          }),
                                        )
                                      }
                                    >
                                      Прочитано
                                    </button>
                                  )}
                                  {tab === "collections" && can("catalog.edit", r.id) && (
                                    <button
                                      className="button small"
                                      onClick={() =>
                                        setDialog({
                                          title: "Коллекция",
                                          fields: [
                                            {
                                              key: "title",
                                              label: "Название",
                                              required: true,
                                              initial: r.title,
                                            },
                                            {
                                              key: "season",
                                              label: "Сезон",
                                              initial: r.season,
                                            },
                                            {
                                              key: "description",
                                              label: "Описание",
                                              type: "textarea",
                                              initial: r.description,
                                            },
                                            {
                                              key: "archived",
                                              label: "Архивировать коллекцию",
                                              type: "checkbox",
                                              initial: r.archived,
                                            },
                                          ],
                                          save: (d) =>
                                            api(
                                              base + `collections/${r.id}/`,
                                              "PATCH",
                                              d,
                                            ),
                                        })
                                      }
                                    >
                                      Изменить
                                    </button>
                                  )}
                                  {tab === "settings" && (
                                    <>
                                      <button
                                        className="button small"
                                        onClick={() =>
                                          run(() =>
                                            api(
                                              base + `taxons/${r.id}/`,
                                              "PATCH",
                                              { active: !r.active },
                                            ),
                                          )
                                        }
                                      >
                                        {r.active ? "Отключить" : "Включить"}
                                      </button>
                                      <button
                                        className="button small danger-text"
                                        onClick={() =>
                                          confirmDelete(
                                            r.name,
                                            base + `taxons/${r.id}/`,
                                          )
                                        }
                                      >
                                        Удалить
                                      </button>
                                    </>
                                  )}
                                  {tab === "fields" && (
                                    <button
                                      className="button small danger-text"
                                      onClick={() =>
                                        confirmDelete(
                                          r.label,
                                          base + `fields/${r.id}/`,
                                        )
                                      }
                                    >
                                      Удалить
                                    </button>
                                  )}
                                  {tab === "collections" && can("catalog.edit", r.id) && (
                                    <button
                                      className="button small danger-text"
                                      onClick={() =>
                                        confirmDelete(
                                          r.title,
                                          base + `collections/${r.id}/`,
                                        )
                                      }
                                    >
                                      Удалить
                                    </button>
                                  )}
                                  {tab === "roles" && (
                                    <button
                                      className="button small"
                                      onClick={() => {
                                        setDialog({
                                          title: "Полномочия роли",
                                          description:
                                            "Область роли закреплена при создании. Чтобы перенести права в другую коллекцию, создайте новую роль.",
                                          fields: [
                                            {
                                              key: "name",
                                              label: "Название",
                                              initial: r.name,
                                              required: true,
                                            },
                                            {
                                              key: "permissions",
                                              label: "Полномочия",
                                              type: "permissions",
                                              initial: r.permissions,
                                              permissionsFor: () => rolePermissionOptions(r.collection),
                                            },
                                          ],
                                          save: (d) =>
                                            api(
                                              base + `roles/${r.id}/`,
                                              "PATCH",
                                              d,
                                            ),
                                        });
                                      }}
                                    >
                                      Изменить
                                    </button>
                                  )}
                                  {tab === "roles" && (
                                    <button
                                      className="button small danger-text"
                                      onClick={() =>
                                        confirmDelete(
                                          r.name,
                                          base + `roles/${r.id}/`,
                                        )
                                      }
                                    >
                                      Удалить
                                    </button>
                                  )}
                                </td>
                              </>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
              )}
              {total > 30 && tab !== "overview" && tab !== "messages" && (
                <div className="pagination">
                  <button
                    className="button small"
                    disabled={pageNumber === 1}
                    onClick={() => setPageNumber(pageNumber - 1)}
                  >
                    Назад
                  </button>
                  <span>
                    Страница {pageNumber} / {Math.ceil(total / 30)}
                  </span>
                  <button
                    className="button small"
                    disabled={pageNumber * 30 >= total}
                    onClick={() => setPageNumber(pageNumber + 1)}
                  >
                    Далее
                  </button>
                </div>
              )}
            </>
          )}
        </main>
      </div>
      {detail && (
        <div
          className="drawer-overlay"
          onMouseDown={(e) => {
            if (e.currentTarget === e.target) closeItem();
          }}
        >
          <aside
            className="drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Мастер-запись"
          >
            <header>
              <span>Мастер-запись · {detail.code}</span>
              <button onClick={closeItem} title="Закрыть">
                <X size={21} />
              </button>
            </header>
            <span className={`badge ${detail.state}`}>
              {labels[detail.state]}
            </span>
            <h2>{detail.title}</h2>
            <p className="muted">
              Версия {detail.version} · утверждённая ревизия{" "}
              {detail.approved_revision || "—"}
            </p>
            {detailError && (
              <div className="notice error" role="alert">
                <span>{detailError}</span>
                <button type="button" className="button small" onClick={() => void reloadItem(detail)}>Обновить карточку</button>
              </div>
            )}
            <div className="record-toolbar">
              <div className="record-sections" role="group" aria-label="Раздел карточки">
                {[["data", "Данные"], ["workflow", "Согласование"], ["files", "Файлы"], ["usage", "Где используется"], ["history", "История"]]
                  .filter(([value]) => value !== "files" || hasFiles || readiness?.can_upload).map(([value, label]) => (
                  <button key={value} type="button" className="filter-chip" aria-pressed={recordSection === value}
                    onClick={() => setRecordSection(value)}>{label}</button>
                ))}
              </div>
              {recordSection !== "workflow" && readiness?.can_edit && <button className="button dark" onClick={() => void run(editItem, "")}>Изменить данные</button>}
            </div>
            <div hidden={recordSection !== "workflow"}>
            <RecordReadiness data={readiness} loading={readinessLoading || detailLoading} error={readinessError} editable={!!readiness?.can_edit} uploadable={!!readiness?.can_upload} onRetry={()=>reloadItem(detail)} onEdit={()=>run(editItem,'')} onUpload={() => uploadAsset(detail, true)} onSubmit={()=>workflow('submit')} onCompare={()=>run(compareItem,'')} onApprove={()=>workflow('approve')} onReject={()=>workflow('reject')} onPublish={publishItem}/>
            {(canUpdatePublication || canArchive || canDeleteDraft || canWithdraw || canMergeDetail) && (
            <details className="record-other-actions"><summary>Другие действия с записью</summary>
            <div className="row-actions">
              {canUpdatePublication && (
                <button className="button" disabled={detailLoading} onClick={publishItem}>
                  Обновить публикацию
                </button>
              )}
              {detail.state !== "archived" && canArchive && (
                  <button
                    className="button"
                    onClick={() => {
                      if (confirm("Архивировать запись и снять публикацию?"))
                        workflow("archive");
                    }}
                  >
                    В архив
                  </button>
                )}
              {detail.state === "archived" && canArchive && (
                  <button
                    className="button"
                    onClick={() => workflow("unarchive")}
                  >
                    Восстановить как черновик
                  </button>
                )}
              {canDeleteDraft && (
                  <button
                    className="button danger-text"
                    onClick={() =>
                      confirmDelete(
                        `${detail.title} (${detail.code})`,
                        base + `items/${detail.id}/`,
                        () => setDetail(null),
                      )
                    }
                  >
                    Удалить
                  </button>
                )}
              {canWithdraw && <button
                className="button"
                onClick={() =>
                  run(async () => { await api(base + `items/${detail.id}/unpublish/`, "POST"); await openItem(detail); })
                }
              >
                Снять публикацию
              </button>}
              {canMergeDetail && (
                <button
                  className="button"
                  onClick={() => void run(() => reviewDuplicates(detail), "")}
                >
                  <GitMerge size={15} />
                  Сравнить и объединить
                </button>
              )}
            </div>
            </details>
            )}
            </div>
            <div hidden={recordSection !== "data"}>
            <div className="drawer-section">
              <h3>Характеристики модели</h3>
              <p>{detail.data.description || "Описание пока не заполнено."}</p>
              <dl>
                <div><dt>Коллекция</dt><dd>{recordRefs?.collection || (recordRefs ? "—" : "Загружаем…")}</dd></div>
                <div><dt>Категория</dt><dd>{detail.category ? recordRefs?.names[detail.category] || (recordRefs ? "Недоступна" : "Загружаем…") : "—"}</dd></div>
                {Object.entries({
                  color: null, year: null, materials: [],
                  ...Object.fromEntries(Object.entries(detail.data).filter(([key]) => !["description", "custom"].includes(key))),
                }).map(([key, value]) => (
                  <div key={key}>
                    <dt>{({ color: "Цвет", year: "Год", silhouette: "Силуэт", materials: "Материалы" } as Row)[key] || key}</dt>
                    <dd>{key === "materials" && Array.isArray(value) && value.length
                      ? recordRefs ? value.map(id => recordRefs.names[id] || "Недоступный материал").join(", ") : "Загружаем…"
                      : recordValue(value)}</dd>
                  </div>
                ))}
                {Object.entries(detail.data.custom || {}).map(([key, value]) => (
                  <div key={key}>
                    <dt>{recordRefs?.fields[key] || key}</dt>
                    <dd>{recordValue(value)}</dd>
                  </div>
                ))}
              </dl>
            </div>
            <div className="drawer-section">
              <h3>Происхождение данных</h3>
              <div className="row-actions">
                <button
                  className="button small"
                  onClick={() =>
                    run(async () => {
                      const sources = await api(
                        base + `items/${detail.id}/sources/`,
                      );
                      setDialog({
                        title: "Источники записи",
                        description: sources.length
                          ? sources
                              .map((x: Row) => `${x.source}: ${x.key}`)
                              .join("; ")
                          : "Внешние источники ещё не зарегистрированы.",
                        fields: can("catalog.edit", detail.collection)
                          ? [
                              {
                                key: "source",
                                label:
                                  "Новый источник (таблица, система или пакет)",
                                required: true,
                              },
                              {
                                key: "key",
                                label: "Внешний ключ",
                                required: true,
                              },
                            ]
                          : [],
                        save: (d) =>
                          can("catalog.edit", detail.collection)
                            ? api(
                                base + `items/${detail.id}/sources/`,
                                "POST",
                                { source: d.source, key: d.key },
                              )
                            : Promise.resolve(),
                      });
                    }, "")
                  }
                >
                  Источники и внешние ключи
                </button>
              </div>
            </div>
            </div>
            <div className="drawer-section" hidden={recordSection !== "files"}>
              <h3>
                Цифровые материалы{" "}
                <span className="count">{assets.length}</span>
              </h3>
              {detailLoading && <p role="status">Загрузка материалов…</p>}
              {!detailLoading && !assets.length && (
                <p className="muted">
                  Добавьте фото, чтобы отправить запись на проверку. GLB —
                  опционально.
                </p>
              )}
              {readiness?.can_upload && <button className="button" onClick={() => uploadAsset()}>Добавить материал</button>}
              {assets.map((a) => (
                <article className="asset-row" key={a.id}>
                  {a.kind === "photo" ? (
                    <ImageIcon size={21} />
                  ) : (
                    <Box size={21} />
                  )}
                  <div>
                    <strong>{a.title}</strong>
                    {a.versions.map((v: Row) => (
                      <a
                        key={v.id}
                        href={v.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        v{v.number} · {(v.size / 1024).toFixed(0)} КБ ·{" "}
                        {v.checksum.slice(0, 12)}… ↗
                      </a>
                    ))}
                  </div>
                </article>
              ))}
            </div>
            <div className="drawer-section" hidden={recordSection !== "usage"}>
              <h3>Где используется модель</h3>
              {recordUsageError ? <div className="notice error" role="alert">
                {recordUsageError}
                <button className="button" onClick={() => setUsageRetry(value => value + 1)}>Повторить</button>
              </div> : recordUsage && recordUsage.id === detail.id ? <>
                <h4>Образы · {recordUsage.look_count}</h4>
                {recordUsage.looks.length ? <ul className="record-usage">
                  {recordUsage.looks.map((look: Row) => <li key={look.id}>
                    <a href={`/workspace?org=${org}&tab=looks&capsule=${look.capsule_id}&look=${look.id}`}>{look.title}</a>
                    <small>{look.capsule__collection__title} · {look.capsule__title}</small>
                  </li>)}
                </ul> : <p>Модель пока не входит в доступные вам образы.</p>}
                {recordUsage.look_count > recordUsage.looks.length && <p>Показаны первые {recordUsage.looks.length} образов.</p>}
                {recordUsage.instances && <>
                  <h4>Изделия на складе · {recordUsage.instance_count}</h4>
                  {recordUsage.instances.length ? <ul className="record-usage">
                    {recordUsage.instances.map((instance: Row) => <li key={instance.inventory_no}>
                      <a href={`/workspace?org=${org}&tab=inventory&q=${encodeURIComponent(instance.inventory_no)}`}>№ {instance.inventory_no}</a>
                      <small>{[labels[instance.status], instance.size, instance.location__name].filter(Boolean).join(" · ")}</small>
                    </li>)}
                  </ul> : <p>На складе пока нет изделий этой модели.</p>}
                  {recordUsage.instance_count > recordUsage.instances.length && <p>Показаны первые {recordUsage.instances.length} изделий.</p>}
                </>}
              </> : <p role="status">Загружаем связи модели…</p>}
            </div>
            <div className="drawer-section" hidden={recordSection !== "history"}>
              <h3>История ревизий</h3>
              {!detailLoading && !history.length && <p className="muted">Изменений пока нет.</p>}
              {history.map((h) => (
                <article className="timeline" key={h.id}>
                  <span className="timeline-dot" />
                  <div>
                    <strong>
                      {revisionLabels[h.decision] || h.decision} · версия {h.number}
                    </strong>
                    <small>{date(h.created_at)}</small>
                    {h.note && <p>{h.note}</p>}
                  </div>
                </article>
              ))}
            </div>
            {error && <div className="notice error">{error}</div>}
          </aside>
        </div>
      )}
      {importCollections && <CatalogImport
        endpoint={base + "import/"}
        collections={importCollections}
        onClose={() => setImportCollections(null)}
        onImported={result => {
          setImportCollections(null);
          setNotice(result.updated === undefined
            ? `Создано черновиков: ${result.valid}.`
            : `Создано: ${result.created}. Обновлено: ${result.updated}. Без изменений: ${result.unchanged}.`);
          void load();
        }}
      />}
      {mergeReview && <MergeReview
        base={base}
        {...mergeReview}
        canMerge={item => item.state !== "review" && can("catalog.merge", item.collection)}
        onClose={() => setMergeReview(null)}
        onMerged={id => {
          setMergeReview(null);
          setDetail(null);
          setNotice("Записи объединены. Основная карточка сохранена как черновик.");
          void load();
          void run(async () => openItem(await api(base + `items/${id}/`), "data"), "");
        }}
      />}
      {inventoryDetail && (
        <InventoryCard
          instance={inventoryDetail}
          base={base}
          org={org}
          editable={can("inventory.manage", inventoryDetail.collection)}
          onRequest={can("inventory.request", inventoryDetail.collection) ? () => newRequest(inventoryDetail.id) : undefined}
          onClose={() => setInventoryDetail(null)}
          onAction={(action, history) => inventoryAction(inventoryDetail, action, history)}
          onDelete={() => {
            confirmDelete(inventoryDetail.inventory_no, base + `instances/${inventoryDetail.id}/`);
            setInventoryDetail(null);
          }}
        />
      )}
      {dialog && (
        <FormDialog
          key={dialog.key || dialog.title}
          dialog={dialog}
          close={() => setDialog(null)}
          onDone={() => {
            load();
            if (dialog.successMessage) setNotice(dialog.successMessage);
            else if (!notice) setNotice("Изменения сохранены");
          }}
        />
      )}
    </div>
  );
}
