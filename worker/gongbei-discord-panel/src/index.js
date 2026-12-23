// 公杯會 Discord 客服面板 — Cloudflare Worker（Discord Interactions endpoint）
// 分工：機器人（本 Worker 用 bot token）只做互動/客服討論串；
// 六分類推播走 webhook，不經本 Worker。免費額度：Workers Free
// 100,000 requests/日（帳號共用），一次按鈕=1 request，預估每日 <100。
// Secrets（Cloudflare Worker 設定，不進聊天/repo）：
//   DISCORD_PUBLIC_KEY / DISCORD_BOT_TOKEN / DISCORD_APPLICATION_ID
//   選填 DISCORD_ADMIN_ROLE_ID（客服討論串通知管理員身分組）
//   選填 SITE_URL（預設公杯會網站）

const API = "https://discord.com/api/v10";
const DEFAULT_SITE = "https://playhere888-cat.github.io/gongbei/";
const DISCLAIMER =
  "僅供學習與資訊整理，不構成投資建議、不代下單；進出場與風險請自行判斷。";

export const MODALS = {
  "gongbei:ticket": { kind: "ticket", label: "📝 客服表單", title: "客服表單" },
  "gongbei:question": { kind: "question", label: "💬 我有問題", title: "我有問題" },
  "gongbei:suggest": { kind: "suggest", label: "💡 建議", title: "建議" },
  "gongbei:report_abuse": { kind: "report_abuse", label: "🚨 檢舉", title: "檢舉" },
};

export const INFO_BUTTONS = {
  "gongbei:watchlist": {
    title: "⭐ 我的追蹤",
    body: "追蹤清單與到價提醒在公杯會網站維護；加入追蹤即開啟到價通知，取消追蹤即移除。Discord 的 ⭐-我的追蹤 頻道只接收到價推播。",
  },
  "gongbei:candidates": {
    title: "⚡ 今日候選",
    body: "今日當沖候選、進場/停損/目標與盤勢狀態在網站即時更新；Discord 的 ⚡-當沖 頻道接收候選與進出場推播。",
  },
  "gongbei:report": {
    title: "📋 盤前盤後",
    body: "盤前報告、監控啟動/結束與訊號結果在 📋-盤前盤後 頻道推播，完整數據回網站看。",
  },
  "gongbei:faq": {
    title: "❓ 常見問題",
    body: [
      "**通知太多？** 長按頻道 → 通知設定，💥大單/📈反彈/📋盤前盤後 可靜音，⭐追蹤/⚡當沖 建議開通知。",
      "**候選怎麼看？** 網站看進場/停損/目標與斐波位置，Discord 只推重點。",
      "**會自動下單嗎？** 不會。系統只做監測、訊號與紙上模擬，不接真錢、不代下單。",
      "**資料怪怪的？** 用 📝客服表單 開私密討論串，附截圖與時間。",
    ].join("\n"),
  },
};

function hexToBytes(hex) {
  const clean = String(hex || "").trim();
  if (!/^[0-9a-fA-F]+$/.test(clean) || clean.length % 2) return null;
  return Uint8Array.from(clean.match(/../g).map((h) => parseInt(h, 16)));
}

export async function verifySignature(publicKeyHex, signatureHex, timestamp, body) {
  const keyBytes = hexToBytes(publicKeyHex);
  const sigBytes = hexToBytes(signatureHex);
  if (!keyBytes || !sigBytes || !timestamp) return false;
  try {
    const key = await crypto.subtle.importKey(
      "raw", keyBytes, { name: "Ed25519" }, false, ["verify"]);
    const data = new TextEncoder().encode(String(timestamp) + body);
    return await crypto.subtle.verify("Ed25519", key, sigBytes, data);
  } catch {
    return false;
  }
}

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status, headers: { "Content-Type": "application/json" },
  });
}

function ephemeral(content, embeds) {
  const data = { content, flags: 64 }; // EPHEMERAL：只有按的人看得到
  if (embeds) data.embeds = embeds;
  return { type: 4, data };
}

export function buildModal(customId) {
  const m = MODALS[customId];
  return {
    type: 9, // MODAL
    data: {
      custom_id: `gongbei:modal:${m.kind}`,
      title: `公杯會${m.title}`,
      components: [
        { type: 1, components: [{
          type: 4, custom_id: "subject", label: "主題（一句話）",
          style: 1, required: true, max_length: 100,
          placeholder: "例：到價提醒沒收到",
        }]},
        { type: 1, components: [{
          type: 4, custom_id: "detail", label: "詳細說明",
          style: 2, required: true, max_length: 1500,
          placeholder: "發生時間、頻道/股票、截圖說明。請勿貼密碼、token 或付款資料。",
        }]},
      ],
    },
  };
}

