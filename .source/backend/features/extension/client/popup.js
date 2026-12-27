import { api, ApiError, SignedOut, dropPinDevice, forget, pinDevice, remember, savePinDevice, session, settings, saveSettings } from "./api.js";

const view = document.getElementById("view");
const statusLine = document.getElementById("status");
const whoLine = document.getElementById("who-line");
const lockBtn = document.getElementById("lock");
const openBtn = document.getElementById("open-server");

let cfg = { server: "", username: "" };
let tab = null;             // the tab the popup was opened on
let ticket = null;          // waiting two-factor sign-in
let searchTimer = null;
let clipboardTimer = null;
const PIN_OFFER = "pinOfferDeclined";   // in chrome.storage.local: the user said "Not now"

// --- small DOM helpers (text only, never HTML from the server) ----------------------------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function show(...nodes) {
  view.replaceChildren(...nodes.flat().filter(Boolean));
}

function say(text, bad = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("bad", bad);
  statusLine.hidden = !text;
}

function host(url) {
  try { return new URL(url).host; } catch (e) { return url; }
}

function webAddress(address) {
  if (!address) return null;
  const text = /^[a-z][a-z0-9+.-]*:\/\//i.test(address) ? address : "https://" + address;
  try {
    const url = new URL(text);
    if (url.protocol !== "https:" && url.protocol !== "http:") return null;
    return url.pathname === "/" && !url.search && !url.hash ? url.origin : url.href;
  } catch (e) { return null; }
}

// Only scheme, host and port: the rest of a page address can hold private things and would
// end up in the access log of the server or of a proxy in front of it.
function siteOf(url) {
  try { return new URL(url).origin; } catch (e) { return ""; }
}

function openTab(url) {
  chrome.tabs.create({ url });
  window.close();
}

function header(signedIn) {
  const who = cfg.server ? host(cfg.server) + (cfg.username ? " · " + cfg.username : "") : "Not set up yet";
  whoLine.textContent = who;
  whoLine.title = who;
  lockBtn.hidden = !signedIn;
  openBtn.hidden = !cfg.server;
}

async function handle(error) {
  if (error instanceof SignedOut) {
    say("");
    return showLocked("You were signed out. Unlock again to go on.");
  }
  say(error.message || "Something went wrong.", true);
}

// --- screens --------------------------------------------------------------------------------

function showSetup() {
  header(false);
  show(
    el("section", {},
      el("h2", {}, "Set up"),
      el("p", {}, "Connect the extension to your PrivateGlue server once. You need its address and your username."),
      el("button", { class: "btn primary wide", type: "button", onclick: () => { chrome.runtime.openOptionsPage(); window.close(); } },
        "Set up the extension")));
}

async function showLocked(message, { password = false } = {}) {
  if (!password && await pinDevice()) return showPin(message);
  showPassword(message);
}

function showPassword(message) {
  header(false);
  ticket = null;
  const info = Boolean(message && message.startsWith("You were"));
  const error = el("p", { class: "error", hidden: !message || info }, info ? "" : (message || ""));
  const pw = el("input", { type: "password", id: "password", name: "password", autocomplete: "current-password", required: true });
  const submit = el("button", { class: "btn primary wide", type: "submit" }, "Unlock");
  const form = el("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      error.hidden = true;
      try {
        const result = await api.signIn(cfg.username, pw.value);
        pw.value = "";
        if (result.step === "code") {
          ticket = result.ticket;
          return showCode();
        }
        await remember(result.token, result.idle_seconds);
        await afterPassword();
      } catch (err) {
        error.textContent = err.message || "That did not work.";
        error.hidden = false;
        submit.disabled = false;
        pw.select();
      }
    },
  },
  el("h2", {}, "Unlock"),
  info ? el("p", { class: "note" }, message) : null,
  error,
  el("div", { class: "field" }, el("label", { for: "password" }, "Password for " + cfg.username), pw),
  submit);
  show(el("section", {}, form,
    el("div", { class: "links" },
      el("button", { type: "button", class: "link-btn", onclick: switchUser }, `Not ${cfg.username}? Sign out`),
      el("a", { href: "#", onclick: (e) => { e.preventDefault(); openTab(new URL("/login", cfg.server).href); } }, "Forgot password?"))));
  pw.focus();
}

