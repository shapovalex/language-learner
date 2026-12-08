// Item detail, editable (S-ItemDetail; FR-22, FR-23; story 5.1). params are { lang, itemId }.
// Every mount reads the Item from Anki (AD-13), so a value edited in Anki shows the next time;
// nothing from the Items list or an earlier editor is reused. The editor shows the Category's
// fields, the Draft editor's own (make-item.js), and edits stay local until "Save changes"
// (FR-18, NFR-4). The unsaved chip and the router's unsaved alert count the fields that differ
// from the loaded values; back to the loaded values is clean again.
//
// Save changes is the existing Save, POST /api/items/<lang>, under the loaded ItemId with
// `audio: "keep"`, so it updates that note in place (AD-20). A changed Target is first checked
// for duplicates, this Item left out: a match opens the duplicate sheet, whose Cancel keeps the
// edits, Create anyway saves under this ItemId, and Open existing goes, once the router's
// unsaved alert allows, to the match. A failed Save keeps the edits and the dirty state, with an
// inline alert; Save changes again retries the same ItemId.
//
// Regenerate (FR-24, story 5.2) asks POST /api/drafts/regenerate with the edit buffer's Target
// and the Item's Language and Category, never the ItemId, and takes only its group: the Russian
// meaning and alternatives, the Vocabulary example and its translation, or the Sentence Note. The
// group's compare pair shows Current over (or beside) the Preview; Use preview copies the group
// into the edit buffer and Keep current drops the Preview. Neither writes: only Save changes does
// (NFR-4), and it never sends an open Preview. An open Preview counts as one unsaved change for
// the chip and the router's unsaved alert. One regeneration runs at a time; a failed one shows
// its alert with Try again in its group and leaves the buffer as it was, and a reply arriving
// after the screen is gone opens nothing. Previews stay open across a Save and compare against
// the new Current. Delete permanently removes the persisted Item, with a reusable confirmation;
// cancellation and failures keep this buffer and every Preview.
//
// The Vocabulary example group is the exception: "Regenerate example" opens a choices panel
// instead of a compare pair. It shows the current Example, an optional context (used once,
// never saved) and Generate, which asks POST /api/helpers/example-choices with the buffer's
// Target, the Item's Language, the context and the buffer's Russian meaning; the context stays
// in the box while the panel is open. The ten sentence/Russian pairs it answers are listed, each
// with "Use this example", which puts the pair into the edit buffer and closes the panel; Keep
// current closes it with the buffer as it was. A failure shows the same alert as the other
// groups, whose Try again asks again with the panel's current context and the buffer's Target
// and meaning. A listed answer counts as one unsaved change, like an open Preview; nothing is
// written until Save changes, whose `exampleVoice` remakes the example audio. The panel's DOM is
// example-choices.js, shared with the Draft editor; its state and focus stay here.
//
// Reference audio (FR-23, story 6.2) is a card after the fields. The current clip plays from
// /api/media/<audio> of this mount's read, never autoplaying; a clip that fails to load leaves
// the card without a player and the edits unaffected. Voice changes only write voice-pref.js;
// only "Regenerate audio" (or "Preview" when there is no audio) synthesizes, via 6.1's Preview,
// and writes nothing. Its compare pair offers Keep current / Use preview; "Remove audio" marks a
// pending removal that "Keep audio" undoes. The offered clip, the accepted one and the removal
// each count as one unsaved change and live only in screen memory. Save changes sends the
// intent (`replace` with the accepted Blob, `remove`, else `keep`) with the edits in one Save;
// a failed Save keeps them, so a retry resends the same bytes under the same ItemId. A buffer
// Target that differs from the remaining clip's Target warns "Audio no longer matches the
// text." without blocking Save. Blob URLs are revoked when replaced, discarded or left behind.
//
// A Vocabulary Item has an Example audio card after it (plan item-example-and-capture-
// improvements): the saved clip of the read's `exampleAudio`, and "Regenerate example audio",
// which previews the buffer's Example in the Reference audio card's Voice. Keep current / Use new
// work like Reference audio's pair, and the offered and accepted clips each count as one unsaved
// change. Save changes uploads the accepted clip as `exampleAudioFile` only while it speaks the
// Example being saved (else `exampleVoice` decides); it then becomes the current clip. A Save that
// changed the Example without one re-reads the Item for its new clip. A blank Example disables
// the card with "Add an example to make its audio."
//
// Pronunciation is a card after Reference audio (and Example audio): "Practise pronunciation", checked unless the
// read says `pronunciationExcluded`. A toggle writes at once through PUT
// /api/items/<lang>/<itemId>/pronunciation (its Pronounce Card suspended or not in Anki, AD-13),
// never through the Save buffer, so it is no unsaved change. The checkbox shows the new state,
// disabled, while the write runs; a failure puts it back with an inline alert whose Try again
// sends the same change. Without Pronunciation (capabilities: no Azure) the card isn't shown.
//
// Flagged Items: when the read says `flagged` (a card of the Item carries a flag in Anki), a
// "Flagged in Anki" notice with a "Clear flag" button sits before the Pronunciation card. Clear
// flag writes at once through DELETE /api/items/<lang>/<itemId>/flag (every flagged card set to
// flag 0 in Anki), never through the Save buffer, and Save never clears it. The button is
// disabled while the write runs; success hides the notice, a failure keeps it with an inline
// alert whose Try again clears again.

import {
  clearFlag,
  deleteItem,
  errorMessage,
  exampleChoices,
  findDuplicates,
  getCapabilities,
  getItem,
  isApiError,
  regenerateContent,
  saveItem,
  setPronunciationExcluded,
} from "../api.js";
import { categoryName, languageName } from "../catalog.js";
import { exampleChoicesPanel } from "../example-choices.js";
import { nativeLanguage } from "../native-language.js";
import { alertBox, element, skeleton, tryAgain } from "../dom.js";
import {
  loadVoices as loadVoiceList,
  releasePlayer,
  requestPreview,
  voicePicker,
} from "../reference-audio.js";
import { confirmDestructive, confirmLeave, navigate, setDirty } from "../router.js";
import {
  EXAMPLE_AUDIO_FAILED,
  duplicateSheet,
  editorFields,
  generatedValues,
  itemPart,
  saveBlocker,
  saveFailure,
} from "./make-item.js";

