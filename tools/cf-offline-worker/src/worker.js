/**
 * Edge gate for chat.example.com
 * - Origin / tunnel OK  → pass through
 * - 502 / 1033 / tunnel down → Chinese offline page
 *
 * Deploy: 双击「部署离线中文页.bat」或运行 tools/deploy-offline-worker.ps1
 */

const OFFLINE_HTML = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI镜像聊天助手 · 未运行</title>
  <style>
    :root { --bg:#f3f4f6; --panel:#fff; --text:#1f2937; --muted:#6b7280; --accent:#0f766e; }
    * { box-sizing: border-box; }
    body {
      margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
      padding:24px 16px; font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
      color:var(--text);
      background:
        radial-gradient(ellipse at 20% 10%, #ccfbf1 0%, transparent 45%),
        radial-gradient(ellipse at 80% 90%, #e0e7ff 0%, transparent 40%),
        var(--bg);
    }
    .card {
      width:min(520px,100%); background:var(--panel); border:1px solid #e5e7eb;
      border-radius:16px; padding:28px 24px; box-shadow:0 10px 30px rgba(15,23,42,.06);
    }
    h1 { margin:0 0 10px; font-size:1.45rem; color:var(--accent); }
    p { margin:0; line-height:1.7; color:var(--muted); font-size:1.02rem; }
    .hint { margin-top:18px; font-size:.88rem; color:#9ca3af; }
  </style>
</head>
<body>
  <div class="card">
    <h1>AI镜像聊天助手暂时不在线</h1>
    <p>管理员没开电脑，AI镜像聊天助手没有运行，请自行联系管理员。</p>
    <p class="hint">管理员启动服务后，刷新本页即可继续使用。</p>
  </div>
</body>
</html>`;

const CF_DOWN_STATUSES = new Set([
  502, 504, 520, 521, 522, 523, 524, 525, 526, 530,
]);

function offlineResponse() {
  return new Response(OFFLINE_HTML, {
    status: 503,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store, no-cache, must-revalidate",
    },
  });
}

function looksLikeOurOfflinePage(text) {
  return (
    typeof text === "string" &&
    (text.includes("AI镜像聊天助手暂时不在线") || text.includes("没开电脑"))
  );
}

function looksLikeCloudflareErrorPage(text) {
  if (!text || text.length > 200000) return false;
  const t = text.toLowerCase();
  return (
    t.includes("error code 502") ||
    t.includes("error code 1033") ||
    t.includes("bad gateway") ||
    t.includes("cloudflare tunnel error") ||
    t.includes("cloudflare</title>") ||
    (t.includes("cf-error") && t.includes("cloudflare"))
  );
}

async function shouldReplaceWithOffline(resp) {
  const status = resp.status;
  if (CF_DOWN_STATUSES.has(status)) return true;

  const ct = (resp.headers.get("content-type") || "").toLowerCase();
  if (!ct.includes("text/html") && !ct.includes("text/plain")) {
    // API JSON etc.: only swap hard CF gateway statuses (already handled)
    return false;
  }

  let text = "";
  try {
    text = await resp.clone().text();
  } catch {
    return status >= 500;
  }

  if (looksLikeOurOfflinePage(text)) return false;
  if (looksLikeCloudflareErrorPage(text)) return true;
  // Generic 503 HTML from CF / unknown
  if (status === 503) return true;
  return false;
}

export default {
  async fetch(request) {
    try {
      const resp = await fetch(request, {
        redirect: "manual",
        cf: { cacheTtl: 0, cacheEverything: false },
      });
      if (await shouldReplaceWithOffline(resp)) {
        return offlineResponse();
      }
      return resp;
    } catch (_) {
      // Tunnel fully disconnected / fetch failed at edge
      return offlineResponse();
    }
  },
};
