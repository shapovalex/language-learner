// The only module that calls fetch (AD-13).

// A failed API call, parsed from the AD-15 envelope `{error: {code, message, requestId, details?}}`.
export class ApiError extends Error {
  constructor({ status, code, message, requestId = null, details = null }) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

// What the screens show when a request never reached the server (no envelope)
export const NETWORK_FALLBACK = "LanguageLab could not reach the server.";

export function isApiError(error, code) {
  return error?.name === "ApiError" && error.code === code;
}

// An ApiError carries the envelope's fixed message (AD-15)
export function errorMessage(error) {
  return error?.name === "ApiError" ? error.message : NETWORK_FALLBACK;
}

async function toApiError(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    // Not JSON, e.g. an HTML error page from a proxy
  }
  const error = body && typeof body === "object" ? body.error : null;
  if (error && typeof error.code === "string" && typeof error.message === "string") {
    return new ApiError({
      status: response.status,
      code: error.code,
      message: error.message,
      requestId: typeof error.requestId === "string" ? error.requestId : null,
      details: error.details ?? null,
    });
  }
  return new ApiError({
    status: response.status,
    code: "internal_error",
    message: `Request failed: ${response.status}`,
  });
}

export async function request(path, options = {}, binary = false) {
  const headers = new Headers(options.headers);
  headers.set("Accept", binary ? "audio/mpeg" : "application/json");
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    throw await toApiError(response);
  }
  if (response.status === 204) return null; // No Content: nothing to parse
  return binary ? response.blob() : response.json();
}

export function getHealth() {
  return request("/api/health");
}

// What this install can do, and for whom: `{pronunciation: bool, nativeLanguage: {code, name}}`
// (Pronunciation needs Azure; the native language is NATIVE_LANGUAGE). Read once and kept, so
// every screen sees the same answer; `fresh` reads it again (after a Setup save that applied new
// settings). A failed read counts as everything available, in Russian, as before capabilities
// existed.
let capabilities = null;
export function getCapabilities({ fresh = false } = {}) {
  if (fresh) capabilities = null;
  capabilities ??= request("/api/capabilities").catch(() => ({
    pronunciation: true,
    nativeLanguage: { code: "ru", name: "Russian" },
  }));
  return capabilities;
}

// `{prefix, checks: [{id, ok}]}`, the checks in tile order (FR-5); `fullSync` last (AD-17)
export function getReadiness() {
  return request("/api/setup/readiness");
}

// `{prefix, planHash, state, items: [{action, kind, name, requiresFullSync}],
// repairs: [{key, action, kind, name, checked, ...detail}], unmanaged: [{kind, name}]}`
// (FR-6, AD-3). `repairs` are the checked opt-in repair keys: the server re-plans with them,
// and `planHash` covers the items plus those rows.
export function getPlan(repairs = []) {
  const query = new URLSearchParams(repairs.map((key) => ["repair", key])).toString();
  return request(query ? `/api/setup/plan?${query}` : "/api/setup/plan");
}

// Apply the plan the user confirmed by its hash, run to its end and verified (FR-6, AD-3):
// `{verified, planHash, discrepancies: [{action, kind, name, requiresFullSync}], fullSyncRequired}`.
// A stale hash is 409 `plan_changed`; a field change whose Sync failed is 409 `sync_required`.
// `repairs` are the checked opt-in repair keys `planHash` was read with.
export function applySetup(planHash, repairs = []) {
  return request("/api/setup/apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ planHash, repairs }),
  });
}

// `{state: "idle" | "running" | "finished", result}`: the last apply run, for a screen coming back
export function getApplyStatus() {
  return request("/api/setup/apply/status");
}

// The user uploaded in Anki Desktop after a field change: clears Full sync required (204)
export function fullSyncUploaded() {
  return request("/api/setup/full-sync/uploaded", { method: "POST" });
}

// The active `.env` as the Setup screen's Configuration section shows it: `{fields: [{key,
// secret, env, value?, set?}], suggestions: {text, speech}, path}`. A secret carries only `set`.
export function getConfig() {
  return request("/api/config");
}

// Write `values` (env key -> value; a blank secret keeps the current one) to the active `.env`.
// The provider keys apply at once; `{restartRequired}` is true when the save changed a server
// or Anki key, which apply only after a restart. A refused save is 422 `validation_failed` with
// `details.fields` naming each key, and writes nothing.
export function saveConfig(values) {
  return request("/api/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
}

// The voices `provider` (`openrouter` | `azure`) offers `language` (`en` | `fr`), for Setup's
// voice dropdowns: `{voices: [{name, locale, displayName}]}`. `model` is the OpenRouter speech
// model the form shows, saved or not (required for openrouter). Credentials are the saved
// config's. A failure is 502 `tts_failed`; `details.reason` `not_configured` comes with
// `details.keys` naming what to set and save.
export function getConfigVoices({ provider, language, model }) {
  const query = new URLSearchParams({ provider, language });
  if (model) query.set("model", model);
  return request(`/api/config/voices?${query}`);
}

// Save a Capture under the composition's CaptureId (FR-9, AD-8): 201 `{captureId, text,
// createdAt}`. A retry with the same CaptureId returns the Capture already saved (AD-20).
export function createCapture(captureId, text) {
  return request("/api/captures", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ captureId, text }),
  });
}

