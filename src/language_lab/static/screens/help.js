// Help screen: static guidance, split into topics. `/help` is the index: every topic as a link
// with a one-line summary, grouped (Learning, Using LanguageLab, Setting up). `/help/<topic>`
// is one topic on its own page, with a back link to the index; an unknown topic shows the
// index. The screen stays mounted between them (`update(params)`). Plain content built with
// DOM APIs; links to official sites open in a new tab.

import { element } from "../dom.js";

// A paragraph from strings and nodes: a string is text, anything else is appended as it is
function paragraph(...parts) {
  const node = element("p", "help-text");
  node.append(...parts);
  return node;
}

function list(tag, className, items) {
  const node = element(tag, className);
  for (const parts of items) {
    const item = element("li");
    item.append(...(Array.isArray(parts) ? parts : [parts]));
    node.append(item);
  }
  return node;
}

function steps(...items) {
  return list("ol", "help-steps", items);
}

function bullets(...items) {
  return list("ul", "help-steps help-bullets", items);
}

// "Name: text", the name in bold
function term(name, text) {
  return [element("b", "", name), `: ${text}`];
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

// Learning

function method() {
  return [
    section(
      "Understand first, then produce",
      paragraph(
        "You learn a language by understanding it first. Reading and listening to things you can almost follow gives your brain the words and patterns it needs. Speaking and writing come after: you can only say what you have first understood.",
      ),
      paragraph(
        "Recognising a word is easier than recalling it. So every Item starts with an Understand card, which builds a base, and moves on to cards that ask you to produce the language yourself.",
      ),
    ),
    section(
      "What each card trains",
      bullets(
        term("Understand", "reading and listening. You see and hear the word or sentence, and say what it means."),
        term("Example", "speaking in context. You see the meaning of a whole sentence that uses the word, and say the sentence; then you hear it on the back."),
        term("Produce", "speaking. You see the meaning, and say the word or sentence out loud."),
        term("Write", "writing and spelling. You see the meaning, and type the word or sentence."),
        term("Pronounce", "pronunciation. You say it, and Azure scores how it sounded, on the Pronunciation screen."),
        term("Reading Rules (French)", "how French spelling sounds, so you can read a new word aloud."),
      ),
    ),
    section(
      "Why some cards wait",
      paragraph(
        "A new Item starts with Understand only. Produce, Write and Example unlock after its first Understand review: once you know what it means, you are ready to practise using it.",
      ),
    ),
  ];
}

function repetition() {
  return [
    section(
      "Recall beats re-reading",
      paragraph(
        "Pulling an answer out of your memory strengthens it far more than reading it again. This is called the testing effect: each time you remember something, it gets easier to remember next time.",
      ),
      paragraph(
        "So make a real attempt before you turn the card, even when you are not sure. Say the answer out loud or in your head, then check. The effort is the point: a card that feels a little hard is doing its job.",
      ),
    ),
    section(
      "Spaced repetition",
      paragraph(
        "You review a card just before you would forget it. Each time you remember it, the gap before the next review grows: a day, a few days, a week, a month. Anki works out these gaps for you from your answers.",
      ),
      paragraph(
        "This way you spend your time on what you are about to forget, not on what you already know.",
      ),
    ),
  ];
}

function memory() {
  return [
    section(
      "How a memory forms",
      steps(
        "You notice something new: a word, a sound, a sentence. That is encoding.",
        "It sits in short-term memory for a little while, and fades fast if nothing happens.",
        "Over the following hours and nights your brain consolidates it: it makes it stable.",
        "It is now in long-term memory, ready to be recalled.",
      ),
    ),
    section(
      "The forgetting curve",
      paragraph(
        "Without review, most of what you learn fades within days. Each time you recall it successfully, the curve flattens: you forget more slowly, and the next review can wait longer.",
      ),
    ),
    section(
      "Why sleep matters",
      paragraph(
        "While you sleep, the hippocampus replays what you learned during the day and moves it into long-term storage. Deep sleep helps most with facts and words; dream (REM) sleep helps with patterns, like grammar and sounds.",
      ),
      paragraph(
        "This is why reviews spread over several days beat cramming, and why a short session every day beats one long session a week. Study, sleep, and let your brain do the rest.",
      ),
    ),
  ];
}

function rating() {
  return [
    section(
      "The four buttons",
      paragraph(
        "After each card, you tell Anki (or the Pronunciation screen) how it went. Your rating decides when you see the card again.",
      ),
      bullets(
        term("Again (red)", "you didn't remember, or remembered it wrong. You will see it again soon."),
        term("Hard", "you got it, but only just, after a long effort. The next gap is shorter."),
        term("Good", "you remembered it and could produce it. This is the normal choice."),
        term("Easy", "instant and effortless. Use it rarely."),
      ),
      paragraph(
        "Be honest. The schedule is only as good as your ratings: rating Good when you didn't remember means you will forget it before the next review.",
      ),
    ),
  ];
}

// Using LanguageLab

function using() {
  return [
    section(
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
    ),
  ];
}

// Setting up

function openRouter() {
  return [
    section(
      "OpenRouter key",
      paragraph(
        "LanguageLab needs an OpenRouter key: OpenRouter runs the AI that writes Drafts, and it makes the voices by default.",
      ),
      steps(
        ["Sign up at ", externalLink("https://openrouter.ai/", "openrouter.ai"), "."],
        "Add some credits to your account.",
        "Open Keys and choose Create key. Copy the key.",
        "Paste it in Setup → Configuration and save, or enter it when LanguageLab asks on first start. It is used straight away.",
      ),
    ),
  ];
}

function azure() {
  return [
    section(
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
        "Set both in Setup → Configuration and save. Pronunciation is now on.",
        "Optional: to use Azure voices (e.g. Canadian French), set “English speech from” or “French speech from” to azure and pick a voice in “English voice” or “French voice” in Setup → Configuration, then save.",
      ),
    ),
  ];
}