function showCode() {
  header(false);
  const error = el("p", { class: "error", hidden: true });
  const code = el("input", { type: "text", id: "code", name: "code", inputmode: "numeric",
    autocomplete: "one-time-code", required: true, maxlength: "40", spellcheck: "false" });
  const submit = el("button", { class: "btn primary wide", type: "submit" }, "Unlock");
  show(el("section", {}, el("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      error.hidden = true;
      try {
        const result = await api.signInCode(ticket, code.value.trim());
        ticket = null;
        await remember(result.token, result.idle_seconds);
        await afterPassword();
      } catch (err) {
        if (err instanceof ApiError && err.code === "start_again") return showPassword(err.message);
        error.textContent = err.message || "That did not work.";
        error.hidden = false;
        submit.disabled = false;
        code.select();
      }
    },
  },
  el("p", { class: "step" }, "Step 2 of 2"),
  el("h2", {}, "Two-factor code"),
  error,
  el("div", { class: "field" },
    el("label", { for: "code" }, "Code from your authenticator app"), code,
    el("p", { class: "note" }, "Lost your phone? A recovery code works here too.")),
  submit),
  el("div", { class: "links" },
    el("button", { type: "button", class: "link-btn", onclick: () => showPassword() }, "Back"))));
  code.focus();
}


// --- PIN ------------------------------------------------------------------------------------

function pinInput(id, autocomplete = "off") {
  return el("input", { type: "password", id, name: id, inputmode: "numeric", autocomplete,
    required: true, minlength: "6", maxlength: "64", spellcheck: "false" });
}

function showPin(message) {
  header(false);
  ticket = null;
  const info = Boolean(message && message.startsWith("You were"));
  const error = el("p", { class: "error", hidden: !message || info }, info ? "" : (message || ""));
  const pin = pinInput("pin");
  const submit = el("button", { class: "btn primary wide", type: "submit" }, "Unlock");
  const form = el("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      error.hidden = true;
      const device = await pinDevice();
      if (!device) return showPassword();
      try {
        const result = await api.pinUnlock(device, pin.value);
        pin.value = "";
        await remember(result.token, result.idle_seconds);
        await showMain();
      } catch (err) {
        pin.value = "";
        if (err instanceof ApiError && err.code === "pin_removed") {
          await dropPinDevice();
          return showPassword(err.message);
        }
        error.textContent = err.message || "That did not work.";
        error.hidden = false;
        submit.disabled = false;
        pin.focus();
      }
    },
  },
  el("h2", {}, "Unlock"),
  info ? el("p", { class: "note" }, message) : null,
  error,
  el("div", { class: "field" }, el("label", { for: "pin" }, "PIN for " + cfg.username), pin),
  submit);
  show(el("section", {}, form,
    el("div", { class: "links" },
      el("button", { type: "button", class: "link-btn", onclick: () => showPassword() }, "Use password instead"),
      el("button", { type: "button", class: "link-btn", onclick: switchUser }, `Not ${cfg.username}? Sign out`))));
  pin.focus();
}

async function afterPassword() {
  if (await pinDevice()) return showMain();
  const { [PIN_OFFER]: declined } = await chrome.storage.local.get([PIN_OFFER]);
  if (declined) return showMain();
  showSetPin(true);
}

