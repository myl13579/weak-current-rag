/**
 * 代码审查整改回归测试 —— 前端侧（按批次的验收用例）。
 *
 * 覆盖 `docs/code-review-2026-09-14.md` 中已修复项的前端验收断言。
 * 项目未引入测试框架，这里用 esbuild 打包成 CJS 后在 Node 中直接执行，
 * 只依赖已有的 zustand / 浏览器 API 垫片，不新增任何依赖。
 *
 * 用法（在 frontend 目录下）：
 *     npm run verify
 */
import { useChatStore } from '../src/store/chatStore';

let pass = 0;
const failed: string[] = [];

function check(condition: boolean, message: string): boolean {
  if (condition) {
    pass += 1;
    console.log(`PASS  ${message}`);
  } else {
    failed.push(message);
    console.log(`FAIL  ${message}`);
  }
  return condition;
}

/** 最小 localStorage 垫片：token.ts 依赖它。seedToken 用于预置登录态。 */
function installStorageShim(seedToken?: string): void {
  const map = new Map<string, string>();
  (globalThis as Record<string, unknown>).localStorage = {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
    removeItem: (k: string) => void map.delete(k),
    clear: () => map.clear(),
  };
  if (seedToken) localStorage.setItem('wcr_token', seedToken);
}

function installFetchShim(handler: (url: string, init?: RequestInit) => Response): void {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  (globalThis as Record<string, unknown>).fetch = async (
    url: string,
    init?: RequestInit,
  ) => {
    calls.push({ url, init });
    return handler(url, init);
  };
  (globalThis as Record<string, unknown>).__fetchCalls = calls;
}

function fetchCalls(): Array<{ url: string; init?: RequestInit }> {
  return (globalThis as Record<string, unknown>).__fetchCalls as Array<{
    url: string;
    init?: RequestInit;
  }>;
}

/** 服务端返回 200 + JSON 正文 */
function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

// ======================================================================
// P0-2 新建会话时，首轮问答必须携带新会话 id
// ======================================================================

function testP0_2_ensure_active_session(): void {
  console.log('\n--- P0-2 新建会话后首轮问答携带正确 session_id ---');

  const store = useChatStore.getState();

  // 复现旧缺陷：先取状态快照，再新建会话
  useChatStore.setState({ sessions: [], activeSessionId: null });
  const snapshot = useChatStore.getState();
  check(
    snapshot.activeSessionId === null,
    '复现前提：初始状态无活跃会话（状态快照上 activeSessionId 为 null）',
  );

  // 旧实现用 snapshot.activeSessionId ?? snapshot.createSession() 的取值方式，
  // 取出来仍是快照上的 null；新实现走 ensureActiveSession()，从实时状态取值。
  const resolved = snapshot.ensureActiveSession();
  check(
    typeof resolved === 'string' && resolved.length > 0,
    'ensureActiveSession() 返回可用 session_id（修复前该处会取到 null → undefined）',
  );
  check(
    useChatStore.getState().activeSessionId === resolved,
    '返回的 session_id 与 store 中的活跃会话一致（thread_id 可用于累积记忆）',
  );
  check(
    resolved !== null && resolved !== undefined,
    '未退化为 null/undefined（否则后端会用 ephemeral-<uuid> 丢弃首轮记忆）',
  );

  // 已有活跃会话时不得新建
  const before = useChatStore.getState().sessions.length;
  const again = snapshot.ensureActiveSession();
  check(again === resolved, '已有活跃会话时复用同一 id（不重复新建）');
  check(
    useChatStore.getState().sessions.length === before,
    '复用路径未新增会话（会话列表数量不变）',
  );
}

/** 消息必须写入「发起提问时解析出的那个会话」，而非其他会话 */
function testP0_2_messages_land_in_resolved_session(): void {
  console.log('\n--- P0-2 消息写入解析出的会话 ---');

  useChatStore.setState({ sessions: [], activeSessionId: null });
  const store = useChatStore.getState();
  const sessionId = store.ensureActiveSession();

  store.addUserMessage('综合布线包含哪些子系统？');
  store.addAssistantPlaceholder();
  store.appendToLastMessage('综合布线');
  store.appendToLastMessage('包含六个子系统。');
  store.finalizeLastMessage('综合布线包含六个子系统。', []);

  const session = useChatStore.getState().sessions.find(s => s.id === sessionId);
  check(!!session, '会话已存在于 store 中');
  check(session?.messages.length === 2, `会话含 2 条消息（实际 ${session?.messages.length}）`);
  check(session?.messages[0].role === 'user', '第 1 条为用户消息');
  check(session?.messages[1].role === 'assistant', '第 2 条为助手消息');
  check(
    session?.messages[1].content === '综合布线包含六个子系统。',
    'token 累积后由 finalize 覆盖为完整答案',
  );
  check(session?.title !== '新对话', `首条消息自动生成标题（实际「${session?.title}」）`);
}

