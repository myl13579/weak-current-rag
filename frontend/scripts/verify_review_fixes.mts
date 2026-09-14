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
// P1-6 401 统一处理 / WS 4401 不再无限重连
// ======================================================================

/** 受控 window 垫片：记录跳转与定时器，便于断言"是否还会重连" */
interface FakeWindow {
  location: {
    protocol: string;
    host: string;
    pathname: string;
    assign: (url: string) => void;
  };
  /** window.location.assign 的目标地址 */
  assigned?: string;
  /** setTimeout 被调用的次数（只记录不触发，让"是否安排重连"可断言） */
  timers: Array<() => void>;
  /** 派发过的事件名（用于断言 USER_UPDATED_EVENT 广播） */
  events: string[];
}

function installWindowShim(pathname = '/'): FakeWindow {
  const w: FakeWindow = {
    location: {
      protocol: 'http:',
      host: 'localhost:5173',
      pathname,
      assign: (url: string) => {
        w.assigned = url;
      },
    },
    timers: [],
    events: [],
  };
  (globalThis as Record<string, unknown>).window = {
    location: w.location,
    setInterval: () => 0,
    clearInterval: () => {},
    setTimeout: (fn: () => void) => {
      w.timers.push(fn);
      return w.timers.length;
    },
    clearTimeout: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: (event: { type?: string }) => {
      w.events.push(String(event?.type ?? ''));
      return true;
    },
  };
  return w;
}

/** 最小 WebSocket 桩：手动触发 onopen / onclose */
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  static OPEN = 1;

  readyState = 1;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(public readonly url: string) {
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.readyState = 3;
  }

  static last(): FakeWebSocket {
    return FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
  }

  static reset(): void {
    FakeWebSocket.instances = [];
  }
}

function assignedUrl(w: FakeWindow): string | undefined {
  return w.assigned;
}

async function testP1_6_http_401(): Promise<void> {
  console.log('\n--- P1-6 REST 401 统一处理 ---');

  const w = installWindowShim('/');
  installStorageShim('expired-token');
  localStorage.setItem('wcr_user', JSON.stringify({ id: 'u1', username: 'a', role: 'user' }));

  const http = await import('../src/api/http');

  installFetchShim(() => jsonResponse({ detail: 'Invalid or expired token' }, 401));
  let err: unknown = null;
  try {
    await http.unwrap(await fetch('/api/sessions'));
  } catch (e) {
    err = e;
  }
  check(err instanceof http.UnauthorizedError, '401 → 抛 UnauthorizedError');
  check(localStorage.getItem('wcr_token') === null, '401 → token 已清除');
  check(localStorage.getItem('wcr_user') === null, '401 → 本地用户信息已清除');
  check(assignedUrl(w) === '/login', `401 → 跳转登录页（实际 ${assignedUrl(w)}）`);

  // 登录页上的 401（账号密码错误）不得清登录态，否则会误伤已登录用户
  installWindowShim('/login');
  installStorageShim('keep-me');
  installFetchShim(() => jsonResponse({ detail: '用户名或密码错误' }, 401));
  let loginErr: unknown = null;
  try {
    await http.unwrap(await fetch('/api/auth/login'), { credentialsCheck: true });
  } catch (e) {
    loginErr = e;
  }
  check(
    loginErr instanceof Error && !(loginErr instanceof http.UnauthorizedError),
    'credentialsCheck:401 → 抛普通 Error（不是会话失效）',
  );
  check(localStorage.getItem('wcr_token') === 'keep-me', 'credentialsCheck:401 → 保留登录态');

  // 403/404 仍走普通错误分支
  const w2 = installWindowShim('/');
  installStorageShim('token');
  installFetchShim(() => jsonResponse({ detail: 'Insufficient privileges' }, 403));
  let forbiddenErr: unknown = null;
  try {
    await http.unwrap(await fetch('/api/admin/users'));
  } catch (e) {
    forbiddenErr = e;
  }
  // 403 现为 ForbiddenError：给中文可读提示，不再透传英文 detail，
  // 便于调用方识别「界面按本地角色显示了管理入口，服务端不认」并收起入口
  check(
    forbiddenErr instanceof http.ForbiddenError &&
      (forbiddenErr as Error).message === '权限不足',
    '403 → ForbiddenError（可读中文提示）',
  );
  check(localStorage.getItem('wcr_token') === 'token', '403 不清除登录态');
  check(assignedUrl(w2) === undefined, '403 不触发跳转');

  installWindowShim('/');
  installStorageShim('token');
  installFetchShim(() => jsonResponse({ detail: '会话不存在' }, 404));
  let missing: unknown = null;
  try {
    await http.unwrap(await fetch('/api/sessions/x'));
  } catch (e) {
    missing = e;
  }
  check(
    missing instanceof Error && (missing as Error).message === '会话不存在',
    '404 → 普通 Error 且取用后端 detail',
  );
}

