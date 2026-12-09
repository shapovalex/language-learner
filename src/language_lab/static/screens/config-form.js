// Setup's Configuration section: every `.env` value, edited in a form (AD-13, AD-18). Reads
// GET /api/config and saves the changed values with PUT /api/config. The provider keys (OpenRouter,
// Azure, models, voices) apply at once: a save ends in "Saved and applied.", the capabilities are
// read again (Pronunciation appears or goes without a reload) and `onSaved` runs (Setup re-reads
// readiness). The server and Anki keys apply only after a restart: when the save changed one, the
// server answers `restartRequired` and the banner says so.
//
// The text and speech models are dropdowns of the server's curated suggestions, labelled
// `claude-opus-5.5 (quality)`, plus "Custom…", which reveals a text field for any other ID (or a
// comma-separated list). A value that is no suggestion opens on Custom.
//
// "Your language" (NATIVE_LANGUAGE) is a dropdown of the server's native languages, by name; a
// saved code the list lacks is offered as itself, so nothing changes unseen. It applies at once:
// the labels that name it ("Ukrainian meaning") follow from the next screen opened.
//
// "English/French Produce & Write cards show" (CARD_FRONT_EN/FR) are dropdowns of the server's
// card fronts (translation, explanation), the same way. A save applies at once, but the cards
// change only through Setup: `onSaved` lets Setup re-read its plan, which then lists the template
// repair.
//
// The English and French voices are dropdowns of what that language's provider offers, read
// live from GET /api/config/voices: for `openrouter`, the voices of the speech model the form
// shows (a suggestion or a typed custom ID, saved or not); for `azure`, its Neural voices. Each
// lists again when its provider or (for OpenRouter) the speech model changes; only the latest
// answer is applied. On load the saved voice is kept as is; after a change the saved voice is
// selected if listed, else the model's suggested voice, else the first. A voice the list lacks,
// or a list that can't be read, shows "Custom…" holding the value, with a hint, so nothing
// changes unseen.
//
// Secrets never come from the server: their field is blank, and a blank secret keeps the current
// one. A key the process env sets is read-only ("Set by environment"). A refused save shows each
// key's message under its field and writes nothing.

import { errorMessage, getConfig, getConfigVoices, saveConfig } from "../api.js";
import { element } from "../dom.js";
import { refreshCapabilities } from "../router.js";

const CUSTOM = "__custom__";
const CUSTOM_LABEL = "Custom…";
const HEADING = "Configuration";
const APPLIED = "Saved and applied.";
const RESTART = "Saved. Restart LanguageLab to apply the server and Anki settings.";
const NOTHING_CHANGED = "Nothing changed.";
const SAVE_LABEL = "Save configuration";
const ENV_HINT = "Set by environment";
const SECRET_SET = "Set. Leave blank to keep it.";
const SECRET_UNSET = "Not set";
const VOICES_LOADING = "Loading voices…";
const VOICES_FAILED = "Couldn't list voices for this choice.";
const VOICES_EMPTY = "No voices for this choice.";
const VOICES_NO_MODEL = "Pick a speech model to list voices.";
const VOICES_UNKNOWN_PROVIDER = "Pick a provider to list voices.";
const MODEL_TYPING_DELAY_MS = 500; // a typed custom speech model lists voices once typing settles

// Groups in screen order, each field `[key, label, kind]`. Kinds: text, secret, provider,
// nativeLanguage, cardFront, textModel, speechModel, voice
const GROUPS = [
  [
    "Language",
    [
      ["NATIVE_LANGUAGE", "Your language", "nativeLanguage"],
      ["CARD_FRONT_EN", "English Produce & Write cards show", "cardFront"],
      ["CARD_FRONT_FR", "French Produce & Write cards show", "cardFront"],
    ],
  ],
  [
    "OpenRouter",
    [
      ["OPENROUTER_API_KEY", "API key", "secret"],
      ["OPENROUTER_MODELS", "Text model", "textModel"],
    ],
  ],
  [
    "Speech",
    [
      ["OPENROUTER_TTS_MODEL", "Speech model", "speechModel"],
      ["TTS_EN_PROVIDER", "English speech from", "provider"],
      ["TTS_EN_VOICE", "English voice", "voice"],
      ["TTS_FR_PROVIDER", "French speech from", "provider"],
      ["TTS_FR_VOICE", "French voice", "voice"],
    ],
  ],
  [
    "Azure",
    [
      ["AZURE_SPEECH_KEY", "Speech key", "secret"],
      ["AZURE_SPEECH_REGION", "Region", "text"],
    ],
  ],
  [
    "Anki",
    [
      ["ANKI_CONNECT_URL", "AnkiConnect URL", "text"],
      ["ANKI_PREFIX", "Prefix", "text"],
    ],
  ],
  [
    "Server",
    [
      ["LANGUAGE_LAB_HOST", "Host", "text"],
      ["LANGUAGE_LAB_PORT", "Port", "text"],
      ["LANGUAGE_LAB_PUBLIC_HOST", "Public host", "text"],
    ],
  ],
];
const PROVIDERS = ["openrouter", "azure"];