// Every Capture, newest first by CreatedAt (FR-10): `{captures: [{captureId, text, createdAt}]}`
export function listCaptures() {
  return request("/api/captures");
}

// One Capture, `{captureId, text, createdAt}`; 404 `not_found` when it isn't in Anki
export function getCapture(captureId) {
  return request(`/api/captures/${encodeURIComponent(captureId)}`);
}

// Delete a Capture (FR-13): 204, also for one already gone, so a retry succeeds
export function deleteCapture(captureId) {
  return request(`/api/captures/${encodeURIComponent(captureId)}`, { method: "DELETE" });
}

// A blank Draft (AD-8): 201 `{itemId}`, the ItemId the Draft carries until Save
export function blankDraft() {
  return request("/api/drafts/blank", { method: "POST" });
}

// A generated Draft (FR-14 to FR-16): `{language, category, target, generationContext}` in,
// 201 `{itemId, ...ItemContent}` out; `llm_failed` or `llm_invalid_output` when the model fails
export function generateDraft(body) {
  return request("/api/drafts/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// An Item's regenerated content, for its Preview (FR-24, AD-11): `{language, category, target,
// generationContext}` in, 200 ItemContent out, the Category's full generated model with no
// `itemId`; `llm_failed` or `llm_invalid_output` when the model fails
export function regenerateContent(body) {
  return request("/api/drafts/regenerate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// The Target's grammar verdict: `{language, category, target}` in, 200 `{correct, corrected,
// explanation}` out, `corrected` null when the Target is correct and the explanation in Russian;
// `llm_failed` or `llm_invalid_output` when the model fails. Nothing is stored
export function checkGrammar(body) {
  return request("/api/helpers/grammar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// Example sentences for a word or phrase: `{language, target, context}` in, 200 `{levels:
// [{level, sentences: [{sentence, russian}] × 5}]}` out, A1 to C2 in order; `llm_failed` or
// `llm_invalid_output` when the model fails. The context is used once, never stored
export function exampleSentences(body) {
  return request("/api/helpers/examples", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// Ten candidate examples for an Item's Example: `{language, target, context, meaning}` in,
// `meaning` the Item's Russian meaning; 200 `{sentences: [{sentence, russian}] × 10}` out;
// `llm_failed` or `llm_invalid_output` when the model fails. The context is used once, never
// stored
export function exampleChoices(body) {
  return request("/api/helpers/example-choices", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// The Russian translation of a saved Capture: `{language, target}` in, 200 `{russian}` out;
// `llm_failed` or `llm_invalid_output` when the model fails. Nothing is stored
export function translateText(body) {
  return request("/api/helpers/translate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// Save an Item (FR-20): `multipart/form-data` with the `item` JSON part, ItemContent plus
// `itemId` and `audio` (Consistency Conventions): `replace` with `audioBlob` as `audioFile`,
// `keep` or `remove` (AD-6, story 6.2) with none. An optional `exampleVoice` lets a Vocabulary
// Save make its example audio in that Voice. 200 `{itemId}`, with `exampleAudioFailed: true`
// when that audio couldn't be made (the Item is saved without it); a retry with the same
// ItemId updates the Item (AD-20). The part is a string field: a Blob would arrive as a file.
// `exampleBlob` (a Vocabulary Item's chosen example clip) goes as `exampleAudioFile` and is
// stored instead of making one
export function saveItem(lang, item, audioBlob = null, exampleBlob = null) {
  const body = new FormData();
  body.append("item", JSON.stringify(item));
  if (audioBlob) body.append("audioFile", audioBlob, "preview.mp3");
  if (exampleBlob) body.append("exampleAudioFile", exampleBlob, "example.mp3");
  return request(`/api/items/${encodeURIComponent(lang)}`, { method: "POST", body });
}

// The duplicate check before a Save (FR-19, AD-12): `{matches: [{itemId, ...ItemContent}]}`,
// the Items of `lang` and `category` whose normalized Target equals `target`'s, without the
// Draft's own `itemId`
export function findDuplicates(lang, { category, target, itemId }) {
  const params = new URLSearchParams({ category, target });
  if (itemId) params.set("itemId", itemId);
  const query = params.toString();
  return request(`/api/items/${encodeURIComponent(lang)}/duplicates?${query}`);
}

// One Item as Anki holds it now (FR-22): `{itemId, ...ItemContent, audio, exampleAudio}`,
// `audio` (Reference audio) and `exampleAudio` the managed clips' names for /api/media or null;
// 404 `not_found` when
// that Language has no Item with the ItemId
export function getItem(lang, itemId) {
  return request(`/api/items/${encodeURIComponent(lang)}/${encodeURIComponent(itemId)}`);
}

// Delete the Item and finish its media cleanup, including on retries (204).
export function deleteItem(lang, itemId) {
  return request(`/api/items/${encodeURIComponent(lang)}/${encodeURIComponent(itemId)}`, {
    method: "DELETE",
  });
}

// Exclude the Item from Pronunciation (`excluded: true`, its Pronounce Card suspended in Anki)
// or include it again (204). A flag that already matches writes nothing, so a retry is safe
export function setPronunciationExcluded(lang, itemId, excluded) {
  const path = `/api/items/${encodeURIComponent(lang)}/${encodeURIComponent(itemId)}/pronunciation`;
  return request(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ excluded }),
  });
}

// The Items of `lang`, both Categories (FR-22):
// `{items: [{itemId, ...ItemContent, hasAudio, flagged}]}`, those whose normalized Target,
// Russian meaning or an alternative contains `query` (AD-12), and with `flagged` only those with
// a flagged card in Anki. A blank `query` is not sent, and lists every Item; `flagged=true` is
// sent only when asked
export function listItems(lang, query = "", flagged = false) {
  const path = `/api/items/${encodeURIComponent(lang)}`;
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query);
  if (flagged) params.set("flagged", "true");
  const search = params.toString();
  return request(search ? `${path}?${search}` : path);
}

// Clear the Anki flag of every flagged card of the Item (204). An Item with no flagged card
// writes nothing, so a retry is safe
export function clearFlag(lang, itemId) {
  const path = `/api/items/${encodeURIComponent(lang)}/${encodeURIComponent(itemId)}/flag`;
  return request(path, { method: "DELETE" });
}

// One batch of the example audio backfill: `{voice, skip}` in, `skip` the Items earlier
// batches failed; 200 `{done, failed, remaining}` out, `remaining` the Items still waiting
export function backfillExampleAudio(lang, { voice, skip = 0 }) {
  return request(`/api/items/${encodeURIComponent(lang)}/example-audio`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice, skip }),
  });
}

// `{voices: [{name, locale, displayName}], default}`: `default` is the Language's configured
// voice, which may be missing from `voices`
export function getVoices(language) {
  return request(`/api/audio/voices?${new URLSearchParams({ language })}`);
}

export function previewAudio(body) {
  return request("/api/audio/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, true);
}

// A managed Reference clip's URL (AD-7 name from a read), for an <audio> the user starts
export function mediaUrl(name) {
  return `/api/media/${encodeURIComponent(name)}`;
}

// `{languages: [{language, items, stages, exercises, categories: [{category, items, stages,
// exercises}]}]}`: `stages` counts Items per notStarted/learning/young/mature/paused, each
// `exercises` row `{exercise, new, learning, young, mature, suspended}` counts cards
export function getProgress() {
  return request("/api/progress");
}

function pronunciationPath(lang, rest) {
  return `/api/pronunciation/${encodeURIComponent(lang)}/${rest}`;
}

// The Language's Pronunciation queue (FR-30): `{due, new, cards: [{cardId, itemId, reps,
// category, target, audio}]}`, due Cards first, then new; `audio` a managed name or null
export function getPronunciationQueue(lang) {
  return request(pronunciationPath(lang, "queue"));
}

export function assessAttempt(lang, itemId, recording, signal) {
  const body = new FormData();
  body.append("itemId", itemId);
  const extension = recording.type.startsWith("audio/mp4") ? "mp4" : "webm";
  body.append("recording", recording, `attempt.${extension}`);
  return request(pronunciationPath(lang, "attempt"), { method: "POST", body, signal });
}

// Rate one Card through Anki's scheduler (FR-34): `{cardId, reps, rating}` in, with `reps` as
// the queue read it; `{alreadyAnswered}` out. A retry with the same body answers nothing twice
// (AD-20)
export function rateCard(lang, { cardId, reps, rating }) {
  return request(pronunciationPath(lang, "rating"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cardId, reps, rating }),
  });
}

function sessionPath(lang, signal) {
  return pronunciationPath(lang, `session/${signal}`);
}

// A Pronunciation session's `start` or `end` (FR-36, AD-17): 204 at once, the Sync it asks for
// never awaited. Fire and forget: a failed signal is never shown. `keepalive` lets it outlive
// the screen that sent it
export function sessionSignal(lang, signal) {
  request(sessionPath(lang, signal), { method: "POST", keepalive: true }).catch(() => {});
}

// The same signal while the page itself goes away (`pagehide`): a beacon, else a keepalive POST
export function sessionBeacon(lang, signal) {
  const path = sessionPath(lang, signal);
  if (typeof navigator.sendBeacon === "function" && navigator.sendBeacon(path)) return;
  sessionSignal(lang, signal);
}