async function testP1_6_ws_4401(): Promise<void> {
  console.log('\n--- P1-6 WS 4401 停止重连 ---');

  const { ChatSocket } = await import('../src/ws/client');
  const g = globalThis as Record<string, unknown>;

  // 1) 无 token：不建立连接，直接交由上层处理登录态
  installWindowShim('/');
  installStorageShim();
  g.WebSocket = FakeWebSocket;
  FakeWebSocket.reset();
  let unauthorized = 0;
  new ChatSocket({ onUnauthorized: () => (unauthorized += 1) }).connect();
  check(FakeWebSocket.instances.length === 0, '无 token 时不发起 WebSocket 连接');
  check(unauthorized === 1, '无 token 时回调 onUnauthorized（交由上层登出）');

  // 2) 4401：停止重连并回调 onUnauthorized
  const w = installWindowShim('/');
  installStorageShim('valid-token');
  FakeWebSocket.reset();
  unauthorized = 0;
  const socket = new ChatSocket({ onUnauthorized: () => (unauthorized += 1) });
  socket.connect();
  const ws = FakeWebSocket.last();
  check(FakeWebSocket.instances.length === 1, '有 token 时建立连接');
  ws.onopen?.();
  check(
    ws.sent.some(m => m.includes('"type":"auth"')),
    '连接建立后首帧发送 auth（token 不进 URL）',
  );

  const timersBefore = w.timers.length;
  ws.onclose?.({ code: 4401 });
  check(unauthorized === 1, '4401 → 回调 onUnauthorized');
  check(
    w.timers.length === timersBefore && FakeWebSocket.instances.length === 1,
    '4401 → 不安排重连（修复前会无限指数退避重连）',
  );

  // 3) 普通断线（如 1006）仍应重连
  const w2 = installWindowShim('/');
  installStorageShim('valid-token');
  FakeWebSocket.reset();
  unauthorized = 0;
  const socket2 = new ChatSocket({ onUnauthorized: () => (unauthorized += 1) });
  socket2.connect();
  const ws2 = FakeWebSocket.last();
  const timersBefore2 = w2.timers.length;
  ws2.onclose?.({ code: 1006 });
  check(
    w2.timers.length === timersBefore2 + 1,
    '普通断线 → 安排一次重连（退避策略未破坏）',
  );
  check(unauthorized === 0, '普通断线不触发登出');

  // 4) 主动 close() 不重连
  const w3 = installWindowShim('/');
  installStorageShim('valid-token');
  FakeWebSocket.reset();
  const socket3 = new ChatSocket({});
  socket3.connect();
  const ws3 = FakeWebSocket.last();
  const timersBefore3 = w3.timers.length;
  socket3.close();
  ws3.onclose?.({ code: 1006 });
  check(w3.timers.length === timersBefore3, '主动 close() 后不重连');

  socket.close();
  socket2.close();
  socket3.close();
}

/** P2-9 warn 帧只提示，不得触发致命错误分支 */
async function testP2_9_warn_frame(): Promise<void> {
  console.log('\n--- P2-9 warn 帧不应被当作致命错误 ---');

  const { ChatSocket } = await import('../src/ws/client');
  const g = globalThis as Record<string, unknown>;
  installWindowShim('/');
  installStorageShim('valid-token');
  g.WebSocket = FakeWebSocket;
  FakeWebSocket.reset();

  const errors: string[] = [];
  const warns: string[] = [];
  const socket = new ChatSocket({
    onError: m => errors.push(m),
    onWarn: m => warns.push(m),
  });
  socket.connect();
  const ws = FakeWebSocket.last();
  ws.onopen?.();

  ws.onmessage?.({ data: JSON.stringify({ type: 'warn', message: '请求过于频繁' }) });
  check(warns.length === 1, 'warn 帧走 onWarn');
  check(errors.length === 0, 'warn 帧不触发 onError（原实现会覆盖已输出的正文）');

  ws.onmessage?.({ data: JSON.stringify({ type: 'error', message: '生成失败' }) });
  check(errors.length === 1, 'error 帧仍走 onError');

  socket.close();
}

