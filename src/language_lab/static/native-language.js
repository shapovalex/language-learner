// The learner's native language (NATIVE_LANGUAGE), from /api/capabilities: what meanings and
// example translations are written in. The router sets it before the first render and again
// after a Setup save; screens read it when they mount, so a label such as "Ukrainian meaning"
// follows the next screen opened. The interface itself stays in English. The wire keys keep
// their `russian` names whatever it is.

const DEFAULT = { code: "ru", name: "Russian" };

let current = DEFAULT;

// `{code, name}`, e.g. `{code: "uk", name: "Ukrainian"}`
export function nativeLanguage() {
  return current;
}

// Keep `value` when it is a well-formed `{code, name}`; anything else means the default
export function setNativeLanguage(value) {
  const valid =
    value && typeof value.code === "string" && value.code && typeof value.name === "string";
  current = valid ? { code: value.code, name: value.name } : DEFAULT;
}

// Mark `node` as text in the native language: its `lang`, and `dir="auto"` so a right-to-left
// language (Arabic) reads in its own direction
export function markNative(node) {
  node.lang = current.code;
  node.dir = "auto";
  return node;
}
