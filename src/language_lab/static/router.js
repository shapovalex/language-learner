// Client-side routing for the shell (AD-13): History API, the Main nav and Menu sheet,
// the per-Language Items / Pronunciation nav, mounting one screen module at a time, the
// unsaved-changes guard on every way off a dirty screen, and the one-shot flash (story 1.7).
// Capabilities (/api/capabilities) are read before the first render, and again by
// `refreshCapabilities()` after a Setup save applies new provider keys: without Pronunciation
// (no Azure), the Language nav has no Pronunciation segment and `/<lang>/pronunciation` shows a
// "not available" note instead of the screen. They also carry the native language, published
// through native-language.js before the first render and on each refresh.
// A screen's `mount` returns its unmount function (or `{unmount}`). One that also carries
// `update(params)`, on that function or that object, stays mounted while the route moves
// within it (`/captures` ↔ `/captures/<id>`), so its unsaved state survives and no unsaved
// alert is asked (story 3.2). A Draft is the exception: it lives only at its route
// (`/captures/<id>/new`, or `/captures/make/draft` with no Capture; AD-13), so any move off that
// path asks about it (story 4.1).
// `confirmDestructive` is the delete confirmation (S-Delete, story 3.3): a sibling of the
// unsaved alert that shares only its focus cycling, so Capture and Item delete both use it.

import { getCapabilities } from "./api.js";
import { languageName } from "./catalog.js";
import { setNativeLanguage } from "./native-language.js";