/** 缺陷 #1：昵称是显示名，改后必须在界面展示；缺陷 #2：登录后进 /admin 不误踢 */
async function test_defect_display_and_admin_route(): Promise<void> {
  console.log('\n--- 缺陷 #1 显示名 / 缺陷 #2 管理台路由 ---');

  const user = await import('../src/auth/user');
  const { resolveAdminGate } = await import('../src/auth/gate');

  // —— #1 显示名：昵称优先，回退用户名 ——
  check(
    user.displayName({ username: 'mei', nickname: 'may' }) === 'may',
    '改昵称后显示名为 may（顶栏/菜单用 displayName，原直接渲染 username 故看似未生效）',
  );
  check(user.displayName({ username: 'mei', nickname: null }) === 'mei', '未设昵称回退用户名');
  check(user.displayName({ username: 'mei', nickname: '  ' }) === 'mei', '空串昵称回退用户名');
  check(user.displayName(null) === '', '无用户返回空串');

  // —— #2 /admin 门卫状态机（纯函数，可直接驱动登录时序）——
  // 未登录 → 回登录页
  check(
    resolveAdminGate({ authed: false, needsAdmin: true, roleChecked: true, role: null }) ===
      'redirect-home',
    '未登录访问 /admin → 回登录页',
  );
  // 登录完成、服务端角色确认尚未返回：必须保持空白而非重定向 ——
  // 这就是「点击管理控制台跳回智能问答」的回归点
  check(
    resolveAdminGate({ authed: true, needsAdmin: true, roleChecked: false, role: null }) ===
      'blank',
    '刚登录、角色未确认时访问 /admin → 空白等待（修复前会被误重定向）',
  );
  check(
    resolveAdminGate({ authed: true, needsAdmin: true, roleChecked: true, role: 'admin' }) ===
      'render',
    '确认角色为 admin → 渲染管理台',
  );
  check(
    resolveAdminGate({ authed: true, needsAdmin: true, roleChecked: true, role: 'user' }) ===
      'redirect-home',
    '确认角色非 admin → 回首页（防篡改本地缓存）',
  );
  check(
    resolveAdminGate({ authed: true, needsAdmin: false, roleChecked: false, role: null }) ===
      'render',
    '普通页面不等角色确认（不引入首屏白屏）',
  );

  // —— #2 数据层时序：登录后 AuthGate 依赖的链能走到 render ——
  const authApi = await import('../src/api/auth');
  const token = await import('../src/auth/token');
  installStorageShim();
  check(token.isAuthenticated() === false, '前置：初始未登录');
  // 模拟登录：写入 token 与用户，再由 refreshCurrentUser 用服务端角色确认
  token.setToken('t');
  installFetchShim(() =>
    jsonResponse({ id: 'a1', username: 'admin', role: 'admin', nickname: null, avatar_key: null }),
  );
  const latest = await authApi.refreshCurrentUser();
  check(latest?.role === 'admin', '登录后 refreshCurrentUser 取回 admin 角色');
  check(user.isAdmin() === true, '登录后 isAdmin() 为真');
  check(
    resolveAdminGate({
      authed: token.isAuthenticated(),
      needsAdmin: true,
      roleChecked: true,
      role: latest?.role,
    }) === 'render',
    '登录时序最终放行 /admin（回归点已消除）',
  );
}

/**
 * 会话隔离：管理员端与用户端（任意两个账号）不得共享同一对话。
 *
 * store 是模块级内存，登出/登录都是 SPA 内跳转（不刷新页面），
 * 不在身份切换时清空就会出现「下一个账号看到上一个账号的对话」。
 */
