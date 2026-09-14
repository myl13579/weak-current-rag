import { BASE, authHeaders, unwrap } from './http';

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
  const resp = await fetch(`${BASE}/knowledge/upload`, {
    method: 'POST',
    headers: { ...authHeaders() }, // 需 admin 角色
    body: form,
  });
  return unwrap(resp);
}

export async function listDocuments(): Promise<{
  documents: Array<{ filename: string; chunks: number; updated_at: string }>;
}> {
  const resp = await fetch(`${BASE}/knowledge/list`, {
    headers: { ...authHeaders() }, // 需登录
  });
  return unwrap(resp);
}

export async function deleteDocument(filename: string): Promise<void> {
  const resp = await fetch(`${BASE}/knowledge/delete?filename=${encodeURIComponent(filename)}`, {
    method: 'DELETE',
    headers: { ...authHeaders() }, // 需 admin 角色
  });
  await unwrap<unknown>(resp);
}