// A path segment, percent-decoded; kept as it is when it isn't valid percent-encoding
function decoded(segment) {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

const ROUTES = [
  [/^\/captures$/, "captures", () => ({})],
  // The Make an Item pane and Draft for the compose text, with no Capture, and the Example
  // sentences pane: before the CaptureId routes, which never read "make" or "examples" as a
  // CaptureId
  [/^\/captures\/make$/, "captures", () => ({ make: true })],
  [/^\/captures\/make\/draft$/, "captures", () => ({ make: true, draft: true })],
  [/^\/captures\/examples$/, "captures", () => ({ examples: true })],
  [
    /^\/captures\/(?!(?:make|examples)(?:\/|$))([^/]+)$/,
    "captures",
    (m) => ({ captureId: decoded(m[1]) }),
  ],
  [
    /^\/captures\/(?!(?:make|examples)\/)([^/]+)\/new$/,
    "captures",
    (m) => ({ captureId: decoded(m[1]), draft: true }),
  ],
  [/^\/(en|fr)\/items$/, "items", (m) => ({ lang: m[1] })],
  [/^\/(en|fr)\/items\/([^/]+)$/, "item-detail", (m) => ({ lang: m[1], itemId: decoded(m[2]) })],
  [/^\/(en|fr)\/pronunciation$/, "pronunciation", (m) => ({ lang: m[1] })],
  [/^\/progress$/, "progress", () => ({})],
  [/^\/setup$/, "setup", () => ({})],
  [/^\/help(?:\/([^/]+))?\/?$/, "help", (m) => ({ topic: m[1] ? decoded(m[1]) : null })],
];

const FALLBACK_PATH = "/captures";
const WIDE = "(min-width: 600px)";

let main;
let screenRoot;
let languageNav = null;
let unmountScreen = null;
let mountedName = null; // the mounted screen's route name
let updateScreen = null; // its `update(params)`, when it keeps its mount within its routes
let renderToken = 0;

let menuButton;
let menuSheet;
let scrim;
let menuRows = [];

// Unsaved-changes guard: null, or { kind, count, target } from the mounted screen
let dirty = null;
let currentPath = null;
let pendingAnswer = null; // the open alert's answer, shared by every leave asked meanwhile
let resolveAlert = null;
let alertReturnFocus = null;
let leaveSeq = 0;

let alertDialog;
let alertBody;
let alertButtons = [];
let keepButton;

// Destructive confirmation: null, or { resolve, reject, trigger, action, busy } while open
let confirmState = null;
let confirmDialog;
let confirmTitle;
let confirmBody;
let confirmButton;
let confirmCancel;
let confirmButtons = [];

// What this install can do, from /api/capabilities: read in start() and refreshCapabilities()
let capabilities = { pronunciation: true };
const PRONUNCIATION_OFF_TITLE = "Pronunciation isn't available";
const PRONUNCIATION_OFF =
  "Pronunciation assessment needs Azure Speech. Add an Azure Speech key and region on the Setup screen, under Configuration, and save.";

// Flash: handed over by navigate(path, { flash }), shown once on the next screen
let pendingFlash = null;
let flashBanner = null;

function matchRoute(path) {
  for (const [pattern, name, toParams] of ROUTES) {
    const match = pattern.exec(path);
    if (match) return { name, params: toParams(match) };
  }
  return null;
}

// "captures", "en", "fr", "progress", "setup" or "help": the Main nav area a route belongs to
function areaOf(route) {
  return route.params.lang ?? route.name;
}

function markCurrent(links, isCurrent) {
  for (const link of links) {
    if (isCurrent(link)) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }
}

function markCurrentArea(area) {
  markCurrent(document.querySelectorAll("a[data-area]"), (link) => link.dataset.area === area);
}

// Tab and Shift+Tab move focus round `items` only, entering at the first or last.
// Any modifiers: WebKit reaches buttons and links with Alt+Tab
function cycleFocus(event, items) {
  event.preventDefault();
  const index = items.indexOf(document.activeElement);
  const step = event.shiftKey ? -1 : 1;
  const next =
    index === -1
      ? event.shiftKey
        ? items.length - 1
        : 0
      : (index + step + items.length) % items.length;
  items[next].focus();
}

// A detail screen (Item detail) has its back link instead (S-ItemDetail)
function renderLanguageNav(route) {
  const { lang } = route.params;
  if (!lang || route.name === "item-detail") {
    languageNav?.remove();
    languageNav = null;
    return;
  }
  if (!languageNav || languageNav.dataset.lang !== lang) {
    languageNav?.remove();
    languageNav = document.createElement("nav");
    languageNav.className = "segmented-control";
    languageNav.dataset.lang = lang;
    languageNav.setAttribute("aria-label", languageName(lang));
    const sections = [["items", "Items"]];
    if (capabilities.pronunciation) sections.push(["pronunciation", "Pronunciation"]);
    for (const [section, label] of sections) {
      const link = document.createElement("a");
      link.className = "segment";
      link.href = `/${lang}/${section}`;
      link.dataset.section = section;
      link.textContent = label;
      languageNav.append(link);
    }
    main.prepend(languageNav);
  }
  markCurrent(languageNav.querySelectorAll("a"), (link) => link.dataset.section === route.name);
}

async function render() {
  const route = matchRoute(location.pathname);
  if (!route) {
    history.replaceState(null, "", FALLBACK_PATH);
    return render();
  }
  const token = ++renderToken;
  currentPath = location.pathname;
  const flash = pendingFlash;
  pendingFlash = null;
  flashBanner?.remove();
  flashBanner = null;
  if (route.name === mountedName && updateScreen) {
    // Within the mounted screen: it stays, and so does its dirty state
    updateScreen(route.params);
    if (flash) showFlash(flash);
    return;
  }
  // Every completed navigation leaves the dirty state behind with the screen that set it
  setDirty(null);

  if (unmountScreen) {
    unmountScreen();
    unmountScreen = null;
  }
  mountedName = null;
  updateScreen = null;
  markCurrentArea(areaOf(route));
  renderLanguageNav(route);

  if (route.name === "pronunciation" && !capabilities.pronunciation) {
    const note = document.createElement("section");
    note.className = "pronunciation-unavailable";
    const title = document.createElement("h1");
    title.className = "review-title";
    title.textContent = PRONUNCIATION_OFF_TITLE;
    const body = document.createElement("p");
    body.className = "make-item-hint";
    body.textContent = PRONUNCIATION_OFF;
    note.append(title, body);
    screenRoot.replaceChildren(note);
    unmountScreen = () => screenRoot.replaceChildren();
    mountedName = route.name;
    if (flash) showFlash(flash);
    return;
  }

  let screen;
  try {
    screen = await import(`./screens/${route.name}.js`);
  } catch {
    // A network blip, or a stale versioned asset after a server upgrade
    if (token !== renderToken) return;
    const alert = document.createElement("p");
    alert.setAttribute("role", "alert");
    alert.textContent = "LanguageLab could not load this screen. Reload the page.";
    screenRoot.replaceChildren(alert);
    return;
  }
  // A later navigation started while the module loaded: only the latest render mounts
  if (token !== renderToken) return;
  const mounted = screen.mount(screenRoot, route.params);
  unmountScreen = typeof mounted === "function" ? mounted : mounted.unmount;
  updateScreen = mounted.update ?? null;
  mountedName = route.name;
  if (flash) showFlash(flash);
}

function showFlash(message) {
  flashBanner = document.createElement("p");
  flashBanner.className = "success-banner";
  flashBanner.setAttribute("role", "status");
  flashBanner.textContent = message;
  main.prepend(flashBanner);
}

// Unsaved-changes guard

function onBeforeUnload(event) {
  event.preventDefault();
  event.returnValue = "";
}

export function setDirty(state) {
  dirty = state ?? null;
  if (dirty) {
    window.addEventListener("beforeunload", onBeforeUnload);
  } else {
    window.removeEventListener("beforeunload", onBeforeUnload);
  }
}

function describeLoss({ kind, count, target }) {
  if (kind === "draft") return "This Draft isn't saved.";
  if (kind === "capture") return "This Capture isn't saved.";
  return `${count} unsaved ${count === 1 ? "change" : "changes"} to “${target}”`;
}

function openAlert(trigger) {
  alertBody.textContent = describeLoss(dirty);
  alertReturnFocus = trigger;
  return new Promise((resolve) => {
    resolveAlert = resolve;
    alertDialog.showModal();
    keepButton.focus();
  });
}

// The one place the alert answers: its buttons, Esc, and a close the browser forces
function answerAlert(discard) {
  const resolve = resolveAlert;
  if (!resolve) return;
  resolveAlert = null;
  if (alertDialog.open) alertDialog.close();
  if (discard) setDirty(null);
  const trigger = alertReturnFocus;
  alertReturnFocus = null;
  if (trigger?.isConnected && trigger.checkVisibility?.() !== false) trigger.focus();
  // Settle now, not on the async close event, so a leave right after this one asks afresh
  pendingAnswer = null;
  resolve(discard);
}

function onAlertKeydown(event) {
  // Keep focus on Discard / Keep editing
  if (event.key === "Tab") cycleFocus(event, alertButtons);
}

function setUpAlert() {
  alertDialog = document.getElementById("unsaved-alert");
  alertBody = document.getElementById("unsaved-alert-body");
  alertButtons = [...alertDialog.querySelectorAll("button")];
  keepButton = alertDialog.querySelector('button[value="keep"]');

  for (const button of alertButtons) {
    button.addEventListener("click", () => answerAlert(button.value === "discard"));
  }
  // Esc is Keep editing
  alertDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    answerAlert(false);
  });
  // A close the browser forces counts as Keep editing. The close event is queued, so it can
  // arrive after the alert reopened for the next leave: that one is not answered by it.
  alertDialog.addEventListener("close", () => {
    if (!alertDialog.open) answerAlert(false);
  });
  alertDialog.addEventListener("keydown", onAlertKeydown);
}