function showSetPin(offer) {
  header(true);
  say("");
  const error = el("p", { class: "error", hidden: true });
  const pin = pinInput("new-pin", "new-password");
  const again = pinInput("new-pin-again", "new-password");
  const submit = el("button", { class: "btn primary wide", type: "submit" }, "Set PIN");
  const form = el("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      error.hidden = true;
      if (pin.value !== again.value) {
        error.textContent = "The two PINs are not the same.";
        error.hidden = false;
        again.select();
        return;
      }
      submit.disabled = true;
      try {
        const old = await pinDevice();
        const result = await api.setPin(pin.value, old && old.id);
        await savePinDevice(result.pin_id, result.pin_secret);
        await chrome.storage.local.remove([PIN_OFFER]);
        await showMain();
        say("PIN set. Next time, unlock with it. After 30 days or 5 wrong tries you need your password again.");
      } catch (err) {
        if (err instanceof SignedOut) return handle(err);
        error.textContent = err.message || "That did not work.";
        error.hidden = false;
        submit.disabled = false;
        pin.select();
      }
    },
  },
  el("h2", {}, offer ? "Unlock faster next time" : "Set a PIN"),
  el("p", { class: "note first" }, "Set a PIN for this browser and use it instead of your password. Your server checks it, and 5 wrong tries remove it."),
  error,
  el("div", { class: "field" }, el("label", { for: "new-pin" }, "New PIN (at least 6 digits or characters)"), pin),
  el("div", { class: "field" }, el("label", { for: "new-pin-again" }, "The same PIN again"), again),
  submit);
  const notNow = async () => {
    if (offer) await chrome.storage.local.set({ [PIN_OFFER]: true });
    await showMain();
  };
  show(el("section", {}, form,
    el("div", { class: "links" },
      el("button", { type: "button", class: "link-btn", onclick: notNow }, offer ? "Not now" : "Cancel"))));
  pin.focus();
}

async function removePin() {
  const device = await pinDevice();
  if (device) { try { await api.pinForget(device); } catch (e) { /* gone already */ } }
  await dropPinDevice();
  await showMain();
  say("PIN removed. Unlock with your password from now on.");
}

async function switchUser() {
  const device = await pinDevice();
  if (device) { try { await api.pinForget(device); } catch (e) { /* gone already */ } }
  await dropPinDevice();
  try { await api.signOut(); } catch (e) { /* signed out already */ }
  await forget();
  await saveSettings(cfg.server, "");
  chrome.runtime.openOptionsPage();
  window.close();
}

// --- the main screen ---------------------------------------------------------------------

function searchBox() {
  const input = el("input", { type: "search", id: "search", placeholder: "Search logins, devices, addresses",
    "aria-label": "Search logins", autocomplete: "off", spellcheck: "false" });
  input.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => runSearch(input.value), 250);
  });
  return el("section", { class: "search" }, input);
}

let pageSection = null;
let resultsSection = null;

async function showMain() {
  header(true);
  say("");
  pageSection = el("div", {}, el("p", { class: "empty" }, "Looking for this page…"));
  resultsSection = el("div", { hidden: true });
  const box = searchBox();
  const hasPin = Boolean(await pinDevice());
  show(box, resultsSection, pageSection,
    el("p", { class: "note" }, "Fills only when you click, and only on the login's saved address. Each fill and copy shows in your activity log."),
    el("div", { class: "links" },
      hasPin
        ? el("button", { type: "button", class: "link-btn", onclick: removePin }, "Remove the PIN of this browser")
        : el("button", { type: "button", class: "link-btn", onclick: () => showSetPin(false) }, "Unlock with a PIN")));
  box.querySelector("input").focus();
  try {
    const found = await api.match(siteOf(tab && tab.url));
    renderMatch(found);
  } catch (err) {
    pageSection.replaceChildren();
    await handle(err);
  }
}

async function runSearch(text) {
  const q = text.trim();
  if (!q) {
    resultsSection.hidden = true;
    pageSection.hidden = false;
    return;
  }
  try {
    const found = await api.search(q);
    const items = found.credentials.map((c) => loginRow(c, false));
    resultsSection.replaceChildren(el("section", {},
      el("h2", {}, "Search results"),
      items.length ? items : el("p", { class: "empty" }, `No logins match “${q}”.`),
      found.more ? el("p", { class: "note" }, "Showing the first 25. Type more to narrow it down.") : null));
    resultsSection.hidden = false;
    pageSection.hidden = true;
  } catch (err) {
    await handle(err);
  }
}