const LOADING = "Loading Item…";
const NOT_IN_ANKI = "This Item isn't in Anki.";
const SAVE_CHANGES = "Save changes";
const WRITING_PREVIEW = "Writing a Preview…";
const CURRENT = "Current";
const PREVIEW_NOT_SAVED = "Preview · not saved";
const KEEP_CURRENT = "Keep current";
const USE_PREVIEW = "Use preview";
const NOT_REGENERATED = "Couldn't regenerate";
const MODEL_UNREACHABLE = ["Couldn't reach the model", "Your Item is unchanged."];
const INVALID_TWICE = "The model's answer failed the checks twice. Your Item is unchanged.";
const EMPTY = "—";

// The regenerable groups: the buffer keys each takes from the reply, the field its slot follows,
// and the Categories that have it. Built when a detail renders: the meaning's name is the
// native language's ("Ukrainian meaning")
const groups = () => [
  {
    key: "russian",
    name: `${nativeLanguage().name} meaning`,
    button: `Regenerate ${nativeLanguage().name} meaning`,
    fields: ["russian", "alternatives"],
    after: "alternatives",
    categories: ["vocabulary", "sentence"],
  },
  {
    key: "example",
    name: "Example",
    button: "Regenerate example",
    fields: ["example", "exampleRussian"],
    after: "exampleRussian",
    categories: ["vocabulary"],
    choices: true, // a list of ten to pick from, not a compare pair
  },
  {
    key: "note",
    name: "Note",
    button: "Regenerate Note",
    fields: ["note"],
    after: "note",
    categories: ["sentence"],
  },
];

// Changed fields, plus one per open Preview (EXPERIENCE.md "Unsaved … Preview") and one per
// pending audio state (offered, accepted, removal)
function unsavedCount(values, loaded, previews, audioPending = 0) {
  const changed = Object.keys(loaded).filter((key) => values[key] !== loaded[key]).length;
  return changed + Object.keys(previews).length + audioPending;
}

const REGENERATE_AUDIO = "Regenerate audio";
const PREVIEW_AUDIO = "Preview";
const MAKING_AUDIO = "Making audio…";
const REMOVE_AUDIO = "Remove audio";
const KEEP_AUDIO = "Keep audio";
const REMOVAL_NOTE = "Audio will be removed when you save.";
const STALE_AUDIO = "Audio no longer matches the text.";
const TTS_FAILED = "Couldn't make the audio. Current audio is unchanged.";
const MEDIA_FAILED = "Couldn't load the saved audio.";
let compareIds = 0; // unique ids for the audio compare headings
const CHOICES_CONTEXT_ID = "item-example-context";
const FLAGGED = "Flagged in Anki";
const FLAGGED_HINT = "Fix what you flagged while reviewing, then clear the flag.";
const CLEAR_FLAG = "Clear flag";
const PRACTISE = "Practise pronunciation";
const PRACTISE_HINT = "Unchecked, this Item's Pronounce Card stays out of Pronunciation practice.";
const AUDIO_COMPARE_HINT = "The old audio is removed only after Save succeeds.";
const REGENERATE_EXAMPLE_AUDIO = "Regenerate example audio";
const PREVIEW_EXAMPLE_AUDIO = "Preview example audio";
const USE_NEW = "Use new";
const NO_EXAMPLE = "Add an example to make its audio.";
const STALE_EXAMPLE_AUDIO = "Audio no longer matches the example.";
const EXAMPLE_MEDIA_FAILED = "Couldn't load the saved example audio.";