let fieldSeq = 0;

// One field: its label, control, hint and error slot. `read()` is what it would save,
// `set(value)` replaces it, `showError(message)` shows (or with null clears) its error. A voice
// field also has `setVoices(voices)`, `showVoicesNote(text)` and `voiceNames`.
function buildField(key, label, kind, field, suggestions) {
  const id = `config-${key.toLowerCase()}-${++fieldSeq}`;
  const wrap = element("div", "config-field");
  wrap.dataset.configKey = key;
  // The label names the field; the key, beside it, is what the `.env` line starts with
  const head = element("div", "config-label");
  const caption = element("label", "compose-label", label);
  caption.htmlFor = id;
  head.append(caption, element("code", "config-key", key));
  wrap.append(head);

  let control;
  let custom = null;
  if (kind === "provider") {
    control = element("select", "compose-field config-select");
    for (const name of PROVIDERS) control.append(new Option(name, name));
    if (!PROVIDERS.includes(field.value)) control.append(new Option(field.value, field.value));
  } else if (kind === "nativeLanguage") {
    control = element("select", "compose-field config-select");
    for (const language of suggestions) control.append(new Option(language.label, language.id));
    // An empty value means the default, the list's first
    const unknown = field.value ?? "";
    if (!suggestions.some((language) => language.id === unknown)) {
      const name = unknown || `${suggestions[0]?.label ?? "Russian"} (default)`;
      control.append(new Option(name, unknown));
    }
  } else if (kind === "cardFront") {
    control = element("select", "compose-field config-select");
    for (const front of suggestions) control.append(new Option(front.label, front.id));
    // An empty value means the default, the list's first; an unknown one is offered as itself
    const value = field.value ?? "";
    if (!suggestions.some((front) => front.id === value)) {
      const name = value || `${suggestions[0]?.label ?? "Translation"} (default)`;
      control.append(new Option(name, value));
    }
  } else if (kind === "textModel" || kind === "speechModel" || kind === "voice") {
    control = element("select", "compose-field config-select");
    for (const model of suggestions) control.append(new Option(model.label, model.id));
    control.append(new Option(CUSTOM_LABEL, CUSTOM));
    custom = element("input", "compose-field config-custom");
    custom.type = "text";
    custom.id = `${id}-custom`;
    custom.setAttribute("aria-label", `${label}, custom ID`);
    custom.spellcheck = false;
    custom.autocomplete = "off";
  } else {
    control = element("input", "compose-field config-input");
    control.type = kind === "secret" ? "password" : "text";
    control.spellcheck = false;
    control.autocomplete = kind === "secret" ? "new-password" : "off";
  }
  control.id = id;
  wrap.append(control);
  if (custom) wrap.append(custom);

  const note = element("p", "config-hint");
  wrap.append(note);
  // A voice's list state (loading, why it fell back to Custom), apart from the env note
  const voicesNote = element("p", "config-hint config-voices-hint");
  voicesNote.hidden = true;
  if (kind === "voice") wrap.append(voicesNote);
  const error = element("p", "config-error");
  error.hidden = true;
  wrap.append(error);

  const isModel = custom !== null;
  const syncCustom = () => {
    custom.hidden = control.value !== CUSTOM;
  };
  if (isModel) control.addEventListener("change", syncCustom);

  const api = {
    key,
    kind,
    control,
    custom,
    env: field.env,
    initial: field.value ?? "",
    voiceNames: new Set(), // a voice field's listed voices
    read() {
      if (isModel) return (control.value === CUSTOM ? custom.value : control.value).trim();
      return control.value.trim();
    },
    set(value) {
      if (isModel) {
        const known =
          kind === "voice"
            ? api.voiceNames.has(value)
            : suggestions.some((model) => model.id === value);
        control.value = known ? value : CUSTOM;
        custom.value = known ? "" : value;
        syncCustom();
      } else if (kind !== "secret") {
        control.value = value;
      }
    },
    // Replace a voice field's options with `voices`, one group per locale in list order, Custom
    // last. The selection is left to `set()`.
    // A voice listed under several locales (a model that tags none: every voice is every
    // locale's) is offered once, in a group naming all its locales.
    setVoices(voices) {
      const localesOf = new Map();
      for (const voice of voices) {
        if (!localesOf.has(voice.name)) localesOf.set(voice.name, []);
        localesOf.get(voice.name).push(voice.locale);
      }
      const groups = new Map();
      const seen = new Set();
      for (const voice of voices) {
        if (seen.has(voice.name)) continue;
        seen.add(voice.name);
        const where = localesOf.get(voice.name).join(", ");
        if (!groups.has(where)) {
          const group = document.createElement("optgroup");
          group.label = where;
          groups.set(where, group);
        }
        groups.get(where).append(new Option(`${voice.displayName} (${where})`, voice.name));
      }
      control.replaceChildren(...groups.values(), new Option(CUSTOM_LABEL, CUSTOM));
      api.voiceNames = new Set(voices.map((voice) => voice.name));
    },
    showVoicesNote(text) {
      voicesNote.textContent = text ?? "";
      voicesNote.hidden = !text;
    },
    secretSet(isSet) {
      control.value = "";
      control.placeholder = isSet ? "••••••••" : "";
      note.textContent = isSet ? SECRET_SET : SECRET_UNSET;
    },
    showError(message) {
      error.textContent = message ?? "";
      error.hidden = !message;
      if (message) error.setAttribute("role", "alert");
      else error.removeAttribute("role");
      for (const node of custom ? [control, custom] : [control]) {
        if (message) node.setAttribute("aria-invalid", "true");
        else node.removeAttribute("aria-invalid");
      }
    },
  };

  if (kind === "secret") api.secretSet(field.set);
  else api.set(api.initial);
  if (field.env) {
    control.disabled = true;
    if (custom) custom.disabled = true;
    note.textContent = ENV_HINT; // in place of a secret's "Set" note: it can't be changed here
  }
  note.hidden = !note.textContent;
  return { node: wrap, api };
}

