// Help screen: static guidance, split into topics. `/help` is the index: every topic as a link
// with a one-line summary, grouped (Quick start, Learning, Using LanguageLab, Setting up).
// `/help/<topic>` is one topic on its own page, with a back link to the index; an unknown topic
// shows the index. The screen stays mounted between them (`update(params)`), so a link from one
// topic to another swaps in place. Plain content built with DOM APIs; links to official sites
// open in a new tab.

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

// A link to another Help topic, followed inside the app like any other in-app link
function topicLink(id, text) {
  const link = element("a", "help-link", text);
  link.href = `/help/${id}`;
  return link;
}

function section(title, ...children) {
  const node = element("section", "setup-card help-section");
  const heading = element("h2", "setup-card-title", title);
  node.append(heading, ...children);
  return node;
}

// Quick start

function quickstart() {
  return [
    section(
      "What you need",
      paragraph(
        "Do every step on the computer that hosts LanguageLab: the one that runs Anki. Allow about 20 minutes, most of it spent on accounts.",
      ),
      bullets(
        term("uv", "downloads and runs LanguageLab, and installs Python for you."),
        term("Anki Desktop with AnkiConnect", "where your Items and cards are saved."),
        term("An OpenRouter key", "for the AI that writes Drafts and makes the voices."),
        term("Optional: an Azure Speech key", "for Pronunciation scoring and Azure voices."),
      ),
    ),
    section(
      "1. Install uv",
      paragraph(
        "uv is a small tool that installs and runs Python apps. LanguageLab starts with uvx, which comes with uv: it downloads a release and runs it, with nothing to clone or build.",
      ),
      steps(
        [
          "Follow the ",
          externalLink("https://docs.astral.sh/uv/getting-started/installation/", "uv installation guide"),
          " for your system. On macOS you can also run ",
          element("b", "", "brew install uv"),
          ".",
        ],
        "Open a new terminal, so it finds the new commands.",
        [
          "Run ",
          element("b", "", "uv --version"),
          ". It should print 0.12 or newer; if not, run ",
          element("b", "", "uv self update"),
          ".",
        ],
      ),
    ),
    section(
      "2. Install Anki and AnkiConnect",
      paragraph(
        "Install Anki Desktop, add AnkiConnect, and keep Anki open while you use LanguageLab. ",
        topicLink("anki", "Anki and AnkiConnect"),
        " has the steps.",
      ),
    ),
    section(
      "3. Get an OpenRouter key",
      paragraph(
        "Create a key and add some credits. ",
        topicLink("openrouter", "OpenRouter key"),
        " has the steps.",
      ),
    ),
    section(
      "4. Start LanguageLab",
      steps(
        [
          "In a terminal, run the uvx command from the ",
          externalLink(
            "https://github.com/shapovalex/language-learner/blob/main/QUICKSTART.md",
            "Quick start on GitHub",
          ),
          ".",
        ],
        "The first start asks for the OpenRouter key. Paste it, or press Enter to set it later on the Setup screen.",
        "Open the address it prints, http://127.0.0.1:8787/. LanguageLab runs while the terminal stays open; Ctrl+C stops it.",
      ),
    ),
    section(
      "5. Run Setup",
      steps(
        "With Anki open, open Setup. The “Ready to go?” card checks Anki and the OpenRouter key, and shows how to fix anything that fails.",
        "Under Your language, pick the language you want meanings and explanations in.",
        "Read “What will change in Anki”, then choose Apply setup. It creates LanguageLab's decks and note types in Anki.",
      ),
    ),
    section(
      "6. Make your first card",
      steps(
        "On Captures, jot down a word or phrase you want to learn.",
        "Turn it into an Item: the AI writes a Draft, which you check, edit and save.",
        [
          "In any Anki app, study the ",
          element("b", "", "<Prefix>::Study"),
          " deck (LanguageLab::Study unless you changed the prefix).",
        ],
      ),
      paragraph(
        topicLink("using", "Using LanguageLab"),
        " explains how Items become cards, and ",
        topicLink("method", "How the method works"),
        " explains why.",
      ),
    ),
    section(
      "Optional extras",
      bullets(
        [
          "Pronunciation scoring and Azure voices: ",
          topicLink("azure", "Azure Speech key (optional)"),
          ".",
        ],
        [
          "Your phone or tablet: put LanguageLab behind Tailscale Serve, which gives it HTTPS so the microphone works. See ",
          externalLink(
            "https://github.com/shapovalex/language-learner/blob/main/docs/remote-access.md",
            "Remote access",
          ),
          ".",
        ],
      ),
    ),
  ];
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

// A label as the Azure portal shows it, in bold so it is easy to find on screen
function ui(label) {
  return element("b", "", label);
}

function azure() {
  return [
    section(
      "What you get, and what it costs",
      paragraph(
        "Azure is optional. Its Key and Region turn on Pronunciation scoring, and they let you use Azure voices, such as Canadian French. Without it, everything else works.",
      ),
      paragraph(
        "Azure is Microsoft's cloud. Its Speech service listens to your recording and scores how it sounded. You set it up once, in about 15 minutes, and get two values to paste into LanguageLab: a Key and a Region.",
      ),
      paragraph(
        "The Free (F0) tier is enough for daily practice. It gives you a monthly allowance at no cost; when you use it up, scoring pauses until the next month instead of charging you.",
      ),
    ),
    section(
      "Words you will meet",
      bullets(
        term("Subscription", "your Azure billing account. Everything you create belongs to one. A new account gets one, often called “Azure subscription 1”."),
        term("Resource", "one service you switch on in Azure. Here it is a Speech resource."),
        term("Resource group", "a folder for resources. You choose or create one when you create a resource. Deleting the group deletes everything in it, which makes cleaning up easy."),
        term("Region", "the Microsoft data centre your resource runs in, such as West Europe or East US. Pick one near you."),
        term("Key", "a secret password for your resource. LanguageLab sends it with each request. Treat it like a password."),
      ),
    ),
    section(
      "Step 1: Create an Azure account",
      paragraph("Skip this if you already have an Azure account with a subscription."),
      steps(
        [
          "Go to ",
          externalLink("https://azure.microsoft.com/free/", "azure.microsoft.com/free"),
          " and choose ",
          ui("Try Azure for free"),
          " (or ",
          ui("Start free"),
          ").",
        ],
        "Sign in with a Microsoft account (Outlook, Hotmail, Xbox, Skype), or create one.",
        "Fill in your details. Azure asks for a phone number and a bank card to confirm who you are. The Free (F0) Speech tier does not charge the card.",
        [
          "When it is done, open ",
          externalLink("https://portal.azure.com/", "portal.azure.com"),
          ". This is the Azure portal, where you manage everything.",
        ],
      ),
    ),
    section(
      "Step 2: Create a Speech resource",
      paragraph(
        "You create the resource group on the same page, so there is nothing to prepare first.",
      ),
      steps(
        [
          "Open ",
          externalLink(
            "https://portal.azure.com/#create/Microsoft.CognitiveServicesSpeechServices",
            "the Create Speech page",
          ),
          ". Or, in the portal, type ",
          ui("Speech"),
          " in the search bar at the top and choose ",
          ui("Speech service"),
          ", then ",
          ui("Create"),
          ".",
        ],
        [
          ui("Subscription"),
          ": leave the one that is selected (for a new account, “Azure subscription 1”).",
        ],
        [
          ui("Resource group"),
          ": choose ",
          ui("Create new"),
          " under the box, type a name such as ",
          ui("languagelab"),
          ", and choose ",
          ui("OK"),
          ". If you already made one, pick it from the list instead.",
        ],
        [
          ui("Region"),
          ": pick one near you, such as ",
          ui("West Europe"),
          " or ",
          ui("East US"),
          ".",
        ],
        [
          ui("Name"),
          ": a name for this resource, unique across Azure, such as ",
          ui("languagelab-speech-yourname"),
          ". Letters, numbers and hyphens only. A green tick shows it is free to use.",
        ],
        [
          ui("Pricing tier"),
          ": choose ",
          ui("Free F0"),
          ". If it is not in the list, this subscription already has a free Speech resource: use that one (go to Step 3), or choose ",
          ui("Standard S0"),
          ", which you pay for as you use it.",
        ],
        [
          "Leave the other tabs (",
          ui("Network"),
          ", ",
          ui("Identity"),
          ", ",
          ui("Tags"),
          ") as they are. Choose ",
          ui("Review + create"),
          ", wait for “Validation passed”, then choose ",
          ui("Create"),
          ".",
        ],
        [
          "Wait a minute or two until it says ",
          ui("Your deployment is complete"),
          ", then choose ",
          ui("Go to resource"),
          ".",
        ],
      ),
    ),
    section(
      "Step 3: Copy the Key and the Region",
      steps(
        [
          "On your Speech resource, open ",
          ui("Keys and Endpoint"),
          " in the menu on the left, under ",
          ui("Resource Management"),
          ". To find the resource later, type its name in the portal's search bar.",
        ],
        [
          "Choose ",
          ui("Show Keys"),
          " if the keys are hidden, then copy ",
          ui("KEY 1"),
          " with the copy button next to it. KEY 2 works too; there are two so you can change one at a time.",
        ],
        [
          "Note the ",
          ui("Location/Region"),
          " on the same page, written in lower case with no spaces, such as ",
          ui("westeurope"),
          " or ",
          ui("eastus"),
          ". This is the form LanguageLab needs, not “West Europe”.",
        ],
        "You don't need the Endpoint: LanguageLab works it out from the Region.",
      ),
    ),
    section(
      "Step 4: Add them to LanguageLab",
      steps(
        [
          "Open ",
          ui("Setup → Configuration"),
          ". Under ",
          ui("Azure"),
          ", paste the key into ",
          ui("Speech key"),
          " and the region into ",
          ui("Region"),
          ".",
        ],
        "Save. When it says “Saved and applied.”, Pronunciation is on: open the Pronunciation screen of a language to check.",
        "Optional: to use Azure voices (e.g. Canadian French), set “English speech from” or “French speech from” to azure and pick a voice in “English voice” or “French voice” in Setup → Configuration, then save.",
      ),
    ),
    section(
      "If something goes wrong",
      bullets(
        term("Pronunciation still isn't available", "check that both Speech key and Region are filled in and saved."),
        term("Scoring fails with an error", "the Region must match the resource's Location/Region exactly, such as westeurope. A key from one resource only works with that resource's region."),
        term("Free F0 is missing", "a subscription can have only one free Speech resource. Use the one you have, or choose Standard S0."),
        term("“Disallowed by policy” when creating", "a work or school account may block it. Use a personal Microsoft account instead."),
      ),
    ),
    section(
      "Keep the key safe, and clean up",
      bullets(
        "Don't share the key or post it anywhere. Anyone who has it can use your Speech resource.",
        [
          "If it leaks, open ",
          ui("Keys and Endpoint"),
          ", choose ",
          ui("Regenerate Key1"),
          ", and paste the new key into LanguageLab. The old one stops working.",
        ],
        [
          "To remove everything, type ",
          ui("Resource groups"),
          " in the portal's search bar, open your group (e.g. languagelab), and choose ",
          ui("Delete resource group"),
          ". Then clear the Speech key in LanguageLab.",
        ],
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

const GROUPS = ["Quick start", "Learning", "Using LanguageLab", "Setting up"];

const TOPICS = [
  {
    id: "quickstart",
    group: "Quick start",
    title: "Quick start",
    summary: "From nothing to your first card: uv, Anki, the keys and Setup, step by step.",
    render: quickstart,
  },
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
    summary: "Step by step: an Azure account, a Speech resource, and its Key and Region, for Pronunciation scoring and Azure voices.",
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