// The Item's Reference audio card (story 6.2). `values()` is the edit buffer, `busy()` whether
// a Save or Delete runs, `changed()` reports a pending-state change to the screen. State stays
// in this closure: `current` ({url, target, blob?}: the saved clip, a /api/media URL or, after a
// replace Save, the accepted Blob's URL), `offered` and `accepted` ({blob, url, target}) and
// `removing`. Players are kept per URL, so a re-render moves them without stopping playback.
// `onVoices()` runs once the Voices have loaded.
//
// With `example`, it is the Vocabulary Item's Example audio card instead: no Voice picker (it
// speaks the buffer's Example in `voice()`, the Reference audio card's Voice), no Remove, and
// "Use new" for the offered clip; `target` is then the saved clip's Example. A blank Example
// disables it with "Add an example to make its audio."
function itemAudioCard({
  language, audioName, target, values, busy, changed,
  example = false, voice: exampleVoice = null, onVoices = null,
}) {
  // The text the card speaks: the buffer's Example, or its Target
  const text = () => (example ? values().example ?? "" : values().target);
  const name = example ? "Example audio" : "Reference audio";
  const state = {
    voices: [], voice: null, loading: true, voiceError: false,
    previewing: false, previewError: false, sequence: 0, disposed: false,
    current: audioName ? { url: `/api/media/${encodeURIComponent(audioName)}`, target } : null,
    currentFailed: false, offered: null, accepted: null, removing: false,
  };
  const players = new Map(); // url -> <audio>
  const card = element(
    "section", `reference-audio ${example ? "item-example-audio" : "item-reference-audio"}`,
  );
  card.setAttribute("aria-label", name);
  const heading = element("h2", "make-item-heading", name);
  const body = element("div", "reference-audio-body");
  card.append(heading, body);
  let stale = null; // the stale row, updated on every edit
  let empty = null; // the example card's "Add an example" hint, updated on every edit
  let controls = []; // buttons whose disabled state follows busy/previewing
  let nodes = {}; // this render's focus targets: regenerate, remove, keepAudio, compare, retry

  function remaining() {
    if (state.removing) return null;
    return state.accepted ?? state.current;
  }

  function release(clip) {
    if (!clip) return;
    const audio = players.get(clip.url);
    if (audio) {
      releasePlayer(audio);
      players.delete(clip.url);
    }
    if (clip.blob) URL.revokeObjectURL(clip.url);
  }

  function button(label, action, className = "button button-secondary") {
    const node = element("button", className, label);
    node.type = "button";
    node.addEventListener("click", action);
    controls.push(node);
    return node;
  }

  function player(clip, label) {
    const wrap = element("div", "reference-audio-clip");
    let audio = players.get(clip.url);
    if (!audio) {
      audio = element("audio");
      audio.controls = true;
      audio.preload = clip.blob ? "auto" : "metadata";
      audio.src = clip.url;
      if (clip === state.current && !clip.blob) {
        audio.addEventListener("error", () => {
          if (state.disposed || state.current !== clip) return;
          state.currentFailed = true;
          players.delete(clip.url);
          render();
        });
      }
      players.set(clip.url, audio);
    }
    audio.setAttribute("aria-label", label);
    wrap.append(audio);
    return wrap;
  }

  function currentPlayer() {
    const clip = remaining();
    if (!clip) return null;
    if (clip === state.current && state.currentFailed) {
      return element("p", "make-item-hint", example ? EXAMPLE_MEDIA_FAILED : MEDIA_FAILED);
    }
    return player(clip, clip === state.accepted ? "Play new audio" : "Play current audio");
  }

  function render() {
    if (state.disposed) return;
    controls = [];
    nodes = {};
    body.replaceChildren();
    if (!example) body.append(...voicePicker(state, language, loadVoices));

    const hasAudio = Boolean(state.current || state.accepted);
    const regenerateRow = element("div", "reference-audio-actions");
    const idle = example
      ? hasAudio ? REGENERATE_EXAMPLE_AUDIO : PREVIEW_EXAMPLE_AUDIO
      : hasAudio ? REGENERATE_AUDIO : PREVIEW_AUDIO;
    const regenerate = button(state.previewing ? MAKING_AUDIO : idle, preview);
    if (state.previewing) regenerate.setAttribute("aria-busy", "true");
    regenerate.dataset.role = "regenerate";
    nodes.regenerate = regenerate;
    regenerateRow.append(regenerate);
    if (remaining() && !example) {
      nodes.remove = button(REMOVE_AUDIO, removeAudio, "button-link");
      regenerateRow.append(nodes.remove);
    }
    stale = element("p", "reference-audio-stale", example ? STALE_EXAMPLE_AUDIO : STALE_AUDIO);
    regenerateRow.append(stale);
    empty = example ? element("p", "make-item-hint", NO_EXAMPLE) : null;
    if (empty) regenerateRow.append(empty);

    if (state.offered) {
      const pair = element("section", "compare-pair reference-audio-compare");
      pair.setAttribute("role", "group");
      const title = element("h3", "compare-title", `${name} · compare`);
      title.id = `compare-audio-${++compareIds}`;
      title.tabIndex = -1;
      nodes.compare = title;
      pair.setAttribute("aria-labelledby", title.id);
      const panes = element("div", "compare-panes");
      const now = element("div", "compare-pane compare-current");
      now.append(element("span", "compare-label", CURRENT));
      now.append(currentPlayer() ?? element("p", "compare-secondary", "No audio"));
      const offered = element("div", "compare-pane compare-preview");
      offered.append(
        element("span", "compare-label", PREVIEW_NOT_SAVED),
        player(state.offered, "Play audio preview"),
      );
      panes.append(now, offered);
      const actions = element("div", "compare-actions");
      actions.append(
        button(KEEP_CURRENT, keepCurrent),
        button(example ? USE_NEW : USE_PREVIEW, usePreview, "button button-soft"),
      );
      pair.append(
        title,
        panes,
        element("p", "make-item-hint", AUDIO_COMPARE_HINT),
        actions,
      );
      body.append(regenerateRow, pair);
    } else {
      const clip = currentPlayer();
      if (clip) body.append(clip);
      body.append(regenerateRow);
      if (state.accepted) {
        body.append(element("p", "make-item-hint", "New audio · saved when you save."));
      }
    }
    if (state.removing) {
      const row = element("div", "reference-audio-removal");
      row.append(element("p", "reference-audio-removal-note", REMOVAL_NOTE));
      nodes.keepAudio = button(KEEP_AUDIO, keepAudio, "button-link");
      row.append(nodes.keepAudio);
      body.append(row);
    }
    if (state.previewError) {
      nodes.retry = tryAgain(preview);
      body.append(alertBox("reference-audio-error", TTS_FAILED, nodes.retry));
    }
    refresh();
  }

  // Stale warning and disabled states: run on every edit, without rebuilding the players
  function refresh() {
    if (state.disposed) return;
    const clip = remaining();
    if (stale) stale.hidden = !clip || clip.target === text();
    if (empty) empty.hidden = Boolean(text().trim());
    const blocked = busy() || state.previewing;
    for (const node of controls) {
      if (node.dataset.role === "regenerate") {
        // The in-flight button stays focusable, marked busy and aria-disabled (preview()
        // refuses re-entry)
        if (state.previewing) {
          node.disabled = false;
          node.setAttribute("aria-disabled", "true");
          continue;
        }
        node.disabled = busy() || !voiceNow() || !text().trim()
          || (!example && state.loading);
      } else {
        node.disabled = blocked;
      }
    }
  }

  // Report a pending-state change, then focus `key` of the re-rendered card (the pressed
  // control is gone), as the text groups do
  function settle(key) {
    changed();
    if (!state.disposed) nodes[key]?.focus();
  }

  function loadVoices() {
    return loadVoiceList(state, language, () => {
      render();
      if (!state.loading) onVoices?.();
    });
  }

  // The Voice a Preview speaks in: the card's own, or the Reference audio card's
  function voiceNow() {
    return example ? exampleVoice?.() ?? null : state.voice;
  }

  // The only synthesis: the buffer's Target (or Example) in the Voice, kept in memory (NFR-4)
  async function preview() {
    const spoken = text();
    const voice = voiceNow();
    if (state.previewing || busy() || !voice || !spoken.trim()) return;
    state.previewing = true;
    state.previewError = false;
    render();
    nodes.regenerate?.focus();
    try {
      const blob = await requestPreview(state, { language, voice, target: spoken });
      if (!blob) return;
      release(state.offered);
      state.offered = { blob, target: spoken, url: URL.createObjectURL(blob) };
    } catch {
      state.previewError = true;
    }
    state.previewing = false;
    render();
    settle(state.previewError ? "retry" : "compare");
  }

  function keepCurrent() {
    release(state.offered);
    state.offered = null;
    render();
    settle("regenerate");
  }

  function usePreview() {
    if (!state.offered) return;
    release(state.accepted);
    state.accepted = state.offered;
    state.offered = null;
    state.removing = false;
    render();
    settle("regenerate");
  }

  function removeAudio() {
    release(state.accepted);
    state.accepted = null;
    state.removing = Boolean(state.current);
    render();
    settle(state.removing ? "keepAudio" : "regenerate");
  }

  function keepAudio() {
    state.removing = false;
    render();
    settle("remove");
  }

  render();
  if (!example) loadVoices();
  return {
    card,
    render,
    refresh,
    // Unsaved changes the card holds: one each for the offered clip, accepted clip, removal
    pending: () => Number(Boolean(state.offered)) + Number(Boolean(state.accepted))
      + Number(state.removing),
    intent: () => (state.accepted ? "replace" : state.removing ? "remove" : "keep"),
    blob: () => state.accepted?.blob ?? null,
    // The accepted clip's text (the Target or Example it speaks), else null
    acceptedText: () => state.accepted?.target ?? null,
    voice: () => state.voice,
    // Whether a saved clip is shown (an accepted one aside)
    hasCurrent: () => Boolean(state.current),
    // Drop the accepted clip: a Save withheld it, so it is no longer an unsaved change
    dropAccepted() {
      if (state.disposed || !state.accepted) return;
      release(state.accepted);
      state.accepted = null;
      render();
    },
    // The saved clip is now `audioName` (a /api/media name, or null) for `spoken`: a Save
    // remade or dropped it
    reset(audioName, spoken) {
      if (state.disposed) return;
      release(state.current);
      state.current = audioName
        ? { url: `/api/media/${encodeURIComponent(audioName)}`, target: spoken }
        : null;
      state.currentFailed = false;
      render();
    },
    // A successful Save of `intent`: the accepted clip becomes Current, or the clip is gone
    saved(intent) {
      if (state.disposed) return;
      if (intent === "replace" && state.accepted) {
        release(state.current);
        state.current = state.accepted;
        state.currentFailed = false;
        state.accepted = null;
      } else if (intent === "remove") {
        release(state.current);
        state.current = null;
        state.currentFailed = false;
        state.removing = false;
      }
      render();
    },
    dispose() {
      state.disposed = true;
      for (const clip of [state.current, state.accepted, state.offered]) release(clip);
      for (const audio of players.values()) {
        audio.pause();
        audio.removeAttribute("src");
      }
      players.clear();
      state.current = state.accepted = state.offered = null;
    },
  };
}