function ask(trigger) {
  if (!dirty) return Promise.resolve(true);
  pendingAnswer ??= openAlert(trigger);
  return pendingAnswer;
}

// Destructive confirmation (S-Delete)

// Opens the confirmation for `trigger`'s action. Delete permanently runs `action` (async) while
// the dialog stays open and busy, and resolves true once it succeeds, or rejects with its
// failure; Cancel, Esc and a browser back resolve false. Focus returns to `trigger` on close.
export function confirmDestructive({ title, body, confirmLabel, trigger = null, action }) {
  if (confirmState) return Promise.resolve(false);
  confirmTitle.textContent = title;
  // Strings stay plain text; structured content is built by the caller with safe DOM APIs.
  confirmBody.replaceChildren(body);
  confirmButton.textContent = confirmLabel;
  return new Promise((resolve, reject) => {
    confirmState = { resolve, reject, trigger, action, busy: false };
    setConfirmBusy(false);
    confirmDialog.showModal();
    confirmCancel.focus();
  });
}

// Both buttons are disabled while the action runs; their labels stay
function setConfirmBusy(busy) {
  for (const button of confirmButtons) button.disabled = busy;
}

// Closes the dialog and returns focus; the state is handed back for the caller to settle
function finishConfirm() {
  const state = confirmState;
  confirmState = null;
  setConfirmBusy(false);
  if (confirmDialog.open) confirmDialog.close();
  const trigger = state.trigger;
  if (trigger?.isConnected && trigger.checkVisibility?.() !== false) trigger.focus();
  return state;
}

