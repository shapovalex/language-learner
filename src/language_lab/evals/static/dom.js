// What both evaluator modules share: text-only DOM building and JSON requests.
// Every value from the server is set as text, never as HTML.

export const POLL_MS = 1000;

export const $ = (selector) => document.querySelector(selector);

export function el(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}

// FastAPI's own 422 is a list of {loc, msg}; ours is a string naming the field
function detailText(detail) {
  if (Array.isArray(detail)) {
    return detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
  }
  return String(detail);
}

export async function getJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail ? detailText(body.detail) : `HTTP ${response.status}`);
  return body;
}

export function sendJson(url, method, body) {
  const options = { method, headers: { "Content-Type": "application/json" } };
  if (body !== undefined) options.body = JSON.stringify(body);
  return getJson(url, options);
}
