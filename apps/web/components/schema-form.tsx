"use client";

import type { JsonSchema, SchemaProp } from "@/lib/api";

export type Params = Record<string, unknown>;

/** Initial values from the schema defaults. */
export function defaultsFor(schema: JsonSchema): Params {
  const out: Params = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) out[key] = prop.default;
  }
  return out;
}

const input =
  "h-9 rounded-md border border-neutral-300 bg-transparent px-2 text-sm dark:border-neutral-700";

/** Renders a form from a Pydantic-generated JSON Schema (flat primitives and enums). */
export function SchemaForm({
  schema,
  value,
  onChange,
}: {
  schema: JsonSchema;
  value: Params;
  onChange: (next: Params) => void;
}) {
  const props = Object.entries(schema.properties ?? {});
  if (props.length === 0) return null;
  const set = (key: string, v: unknown) => onChange({ ...value, [key]: v });

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {props.map(([key, prop]) => (
        <Field key={key} id={key} prop={prop} value={value[key]} onChange={(v) => set(key, v)} />
      ))}
    </div>
  );
}

function Field({
  id,
  prop,
  value,
  onChange,
}: {
  id: string;
  prop: SchemaProp;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  const label = prop.title ?? id;
  if (prop.type === "boolean") {
    return (
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />
        {label}
      </label>
    );
  }
  return (
    <label className="grid gap-1 text-sm">
      <span className="text-neutral-600 dark:text-neutral-400" title={prop.description}>
        {label}
      </span>
      {prop.enum ? (
        <select
          className={input}
          value={String(value ?? "")}
          // Pydantic Literal[90, 180] gives numeric enums: keep the number type.
          onChange={(e) => onChange(typeof prop.enum![0] === "number" ? Number(e.target.value) : e.target.value)}
        >
          {prop.enum.map((o) => (
            <option key={String(o)} value={String(o)}>
              {String(o)}
            </option>
          ))}
        </select>
      ) : prop.type === "integer" || prop.type === "number" ? (
        <input
          className={input}
          type="number"
          min={prop.minimum}
          max={prop.maximum}
          value={value === undefined ? "" : String(value)}
          onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
        />
      ) : prop.format === "color" ? (
        <input
          className={`${input} w-20 cursor-pointer p-1`}
          type="color"
          value={String(value ?? "#000000")}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input
          className={input}
          type={prop.format === "password" ? "password" : "text"}
          autoComplete={prop.format === "password" ? "new-password" : "off"}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </label>
  );
}