export function modalFields(interaction) {
  const out = {};
  for (const row of interaction?.data?.components || []) {
    for (const c of row.components || []) out[c.custom_id] = c.value || "";
  }
  return out;
}

async function discord(env, method, path, body, fetchImpl) {
  const res = await fetchImpl(API + path, {
    method,
    headers: {
      Authorization: `Bot ${env.DISCORD_BOT_TOKEN}`,
      "Content-Type": "application/json",
      "User-Agent": "gongbei-discord-panel (worker, 1.0)",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
  return { status: res.status, data };
}

// Modal 提交：開私密討論串（type 12）→ 加提問者 → 貼內容並通知管理員
export async function openTicketThread(env, interaction, fetchImpl = fetch) {
  const kind = String(interaction.data.custom_id).split(":").pop();
  const meta = Object.values(MODALS).find((m) => m.kind === kind)
    || { label: "📝 客服表單", title: "客服" };
  const fields = modalFields(interaction);
  const userId = interaction.member?.user?.id || interaction.user?.id;
  const channelId = interaction.channel_id;
  const name = `${meta.title}｜${(fields.subject || "未命名").slice(0, 60)}`.slice(0, 100);

  const created = await discord(env, "POST", `/channels/${channelId}/threads`, {
    name, type: 12, auto_archive_duration: 1440, invitable: false,
  }, fetchImpl);
  if (created.status !== 201 && created.status !== 200) {
    throw new Error(`thread create HTTP ${created.status}`);
  }
  const threadId = created.data.id;
  if (userId) {
    await discord(env, "PUT", `/channels/${threadId}/thread-members/${userId}`,
      undefined, fetchImpl);
  }
  const admin = env.DISCORD_ADMIN_ROLE_ID
    ? `<@&${env.DISCORD_ADMIN_ROLE_ID}> ` : "";
  const mention = userId ? `<@${userId}> ` : "";
  await discord(env, "POST", `/channels/${threadId}/messages`, {
    content: `${mention}${admin}${meta.label} 已建立，管理員會在這裡回覆。`,
    embeds: [{
      title: fields.subject || meta.title,
      description: (fields.detail || "").slice(0, 3500),
      color: 0x5865f2,
      footer: { text: `公杯會客服｜${DISCLAIMER}` },
    }],
    allowed_mentions: { parse: ["users", "roles"] },
  }, fetchImpl);
  return { threadId, guildId: interaction.guild_id };
}

async function followUp(env, interaction, content, fetchImpl) {
  const appId = env.DISCORD_APPLICATION_ID || interaction.application_id;
  await fetchImpl(
    `${API}/webhooks/${appId}/${interaction.token}/messages/@original`,
    { method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }) });
}

export async function handleInteraction(env, interaction, ctx, fetchImpl = fetch) {
  if (interaction.type === 1) return { type: 1 }; // PING
  const customId = interaction.data?.custom_id || "";

  if (interaction.type === 3) { // 按鈕
    if (MODALS[customId]) return buildModal(customId);
    const info = INFO_BUTTONS[customId];
    if (info) {
      const site = env.SITE_URL || DEFAULT_SITE;
      return ephemeral("", [{
        title: info.title,
        description: `${info.body}\n\n[開啟公杯會網站](${site})`,
        color: 0x5865f2,
        footer: { text: DISCLAIMER },
      }]);
    }
    return ephemeral("這個按鈕還沒接好，請用 📝客服表單 告訴我們。");
  }

  if (interaction.type === 5) { // Modal 提交：先 deferred ephemeral，再背景開串
    const work = (async () => {
      try {
        const { threadId, guildId } =
          await openTicketThread(env, interaction, fetchImpl);
        await followUp(env, interaction,
          `✅ 已開私密討論串：https://discord.com/channels/${guildId}/${threadId}\n` +
          "只有你與管理員看得到，請在裡面補截圖。", fetchImpl);
      } catch (e) {
        await followUp(env, interaction,
          "⚠️ 開討論串失敗（機器人權限或頻道設定）。請截圖這則訊息給管理員，稍後再試。",
          fetchImpl).catch(() => {});
      }
    })();
    if (ctx?.waitUntil) ctx.waitUntil(work); else await work;
    return { type: 5, data: { flags: 64 } }; // DEFERRED ephemeral
  }

  return ephemeral("不支援的互動類型。");
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "POST") {
      return new Response("gongbei discord panel: POST interactions only",
        { status: 405 });
    }
    const body = await request.text();
    const ok = await verifySignature(
      env.DISCORD_PUBLIC_KEY,
      request.headers.get("X-Signature-Ed25519"),
      request.headers.get("X-Signature-Timestamp"),
      body);
    if (!ok) return new Response("invalid signature", { status: 401 });
    let interaction;
    try { interaction = JSON.parse(body); }
    catch { return new Response("bad json", { status: 400 }); }
    return json(await handleInteraction(env, interaction, ctx));
  },
};