async function test_session_isolation_between_accounts(): Promise<void> {
  console.log('\n--- 会话隔离：不同账号不共享对话 ---');

  installWindowShim('/');
  installStorageShim();
  const { useChatStore } = await import('../src/store/chatStore');
  const { setCurrentUser, clearCurrentUser } = await import('../src/auth/user');

  const store = () => useChatStore.getState();
  const fresh = () => {
    useChatStore.setState({
      sessions: [],
      activeSessionId: null,
      loading: false,
      role: 'user',
      ownerUserId: null,
    });
  };

  // —— 复现路径：账号 A 登录并对话 ——
  fresh();
  setCurrentUser({ id: 'u-admin', username: 'admin', role: 'admin' });
  const sidA = store().ensureActiveSession();
  store().addUserMessage('安防监控的施工工艺流程是怎样的？');
  check(store().sessions.length === 1, '账号 A 建立了一个会话');
  check(
    store().sessions[0].messages.some(m => m.content.includes('安防监控')),
    '账号 A 的消息已进入会话',
  );

  // —— 切到账号 B（用户端）：必须看不到 A 的对话 ——
  setCurrentUser({ id: 'u-mei', username: 'mei', role: 'user' });
  check(store().sessions.length === 0, '切到账号 B 后会话列表为空（修复前可见 A 的对话）');
  check(store().activeSessionId === null, '切到账号 B 后无活跃会话');
  check(store().ownerUserId === 'u-mei', '会话状态已归属账号 B');

  // —— session_id 不复用：B 拿到新 id，避免保存时撞他人会话（后端 409）——
  const sidB = store().ensureActiveSession();
  check(sidB !== sidA, `账号 B 使用新的 session_id（${sidB} ≠ ${sidA}）`);
  store().addUserMessage('B 的问题');
  check(
    store().sessions.length === 1 && store().sessions[0].messages.length === 1,
    '账号 B 在自己独立的会话里对话',
  );

  // —— 幂等：同一账号重复绑定不得清空（否则改昵称会把对话清掉）——
  store().setRole('admin');
  setCurrentUser({ id: 'u-mei', username: 'mei', role: 'user', nickname: 'may' });
  check(
    store().sessions.length === 1 && store().role === 'admin',
    '同一账号重复绑定（如资料刷新/改昵称）不清空会话与角色选择',
  );

  // —— 登出同样清空（登出是 SPA 跳转，不刷新页面）——
  clearCurrentUser();
  check(store().sessions.length === 0, '登出后会话状态已清空');
  check(store().ownerUserId === null, '登出后归属回到空');

  // —— 切回账号 A 也不应看到 B 的对话（双向隔离）——
  setCurrentUser({ id: 'u-admin', username: 'admin', role: 'admin' });
  check(store().sessions.length === 0, '切回账号 A 也看不到账号 B 的对话（双向隔离）');

  // 复位，避免影响后续用例
  fresh();
}

/** 403 需与 401 区分，且角色必须以服务端为准覆盖可被篡改的本地缓存 */
async function test_defect1_role_authority(): Promise<void> {
  console.log('\n--- 缺陷 1：角色以服务端为权威 + 403 区分 ---');

  const w = installWindowShim('/');
  installStorageShim('valid-token');
  const http = await import('../src/api/http');
  const authApi = await import('../src/api/auth');
  const user = await import('../src/auth/user');

  // 403：抛 ForbiddenError，且不得清除登录态（不是会话失效）
  installFetchShim(() => jsonResponse({ detail: 'Insufficient privileges' }, 403));
  let forbidden: unknown = null;
  try {
    await http.unwrap(await fetch('/api/knowledge/upload'));
  } catch (e) {
    forbidden = e;
  }
  check(forbidden instanceof http.ForbiddenError, '403 → 抛 ForbiddenError');
  check(
    !(forbidden instanceof http.UnauthorizedError),
    '403 不等于 401（不触发登出与跳转）',
  );
  check(localStorage.getItem('wcr_token') === 'valid-token', '403 清除登录态？否（保留）');
  check(w.assigned === undefined, '403 不跳转登录页');

  // 篡改本地缓存，冒充管理员
  localStorage.setItem(
    'wcr_user',
    JSON.stringify({ id: 'u1', username: 'mei', role: 'admin' }),
  );
  check(user.isAdmin() === true, '复现前提：篡改 localStorage 后 isAdmin() 为真（界面会显示上传入口）');

  // 服务端返回真实角色为 user → refreshCurrentUser 覆盖缓存
  installFetchShim(() =>
    jsonResponse({
      id: 'u1',
      username: 'mei',
      role: 'user',
      nickname: 'mei',
      avatar_key: null,
    }),
  );
  const latest = await authApi.refreshCurrentUser();
  check(latest?.role === 'user', 'refreshCurrentUser 取回服务端角色');
  check(
    JSON.parse(localStorage.getItem('wcr_user') ?? '{}').role === 'user',
    '服务端角色覆盖了被篡改的缓存（篡改只能短暂生效）',
  );
  check(user.isAdmin() === false, '覆盖后 isAdmin() 为假（上传入口随之收起）');
  check(
    w.events.filter(e => e === authApi.USER_UPDATED_EVENT).length === 1,
    '广播 USER_UPDATED_EVENT 通知顶栏同步（无需各自再发请求）',
  );

  // 服务端故障时不得误清登录态
  installStorageShim('valid-token');
  localStorage.setItem('wcr_user', JSON.stringify({ id: 'u1', username: 'mei', role: 'admin' }));
  installFetchShim(() => jsonResponse({ detail: 'boom' }, 500));
  const failed = await authApi.refreshCurrentUser();
  check(failed === null, '服务端错误时返回 null');
  check(
    localStorage.getItem('wcr_token') === 'valid-token' &&
      JSON.parse(localStorage.getItem('wcr_user') ?? '{}').role === 'admin',
    '非 401 错误不误清登录态与缓存',
  );
}
/** P0-4 头像前端：带鉴权拉取 Blob，未设置头像时回退默认头像 */
async function testP0_4_avatar_client(): Promise<void> {
  console.log('\n--- P0-4 前端头像拉取 ---');

  installWindowShim('/');
  installStorageShim('seed-token');
  const auth = await import('../src/api/auth');

  // 未设置头像（404）：应 reject，由 useAvatarUrl 回退默认头像
  installFetchShim(() => new Response('', { status: 404 }));
  let rejected = false;
  try {
    await auth.fetchAvatarBlob();
  } catch {
    rejected = true;
  }
  check(rejected, '未设置头像（404）→ reject（调用方回退默认头像，不弹错）');

  // 有头像：返回图片 Blob
  const bytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  installFetchShim(
    () => new Response(bytes, { status: 200, headers: { 'Content-Type': 'image/png' } }),
  );
  const blob = await auth.fetchAvatarBlob();
  check(blob instanceof Blob && blob.size === bytes.length, '返回 Blob 且字节数正确');
  check(blob.type === 'image/png', `保留媒体类型（实际 ${blob.type}）`);

  const last = fetchCalls().at(-1);
  const headers = (last?.init?.headers ?? {}) as Record<string, string>;
  check(
    headers.Authorization === 'Bearer seed-token',
    '携带 Authorization 头（图片请求不会自动带令牌，故必须显式拉取）',
  );
  check(
    !(last?.url ?? '').includes('token'),
    'token 不出现在 URL 中（避免落进访问日志）',
  );

  // 401 仍走统一登录态处理
  const w = installWindowShim('/');
  installStorageShim('expired');
  installFetchShim(() => new Response('', { status: 401 }));
  let unauthorized = false;
  try {
    await auth.fetchAvatarBlob();
  } catch {
    unauthorized = true;
  }
  check(unauthorized, '头像接口 401 → 抛错');
  check(
    localStorage.getItem('wcr_token') === null && w.assigned === '/login',
    '头像接口 401 与其它接口一致：清凭据并跳登录页（ensureOk 单一出口）',
  );
}