function renderMatch(found) {
  if (!found.page) {
    pageSection.replaceChildren(el("section", {},
      el("p", { class: "empty" }, "This is not a web page, so there is nothing to fill. Search for a login above.")));
    return;
  }
  if (found.exact.length) {
    const devices = [...new Set(found.exact.flatMap((c) => c.devices))];
    pageSection.replaceChildren(el("section", {},
      el("h2", {}, "Matches this page"),
      el("p", { class: "ok" }, "✓ ",
        devices.length ? `This page is a saved address of ${devices.join(", ")}.` : "This page is the login's saved address."),
      found.exact.map((c, i) => loginRow(c, true, i === 0))));
    return;
  }
  if (found.warnings.length) {
    pageSection.replaceChildren(warningScreen(found.page, found.warnings[0]));
    return;
  }
  pageSection.replaceChildren(el("section", {},
    el("p", { class: "empty" }, `Fill is off: ${found.page.host} is not a saved address in PrivateGlue. Search for a login to copy its password.`)));
}

function warningScreen(page, cred) {
  const name = cred.devices.length ? cred.devices.join(", ") : cred.title;
  const saved = webAddress(cred.address) || ("https://" + cred.saved_host);
  const insecure = cred.match === "insecure";
  return el("section", {},
    el("div", { class: "warn", role: "alert" },
      el("strong", {}, "Fill is off for this page. "),
      insecure
        ? `This page uses http, but the address saved for ${name} uses https. Someone could be reading the connection.`
        : `It looks like ${name}, but the address is not the one saved for it.`),
    el("dl", { class: "facts" },
      el("dt", {}, "This page"), el("dd", {}, page.origin),
      el("dt", {}, "Saved address"), el("dd", {}, saved)),
    el("button", { class: "btn primary wide", type: "button", onclick: () => openTab(saved) }, "Go to the saved address"),
    el("div", { class: "links" },
      el("a", { href: "#", onclick: (e) => { e.preventDefault(); openTab(new URL(`/credentials/view/${cred.id}`, cfg.server).href); } },
        "The device moved? Update its address in PrivateGlue")));
}

function loginRow(c, canFill, primary = false) {
  const buttons = [
    el("button", { class: "btn", type: "button", title: "Copy username", onclick: () => copyText(c.username, "Username copied.") }, "Username"),
    el("button", { class: "btn", type: "button", title: "Copy password", onclick: () => copySecret(c, "copy_password") }, "Password"),
  ];
  if (c.has_code) {
    buttons.push(el("button", { class: "btn", type: "button", title: "Copy one-time code", onclick: () => copySecret(c, "copy_code") }, "Code"));
  }
  const web = webAddress(c.address);
  if (canFill) {
    buttons.push(el("button", { class: primary ? "btn primary" : "btn", type: "button", onclick: (e) => fill(c, e.currentTarget) }, "Fill"));
  } else if (web) {
    // Like the app's Open button. Fill happens there, after another click on the extension.
    buttons.push(el("button", { class: "btn", type: "button", title: "Open " + web + " in a new tab",
      onclick: () => openTab(web) }, "Open"));
  }
  const address = web
    ? el("a", { href: web, title: "Open in a new tab", onclick: (e) => { e.preventDefault(); openTab(web); } }, c.address)
    : c.address;
  const devices = c.devices.join(", ");
  const where = [devices, devices && address ? " · " : "", address].filter(Boolean);
  return el("div", { class: "login" },
    el("h3", {}, c.title, " ", c.username ? el("span", { class: "user" }, c.username) : null),
    el("p", { class: "where" }, where.length ? where : "\u00a0"),
    el("div", { class: buttons.length === 4 ? "actions four" : "actions" }, buttons));
}