// [title, body] of a failed regeneration: the Draft's copy (captures.js), for an Item
function regenerationFailure(error) {
  if (isApiError(error, "llm_failed")) return MODEL_UNREACHABLE;
  if (isApiError(error, "llm_invalid_output")) return [NOT_REGENERATED, INVALID_TWICE];
  return [NOT_REGENERATED, errorMessage(error)];
}

// One pane's lines: the group's first field, then the rest muted (alternatives one per line)
function paneLines(group, groupValues) {
  const [first, ...rest] = group.fields;
  const lines = [element("p", "compare-main", groupValues[first] || EMPTY)];
  for (const key of rest) {
    const text = groupValues[key].split("\n").filter((line) => line.trim()).join("; ");
    if (text) lines.push(element("p", "compare-secondary", text));
  }
  return lines;
}

function comparePane(className, label, lines) {
  const pane = element("div", `compare-pane ${className}`);
  pane.append(element("span", "compare-label", label), ...lines);
  return pane;
}

function unsavedLabel(count) {
  return `${count} unsaved ${count === 1 ? "change" : "changes"}`;
}

export function mount(root, params) {
  const { lang, itemId } = params;
  let mounted = true;
  // The Item as last read or saved, its field values, and the edit buffer
  let item = null;
  let loadedValues = null;
  let values = null;
  let busy = false;
  let error = null;
  let exampleWarning = false; // the last Save couldn't make the example audio
  let deleteError = null;
  let createdAnyway = null; // the Target Create anyway accepted, which skips the check
  let sheet = null;
  let previews = {}; // group key -> the Preview's values for that group's fields
  let regenerating = null; // the group key whose regeneration is in flight
  let regenError = null; // {group, error} of the last failed regeneration
  // The example group's open choices panel: {context, busy, error, result, token}
  let choices = null;
  let choiceTokens = 0;
  let currentInputs = null; // the rendered inputs, to keep focus across a re-render
  let audioCard = null; // the Reference audio card, built once per read
  let exampleCard = null; // a Vocabulary Item's Example audio card, built once per read
  let pronunciationAvailable = true; // from /api/capabilities: Pronunciation needs Azure
  let excluded = false; // the Item's Pronounce Card is suspended, as last read or written
  let practising = null; // the Practise pronunciation value being written, else null
  let pronunciationError = null; // {practise, error} of the last failed write
  let flagged = false; // a card of the Item carries an Anki flag, as last read or cleared
  let clearing = false; // the Clear flag write is running
  let flagError = null; // the last failed Clear flag write's error

  const screen = element("div", "item-detail");
  const back = element("a", "back-link", `‹ ${languageName(lang)} Items`);
  back.href = `/${lang}/items`;
  const body = element("div", "item-detail-body");
  screen.append(back, body);
  root.replaceChildren(screen);

  function syncDirty() {
    const audioPending = (audioCard?.pending() ?? 0) + (exampleCard?.pending() ?? 0);
    const count = unsavedCount(values, loadedValues, previews, audioPending)
      + Number(Boolean(choices?.result));
    setDirty(count ? { kind: "item", count, target: item.target } : null);
    return count;
  }

  function renderEditor({ focus = null } = {}) {
    // The focused field stays focused across a re-render, e.g. while a Preview arrives; it wins
    // over a regeneration's focus target, so typing is not interrupted
    let keepField = null;
    if (currentInputs) {
      const active = document.activeElement;
      keepField = Object.keys(currentInputs).find((key) => currentInputs[key] === active) ?? null;
      if (keepField) {
        const { selectionStart, selectionEnd } = active;
        keepField = { key: keepField, selectionStart, selectionEnd };
      }
    }
    // The choices panel's context, typed into while a re-render lands, keeps focus too
    let keepContext = null;
    const typing = document.activeElement;
    if (typing?.id === CHOICES_CONTEXT_ID && body.contains(typing)) {
      keepContext = { selectionStart: typing.selectionStart, selectionEnd: typing.selectionEnd };
    }

    const form = element("form", "draft-editor item-editor");
    form.setAttribute("aria-label", "Item");
    form.noValidate = true;

    const header = element("header", "item-detail-header");
    const title = element("h1", "item-detail-title", values.target);
    title.tabIndex = -1;
    const chip = element("span", "chip chip-accent item-detail-unsaved");
    header.append(
      title,
      element("span", "chip item-detail-category", categoryName(item.category)),
      chip,
    );

    const { fields, inputs } = editorFields(item.category, values, {
      busy,
      language: lang,
      onChange: (key) => {
        if (key === "target") title.textContent = values.target;
        refresh();
      },
    });
    currentInputs = inputs;

    const regenerateButtons = [];
    const retryButtons = [];
    const focusTargets = {};
    for (const group of groups()) {
      if (!group.categories.includes(item.category)) continue;
      const built = regenerateSlot(group);
      regenerateButtons.push(built.button);
      if (built.retry) retryButtons.push(built.retry);
      if (built.generate) retryButtons.push(built.generate);
      focusTargets[group.key] = built;
      inputs[group.after].parentElement.after(built.slot);
    }

    const alertSlot = element("div", "draft-alert-slot");
    if (error) {
      const [alertTitle, alertBody] = saveFailure(error);
      alertSlot.append(
        alertBox(
          "draft-alert",
          element("p", "compose-alert-title", alertTitle),
          element("p", "draft-alert-body", alertBody),
        ),
      );
    }
    if (exampleWarning) {
      const warning = element("div", "inline-alert-warning draft-alert");
      warning.setAttribute("role", "status");
      warning.append(element("p", "draft-alert-body", EXAMPLE_AUDIO_FAILED));
      alertSlot.append(warning);
    }
    if (deleteError) {
      const unreachable = isApiError(deleteError, "anki_unavailable");
      alertSlot.append(
        alertBox(
          "item-delete-alert",
          element(
            "p", "compose-alert-title",
            unreachable ? "Not deleted — Anki isn't reachable" : "Not deleted",
          ),
          element(
            "p", "draft-alert-body",
            unreachable
              ? "Make sure Anki Desktop is open on the computer running LanguageLab, then try again."
              : errorMessage(deleteError),
          ),
        ),
      );
    }

    const actions = element("div", "draft-actions");
    const reason = element("p", "draft-reason");
    const save = element("button", "button button-primary", SAVE_CHANGES);
    save.type = "submit";
    const remove = element("button", "button-destructive-text", "Delete");
    remove.type = "button";
    remove.disabled = busy;
    remove.addEventListener("click", () => onDelete(remove));
    actions.append(remove, reason, save);

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!save.disabled) saveChanges();
    });
    const flag = flagCard();
    const pronunciation = pronunciationAvailable ? pronunciationCard() : null;
    form.append(header, fields, audioCard.card);
    if (exampleCard) form.append(exampleCard.card);
    if (flag) form.append(flag.card);
    if (pronunciation) form.append(pronunciation.card);
    form.append(alertSlot, actions);
    body.replaceChildren(form);
    audioCard.render();
    exampleCard?.render();

    function refresh() {
      audioCard.refresh();
      exampleCard?.refresh();
      const count = syncDirty();
      chip.textContent = count ? unsavedLabel(count) : "";
      chip.hidden = count === 0;
      const why = saveBlocker(values);
      reason.textContent = why ?? "";
      reason.hidden = why === null;
      save.disabled = why !== null || busy;
      const blocked = busy || regenerating !== null || !values.target.trim();
      for (const button of [...regenerateButtons, ...retryButtons]) {
        // The in-flight group's button stays focusable, marked busy and aria-disabled
        if (button.getAttribute("aria-busy") === "true") continue;
        button.disabled = blocked;
      }
    }

    refresh();
    if (focus === "title") title.focus();
    if (focus === "save") save.focus();
    if (focus === "delete") remove.focus();
    if (focus === "pronunciation") (pronunciation?.retry ?? pronunciation?.box)?.focus();
    if (focus === "flag") (flag ? flag.retry ?? flag.button : pronunciation?.box ?? save).focus();
    if (focus !== null && !focus.group) keepField = keepContext = null;
    if (focus?.group && !keepField && !keepContext) {
      const target = focusTargets[focus.group]?.[focus.part];
      target?.focus();
    }
    if (keepContext && !keepField) {
      const context = body.querySelector(`#${CHOICES_CONTEXT_ID}`);
      if (context) {
        context.focus();
        context.setSelectionRange(keepContext.selectionStart, keepContext.selectionEnd);
      }
    }
    if (keepField) {
      const input = inputs[keepField.key];
      input.focus();
      try {
        input.setSelectionRange(keepField.selectionStart, keepField.selectionEnd);
      } catch {
        // Not every input type keeps a selection
      }
    }
  }

  // The flag notice of a flagged Item: Clear flag, and the alert of a failed write; else null
  function flagCard() {
    if (!flagged) return null;
    const card = element("section", "item-flag");
    card.setAttribute("aria-label", "Flag");
    const text = element("div", "item-flag-text");
    text.append(
      element("p", "item-flag-title", FLAGGED),
      element("p", "item-flag-hint", FLAGGED_HINT),
    );
    const button = element("button", "button button-secondary", CLEAR_FLAG);
    button.type = "button";
    button.dataset.control = "clear-flag";
    button.disabled = busy || clearing;
    button.addEventListener("click", () => onClearFlag());
    const row = element("div", "item-flag-row");
    row.append(text, button);
    card.append(row);
    if (clearing) card.setAttribute("aria-busy", "true");
    let retry = null;
    if (flagError) {
      const unreachable = isApiError(flagError, "anki_unavailable");
      retry = tryAgain(() => onClearFlag());
      retry.disabled = busy || clearing;
      card.append(
        alertBox(
          "item-flag-alert",
          element(
            "p", "compose-alert-title",
            unreachable ? "Flag not cleared — Anki isn't reachable" : "Flag not cleared",
          ),
          element(
            "p", "draft-alert-body",
            unreachable
              ? "Make sure Anki Desktop is open on the computer running LanguageLab, then try again."
              : errorMessage(flagError),
          ),
          retry,
        ),
      );
    }
    return { card, button, retry };
  }

  // Clear flag: written at once, outside the Save buffer
  async function onClearFlag() {
    if (busy || clearing || !item) return;
    clearing = true;
    flagError = null;
    renderEditor();
    try {
      await clearFlag(lang, itemId);
    } catch (failure) {
      if (!mounted) return;
      clearing = false;
      flagError = failure;
      renderEditor({ focus: flagFocus() });
      return;
    }
    if (!mounted) return;
    clearing = false;
    flagged = false;
    renderEditor({ focus: flagFocus() });
  }

  // Back to the flag notice (or, once it is gone, the Pronunciation checkbox) only when focus
  // is still there or was dropped by the disabled button
  function flagFocus() {
    const active = document.activeElement;
    if (!active || active === document.body) return "flag";
    return body.querySelector(".item-flag")?.contains(active) ? "flag" : null;
  }

  // The Pronunciation card: the checkbox, and the alert of a failed write
  function pronunciationCard() {
    const card = element("section", "item-pronunciation");
    card.setAttribute("aria-label", "Pronunciation");
    const label = element("label", "item-pronunciation-label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.dataset.control = "practise";
    box.checked = practising ?? !excluded;
    box.disabled = busy || practising !== null;
    box.addEventListener("change", () => setPractise(box.checked));
    const text = element("span", "item-pronunciation-text", PRACTISE);
    text.append(element("span", "item-pronunciation-hint", PRACTISE_HINT));
    label.append(box, text);
    card.append(element("h2", "make-item-heading", "Pronunciation"), label);
    if (practising !== null) card.setAttribute("aria-busy", "true");
    let retry = null;
    if (pronunciationError) {
      const { practise, error: failure } = pronunciationError;
      const unreachable = isApiError(failure, "anki_unavailable");
      retry = tryAgain(() => setPractise(practise));
      retry.disabled = busy;
      card.append(
        alertBox(
          "item-pronunciation-alert",
          element(
            "p", "compose-alert-title",
            unreachable ? "Not changed — Anki isn't reachable" : "Not changed",
          ),
          element(
            "p", "draft-alert-body",
            unreachable
              ? "Make sure Anki Desktop is open on the computer running LanguageLab, then try again."
              : errorMessage(failure),
          ),
          retry,
        ),
      );
    }
    return { card, box, retry };
  }

  // Practise pronunciation toggled: written at once, outside the Save buffer
  async function setPractise(practise) {
    if (busy || practising !== null || !item) return;
    practising = practise;
    pronunciationError = null;
    renderEditor();
    try {
      await setPronunciationExcluded(lang, itemId, !practise);
    } catch (failure) {
      if (!mounted) return;
      practising = null;
      pronunciationError = { practise, error: failure };
      renderEditor({ focus: pronunciationFocus() });
      return;
    }
    if (!mounted) return;
    excluded = !practise;
    practising = null;
    renderEditor({ focus: pronunciationFocus() });
  }

  // Back to the Pronunciation card only when focus is still there (or was dropped by the
  // disabled checkbox), so a field the user moved to keeps it
  function pronunciationFocus() {
    const active = document.activeElement;
    if (!active || active === document.body) return "pronunciation";
    return body.querySelector(".item-pronunciation")?.contains(active) ? "pronunciation" : null;
  }

  async function onDelete(trigger) {
    if (busy || !item) return;
    const content = document.createDocumentFragment();
    content.append(
      document.createTextNode(
        "This permanently removes the Item and its 4 Cards from Anki, with their review history:",
      ),
    );
    const cards = element("ul");
    for (const name of ["Understand", "Produce", "Write", "Pronounce"]) {
      cards.append(element("li", "", name));
    }
    content.append(cards, element("p", "", "There is no undo."));
    try {
      const deleted = await confirmDestructive({
        title: `Delete “${item.target}”?`,
        body: content,
        confirmLabel: "Delete permanently",
        trigger,
        action: async () => {
          busy = true;
          deleteError = null;
          renderEditor();
          await deleteItem(lang, itemId);
        },
      });
      if (!deleted) {
        // A regeneration may have replaced the original trigger while the dialog was open.
        if (mounted) body.querySelector(".button-destructive-text")?.focus();
        return;
      }
    } catch (failure) {
      if (!mounted) return;
      busy = false;
      deleteError = failure;
      renderEditor({ focus: "delete" });
      return;
    }
    if (!mounted) return;
    setDirty(null);
    navigate(`/${lang}/items`);
  }

  // A group's Regenerate button, then its loading state, failure alert or compare pair; the
  // example group's button opens its choices panel instead
  function regenerateSlot(group) {
    const slot = element("div", "regenerate-slot");
    const row = element("div", "regenerate-row");
    const button = element("button", "button-link", group.button);
    button.type = "button";
    if (regenerating === group.key && !group.choices) {
      button.setAttribute("aria-busy", "true");
      button.setAttribute("aria-disabled", "true");
    }
    button.addEventListener("click", () =>
      group.choices ? openChoices(group) : regenerate(group));
    row.append(button);
    slot.append(row);
    const built = { slot, button, retry: null, heading: null, generate: null, context: null };
    if (group.choices) {
      if (choices) slot.append(choicesPanel(group, built));
      return built;
    }

    if (regenerating === group.key) {
      slot.append(skeleton(WRITING_PREVIEW));
    } else if (regenError?.group === group.key) {
      const [alertTitle, alertBody] = regenerationFailure(regenError.error);
      built.retry = tryAgain(() => regenerate(group));
      slot.append(
        alertBox(
          "regenerate-alert",
          element("p", "compose-alert-title", alertTitle),
          element("p", "draft-alert-body", alertBody),
          built.retry,
        ),
      );
    } else if (previews[group.key]) {
      const pair = element("section", "compare-pair");
      pair.setAttribute("role", "group");
      const heading = element("h2", "compare-title", `${group.name} · compare`);
      heading.id = `compare-${group.key}-${itemId}`;
      heading.tabIndex = -1;
      pair.setAttribute("aria-labelledby", heading.id);
      built.heading = heading;

      const panes = element("div", "compare-panes");
      panes.append(
        comparePane("compare-current", CURRENT, paneLines(group, values)),
        comparePane("compare-preview", PREVIEW_NOT_SAVED, paneLines(group, previews[group.key])),
      );

      const actions = element("div", "compare-actions");
      const keep = element("button", "button button-secondary", KEEP_CURRENT);
      keep.type = "button";
      keep.disabled = busy; // a choice made during a Save would be lost when it lands
      keep.addEventListener("click", () => keepCurrent(group));
      const use = element("button", "button button-soft", USE_PREVIEW);
      use.type = "button";
      use.disabled = busy;
      use.addEventListener("click", () => usePreview(group));
      actions.append(keep, use);

      pair.append(heading, panes, actions);
      slot.append(pair);
    }
    return built;
  }

  // The example group's choices panel (example-choices.js): the current Example, the context and
  // Generate, then the loading state, the failure alert with Try again, or the ten pairs
  function choicesPanel(group, built) {
    const parts = exampleChoicesPanel(choices, {
      title: `${group.name} · choose`,
      headingId: `choices-${group.key}-${itemId}`,
      contextId: CHOICES_CONTEXT_ID,
      current: comparePane("compare-current", CURRENT, paneLines(group, values)),
      failure: regenerationFailure,
      locked: busy,
      onGenerate: generateChoices,
      onUse: chooseExample,
      onKeep: () => closeChoices(group),
    });
    Object.assign(built, {
      heading: parts.heading,
      context: parts.context,
      generate: parts.generate,
      retry: parts.retry,
    });
    return parts.panel;
  }

  // Regenerate example: open the choices panel, or go to it when it's open
  function openChoices(group) {
    if (busy || regenerating !== null || !values?.target.trim()) return;
    if (!choices) choices = { context: "", busy: false, error: null, result: null };
    renderEditor({ focus: { group: group.key, part: "context" } });
  }

  // Generate: the buffer's Target and Russian meaning, with the panel's context
  function generateChoices() {
    if (!choices || choices.busy || busy || regenerating !== null) return;
    if (!values.target.trim()) return;
    runChoices({
      language: lang,
      target: values.target,
      context: choices.context,
      meaning: values.russian ?? "",
    });
  }

  // Ask for `request`'s ten examples (Try again builds a new one from the panel's context). One
  // regeneration runs at a time, and a reply for a closed panel or a left screen opens nothing
  async function runChoices(request) {
    if (!choices || busy || regenerating !== null) return;
    const token = ++choiceTokens;
    Object.assign(choices, { token, busy: true, error: null, result: null });
    regenerating = "example";
    renderEditor({ focus: { group: "example", part: "generate" } });
    let result = null;
    let failure = null;
    try {
      result = await exampleChoices(request);
    } catch (error) {
      failure = error;
    }
    if (!mounted || choices?.token !== token) return;
    regenerating = null;
    choices.busy = false;
    if (failure) {
      choices.error = failure;
      renderEditor({ focus: { group: "example", part: "retry" } });
      return;
    }
    choices.result = result;
    renderEditor({ focus: { group: "example", part: "heading" } });
  }

  // Use this example: the pair into the edit buffer, nothing written (NFR-4)
  function chooseExample(sentence, russian) {
    if (busy || !choices) return;
    values.example = sentence;
    values.exampleRussian = russian;
    choices = null;
    renderEditor({ focus: { group: "example", part: "button" } });
  }

  // Keep current: the panel goes (an answer still on its way is dropped), the buffer stays
  function closeChoices(group) {
    if (choices?.busy) regenerating = null;
    choices = null;
    renderEditor({ focus: { group: group.key, part: "button" } });
  }

  // Ask for the group's Preview with the buffer's Target; only one runs at a time
  async function regenerate(group) {
    if (busy || regenerating !== null || !values?.target.trim()) return;
    regenerating = group.key;
    if (regenError?.group === group.key) regenError = null;
    renderEditor({ focus: { group: group.key, part: "button" } });
    let reply;
    try {
      reply = await regenerateContent({
        language: lang,
        category: item.category,
        target: values.target,
      });
    } catch (failure) {
      if (!mounted) return;
      regenerating = null;
      regenError = { group: group.key, error: failure };
      delete previews[group.key];
      renderEditor({ focus: { group: group.key, part: "retry" } });
      return;
    }
    if (!mounted) return;
    regenerating = null;
    if (regenError?.group === group.key) regenError = null;
    const offered = generatedValues({ ...reply, category: item.category });
    previews[group.key] = Object.fromEntries(group.fields.map((key) => [key, offered[key]]));
    renderEditor({ focus: { group: group.key, part: "heading" } });
  }

  // Use preview: the group into the edit buffer, nothing written (NFR-4)
  function usePreview(group) {
    const preview = previews[group.key];
    if (!preview) return;
    Object.assign(values, preview);
    delete previews[group.key];
    renderEditor({ focus: { group: group.key, part: "button" } });
  }

  // Keep current: the Preview goes, the buffer stays
  function keepCurrent(group) {
    delete previews[group.key];
    renderEditor({ focus: { group: group.key, part: "button" } });
  }

  async function load() {
    body.replaceChildren(skeleton(LOADING));
    let read;
    try {
      [read, { pronunciation: pronunciationAvailable }] = await Promise.all([
        getItem(lang, itemId),
        getCapabilities(),
      ]);
    } catch (failure) {
      if (!mounted) return;
      if (isApiError(failure, "not_found")) {
        body.replaceChildren(element("p", "item-detail-empty", NOT_IN_ANKI));
        return;
      }
      body.replaceChildren(
        alertBox(
          "item-detail-alert",
          element("p", "item-detail-alert-body", errorMessage(failure)),
          tryAgain(load),
        ),
      );
      return;
    }
    if (!mounted) return;
    item = read;
    excluded = read.pronunciationExcluded === true;
    flagged = read.flagged === true;
    loadedValues = generatedValues(read);
    values = { ...loadedValues };
    audioCard = itemAudioCard({
      language: lang,
      audioName: read.audio ?? null,
      target: read.target,
      values: () => values,
      busy: () => busy,
      changed: () => renderEditor(),
      onVoices: () => exampleCard?.refresh(),
    });
    exampleCard = read.category === "vocabulary"
      ? itemAudioCard({
        language: lang,
        audioName: read.exampleAudio ?? null,
        target: read.example ?? "",
        values: () => values,
        busy: () => busy,
        changed: () => renderEditor(),
        example: true,
        voice: () => audioCard.voice(),
      })
      : null;
    renderEditor();
  }

  // Save changes: the duplicate check first when the Target changed, then the Save
  async function saveChanges() {
    if (busy || !values) return;
    busy = true;
    error = null;
    exampleWarning = false;
    renderEditor();
    const part = itemPart({ category: item.category, itemId: item.itemId, values });
    part.audio = audioCard.intent();
    // The card's Voice makes the example audio when the Example changed or has none
    const voice = audioCard.voice();
    if (item.category === "vocabulary" && voice) part.exampleVoice = voice;
    const audioBlob = part.audio === "replace" ? audioCard.blob() : null;
    // An accepted example clip goes only while it speaks the Example being saved; otherwise
    // `exampleVoice` decides, as without one
    const exampleBlob = exampleCard && exampleCard.acceptedText() === part.example
      && part.example.trim() && part.exampleRussian.trim()
      ? exampleCard.blob()
      : null;
    if (part.target !== item.target && part.target !== createdAnyway) {
      let matches;
      try {
        ({ matches } = await findDuplicates(lang, {
          category: item.category,
          target: part.target,
          itemId: item.itemId,
        }));
      } catch (failure) {
        if (!mounted) return;
        busy = false;
        error = failure;
        renderEditor({ focus: "save" });
        return;
      }
      if (!mounted) return;
      if (matches.length > 0) {
        busy = false;
        renderEditor();
        openSheet(matches);
        return;
      }
    }
    let result;
    try {
      result = await saveItem(lang, part, audioBlob, exampleBlob);
    } catch (failure) {
      if (!mounted) return;
      busy = false;
      error = failure;
      renderEditor({ focus: "save" });
      return;
    }
    if (!mounted) return;
    // The saved values are now the Item's: clean again
    const { audio: intent, exampleVoice: _voice, ...saved } = part;
    const exampleBefore = loadedValues.example;
    item = saved;
    exampleWarning = Boolean(result?.exampleAudioFailed);
    loadedValues = generatedValues(saved);
    values = { ...loadedValues };
    busy = false;
    createdAnyway = null;
    audioCard.saved(intent);
    if (exampleBlob) {
      exampleCard.saved("replace");
    } else if (exampleCard) {
      // A withheld clip (made for another Example) is not saved and no longer pending
      exampleCard.dropAccepted();
      // The Save remade (or dropped) the example audio, or made it for an Item that had none:
      // read which clip it holds now
      const madeForNone = !exampleCard.hasCurrent() && Boolean(part.exampleVoice)
        && saved.example.trim() && saved.exampleRussian.trim();
      if (saved.example !== exampleBefore || madeForNone) refreshExampleAudio();
    }
    renderEditor({ focus: "save" });
  }

  // Best effort: the Item's example clip after a Save that changed the Example. A failed read
  // leaves the card as it was; the next visit reads it anyway
  async function refreshExampleAudio() {
    const card = exampleCard;
    let read;
    try {
      read = await getItem(lang, itemId);
    } catch {
      return;
    }
    if (!mounted || exampleCard !== card || busy) return;
    card.reset(read.exampleAudio ?? null, read.example ?? "");
  }

  function openSheet(matches) {
    const built = duplicateSheet({ language: lang, category: item.category }, matches, {
      onOpen: (match) => openExisting(match),
      onCancel: () => {
        closeSheet();
        body.querySelector('button[type="submit"]')?.focus();
      },
      onCreate: () => {
        closeSheet();
        createdAnyway = values.target;
        saveChanges();
      },
    });
    sheet = built.dialog;
    root.append(sheet);
    sheet.showModal();
    built.primary.focus();
  }

  function closeSheet() {
    if (!sheet) return;
    if (sheet.open) sheet.close();
    sheet.remove();
    sheet = null;
  }

  // Open existing: the router asks about the edits (AD-13); Keep editing leaves the sheet open
  async function openExisting(match) {
    if (!(await confirmLeave())) return;
    if (!mounted) return;
    closeSheet();
    setDirty(null);
    navigate(`/${lang}/items/${encodeURIComponent(match.itemId)}`);
  }

  load();
  return () => {
    mounted = false;
    closeSheet();
    audioCard?.dispose();
    exampleCard?.dispose();
    root.replaceChildren();
  };
}
