export type FileInfo = {
  file_id: string;
  name: string;
  size: number;
  extension: string;
  mime: string;
  pages?: number | null;
  encrypted?: boolean;
  confidence: "high" | "medium" | "low";
  extension_mismatch: boolean;
};

export type JsonSchema = {
  properties?: Record<string, SchemaProp>;
  required?: string[];
};

export type SchemaProp = {
  type?: "integer" | "number" | "string" | "boolean";
  title?: string;
  description?: string;
  format?: string;
  default?: unknown;
  enum?: (string | number)[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  /** Hints of our own (docs/ARCHITECTURE.md): show the option only with these values of others… */
  show_if?: Record<string, (string | number)[]>;
  /** …or only for files with these extensions; and which choices a kind of file does not have. */
  only_for?: string[];
  not_from?: Record<string, (string | number)[]>;
};

export type Operation = {
  id: string;
  title: string;
  title_vi: string;
  group: string;
  min_inputs: number;
  max_inputs: number | null;
  per_file?: boolean;
  input_types: string[];
  /** Of each of these lists at least one file must be there, e.g. a PDF and a picture. */
  needs?: string[][];
  output_types: string[];
  /** The same as file name extensions, e.g. ["pdf", "jpg"]. Empty = any file. */
  inputs: string[];
  outputs: string[];
  params_schema: JsonSchema;
};

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "expired";

export type Job = {
  id: string;
  operation_id: string;
  status: JobStatus;
  progress: number;
  message: string;
  error: string | null;
  outputs: string[];
  fidelity: { ok: boolean; warnings: string[]; details: Record<string, unknown> } | null;
  expires_at: string;
};

export const TERMINAL: JobStatus[] = ["succeeded", "failed", "cancelled", "expired"];

export type Me = {
  login_available: boolean;
  login_required: boolean;
  user: { name: string; email: string; picture: string } | null;
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

/** Fired when the server no longer accepts the session, so the page can ask to sign in again. */
export const SIGNED_OUT = "konvert:signed-out";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {}
    if (res.status === 401) window.dispatchEvent(new Event(SIGNED_OUT));
    throw new ApiError(detail, res.status);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const post = (url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const LOGIN_URL = "/api/auth/google/login";

export async function getMe(): Promise<Me> {
  return json(await fetch("/api/auth/me"));
}

export async function logout(): Promise<void> {
  await json(await post("/api/auth/logout"));
}

export async function listOperations(): Promise<Operation[]> {
  return json(await fetch("/api/operations"));
}

/** Chunked upload with per-chunk retry. Resumable server-side; the client restarts from 0 on reload. */
export async function uploadFile(file: File, onProgress: (fraction: number) => void, signal: AbortSignal): Promise<FileInfo> {
  signal.throwIfAborted();
  const init = await json<{ upload_id: string; chunk_size: number; total_chunks: number }>(
    await post("/api/uploads", { filename: file.name, size: file.size }),
  );
  for (let i = 0; i < init.total_chunks; i++) {
    const blob = file.slice(i * init.chunk_size, (i + 1) * init.chunk_size);
    let attempt = 0;
    for (;;) {
      try {
        await json(await fetch(`/api/uploads/${init.upload_id}/chunks/${i}`, { method: "PUT", body: blob, signal }));
        break;
      } catch (err) {
        if (signal.aborted) {
          fetch(`/api/uploads/${init.upload_id}`, { method: "DELETE" }).catch(() => {});
          throw err;
        }
        if (++attempt >= 3) throw err;
        await new Promise((r) => setTimeout(r, 500 * attempt));
      }
    }
    onProgress((i + 1) / init.total_chunks);
  }
  const info = await json<FileInfo>(await post(`/api/uploads/${init.upload_id}/complete`));
  if (signal.aborted) deleteFile(info.file_id).catch(() => {});
  signal.throwIfAborted();
  return info;
}

export async function createJob(operationId: string, fileIds: string[], params: Record<string, unknown>): Promise<Job> {
  return json(await post("/api/jobs", { operation_id: operationId, file_ids: fileIds, params }));
}

/** The newest 50 jobs of this person. */
export async function listJobs(): Promise<Job[]> {
  return json(await fetch("/api/jobs"));
}

export async function deleteJob(id: string): Promise<void> {
  await json(await fetch(`/api/jobs/${id}`, { method: "DELETE" }));
}

/** Follow a job over SSE. Returns an unsubscribe function. */
export function watchJob(id: string, onUpdate: (job: Job) => void, onLost: () => void): () => void {
  const es = new EventSource(`/api/jobs/${id}/events`);
  es.onmessage = (ev) => {
    const job = JSON.parse(ev.data) as Job;
    onUpdate(job);
    if (TERMINAL.includes(job.status)) es.close();
  };
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED) onLost(); // otherwise the browser reconnects itself
  };
  return () => es.close();
}

export type Output = { name: string; size: number };

export async function listOutputs(jobId: string): Promise<Output[]> {
  return json(await fetch(`/api/jobs/${jobId}/outputs`));
}

/** All results of a job, or one of them. */
export const downloadUrl = (id: string, name?: string) =>
  `/api/jobs/${id}/download${name === undefined ? "" : `?name=${encodeURIComponent(name)}`}`;

/** A picture of a result, the start of its text, or the sound or film itself. */
export const resultUrl = (id: string, name: string, width = 1000) =>
  `/api/jobs/${id}/preview?name=${encodeURIComponent(name)}&w=${width}`;

export const thumbUrl = (fileId: string, page: number, width = 160) =>
  `/api/files/${fileId}/pages/${page}/thumb?w=${width}`;

export const previewUrl = (fileId: string, width = 96) => `/api/files/${fileId}/preview?w=${width}`;

export async function deleteFile(id: string): Promise<void> {
  await json(await fetch(`/api/files/${id}`, { method: "DELETE" }));
}

// True if `op` accepts a file of this type (wildcards like "image/*" are allowed).
export function accepts(op: Pick<Operation, "input_types">, file: Pick<FileInfo, "mime" | "extension">): boolean {
  return op.input_types.some(
    (t) =>
      t === "*" ||
      t === "*/*" ||
      t === file.mime ||
      t.toLowerCase() === file.extension.toLowerCase() ||
      (t.endsWith("/*") && file.mime.startsWith(t.slice(0, -1))),
  );
}

/** Operations that can run on exactly these files, in the file order given. */
export function applicableOperations(ops: Operation[], files: FileInfo[]): Operation[] {
  if (files.length === 0) return [];
  return ops.filter(
    (op) =>
      files.length >= op.min_inputs &&
      (op.max_inputs === null || files.length <= op.max_inputs) &&
      files.every((f) => accepts(op, f)) &&
      (op.needs ?? []).every((types) => files.some((f) => accepts({ input_types: types }, f))),
  );
}
