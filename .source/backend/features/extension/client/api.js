// Talking to the user's own PrivateGlue server, and what the extension remembers.
//
// Kept in chrome.storage.local (on disk): the server address and the username, and when a PIN
// is set, this browser's PIN record id and its random secret. That secret is useless without the
// PIN, and the PIN is only checked by the server, which removes it after 5 wrong tries.
// Kept in chrome.storage.session (memory only, gone when the browser closes): the sign-in token
// and when it was last used. Passwords are never stored: they are fetched for one fill or copy.

export class SignedOut extends Error {}
export class ApiError extends Error {
  constructor(message, code, status) { super(message); this.code = code; this.status = status; }
}

export async function settings() {
  const s = await chrome.storage.local.get(["server", "username"]);
  return { server: s.server || "", username: s.username || "" };
}

export async function saveSettings(server, username) {
  await chrome.storage.local.set({ server, username });
}

export function normaliseServer(text) {
  let value = (text || "").trim();
  if (!value) return "";
  if (!/^https?:\/\//i.test(value)) value = "https://" + value;
  const url = new URL(value);   // throws on rubbish
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new Error("not a web address");
  return url.origin;
}

export function originPattern(server) {
  return new URL(server).origin + "/*";
}

export async function pinDevice() {
  const { server, username } = await settings();
  const { pin } = await chrome.storage.local.get(["pin"]);
  if (!pin || pin.server !== server || pin.username !== username) return null;
  return pin;
}

export async function savePinDevice(id, secret) {
  const { server, username } = await settings();
  await chrome.storage.local.set({ pin: { id, secret, server, username } });
}

export async function dropPinDevice() {
  await chrome.storage.local.remove(["pin"]);
}

export async function session() {
  const s = await chrome.storage.session.get(["token", "lastUsed", "idleSeconds"]);
  if (!s.token) return null;
  const idle = (s.idleSeconds || 1800) * 1000;
  if (!s.lastUsed || Date.now() - s.lastUsed > idle) {
    await forget();
    return null;
  }
  return s;
}

export async function remember(token, idleSeconds) {
  await chrome.storage.session.set({ token, idleSeconds, lastUsed: Date.now() });
}

export async function forget() {
  await chrome.storage.session.remove(["token", "lastUsed", "idleSeconds", "ticket"]);
}

async function call(path, { method = "GET", body = null, query = null, auth = true } = {}) {
  const { server } = await settings();
  if (!server) throw new ApiError("Set up the extension first.", "not_set_up", 0);
  const url = new URL("/api/extension" + path, server);
  if (query) for (const [k, v] of Object.entries(query)) url.searchParams.set(k, v);
  const headers = { Accept: "application/json" };
  let token = null;
  if (auth) {
    const s = await session();
    if (!s) throw new SignedOut();
    token = s.token;
    headers.Authorization = "Bearer " + token;
  }
  if (body !== null) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(url, {
      method, headers, body: body === null ? undefined : JSON.stringify(body),
      credentials: "omit", cache: "no-store", redirect: "error",
    });
  } catch (e) {
    throw new ApiError(`Can't reach ${new URL(server).host}. Check that it is running and that this browser trusts its certificate.`, "unreachable", 0);
  }
  if (response.status === 204) return null;
  let data = null;
  try { data = await response.json(); } catch (e) { data = null; }
  if (response.status === 401 && auth) {
    await forget();
    throw new SignedOut();
  }
  if (!response.ok) {
    if (response.status === 404 && (!data || data.error === "not_found") && path === "/hello") {
      throw new ApiError("This server does not have the browser extension turned on (BROWSER_EXTENSION=on), or it is not PrivateGlue.", "off", 404);
    }
    throw new ApiError((data && data.message) || `The server answered ${response.status}.`, data && data.error, response.status);
  }
  if (auth && token) await chrome.storage.session.set({ lastUsed: Date.now() });
  return data;
}

export const api = {
  hello: () => call("/hello", { auth: false }),
  signIn: (username, password) => call("/signin", { method: "POST", auth: false, body: { username, password } }),
  signInCode: (ticket, code) => call("/signin/code", { method: "POST", auth: false, body: { ticket, code } }),
  signOut: () => call("/signout", { method: "POST", body: {} }),
  match: (url) => call("/match", { query: { url } }),
  search: (q) => call("/search", { query: { q } }),
  setPin: (pin, replace) => call("/pin", { method: "POST", body: { pin, replace: replace || "" } }),
  pinUnlock: (device, pin) => call("/pin/unlock", { method: "POST", auth: false,
    body: { pin_id: device.id, pin_secret: device.secret, pin } }),
  pinForget: (device) => call("/pin/forget", { method: "POST", auth: false,
    body: { pin_id: device.id, pin_secret: device.secret } }),
  secret: (credentialId, purpose, url) =>
    call("/secret", { method: "POST", body: { credential_id: credentialId, purpose, url: url || "" } }),
};