function cancelConfirm() {
  if (!confirmState || confirmState.busy) return;
  finishConfirm().resolve(false);
}

async function runConfirm() {
  const state = confirmState;
  if (!state || state.busy) return;
  state.busy = true;
  setConfirmBusy(true);
  try {
    await state.action();
  } catch (error) {
    finishConfirm();
    state.reject(error);
    return;
  }
  finishConfirm();
  state.resolve(true);
}

function setUpConfirm() {
  confirmDialog = document.getElementById("confirm-dialog");
  confirmTitle = document.getElementById("confirm-dialog-title");
  confirmBody = document.getElementById("confirm-dialog-body");
  confirmButtons = [...confirmDialog.querySelectorAll("button")];
  confirmButton = confirmDialog.querySelector('button[value="confirm"]');
  confirmCancel = confirmDialog.querySelector('button[value="cancel"]');

  confirmButton.addEventListener("click", runConfirm);
  confirmCancel.addEventListener("click", cancelConfirm);
  // Esc is Cancel, and does nothing while the action runs
  confirmDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    cancelConfirm();
  });
  // A close the browser forces is Cancel; while the action runs the dialog stays up
  confirmDialog.addEventListener("close", () => {
    if (!confirmState || confirmDialog.open) return;
    if (confirmState.busy) {
      confirmDialog.showModal();
    } else {
      cancelConfirm();
    }
  });
  confirmDialog.addEventListener("keydown", (event) => {
    if (event.key === "Tab") cycleFocus(event, confirmButtons);
  });
}

// Resolves true when the screen may be left: clean, or the user chose Discard. Never navigates.
export function confirmLeave() {
  return ask(null);
}

// Whether `path` is a route of the mounted screen that keeps its mount (no leave to ask about)
function staysOnScreen(path) {
  return updateScreen !== null && matchRoute(path)?.name === mountedName;
}

// Whether moving to `path` loses the dirty state: leaving the screen, or a Draft's route
function losesDirty(path) {
  if (!dirty) return false;
  return dirty.kind === "draft" ? path !== currentPath : !staysOnScreen(path);
}

// Swap the current URL for `path` without a render, for a screen that shows `path`'s content
// already (a Draft route with no Draft in memory shows its Capture)
export function redirect(path) {
  history.replaceState(null, "", path);
  currentPath = location.pathname;
}

