export type FileInfo = {
  file_id: string;
  name: string;
  size: number;
  extension: string;
  mime: string;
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
  default?: unknown;
  enum?: string[];
  minimum?: number;
  maximum?: number;
};

export type Operation = {
  id: string;
  title: string;
  group: string;
  input_types: string[];
  output_types: string[];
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
  expires_at: string;
};

export const TERMINAL: JobStatus[] = ["succeeded", "failed", "cancelled", "expired"];

export class ApiError extends Error {}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {}
    throw new ApiError(detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const post = (url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export async function listOperations(): Promise<Operation[]> {
  return json(await fetch("/api/operations"));
}

/** Chunked upload with per-chunk retry. Resumable server-side; the client restarts from 0 on reload. */
export async function uploadFile(file: File, onProgress: (fraction: number) => void): Promise<FileInfo> {
  const init = await json<{ upload_id: string; chunk_size: number; total_chunks: number }>(
    await post("/api/uploads", { filename: file.name, size: file.size }),
  );
  for (let i = 0; i < init.total_chunks; i++) {
    const blob = file.slice(i * init.chunk_size, (i + 1) * init.chunk_size);
    let attempt = 0;
    for (;;) {
      try {
        await json(await fetch(`/api/uploads/${init.upload_id}/chunks/${i}`, { method: "PUT", body: blob }));
        break;
      } catch (err) {
        if (++attempt >= 3) throw err;
        await new Promise((r) => setTimeout(r, 500 * attempt));
      }
    }
    onProgress((i + 1) / init.total_chunks);
  }
  return json(await post(`/api/uploads/${init.upload_id}/complete`));
}

export async function createJob(operationId: string, fileIds: string[], params: Record<string, unknown>): Promise<Job> {
  return json(await post("/api/jobs", { operation_id: operationId, file_ids: fileIds, params }));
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

export const downloadUrl = (id: string) => `/api/jobs/${id}/download`;