async function testP1_4_logout_clears_session(): Promise<void> {
  console.log('\n--- P1-4 登出清理完整登录态 ---');

  installWindowShim('/');
  installStorageShim('a-token');
  localStorage.setItem('wcr_user', JSON.stringify({ id: 'u1', username: 'a', role: 'admin' }));
  const auth = await import('../src/api/auth');
  const http = await import('../src/api/http');
  auth.logout();
  check(localStorage.getItem('wcr_token') === null, '登出清除 token');
  check(localStorage.getItem('wcr_user') === null, '登出清除本地用户信息（原实现残留）');
  check(http.authHeaders().Authorization === undefined, '登出后不再附带 Authorization');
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
  const http = await import('../src/api/http');

  installFetchShim(() =>
    jsonResponse({
      token: 'jwt-token',
      user: { id: 'u1', username: 'alice', role: 'user', nickname: 'alice' },
    }),
  );
  const user = await auth.login('alice', 'Str0ng-Pass');
  check(user.username === 'alice' && user.role === 'user', '登录成功并返回用户信息');
  check(http.authHeaders().Authorization === 'Bearer jwt-token', 'token 已写入本地存储');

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
  check(!http.authHeaders().Authorization, '登出后不再附带 Authorization 头');
}

async function main(): Promise<void> {
  installWindowShim('/');
  installStorageShim();
  testP0_2_ensure_active_session();
  testP0_2_messages_land_in_resolved_session();
  await testP0_3_session_api_errors();
  await testP1_6_http_401();
  await testP1_6_ws_4401();
  await testP2_9_warn_frame();
  await test_defect1_role_authority();
  await test_defect_display_and_admin_route();
  await test_session_isolation_between_accounts();
  await testP0_4_avatar_client();
  await testP1_4_logout_clears_session();
  await testRegressionAuthApi();

  console.log(`\n通过 ${pass} 项，失败 ${failed.length} 项`);
  for (const item of failed) console.log(`  FAILED: ${item}`);
  console.log('结果:', failed.length === 0 ? '全部通过' : '存在失败项');
  if (failed.length > 0) process.exitCode = 1;
}

void main();