// ======================================================================
// P0-3 saveSession / removeSession 必须把非 2xx 变成异常
// ======================================================================

async function testP0_3_session_api_errors(): Promise<void> {
  console.log('\n--- P0-3 会话接口非 2xx 必须 reject ---');

  installStorageShim('seed-token'); // 预置登录态，才能断言 Authorization 头
  const auth = await import('../src/api/auth');

  // 1) 删除失败（404）必须抛错，而不是静默 resolve
  installFetchShim(() => jsonResponse({ detail: '会话不存在' }, 404));
  let rejected = false;
  let message = '';
  try {
    await auth.removeSession('sess-x');
  } catch (err) {
    rejected = true;
    message = err instanceof Error ? err.message : String(err);
  }
  check(rejected, 'removeSession 收到 404 → reject（修复前会静默 resolve 导致假成功）');
  check(message === '会话不存在', `错误信息取自响应体 detail（实际「${message}」）`);

  // 2) 保存失败（409 会话 id 冲突）必须抛错
  installFetchShim(() => jsonResponse({ detail: '会话 ID 已被占用，请重新创建会话' }, 409));
  rejected = false;
  try {
    await auth.saveSession({ id: 'sess-x', title: 't', messages: [] });
  } catch {
    rejected = true;
  }
  check(rejected, 'saveSession 收到 409 → reject（与后端 P0-3 修复配套）');

  // 3) 成功路径仍正常 resolve，并带上 Authorization 头
  installFetchShim(() => jsonResponse({ status: 'saved', id: 'sess-ok' }));
  let ok = true;
  try {
    await auth.saveSession({ id: 'sess-ok', title: 't', messages: [] });
  } catch {
    ok = false;
  }
  check(ok, 'saveSession 收到 200 → 正常 resolve（未误伤成功路径）');
  const last = fetchCalls().at(-1);
  const headers = (last?.init?.headers ?? {}) as Record<string, string>;
  check(
    typeof headers.Authorization === 'string' && headers.Authorization.startsWith('Bearer '),
    '请求携带 Authorization 头',
  );
}

/** 回归：登录 / 注册 / 会话拉取的成功路径不受影响 */
async function testRegressionAuthApi(): Promise<void> {
  console.log('\n--- 回归：认证与会话 API 成功路径 ---');

  installStorageShim();
  const auth = await import('../src/api/auth');

  installFetchShim(() =>
    jsonResponse({
      token: 'jwt-token',
      user: { id: 'u1', username: 'alice', role: 'user', nickname: 'alice' },
    }),
  );
  const user = await auth.login('alice', 'Str0ng-Pass');
  check(user.username === 'alice' && user.role === 'user', '登录成功并返回用户信息');
  check(auth.authHeaders().Authorization === 'Bearer jwt-token', 'token 已写入本地存储');

  installFetchShim(() =>
    jsonResponse({
      sessions: [
        {
          id: 's1',
          title: 't',
          session_type: 'user',
          message_count: 2,
          created_at: '2026-09-14T01:00:00',
          updated_at: '2026-09-14T01:00:00',
        },
      ],
    }),
  );
  const sessions = await auth.listSessions();
  check(sessions.length === 1 && sessions[0].id === 's1', '会话列表解析正常');

  auth.logout();
  check(!auth.authHeaders().Authorization, '登出后不再附带 Authorization 头');
}

async function main(): Promise<void> {
  installStorageShim();
  testP0_2_ensure_active_session();
  testP0_2_messages_land_in_resolved_session();
  await testP0_3_session_api_errors();
  await testRegressionAuthApi();

  console.log(`\n通过 ${pass} 项，失败 ${failed.length} 项`);
  for (const item of failed) console.log(`  FAILED: ${item}`);
  console.log('结果:', failed.length === 0 ? '全部通过' : '存在失败项');
  if (failed.length > 0) process.exitCode = 1;
}

void main();