function anki() {
  return [
    section(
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
    ),
  ];
}

const GROUPS = ["Learning", "Using LanguageLab", "Setting up"];

const TOPICS = [
  {
    id: "method",
    group: "Learning",
    title: "How the method works",
    summary: "Understand first, then speak and write: what each card trains.",
    render: method,
  },
  {
    id: "repetition",
    group: "Learning",
    title: "Why recall and repetition",
    summary: "Why you try to remember before you look, and why reviews come back.",
    render: repetition,
  },
  {
    id: "memory",
    group: "Learning",
    title: "How memory works, and why sleep matters",
    summary: "How a word moves into long-term memory, and what sleep does for it.",
    render: memory,
  },
  {
    id: "rating",
    group: "Learning",
    title: "Rating your answers",
    summary: "When to press Again, Hard, Good or Easy.",
    render: rating,
  },
  {
    id: "using",
    group: "Using LanguageLab",
    title: "Using LanguageLab",
    summary: "From a Capture to an Item to cards in Anki.",
    render: using,
  },
  {
    id: "openrouter",
    group: "Setting up",
    title: "OpenRouter key",
    summary: "The key for the AI that writes Drafts and makes the voices.",
    render: openRouter,
  },
  {
    id: "azure",
    group: "Setting up",
    title: "Azure Speech key (optional)",
    summary: "Turns on Pronunciation scoring and Azure voices.",
    render: azure,
  },
  {
    id: "anki",
    group: "Setting up",
    title: "Anki and AnkiConnect",
    summary: "Where your Items are saved, and how to connect it.",
    render: anki,
  },
];

function index() {
  const nodes = [element("h1", "", "Help")];
  for (const group of GROUPS) {
    const links = element("ul", "help-topics");
    for (const topic of TOPICS.filter((t) => t.group === group)) {
      const item = element("li", "help-topic");
      const link = element("a", "help-topic-link", topic.title);
      link.href = `/help/${topic.id}`;
      item.append(link, element("p", "help-topic-summary", topic.summary));
      links.append(item);
    }
    nodes.push(section(group, links));
  }
  return nodes;
}

function topicPage(topic) {
  const back = element("a", "back-link", "‹ Help");
  back.href = "/help";
  return [back, element("h1", "", topic.title), ...topic.render()];
}

export function mount(root, params = {}) {
  const show = ({ topic } = {}) => {
    const found = TOPICS.find((t) => t.id === topic);
    root.replaceChildren(...(found ? topicPage(found) : index()));
    window.scrollTo(0, 0);
  };
  show(params);
  const unmount = () => root.replaceChildren();
  unmount.update = show; // within Help, the index and the topics swap in place
  return unmount;
}
