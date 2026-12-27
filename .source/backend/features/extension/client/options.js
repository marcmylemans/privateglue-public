import { api, dropPinDevice, forget, pinDevice, normaliseServer, originPattern, saveSettings, settings } from "./api.js";

const form = document.getElementById("setup");
const server = document.getElementById("server");
const username = document.getElementById("username");
const error = document.getElementById("error");
const save = document.getElementById("save");
const done = document.getElementById("done");
const doneText = document.getElementById("done-text");

function fail(text) {
  error.textContent = text;
  error.hidden = false;
  save.disabled = false;
}

(async () => {
  const cfg = await settings();
  server.value = cfg.server;
  username.value = cfg.username;
  (cfg.server ? username : server).focus();
})();

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  error.hidden = true;
  done.hidden = true;
  save.disabled = true;
  let origin;
  try {
    origin = normaliseServer(server.value);
  } catch (err) {
    return fail("That is not a web address. Example: https://privateglue.home.lan");
  }
  const name = username.value.trim();
  if (!name) return fail("Enter your username.");
  // Must run straight from the click: the browser only asks during a user action.
  const granted = await chrome.permissions.request({ origins: [originPattern(origin)] });
  if (!granted) return fail("The extension needs permission to talk to your server. Try again and choose Allow.");
  const previous = await settings();
  if (previous.server !== origin || previous.username !== name) {
    const old = await pinDevice();   // still the previous server and user
    if (old) { try { await api.pinForget(old); } catch (err) { /* gone already or unreachable */ } }
    await dropPinDevice();
    await forget();
  }
  await saveSettings(origin, name);
  server.value = origin;
  try {
    const hello = await api.hello();
    doneText.textContent = `Connected to PrivateGlue ${hello.version || ""} at ${new URL(origin).host}.`.replace("  ", " ");
    done.hidden = false;
  } catch (err) {
    fail(err.message);
    return;
  }
  save.disabled = false;
});