// Why a voice list couldn't be read, for the hint under its field
function voicesFailure(error) {
  const details = error?.details;
  if (details?.reason === "not_configured" && Array.isArray(details.keys)) {
    return `Set and save ${details.keys.join(" and ")} to list voices.`;
  }
  return VOICES_FAILED;
}

// Fill each voice dropdown from its provider, and list again when its provider or (for
// OpenRouter) the speech model changes. Each language keeps a request counter, so an answer
// that a later request overtook is dropped.
function wireVoices(fields, speechModels, isMounted) {
  const speech = fields.get("OPENROUTER_TTS_MODEL");
  const reloads = [];
  for (const lang of ["EN", "FR"]) {
    const voice = fields.get(`TTS_${lang}_VOICE`);
    if (!voice || voice.kind !== "voice") continue;
    const providerField = fields.get(`TTS_${lang}_PROVIDER`);
    const providerName = () => (providerField ? providerField.read() : "openrouter");
    let latest = 0;

    const fallback = (value, hint) => {
      voice.setVoices([]);
      voice.set(value);
      voice.showVoicesNote(hint);
    };

    // `onLoad`: the screen just opened, so the saved voice is kept even if the list lacks it
    const reload = (onLoad) => {
      const request = ++latest;
      const provider = providerName();
      const model = speech ? speech.read() : "";
      if (!PROVIDERS.includes(provider)) return fallback(voice.read(), VOICES_UNKNOWN_PROVIDER);
      if (provider === "openrouter" && !model) return fallback(voice.read(), VOICES_NO_MODEL);
      voice.showVoicesNote(VOICES_LOADING);
      getConfigVoices({
        provider,
        language: lang.toLowerCase(),
        model: provider === "openrouter" ? model : "",
      }).then(
        (body) => {
          if (!isMounted() || request !== latest) return;
          // Read at answer time: the user may have typed or picked while the list loaded
          const current = voice.read();
          const voices = body.voices ?? [];
          if (voices.length === 0) return fallback(current, VOICES_EMPTY);
          voice.setVoices(voices);
          const listed = (name) => Boolean(name) && voice.voiceNames.has(name);
          let pick = current;
          if (!onLoad && !voice.env) {
            const suggested =
              provider === "openrouter"
                ? speechModels.find((m) => m.id === model)?.[lang === "EN" ? "enVoice" : "frVoice"]
                : undefined;
            pick = [voice.initial, suggested, voices[0].name].find(listed);
          }
          voice.set(pick);
          voice.showVoicesNote(null);
        },
        (error) => {
          if (!isMounted() || request !== latest) return;
          fallback(voice.read(), voicesFailure(error));
        },
      );
    };

    providerField?.control.addEventListener("change", () => reload(false));
    reloads.push({ reload, fromOpenRouter: () => providerName() === "openrouter" });
    reload(true);
  }

  if (!speech) return;
  const reloadOpenRouter = () => {
    for (const { reload, fromOpenRouter } of reloads) if (fromOpenRouter()) reload(false);
  };
  speech.control.addEventListener("change", reloadOpenRouter);
  let typing = null;
  speech.custom?.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => {
      if (isMounted()) reloadOpenRouter();
    }, MODEL_TYPING_DELAY_MS);
  });
}

