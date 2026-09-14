/**
 * 对外契约类型 —— 与后端 `app/models/responses.py` 一一对应。
 *
 * 注意：这些类型描述的是**接口实际返回的字段**，不是内部领域模型。
 * 例如引用项的 `source` 只有 `local` / `web` 两种语义值，
 * 后端刻意不返回服务器内部存储路径（见代码审查 P1-1）。
 */

/** 回答引用项 —— 对应后端 `ReferenceItem` */
export interface Reference {
  id: string;
  content: string;
  score: number;
  /** local = 本地知识库；web = 联网搜索 */
  source: 'local' | 'web';
  title: string;
  filename: string;
}

/** 意图分类结果 —— 对应后端 `IntentInfo` */
export interface IntentInfo {
  role: string;
  intent_type: string;
  entities: string[];
  confidence: number;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  references?: Reference[];
  timestamp: string;
}

/** 问答结果 —— 对应后端 `ChatAnswerResponse`，流式 done 帧为同一结构 */
export interface ChatResponse {
  answer: string;
  references: Reference[];
  /** 无意图时为 null（流式与非流式链路均携带该字段） */
  intent: IntentInfo | null;
  from_web: boolean;
  needs_clarification: boolean;
}

export type UserRole = 'user' | 'engineer' | 'designer' | 'manager';
