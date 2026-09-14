/**
 * 当前用户头像的可访问 URL。
 *
 * 为什么不能直接把 `/api/user/avatar` 写进 `<img src>`：
 * 1. 图片请求由浏览器发起，不会带上 `Authorization: Bearer` 头，接口会 401；
 * 2. 若改为把 token 放进 query 外传，凭据会落进访问日志——这与项目
 *    「token 不进 URL」（见 docs/ws-protocol.md §1）的取舍相冲突。
 *
 * 因此这里带鉴权拉取 Blob，再用 objectURL 渲染，并在依赖变化 / 卸载时释放，
 * 避免 `URL.createObjectURL` 造成的内存泄漏。
 */
import { useEffect, useState } from 'react';
import { fetchAvatarBlob } from '../api/auth';

export function useAvatarUrl(avatarKey?: string | null): string | null {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!avatarKey) {
      setUrl(null);
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;

    fetchAvatarBlob()
      .then(blob => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      // 未设置头像（404）或网络异常都回退到默认头像，不打扰用户
      .catch(() => {
        if (!cancelled) setUrl(null);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [avatarKey]);

  return url;
}