// --- copy and fill -------------------------------------------------------------------------

async function copyText(text, message) {
  if (!text) return say("This login has no username.", true);
  await navigator.clipboard.writeText(text);
  say(message);
}

async function copySecret(c, purpose) {
  try {
    const result = await api.secret(c.id, purpose);
    const value = purpose === "copy_code" ? result.code : result.password;
    await navigator.clipboard.writeText(value);
    // Clear it again while the popup is still open. Once it closes, the browser keeps it.
    clearTimeout(clipboardTimer);
    clipboardTimer = setTimeout(() => navigator.clipboard.writeText("").catch(() => {}), 30000);
    say(purpose === "copy_code"
      ? `Code copied. It is valid for ${result.seconds_left} more seconds.`
      : "Password copied. It is cleared in 30 seconds if this stays open.");
  } catch (err) {
    await handle(err);
  }
}

// Runs inside the page. Must be self-contained: it is serialised by chrome.scripting.
function fillPage(expectedOrigin, username, password) {
  if (location.origin !== expectedOrigin) return { ok: false, reason: "moved" };
  const visible = (input) => {
    if (input.disabled || input.readOnly) return false;
    const style = getComputedStyle(input);
    const box = input.getBoundingClientRect();
    return style.visibility !== "hidden" && style.display !== "none" && box.width > 0 && box.height > 0;
  };
  const passwords = [...document.querySelectorAll("input[type=password]")].filter(visible);
  if (!passwords.length) return { ok: false, reason: "no_password_field" };
  const pass = passwords[0];
  const scope = pass.form || document;
  const textish = [...scope.querySelectorAll("input")].filter((i) =>
    visible(i) && ["text", "email", "tel", ""].includes((i.getAttribute("type") || "").toLowerCase()));
  // The username field: the last text field before the password field.
  let user = null;
  for (const input of textish) {
    if (input.compareDocumentPosition(pass) & Node.DOCUMENT_POSITION_FOLLOWING) user = input;
  }
  const set = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    input.focus();
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };
  if (user && username) set(user, username);
  set(pass, password);
  pass.focus();
  return { ok: true, user: !!(user && username) };
}

async function fill(c, button) {
  button.disabled = true;
  try {
    const result = await api.secret(c.id, "fill", tab.url);
    const [run] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: fillPage,
      args: [result.origin, result.username, result.password],
    });
    const outcome = run && run.result;
    if (outcome && outcome.ok) {
      say(outcome.user ? "Filled the username and password. Press Log in on the page." : "Filled the password. Press Log in on the page.");
    } else if (outcome && outcome.reason === "moved") {
      say("The page changed address before the fill, so nothing was filled. Open the extension again.", true);
    } else {
      say("No password field on this page. Use Password to copy it instead.", true);
    }
  } catch (err) {
    if (err instanceof ApiError && err.code === "not_this_page") return say(err.message, true);
    if (!(err instanceof ApiError) && !(err instanceof SignedOut)) return say("This page can't be filled by an extension. Use Password to copy it instead.", true);
    await handle(err);
  } finally {
    button.disabled = false;
  }
}

// --- start ------------------------------------------------------------------------------------

lockBtn.addEventListener("click", async () => {
  try { await api.signOut(); } catch (e) { /* already signed out */ }
  await forget();
  showLocked();
});
openBtn.addEventListener("click", () => openTab(cfg.server));

(async () => {
  cfg = await settings();
  // ?tab=<id> lets the automated tests open this page in a tab of its own.
  const forced = Number(new URLSearchParams(location.search).get("tab"));
  if (forced) tab = await chrome.tabs.get(forced);
  else [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!cfg.server || !cfg.username) return showSetup();
  const permitted = await chrome.permissions.contains({ origins: [new URL(cfg.server).origin + "/*"] });
  if (!permitted) return showSetup();
  if (await session()) return showMain();
  showLocked();
})();
