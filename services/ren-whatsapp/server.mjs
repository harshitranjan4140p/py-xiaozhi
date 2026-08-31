import express from "express";
import QRCode from "qrcode";
import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState
} from "@whiskeysockets/baileys";

const port = Number(process.env.PORT || 8771);
const apiToken = String(process.env.REN_CONNECTOR_TOKEN || "");
if (apiToken.length < 16) throw new Error("REN_CONNECTOR_TOKEN must contain at least 16 characters");

const app = express();
app.disable("x-powered-by");
app.use(express.json({ limit: "128kb" }));

let socket;
let connectionState = "starting";
let qrSvg = "";
let lastError = "";
let eventSequence = 0;
let reconnectTimer;
const events = [];

function pushEvent(event) {
  events.push({ event_id: ++eventSequence, ...event });
  if (events.length > 500) events.splice(0, events.length - 500);
}

function authenticated(request, response, next) {
  if (request.headers.authorization !== `Bearer ${apiToken}`) {
    return response.status(401).json({ ok: false, error: "Unauthorized" });
  }
  next();
}

function messageText(message) {
  const content = message?.message || {};
  return String(
    content.conversation || content.extendedTextMessage?.text ||
    content.imageMessage?.caption || content.videoMessage?.caption ||
    content.documentMessage?.caption || ""
  );
}

async function connect() {
  clearTimeout(reconnectTimer);
  connectionState = "connecting";
  const { state, saveCreds } = await useMultiFileAuthState("/data/auth");
  const { version } = await fetchLatestBaileysVersion();
  socket = makeWASocket({
    version,
    auth: state,
    browser: Browsers.windows("Ren AI"),
    printQRInTerminal: false,
    markOnlineOnConnect: false,
    syncFullHistory: false,
    generateHighQualityLinkPreview: false
  });

  socket.ev.on("creds.update", saveCreds);
  socket.ev.on("connection.update", async (update) => {
    if (update.qr) {
      qrSvg = await QRCode.toString(update.qr, {
        type: "svg", errorCorrectionLevel: "M", margin: 2,
        color: { dark: "#06111f", light: "#ffffff" }
      });
      connectionState = "waiting_for_qr";
      pushEvent({ type: "connection", state: connectionState });
    }
    if (update.connection === "open") {
      connectionState = "ready";
      qrSvg = "";
      lastError = "";
      pushEvent({ type: "connection", state: connectionState });
    }
    if (update.connection === "close") {
      const statusCode = Number(update.lastDisconnect?.error?.output?.statusCode || 0);
      const loggedOut = statusCode === DisconnectReason.loggedOut;
      connectionState = loggedOut ? "logged_out" : "disconnected";
      lastError = String(update.lastDisconnect?.error?.message || update.lastDisconnect?.error || "Disconnected").slice(0, 500);
      pushEvent({ type: "connection", state: connectionState, error: lastError });
      if (!loggedOut) reconnectTimer = setTimeout(() => connect().catch(recordStartupError), 3000);
    }
  });

  socket.ev.on("messages.upsert", ({ messages }) => {
    for (const message of messages || []) {
      const text = messageText(message);
      if (!message?.key || message.key.fromMe || !text) continue;
      pushEvent({
        type: "message",
        message_id: String(message.key.id || ""),
        from: String(message.key.remoteJid || ""),
        to: "self",
        from_me: Boolean(message.key.fromMe),
        timestamp: Number(message.messageTimestamp || Math.floor(Date.now() / 1000)),
        text: text.slice(0, 20000),
        has_media: Boolean(
          message.message?.imageMessage || message.message?.videoMessage ||
          message.message?.audioMessage || message.message?.documentMessage
        )
      });
    }
  });
}

function recordStartupError(error) {
  connectionState = "error";
  lastError = String(error?.message || error).slice(0, 500);
  console.error(lastError);
}

app.get("/health", authenticated, (_request, response) => {
  response.json({
    ok: true,
    state: connectionState,
    ready: connectionState === "ready",
    qr_available: Boolean(qrSvg),
    last_error: lastError,
    library: "@whiskeysockets/baileys@7.0.0-rc14",
    unofficial: true,
    auto_reply: false
  });
});

app.get("/pair", (_request, response) => {
  response.type("html").send(`<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="refresh" content="5"><title>Connect Ren to WhatsApp</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#06111f;color:#eaf8ff;font:16px system-ui}.card{max-width:520px;padding:28px;border:1px solid #1e5068;border-radius:18px;background:#0a1c2d;text-align:center;box-shadow:0 20px 80px #0008}svg{width:min(360px,80vw);height:auto;border-radius:12px}.warning{color:#ffd27a;font-size:14px;line-height:1.45}</style></head>
<body><main class="card"><h1>Connect WhatsApp to Ren</h1>
${qrSvg || `<p>Status: <strong>${connectionState}</strong></p><p>${connectionState === "ready" ? "Connected. You can close this page." : "Waiting for a fresh QR code. This page refreshes automatically."}</p>`}
<p>On your phone: WhatsApp &gt; Linked devices &gt; Link a device.</p>
<p class="warning">This is an unofficial WhatsApp Web connection. Use a secondary number, avoid bulk messaging, and understand that WhatsApp may restrict the account.</p>
</main></body></html>`);
});

app.get("/events", authenticated, (request, response) => {
  const after = Math.max(0, Number(request.query.after || 0));
  response.json({ ok: true, events: events.filter((item) => item.event_id > after).slice(0, 100) });
});

app.post("/send", authenticated, async (request, response) => {
  if (connectionState !== "ready" || !socket) {
    return response.status(409).json({ ok: false, error: "WhatsApp is not connected" });
  }
  const text = String(request.body?.text || "").trim();
  const rawRecipient = String(request.body?.to || "").trim();
  if (!text || text.length > 20000) {
    return response.status(400).json({ ok: false, error: "Text must contain 1 to 20,000 characters" });
  }
  if (rawRecipient.endsWith("@g.us")) {
    return response.status(400).json({ ok: false, error: "Group sending is disabled in this connector" });
  }
  const digits = rawRecipient.replace(/\D/g, "");
  const recipient = rawRecipient.endsWith("@s.whatsapp.net") ? rawRecipient : `${digits}@s.whatsapp.net`;
  if (!/^\d{7,18}@s\.whatsapp\.net$/.test(recipient)) {
    return response.status(400).json({ ok: false, error: "Use a full international phone number" });
  }
  try {
    const sent = await socket.sendMessage(recipient, { text });
    response.json({ ok: true, sent: true, to: recipient, message_id: String(sent?.key?.id || "") });
  } catch (error) {
    response.status(502).json({ ok: false, error: String(error?.message || error).slice(0, 500) });
  }
});

app.listen(port, "0.0.0.0", () => {
  console.log(`Ren WhatsApp sidecar listening on ${port}`);
  connect().catch(recordStartupError);
});

async function shutdown() {
  clearTimeout(reconnectTimer);
  try { socket?.end(undefined); } catch { }
  process.exit(0);
}
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