async function go(path, { flash, trigger } = {}) {
  if (confirmState?.busy) return;
  cancelConfirm();
  if (path === location.pathname) return;
  if (losesDirty(path)) {
    const seq = ++leaveSeq;
    // Only the latest leave asked while the alert was open goes ahead on Discard
    if (!(await ask(trigger)) || seq !== leaveSeq) return;
  }
  pendingFlash = flash ?? null;
  history.pushState(null, "", path);
  render();
}

export function navigate(path, { flash } = {}) {
  return go(path, { flash });
}

async function onPopState() {
  closeMenu();
  if (confirmState?.busy) {
    // The confirmed action is in flight: stay, so its outcome shows where it was asked
    history.pushState(null, "", currentPath);
    return;
  }
  cancelConfirm();
  if (location.pathname !== currentPath && losesDirty(location.pathname)) {
    // Put the dirty screen's URL back (this drops the entry history just moved off), then ask
    history.pushState(null, "", currentPath);
    // The alert is already asking about another leave: this one is undone, that one stands
    if (pendingAnswer) return;
    const seq = ++leaveSeq;
    // Discard cleared the dirty state, so this back is a clean one; a later leave wins
    if ((await ask(null)) && seq === leaveSeq) history.back();
    return;
  }
  render();
}

function onLinkClick(event) {
  if (
    event.defaultPrevented ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  ) {
    return;
  }
  const link = event.target instanceof Element ? event.target.closest('a[href^="/"]') : null;
  if (!link || (link.target && link.target !== "_self") || link.hasAttribute("download")) return;
  const url = new URL(link.href);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/static/")) return;

  event.preventDefault();
  let trigger = link;
  if (menuSheet.contains(link)) {
    closeMenu();
    trigger = menuButton;
  }
  go(url.pathname, { trigger });
}

// Menu sheet (phone)

function isMenuOpen() {
  return !menuSheet.hidden;
}

function openMenu() {
  menuSheet.hidden = false;
  scrim.hidden = false;
  main.inert = true;
  menuButton.setAttribute("aria-expanded", "true");
  const current = menuRows.find((row) => row.getAttribute("aria-current") === "page");
  (current ?? menuRows[0]).focus();
}

function closeMenu() {
  if (!isMenuOpen()) return;
  menuSheet.hidden = true;
  scrim.hidden = true;
  main.inert = false;
  menuButton.setAttribute("aria-expanded", "false");
  menuButton.focus();
}

function onMenuKeydown(event) {
  if (!isMenuOpen()) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeMenu();
    return;
  }
  if (event.key === "Tab") cycleFocus(event, menuRows);
}

function setUpMenu() {
  menuButton = document.querySelector(".menu-button");
  menuSheet = document.getElementById("menu-sheet");
  scrim = document.querySelector(".scrim");
  menuRows = [...menuSheet.querySelectorAll("a")];

  menuButton.addEventListener("click", () => (isMenuOpen() ? closeMenu() : openMenu()));
  scrim.addEventListener("click", closeMenu);
  document.addEventListener("keydown", onMenuKeydown);
  // The sheet only exists below the breakpoint
  window.matchMedia(WIDE).addEventListener("change", (event) => {
    if (event.matches) closeMenu();
  });
}

// Read the capabilities again (a Setup save applied new provider keys) and rebuild the
// Language nav, so Pronunciation appears or goes without a reload
export async function refreshCapabilities() {
  capabilities = await getCapabilities({ fresh: true });
  setNativeLanguage(capabilities.nativeLanguage);
  if (!main) return;
  languageNav?.remove();
  languageNav = null;
  const route = matchRoute(location.pathname);
  if (route) renderLanguageNav(route);
}

export async function start() {
  capabilities = await getCapabilities();
  setNativeLanguage(capabilities.nativeLanguage);
  main = document.getElementById("app");
  screenRoot = document.createElement("div");
  screenRoot.className = "screen";
  main.replaceChildren(screenRoot);

  setUpMenu();
  setUpAlert();
  setUpConfirm();
  document.addEventListener("click", onLinkClick);
  window.addEventListener("popstate", onPopState);
  render();
}
