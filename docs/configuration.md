# Configuration

LanguageLab is configured by one `.env` file of `KEY=value` lines. The app creates it on the
first start (see [Install](install.md#first-start)); after that you change it from the
Configuration section of the Setup screen (see [Editing from Setup](#editing-from-setup)), where
the provider keys apply at once, or by hand, and restart the app.

## Where the file lives

| Mode | File |
| --- | --- |
| Release (the `uvx` command) | `~/.config/language-lab/.env` |
| Dev (`LANGUAGE_LAB_DEV=1` in the shell) | `./.env` in the directory you start the app from, normally the repo root, where it is gitignored |

If the file for the current mode is missing, the app creates it from the template shipped in the
package. First start never changes an existing file, even an empty one; only a save from the
Setup screen does.

## File permissions

The file holds secrets (the OpenRouter key, and the Azure Speech key if you add one), so the
app creates it with mode `600`: only your user can read or write it. If you create the file by
hand, set the same mode yourself:

```sh
mkdir -p ~/.config/language-lab
touch ~/.config/language-lab/.env
chmod 600 ~/.config/language-lab/.env
```

The app does not check the mode of a file that already exists. A save from the Setup screen
replaces the file with one of mode `600`.

## Environment overrides

A variable set in the process environment overrides the same key in the file. For one run on a
different port:

```sh
LANGUAGE_LAB_PORT=8788 uvx --from https://github.com/shapovalex/language-learner/releases/download/v2.2.0/language_lab-2.2.0-py3-none-any.whl language-lab
```

Keys the app does not know are ignored.

## Editing from Setup

The Configuration section at the bottom of the Setup screen (`/setup`) shows every key below
but `LANGUAGE_LAB_DEV`, grouped as Language, OpenRouter, Speech, Azure, Anki and Server, and
names the file it saves to.

- **Your language** (`NATIVE_LANGUAGE`) is a dropdown of the [native languages](#native-language).
- **English Produce & Write cards show** (`CARD_FRONT_EN`) and **French Produce & Write cards
  show** (`CARD_FRONT_FR`) choose what the front of that language's Vocabulary Produce and Write
  cards prompts with: "Translation in your language" or "Explanation in the card's language".
  See [Card fronts](#card-fronts).

- **Text model** (`OPENROUTER_MODELS`) and **Speech model** (`OPENROUTER_TTS_MODEL`) are
  dropdowns of the [default models](#default-models), labelled with their tag, such as
  `claude-haiku-5.5 (speed)`. "Custom…" takes any other model ID; a file that holds an ID that
  isn't a suggestion, or a comma-separated list, opens on Custom with that value.
- **English voice** and **French voice** are dropdowns of the voices that language's provider
  offers, listed live for the provider and speech model the form shows (saved or not), using the
  keys already saved. Changing the speech model keeps the saved voice if the new model has
  it, else selects the model's default (else its first voice). If the list can't be
  read (a key or region not saved yet, an unknown model), the field shows "Custom…" with the
  current value and says what to set; save the key, then reopen Setup to pick from the list.
- The OpenRouter and Azure keys are never shown, not even to the browser: their fields say only
  whether a key is set. Leave a key field blank to keep the current key.
- A key set in the process environment is read-only, marked "Set by environment"; change it
  where it is set.

Save configuration checks every value first, as startup would. If one is invalid (a port that
isn't a number, a value with a space or `#`, the `LanguageLab` Prefix in dev mode), the field
shows why and nothing is written. Otherwise it writes only the keys you changed, in place:
comments, order and lines it doesn't know are kept, and a key missing from the file is added at
the end.

What happens next depends on the keys you changed:

- **Applied at once**: `NATIVE_LANGUAGE`, `CARD_FRONT_EN`, `CARD_FRONT_FR`,
  `OPENROUTER_API_KEY`, `OPENROUTER_MODELS`, `OPENROUTER_TTS_MODEL`, `AZURE_SPEECH_KEY`,
  `AZURE_SPEECH_REGION`, `TTS_EN_PROVIDER`, `TTS_EN_VOICE`, `TTS_FR_PROVIDER` and
  `TTS_FR_VOICE`. A card front reaches your cards only through Setup (see
  [Card fronts](#card-fronts)). The next Draft, helper, voice or
  pronunciation score uses them, and the screen says "Saved and applied." Labels such as
  "Ukrainian meaning" follow the native language from the next screen you open. Adding or
  removing Azure turns Pronunciation on or off without a reload. A request already running finishes with the old settings.
- **Need a restart**: `LANGUAGE_LAB_HOST`, `LANGUAGE_LAB_PORT`, `LANGUAGE_LAB_PUBLIC_HOST`,
  `ANKI_CONNECT_URL` and `ANKI_PREFIX`. The screen says "Saved. Restart LanguageLab to apply
  the server and Anki settings." Provider keys saved at the same time still apply at once.

Nothing watches the file. A change made to it by hand applies at the next restart, or, for
the provider keys above, at the next Setup save, which rebuilds the providers from the whole
file. A change in the process environment needs a restart.

## Native language

`NATIVE_LANGUAGE` is the language you already speak: Drafts give meanings and example
translations in it, the grammar check explains in it, and the CEFR examples, example choices and
translations are written in it. The Draft editor and Items screens name it in their labels
("Ukrainian meaning"); the rest of the interface stays in English. Set it to one of these codes;
English and French are not offered, since they are the languages you learn.

| Code | Language | Code | Language |
| --- | --- | --- | --- |
| `ru` | Russian (the default) | `ar` | Arabic |
| `uk` | Ukrainian | `hi` | Hindi |
| `es` | Spanish | `bn` | Bengali |
| `pt` | Portuguese | `id` | Indonesian |
| `it` | Italian | `vi` | Vietnamese |
| `de` | German | `th` | Thai |
| `pl` | Polish | `zh` | Chinese (Simplified) |
| `nl` | Dutch | `ja` | Japanese |
| `cs` | Czech | `ko` | Korean |
| `tr` | Turkish | `sw` | Swahili |

A file without the key, or with it empty, means `ru`. Any other value is refused at startup and
by Setup.

Anki is not changed by this setting: the note types keep their fields named `Russian`,
`RussianAlternatives` and `ExampleRussian`, which simply hold text in the language you chose.

Switching languages never rewrites existing cards; new and edited Items are written in the new
language. The [model evaluator](evaluator.md) always works in Russian.

## Card fronts

`CARD_FRONT_EN` and `CARD_FRONT_FR` choose, for English and French separately, what the front of
a Vocabulary Produce or Write card prompts with:

- `translation` (the default): the meaning in your language, with the explanation in the card's
  language under it.
- `explanation`: the explanation in the card's language alone (the item's Hint), so you recall
  the word without your language. An item whose explanation is empty shows its meaning instead.

A file without the key, or with it empty, means `translation`. Any other value is refused at
startup and by Setup. Sentence cards and every card's back are the same either way.

The card templates live in Anki, so a save does not change your cards by itself. After the save,
Setup's "What will change in Anki" lists a Repair of the card templates of `<Prefix> English
Vocabulary` or `<Prefix> French Vocabulary`; click "Apply setup" to write it. Until then, the
features that write to Anki refuse with "Setup isn't complete yet." Switching back works the
same way. See [Anki: Vocabulary card fronts](anki.md#vocabulary-card-fronts).

## Default models

The Setup screen suggests these models; the template sets `OPENROUTER_MODELS` to the first. The
list ships with the release and is never fetched. Text models were scored by the
[model evaluator](evaluator.md) on its quick tier (120 cases each, no errors); speech models are
on OpenRouter's speech list and return MP3, ranked by the Artificial Analysis Speech Arena (read
2026-12-05).

| Kind | Model | Tag | Evidence |
| --- | --- | --- | --- |
| Text | `anthropic/claude-opus-5.5` | quality | Score 4.34, 3.2 s. The template's default. |
| Text | `openai/gpt-6.2-sol` | quality | Score 4.34, 2.5 s |
| Text | `openai/gpt-6-luna` | quality | Score 4.09, 3.3 s |
| Text | `anthropic/claude-haiku-5.5` | speed | Score 3.65, 3.0 s |
| Text | `openai/gpt-5.6-luna` | speed | Score 4.00, 2.3 s |
| Text | `google/gemma-4-31b-it` | speed | Score 3.79, 0.9 s |
| Speech | `elevenlabs/eleven-v4` | quality | The default, voices `jessica` (English) and `alice` (French). Arena #4, Elo 1339, $80 per 1M characters |
| Speech | `elevenlabs/eleven-v4-turbo` | quality | Arena #2, Elo 1346, $40 per 1M characters |
| Speech | `microsoft/mai-voice-2.1` | quality | Unranked; voices tagged by locale |
| Speech | `microsoft/mai-voice-2.1-flash` | speed | Unranked; voices tagged by locale |
| Speech | `mistralai/voxtral-mini-tts-3-0` | speed | Arena #21, Elo 1211, $13 per 1M characters; voices `en_paul_neutral`, `fr_marie_neutral` |

Left out: `openai/gpt-6.2-astra` (every case errored) and the Qwen models (3.33 or lower), and
Gemini's speech models, which return PCM or WAV only.

## Configuration keys

The template the app copies is
[`src/language_lab/env.example`](../src/language_lab/env.example). It lists every key with a
comment, and a new `.env` is that file with your answers filled in; in dev mode it also has
`ANKI_PREFIX` set to `LanguageLabDev`. The table below explains the same keys. The default is what the app uses when the key is absent from both the file and the
environment.

| Key | Default | Meaning |
| --- | --- | --- |
| `NATIVE_LANGUAGE` | `ru` | Your native language, as a code: what meanings, example translations and grammar explanations are written in. One of the [native languages](#native-language); English and French are refused. Anki's `Russian*` fields keep their names. |
| `CARD_FRONT_EN` | `translation` | What English Vocabulary Produce and Write cards prompt with: `translation` (your language's meaning, the explanation under it) or `explanation` (the explanation alone). See [Card fronts](#card-fronts). |
| `CARD_FRONT_FR` | `translation` | The same for French Vocabulary Produce and Write cards. |
| `LANGUAGE_LAB_HOST` | `127.0.0.1` | Address the server binds to. Keep the default and use Tailscale Serve for other devices. |
| `LANGUAGE_LAB_PORT` | `8787` | Port the server listens on. If you change it, change the Tailscale Serve port too. See [Remote access](remote-access.md#changing-the-port). |
| `LANGUAGE_LAB_PUBLIC_HOST` | discovered | Tailnet hostname the app is reached by, e.g. `my-computer.tailnet-name.ts.net`. When empty, the app asks Tailscale at startup. See [Remote access](remote-access.md#allowed-hosts). |
| `LANGUAGE_LAB_DEV` | off | Dev mode. Set it in the shell, not in the file: it decides which file is read. See [Development](development.md). |
| `ANKI_CONNECT_URL` | `http://127.0.0.1:8765` | AnkiConnect endpoint; the default is the add-on's own. |
| `ANKI_PREFIX` | `LanguageLab` | Prefix for every deck and note type the app will create: a letter, then letters or digits only. Keep `LanguageLab` for release. Dev mode refuses it. See [Anki](anki.md#the-prefix). |
| `AZURE_SPEECH_KEY` | empty | Azure Speech key (secret). Optional. With the key and region set, Pronunciation (recording an attempt and having it scored) is on, and a language's speech can come from Azure. Without them, the Pronunciation tab and the Item's "Practise pronunciation" toggle are hidden. |
| `AZURE_SPEECH_REGION` | empty | Azure Speech region, e.g. `westeurope`. Optional, with `AZURE_SPEECH_KEY`. |
| `OPENROUTER_API_KEY` | empty | OpenRouter API key (secret). The only key the app needs: Drafts, helpers and, by default, all speech use it. |
| `OPENROUTER_MODELS` | empty | OpenRouter text model ID, or several, comma-separated, in order of preference. The template sets one, `anthropic/claude-opus-5.5`; see [Default models](#default-models). Every model must support strict JSON Schema output. |
| `OPENROUTER_TTS_MODEL` | `elevenlabs/eleven-v4` | OpenRouter text-to-speech model, used by every language whose provider is `openrouter`. Its voices fill the voice picker. A model whose voices are tagged with a locale (`fr-FR-Marc:MAI-Voice-2.1`) offers each voice for its own locale; one with untagged voices offers all of them for every locale. It must return MP3. |
| `TTS_EN_PROVIDER` | `openrouter` | Where English speech (reference and example audio) comes from: `openrouter` or `azure`. `azure` needs `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION`; any other value stops the app at startup. |
| `TTS_EN_VOICE` | `jessica` | The English voice the picker shows until you choose one on a device. It must be a voice of the English provider; if it isn't offered, the picker shows the first voice. |
| `TTS_FR_PROVIDER` | `openrouter` | Where French speech comes from: `openrouter` or `azure`. OpenRouter's voices are either France-French (MAI) or untagged and multilingual (ElevenLabs, offered for every locale); set `azure` for native fr-CA voices. |
| `TTS_FR_VOICE` | `alice` | The French voice the picker shows until you choose one on a device, e.g. `fr-CA-SylvieNeural` with `azure`. |

This release reads and validates every key at startup. [Setup](setup.md) and Sync use the
AnkiConnect endpoint. Setup's readiness checks only that the keys are set, with no call to the
services. Without Azure its tile says pronunciation assessment is off, which is not a failure;
it fails only when a language's provider is `azure` and the Azure key or region is missing.
Generate Draft calls OpenRouter with `OPENROUTER_MODELS`; speech calls OpenRouter with
`OPENROUTER_TTS_MODEL`, or Azure for a language set to `azure`.

## Evaluating a model

Generate Draft sends every request to OpenRouter with `OPENROUTER_MODELS` as an ordered fallback
list: the first model that answers writes the Draft. A model on the list must support
strict JSON Schema output (OpenRouter's structured outputs), or no provider will take the
request.

Before you add a model to `OPENROUTER_MODELS`, or reorder the list so a different model comes
first, evaluate that model against the fixtures below. Put it alone in `OPENROUTER_MODELS`
(from the Setup screen, which applies it at once; by hand, restart the app), and generate a
Draft for each row from a Capture of its Target, with its Generation context. Keep the model only if every Draft passes; you can discard the Drafts
without saving.

| Language | Category | Target | Generation context | A good Draft has |
| --- | --- | --- | --- | --- |
| English | Vocabulary | jump to conclusions | Said about a hasty post-mortem of an outage. | One Russian translation that fits the context and is as specific as the Target, such as "делать поспешные выводы", not a list of dictionary senses or a generic word that many other words also translate to; at most a few alternatives with no commas, closest first; one example sentence using the Target and its Russian translation; no mnemonic. |
| English | Vocabulary | bank | The river overflowed its banks after the storm. | The Russian translation of the riverside sense ("берег"), not the financial one. |
| English | Sentence | I'd rather not jump to conclusions. | | A natural Russian translation of the whole sentence; no example; a note only if it says something useful about "I'd rather". |
| French | Vocabulary | avoir du mal à | Heard in Montréal: "J'ai du mal à me réveiller." | One specific Russian translation such as "с трудом удаётся", the grammar (avoir du mal à + infinitive), and a French example with its Russian translation. |
| French | Sentence | Ne tirons pas de conclusions hâtives. | | A Russian translation of the whole sentence, and a hint in French that doesn't give the sentence away. |

Every Russian meaning must be Russian, and every hint and example in the Target's Language. The
model never writes the Target: the Draft keeps the text you chose. A model that fails any row,
or answers "Couldn't generate a Draft" for one, stays out of the list.

To compare models on every LLM task the app has, with scores you can rank, run the
[model evaluator](evaluator.md) first and use these rows as the last check.
