// Help screen: static guidance for a new user. How LanguageLab teaches, then how to get the
// OpenRouter key, the optional Azure Speech key, and Anki with AnkiConnect running. Plain
// content built with DOM APIs; links to official sites open in a new tab.

import { element } from "../dom.js";

// A paragraph from strings and nodes: a string is text, anything else is appended as it is
function paragraph(...parts) {
  const node = element("p", "help-text");
  node.append(...parts);
  return node;
}

function steps(...items) {
  const list = element("ol", "help-steps");
  for (const parts of items) {
    const item = element("li");
    item.append(...(Array.isArray(parts) ? parts : [parts]));
    list.append(item);
  }
  return list;
}

function externalLink(href, text) {
  const link = element("a", "help-link", text);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

function section(title, ...children) {
  const node = element("section", "setup-card help-section");
  const heading = element("h2", "setup-card-title", title);
  node.append(heading, ...children);
  return node;
}

function teaches() {
  return section(
    "How LanguageLab teaches",
    paragraph(
      "Jot down words and phrases you meet as Captures. When you are ready, turn a Capture into an Item: the AI writes a Draft, which you edit and save.",
    ),
    paragraph(
      "Every Item gets Understand, Produce, Write and Pronounce cards. Vocabulary Items also get an Example card once they have example audio. A new Item starts with Understand; Produce, Write and Example unlock after its first Understand review.",
    ),
    steps(
      [
        "Study the ",
        element("b", "", "<Prefix>::Study"),
        " deck in any Anki app, on your computer or phone. The prefix is LanguageLab unless you changed it.",
      ],
      "Practise Pronounce cards on the Pronunciation screen of each language. Pronunciation needs an Azure Speech key.",
      "French also gets a Reading Rules deck, for how French spelling sounds.",
      "See how far along you are on the Progress screen: your Items per language by stage, and your cards per exercise, read from Anki.",
    ),
  );
}

function openRouter() {
  return section(
    "OpenRouter key",
    paragraph(
      "LanguageLab needs an OpenRouter key: OpenRouter runs the AI that writes Drafts, and it makes the voices by default.",
    ),
    steps(
      ["Sign up at ", externalLink("https://openrouter.ai/", "openrouter.ai"), "."],
      "Add some credits to your account.",
      "Open Keys and choose Create key. Copy the key.",
      "Paste it in Setup → Configuration and restart LanguageLab, or enter it when LanguageLab asks on first start.",
    ),
  );
}

function azure() {
  return section(
    "Azure Speech key (optional)",
    paragraph(
      "Azure is optional. Its Key and Region turn on Pronunciation scoring, and they let you use Azure voices, such as Canadian French. Without it, everything else works.",
    ),
    steps(
      [
        "Sign in at ",
        externalLink("https://portal.azure.com/", "portal.azure.com"),
        " and create a Speech resource. The free F0 tier is enough to start.",
      ],
      "Open the resource's Keys and Endpoint page. Copy Key 1 and the Region.",
      "Set both in Setup → Configuration and restart LanguageLab. Pronunciation is now on.",
      "Optional: to use Azure voices (e.g. Canadian French), set “English speech from” or “French speech from” to azure and enter an Azure voice in “English voice” or “French voice” in Setup → Configuration, then restart LanguageLab.",
    ),
  );
}

function anki() {
  return section(
    "Anki and AnkiConnect",
    paragraph(
      "LanguageLab saves your Items into Anki Desktop through the AnkiConnect add-on, on the same computer that runs LanguageLab.",
    ),
    steps(
      [
        "Install Anki Desktop from ",
        externalLink("https://apps.ankiweb.net/", "apps.ankiweb.net"),
        ".",
      ],
      "Back up your collection first: File → Create Backup.",
      [
        "In Anki, open Tools → Add-ons → Get Add-ons and enter the code ",
        element("b", "", "2055492159"),
        " (",
        externalLink("https://ankiweb.net/shared/info/2055492159", "AnkiConnect"),
        ").",
      ],
      "Restart Anki, and keep it open while you use LanguageLab.",
      "Open Setup in LanguageLab and run Apply setup.",
    ),
    paragraph(
      "AnkiConnect has no key of its own: anyone who can reach it can change your collection. Keep it listening on 127.0.0.1 only, as it does by default.",
    ),
  );
}

export function mount(root) {
  root.replaceChildren(element("h1", "", "Help"), teaches(), openRouter(), azure(), anki());
  return () => root.replaceChildren();
}
