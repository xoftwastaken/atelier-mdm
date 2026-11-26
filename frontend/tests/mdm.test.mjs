import test from "node:test";
import assert from "node:assert/strict";
import { catalogQuery, rebaseEditFields, revisionChanges } from "../src/lib/mdm.ts";

test("editor keeps both coworkers' changes to different fields", () => {
  const original = { title: "Жакет", color: "Синий", materials: ["a", "b"], custom_year: 2020 };
  const draft = { ...original, title: "Летний жакет", materials: ["b", "a"] };
  const latest = { ...original, color: "Белый", materials: ["c"], custom_year: 2022 };
  assert.deepEqual(rebaseEditFields(original, draft, latest), {
    values: { ...latest, title: draft.title },
    conflicts: {},
  });
});

test("editor detects different changes to the same field, including removals", () => {
  const original = { title: "Жакет", embargo_until: "2027-01-01T12:00", year: 2020 };
  const draft = { title: "Мой жакет", embargo_until: "2027-02-02T12:00", year: 2025 };
  const latest = { title: "Другой жакет", embargo_until: "", year: 2025 };
  assert.deepEqual(rebaseEditFields(original, draft, latest), {
    values: draft,
    conflicts: { title: latest.title, embargo_until: latest.embargo_until },
  });
});

test("catalog search sends every filter to the server across pages", () => {
  assert.equal(
    catalogQuery({
      page: 2,
      query: "Жакет & шёлк",
      state: "review",
      collection: "c1",
      clearance: "0",
    }),
    "page=2&q=%D0%96%D0%B0%D0%BA%D0%B5%D1%82+%26+%D1%88%D1%91%D0%BB%D0%BA&state=review&collection=c1&clearance=0",
  );
});
test("empty catalog filters do not constrain results", () => {
  assert.equal(
    catalogQuery({
      page: 1,
      query: "  ",
      state: "",
      collection: "",
      clearance: "",
    }),
    "page=1",
  );
});
test("revision comparison includes removed fields, year, materials and nested custom values", () => {
  const changes = revisionChanges(
    {
      title: "Жакет",
      data: {
        year: 2025,
        materials: ["a"],
        custom: { lining: "Шёлк", retired: "x" },
      },
    },
    {
      title: "Жакет",
      data: {
        year: 2026,
        materials: ["b"],
        custom: { lining: "Хлопок", new: false },
      },
    },
    { a: "Шёлк", b: "Хлопок" },
  );
  assert.deepEqual(
    changes.map((x) => x.path),
    [
      "data.custom.lining",
      "data.custom.new",
      "data.custom.retired",
      "data.materials",
      "data.year",
    ],
  );
  assert.deepEqual(
    changes.find((x) => x.path === "data.materials"),
    { path: "data.materials", label: "Материалы", from: "Шёлк", to: "Хлопок" },
  );
  assert.equal(changes.find((x) => x.path === "data.custom.new").to, "Нет");
});
test("unchanged nested objects and internal revision counters produce no differences", () => {
  assert.deepEqual(
    revisionChanges(
      { revision: 2, data: { custom: { x: 0 } } },
      { revision: 4, data: { custom: { x: 0 } } },
    ),
    [],
  );
});
test("access changes remain visible to the reviewer", () => {
  const changes = revisionChanges(
    { clearance: 1, embargo_until: null },
    { clearance: 2, embargo_until: "2027-01-01T00:00:00Z" },
  );
  assert.deepEqual(
    changes.map((x) => x.path),
    ["clearance", "embargo_until"],
  );
});
