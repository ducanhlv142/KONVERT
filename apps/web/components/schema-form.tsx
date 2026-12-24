"use client";

import { useId } from "react";

import type { JsonSchema, SchemaProp } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { FORMAT_PARAMS, choice, term } from "@/lib/terms";
import { choicesFor, isShown } from "@/lib/tools";
import { cn } from "@/lib/utils";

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
  "h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm outline-none transition-shadow focus:border-accent focus:shadow-[0_0_0_4px_var(--accent-soft)]";

/** Renders a form from a Pydantic-generated JSON Schema (flat primitives and enums). */
export function SchemaForm({
  schema,
  value,
  onChange,
  extensions = [],
}: {
  schema: JsonSchema;
  value: Params;
  onChange: (next: Params) => void;
  /** Kinds of the chosen files: options and choices they do not have are left out. */
  extensions?: string[];
}) {
  const props = Object.entries(schema.properties ?? {})
    .filter(([, prop]) => isShown(prop, value, extensions))
    .map(([key, prop]) => [key, prop.not_from ? { ...prop, enum: choicesFor(prop, extensions) } : prop] as const);
  if (props.length === 0) return null;
  const set = (key: string, v: unknown) => onChange({ ...value, [key]: v });

  return (
    <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
      {props.map(([key, prop]) => (
        <Field key={key} name={key} prop={prop} value={value[key]} onChange={(v) => set(key, v)} />
      ))}
    </div>
  );
}

type FieldProps = { name: string; prop: SchemaProp; value: unknown; onChange: (v: unknown) => void };

/** Few choices are shown side by side; a slider only where both ends are known and close. */
const isShort = (prop: SchemaProp) => (prop.enum?.length ?? 0) <= 4;
const hasSlider = (p: SchemaProp) =>
  (p.type === "integer" || p.type === "number") && p.minimum !== undefined && p.maximum !== undefined && p.maximum - p.minimum <= 400;

function Field({ name, prop, value, onChange }: FieldProps) {
  const { lang } = useI18n();
  const id = useId();
  const label = term(lang, prop.title ?? name);
  const hint = prop.description ? term(lang, prop.description) : "";
  const about = hint ? `${id}-hint` : undefined;
  const small = hint && (
    <span id={about} className="text-xs text-pretty text-muted">
      {hint}
    </span>
  );

  if (prop.type === "boolean") {
    return (
      <div className="grid content-start gap-1 sm:self-end">
        <label className="flex min-h-10 cursor-pointer items-center gap-3 text-sm">
          <input
            type="checkbox"
            role="switch"
            aria-describedby={about}
            checked={Boolean(value)}
            onChange={(e) => onChange(e.target.checked)}
            className="relative h-6 w-10 shrink-0 cursor-pointer appearance-none rounded-full bg-line transition-colors before:absolute before:top-1 before:left-1 before:size-4 before:rounded-full before:bg-white before:shadow before:transition-transform checked:bg-accent checked:before:translate-x-4"
          />
          {label}
        </label>
        {small}
      </div>
    );
  }

  if (prop.enum && (FORMAT_PARAMS.has(name) || isShort(prop))) {
    return <Choices name={name} prop={prop} value={value} onChange={onChange} label={label} hint={small} about={about} />;
  }

  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {prop.enum ? (
        <select
          id={id}
          aria-describedby={about}
          className={cn(input, "cursor-pointer")}
          value={String(value ?? "")}
          // Pydantic Literal[90, 180] gives numeric enums: keep the number type.
          onChange={(e) => onChange(typeof prop.enum![0] === "number" ? Number(e.target.value) : e.target.value)}
        >
          {prop.enum.map((o) => (
            <option key={String(o)} value={String(o)}>
              {choice(lang, name, o)}
            </option>
          ))}
        </select>
      ) : prop.type === "integer" || prop.type === "number" ? (
        <span className="flex items-center gap-3">
          {hasSlider(prop) && (
            <input
              type="range"
              aria-label={label}
              className="h-10 min-w-0 flex-1 cursor-pointer accent-(--accent)"
              min={prop.minimum}
              max={prop.maximum}
              step={prop.type === "integer" ? 1 : (prop.maximum! - prop.minimum!) / 100}
              value={Number(value ?? prop.minimum)}
              onChange={(e) => onChange(Number(e.target.value))}
            />
          )}
          <input
            id={id}
            aria-describedby={about}
            className={cn(input, "tabular-nums", hasSlider(prop) && "w-20 shrink-0 text-center")}
            type="number"
            min={prop.minimum}
            max={prop.maximum}
            step={prop.type === "integer" ? 1 : "any"}
            value={value === undefined ? "" : String(value)}
            onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
          />
        </span>
      ) : prop.format === "color" ? (
        <span className="flex items-center gap-3">
          <input id={id} aria-describedby={about} className="h-10 w-16 cursor-pointer rounded-lg border border-line bg-surface p-1" type="color" value={String(value ?? "#000000")} onChange={(e) => onChange(e.target.value)} />
          <span className="font-board text-sm text-muted">{String(value ?? "")}</span>
        </span>
      ) : (
        <input
          id={id}
          aria-describedby={about}
          className={input}
          type={prop.format === "password" ? "password" : "text"}
          required={(prop.minLength ?? 0) > 0}
          autoComplete={prop.format === "password" ? "new-password" : "off"}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {small}
    </div>
  );
}

/** Tiles to pick from: file formats, or a handful of modes. */
function Choices({ name, prop, value, onChange, label, hint, about }: FieldProps & { label: string; hint: React.ReactNode; about?: string }) {
  const { lang } = useI18n();
  const id = useId();
  const isFormat = FORMAT_PARAMS.has(name);
  return (
    <fieldset className={cn("grid content-start gap-1.5", isFormat && "sm:col-span-2")} aria-describedby={about}>
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      <div className="flex flex-wrap gap-1.5">
        {prop.enum!.map((o) => (
          <label
            key={String(o)}
            className={cn(
              "relative cursor-pointer rounded-lg border border-line bg-surface px-3 py-2 text-sm transition-[background-color,border-color,color,transform] select-none hover:border-accent active:scale-95",
              "has-checked:border-accent has-checked:bg-accent has-checked:text-white has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-(--accent-ink)",
              isFormat && "min-w-14 text-center font-board text-[13px] font-semibold tracking-wide",
            )}
          >
            <input type="radio" name={id} className="sr-only" value={String(o)} checked={value === o} onChange={() => onChange(o)} />
            {choice(lang, name, o)}
          </label>
        ))}
      </div>
      {hint}
    </fieldset>
  );
}
