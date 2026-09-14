import { authHeaders } from './auth';

const BASE_URL = '/api';

/** 统一解包：非 2xx 抛错（从响应体 detail 取可读信息，避免 403/404 静默成功）。 */
async function unwrap<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      /* 响应体非 JSON，保留默认信息 */
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export async function uploadDocument(
  file: File,
  strategy: string = 'paragraph',
  chunkSize?: number,
  chunkOverlap?: number,
): Promise<{
  status: string;
  chunks: number;
  replaced_chunks: number;
  filename: string;
  strategy: string;
}> {
  const form = new FormData();
  form.append('file', file);
  form.append('strategy', strategy);
  if (chunkSize !== undefined) form.append('chunk_size', String(chunkSize));
  if (chunkOverlap !== undefined) form.append('chunk_overlap', String(chunkOverlap));
  const resp = await fetch(`${BASE_URL}/knowledge/upload`, {
    method: 'POST',
    headers: { ...authHeaders() }, // 需 admin 角色
    body: form,
  });
  return unwrap(resp);
}

export async function listDocuments(): Promise<{
  documents: Array<{ filename: string; chunks: number; updated_at: string }>;
}> {
  const resp = await fetch(`${BASE_URL}/knowledge/list`, {
    headers: { ...authHeaders() }, // 需登录
  });
  return unwrap(resp);
}

export async function deleteDocument(filename: string): Promise<void> {
  const resp = await fetch(`${BASE_URL}/knowledge/delete?filename=${encodeURIComponent(filename)}`, {
    method: 'DELETE',
    headers: { ...authHeaders() }, // 需 admin 角色
  });
  await unwrap<unknown>(resp);
}
