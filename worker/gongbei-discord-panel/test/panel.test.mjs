import test from "node:test";
import assert from "node:assert/strict";
import worker, {
  verifySignature, handleInteraction, buildModal, modalFields,
} from "../src/index.js";

const ENV = {
  DISCORD_BOT_TOKEN: "test-token",
  DISCORD_APPLICATION_ID: "app1",
  DISCORD_ADMIN_ROLE_ID: "role9",
};

async function signedRequest(bodyObj) {
  const pair = await crypto.subtle.generateKey(
    { name: "Ed25519" }, true, ["sign", "verify"]);
  const rawPub = new Uint8Array(
    await crypto.subtle.exportKey("raw", pair.publicKey));
  const pubHex = [...rawPub].map((b) => b.toString(16).padStart(2, "0")).join("");
  const body = JSON.stringify(bodyObj);
  const ts = "1798000000";
  const sig = new Uint8Array(await crypto.subtle.sign(
    "Ed25519", pair.privateKey, new TextEncoder().encode(ts + body)));
  const sigHex = [...sig].map((b) => b.toString(16).padStart(2, "0")).join("");
  return { pubHex, sigHex, ts, body };
}

test("Ed25519 驗簽：正確通過、竄改拒絕", async () => {
  const { pubHex, sigHex, ts, body } = await signedRequest({ type: 1 });
  assert.equal(await verifySignature(pubHex, sigHex, ts, body), true);
  assert.equal(await verifySignature(pubHex, sigHex, ts, body + "x"), false);
  assert.equal(await verifySignature(pubHex, "zz", ts, body), false);
});

test("fetch：PING 回 PONG、壞簽名 401", async () => {
  const { pubHex, sigHex, ts, body } = await signedRequest({ type: 1 });
  const env = { ...ENV, DISCORD_PUBLIC_KEY: pubHex };
  const ok = await worker.fetch(new Request("https://x/", {
    method: "POST", body,
    headers: { "X-Signature-Ed25519": sigHex, "X-Signature-Timestamp": ts },
  }), env, {});
  assert.deepEqual(await ok.json(), { type: 1 });
  const bad = await worker.fetch(new Request("https://x/", {
    method: "POST", body,
    headers: { "X-Signature-Ed25519": "00".repeat(64),
               "X-Signature-Timestamp": ts },
  }), env, {});
  assert.equal(bad.status, 401);
});

test("按鈕：客服表單開 Modal、FAQ ephemeral、候選附網站與免責", async () => {
  const modal = await handleInteraction(ENV,
    { type: 3, data: { custom_id: "gongbei:ticket" } }, {});
  assert.equal(modal.type, 9);
  assert.equal(modal.data.custom_id, "gongbei:modal:ticket");
  assert.equal(buildModal("gongbei:question").data.title, "公杯會我有問題");

  const faq = await handleInteraction(ENV,
    { type: 3, data: { custom_id: "gongbei:faq" } }, {});
  assert.equal(faq.data.flags, 64);
  assert.match(faq.data.embeds[0].description, /不會/);

  const cand = await handleInteraction(ENV,
    { type: 3, data: { custom_id: "gongbei:candidates" } }, {});
  assert.match(cand.data.embeds[0].description,
    /playhere888-cat\.github\.io\/gongbei/);
  assert.match(cand.data.embeds[0].footer.text, /不構成投資建議/);
});

test("Modal 提交：開私密討論串、加成員、通知管理員、回覆連結", async () => {
  const calls = [];
  const fetchMock = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || "GET",
                 body: opts.body ? JSON.parse(opts.body) : null });
    const payload = url.endsWith("/threads") ? { id: "thread7" } : {};
    return new Response(JSON.stringify(payload),
      { status: url.endsWith("/threads") ? 201 : 200 });
  };
  const interaction = {
    type: 5, guild_id: "guild1", channel_id: "chan1", token: "tok1",
    application_id: "app1", member: { user: { id: "user5" } },
    data: { custom_id: "gongbei:modal:ticket", components: [
      { components: [{ custom_id: "subject", value: "提醒沒收到" }] },
      { components: [{ custom_id: "detail", value: "09:18 聯發科" }] },
    ]},
  };
  assert.deepEqual(modalFields(interaction),
    { subject: "提醒沒收到", detail: "09:18 聯發科" });

  const res = await handleInteraction(ENV, interaction, {}, fetchMock);
  assert.equal(res.type, 5);
  assert.equal(calls.length, 4);
  assert.equal(calls[0].body.type, 12); // 私密討論串
  assert.equal(calls[0].body.invitable, false);
  assert.match(calls[0].body.name, /客服表單｜提醒沒收到/);
  assert.match(calls[1].url, /thread-members\/user5/);
  assert.match(calls[2].body.content, /<@user5> <@&role9>/);
  assert.match(calls[3].url, /webhooks\/app1\/tok1\/messages\/@original/);
  assert.match(calls[3].body.content, /channels\/guild1\/thread7/);
});

test("Modal 提交失敗：回覆失敗訊息不崩潰", async () => {
  const calls = [];
  const fetchMock = async (url, opts = {}) => {
    calls.push(url);
    return new Response("{}", { status: url.includes("/threads") ? 403 : 200 });
  };
  const res = await handleInteraction(ENV, {
    type: 5, guild_id: "g", channel_id: "c", token: "t",
    member: { user: { id: "u" } },
    data: { custom_id: "gongbei:modal:suggest", components: [] },
  }, {}, fetchMock);
  assert.equal(res.type, 5);
  assert.equal(calls.length, 2); // 建串失敗 + followUp
});
