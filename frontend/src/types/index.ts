export interface Document {
  id: string;
  content: string;
  metadata: Record<string, unknown>;
  images: string[];
  score: number;
  doc_type: string;
  /** API references 返回的简化字段 */
  source?: string;
  title?: string;
  filename?: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  references?: Document[];
  timestamp: string;
}

export interface IntentResult {
  role: string;
  intent_type: string;
  entities: string[];
  confidence: number;
  raw_query: string;
}

export interface ChatResponse {
  answer: string;
  references: Document[];
  intent: IntentResult;
  from_web: boolean;
  needs_clarification: boolean;
}

export type UserRole = 'user' | 'engineer' | 'designer' | 'manager';
