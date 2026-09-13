import type { ChatResponse, UserRole } from '../types';
import { authHeaders } from './auth';

const BASE_URL = '/api';

export async function askQuestion(query: string, role?: UserRole): Promise<ChatResponse> {
  const resp = await fetch(`${BASE_URL}/chat/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ query, role }),
  });
  if (!resp.ok) throw new Error(`API error: ${resp.status}`);
  return resp.json();
}

export async function uploadDocument(
  file: File,
  strategy: string = 'paragraph',
  chunkSize?: number,
  chunkOverlap?: number,
): Promise<{ status: string; chunks: number }> {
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
  if (!resp.ok) throw new Error(`Upload failed: ${resp.status}`);
  return resp.json();
}

export async function listDocuments(): Promise<{
  documents: Array<{ filename: string; chunks: number; updated_at: string }>;
}> {
  const resp = await fetch(`${BASE_URL}/knowledge/list`, {
    headers: { ...authHeaders() }, // 需登录
  });
  return resp.json();
}

export async function deleteDocument(filename: string): Promise<void> {
  await fetch(`${BASE_URL}/knowledge/delete?filename=${encodeURIComponent(filename)}`, {
    method: 'DELETE',
    headers: { ...authHeaders() }, // 需 admin 角色
  });
}