function savedBanner(text) {
  const banner = element("p", "success-banner config-banner", text);
  banner.setAttribute("role", "status");
  return banner;
}

function render(body, isMounted, onSaved) {
  const card = element("section", "setup-card config-card");
  const header = element("div", "setup-card-header");
  const heading = element("h2", "setup-card-title", HEADING);
  heading.id = "config-heading";
  card.setAttribute("aria-labelledby", heading.id);
  header.append(heading, element("p", "setup-card-note", `Saved to ${body.path}`));
  card.append(header);

  const byKey = new Map(body.fields.map((field) => [field.key, field]));
  const fields = new Map();
  const form = element("form", "config-form");
  form.noValidate = true;
  for (const [title, entries] of GROUPS) {
    const group = element("fieldset", "config-group");
    group.append(element("legend", "config-legend", title));
    for (const [key, label, kind] of entries) {
      const field = byKey.get(key);
      if (!field) continue; // a key this server doesn't offer
      const suggestions =
        kind === "textModel"
          ? body.suggestions.text
          : kind === "speechModel"
            ? body.suggestions.speech
            : kind === "nativeLanguage"
              ? (body.suggestions.nativeLanguages ?? [])
              : kind === "cardFront"
                ? (body.suggestions.cardFronts ?? [])
                : [];
      const { node, api } = buildField(key, label, kind, field, suggestions);
      fields.set(key, api);
      group.append(node);
    }
    form.append(group);
  }

  wireVoices(fields, body.suggestions.speech, isMounted);

  const status = element("div", "config-status");
  const formError = element("p", "inline-alert-error config-form-error");
  formError.hidden = true;
  const actions = element("div", "setup-actions config-actions");
  const save = element("button", "button button-primary", SAVE_LABEL);
  save.type = "submit";
  actions.append(save);
  form.append(formError, actions);
  card.append(form, status);

  function changedValues() {
    const values = {};
    for (const field of fields.values()) {
      if (field.env) continue;
      const value = field.read();
      if (field.kind === "secret") {
        if (value) values[field.key] = value;
      } else if (value !== field.initial) {
        values[field.key] = value;
      }
    }
    return values;
  }

  function clearErrors() {
    for (const field of fields.values()) field.showError(null);
    formError.hidden = true;
    formError.removeAttribute("role");
    status.replaceChildren();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (save.disabled) return;
    clearErrors();
    const values = changedValues();
    if (Object.keys(values).length === 0) {
      status.replaceChildren(savedBanner(NOTHING_CHANGED));
      return;
    }
    save.disabled = true;
    saveConfig(values).then(
      async (result) => {
        // Applied whether or not this screen is still mounted; read before the banner, so a
        // screen opened after it shows the new native language. A failed read still saved.
        await refreshCapabilities().catch(() => {});
        if (!isMounted()) return;
        save.disabled = false;
        for (const [key, value] of Object.entries(values)) {
          const field = fields.get(key);
          if (field.kind === "secret") field.secretSet(true);
          else field.initial = value;
        }
        status.replaceChildren(savedBanner(result?.restartRequired ? RESTART : APPLIED));
        onSaved?.();
      },
      (error) => {
        if (!isMounted()) return;
        save.disabled = false;
        const perField = error?.details?.fields ?? {};
        let shown = false;
        for (const [key, message] of Object.entries(perField)) {
          const field = fields.get(key);
          if (field) {
            field.showError(message);
            shown = true;
          }
        }
        if (!shown || Object.keys(perField).some((key) => !fields.has(key))) {
          formError.textContent = errorMessage(error);
          formError.hidden = false;
          formError.setAttribute("role", "alert");
        }
      },
    );
  });

  return card;
}

// Fill `container` with the Configuration card once GET /api/config answers. `onSaved` runs
// after each save while mounted. Returns the unmount: a late answer then writes nothing.
export function mountConfig(container, { onSaved } = {}) {
  let mounted = true;
  const isMounted = () => mounted;
  getConfig().then(
    (body) => {
      if (mounted) container.replaceChildren(render(body, isMounted, onSaved));
    },
    (error) => {
      if (!mounted) return;
      const node = element("p", "inline-alert-error", errorMessage(error));
      node.setAttribute("role", "alert");
      container.replaceChildren(node);
    },
  );
  return () => {
    mounted = false;
  };
}
