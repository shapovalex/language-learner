// Setup's Configuration section: every `.env` value, edited in a form (AD-13, AD-18). Reads
// GET /api/config and saves the changed values with PUT /api/config; nothing applies until
// LanguageLab restarts, so a save ends in a "Restart LanguageLab to apply" banner.
//
// The text and speech models are dropdowns of the server's curated suggestions, labelled
// `claude-opus-5.5 (quality)`, plus "Custom…", which reveals a text field for any other ID (or a
// comma-separated list). A value that is no suggestion opens on Custom. Picking a suggested
// speech model prefills both voices with that model's defaults. Secrets never come from the
// server: their field is blank, and a blank secret keeps the current one. A key the process env
// sets is read-only ("Set by environment"). A refused save shows each key's message under its
// field and writes nothing.

import { errorMessage, getConfig, saveConfig } from "../api.js";
import { element } from "../dom.js";

const CUSTOM = "__custom__";
const CUSTOM_LABEL = "Custom…";
const HEADING = "Configuration";
const RESTART = "Saved. Restart LanguageLab to apply.";
const NOTHING_CHANGED = "Nothing changed.";
const SAVE_LABEL = "Save configuration";
const ENV_HINT = "Set by environment";
const SECRET_SET = "Set. Leave blank to keep it.";
const SECRET_UNSET = "Not set";

// Groups in screen order, each field `[key, label, kind]`. Kinds: text, secret, provider,
// textModel, speechModel
const GROUPS = [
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
      ["TTS_EN_VOICE", "English voice", "text"],
      ["TTS_FR_PROVIDER", "French speech from", "provider"],
      ["TTS_FR_VOICE", "French voice", "text"],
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
// `set(value)` replaces it, `showError(message)` shows (or with null clears) its error.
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
  } else if (kind === "textModel" || kind === "speechModel") {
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
    env: field.env,
    initial: field.value ?? "",
    read() {
      if (isModel) return (control.value === CUSTOM ? custom.value : control.value).trim();
      return control.value.trim();
    },
    set(value) {
      if (isModel) {
        const known = suggestions.some((model) => model.id === value);
        control.value = known ? value : CUSTOM;
        custom.value = known ? "" : value;
        syncCustom();
      } else if (kind !== "secret") {
        control.value = value;
      }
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

function restartBanner(text) {
  const banner = element("p", "success-banner config-banner", text);
  banner.setAttribute("role", "status");
  return banner;
}

function render(body, isMounted) {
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
            : [];
      const { node, api } = buildField(key, label, kind, field, suggestions);
      fields.set(key, api);
      group.append(node);
    }
    form.append(group);
  }

  // A suggested speech model brings its own voices: prefill each OpenRouter language's, unless
  // the env sets it
  const speech = fields.get("OPENROUTER_TTS_MODEL");
  speech?.control.addEventListener("change", () => {
    const model = body.suggestions.speech.find((m) => m.id === speech.control.value);
    if (!model) return;
    // Only a language whose speech comes from OpenRouter: an Azure voice stays as it is
    for (const [lang, voice] of [
      ["EN", model.enVoice],
      ["FR", model.frVoice],
    ]) {
      const provider = fields.get(`TTS_${lang}_PROVIDER`);
      if (provider && provider.read() !== "openrouter") continue;
      const voiceField = fields.get(`TTS_${lang}_VOICE`);
      if (voiceField && !voiceField.env) voiceField.set(voice);
    }
  });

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
      status.replaceChildren(restartBanner(NOTHING_CHANGED));
      return;
    }
    save.disabled = true;
    saveConfig(values).then(
      () => {
        if (!isMounted()) return;
        save.disabled = false;
        for (const [key, value] of Object.entries(values)) {
          const field = fields.get(key);
          if (field.kind === "secret") field.secretSet(true);
          else field.initial = value;
        }
        status.replaceChildren(restartBanner(RESTART));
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

// Fill `container` with the Configuration card once GET /api/config answers. Returns the
// unmount: a late answer then writes nothing.
export function mountConfig(container) {
  let mounted = true;
  const isMounted = () => mounted;
  getConfig().then(
    (body) => {
      if (mounted) container.replaceChildren(render(body, isMounted));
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
