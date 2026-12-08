# Quick start

From nothing to your first card in Anki. You need about 20 minutes, most of it spent on
accounts. Do every step on the computer that will host LanguageLab: the one that runs Anki.

Inside the app, the same steps are on the Help screen under **Quick start**
(<http://127.0.0.1:8787/help/quickstart> once LanguageLab is running).

## What you need

| What | Why | Required? |
| --- | --- | --- |
| [uv](https://docs.astral.sh/uv/) 0.12 or newer | Downloads and runs LanguageLab. It installs Python 3.14 for you. | Yes |
| [Anki Desktop](https://apps.ankiweb.net/) | Stores your Items and cards. LanguageLab has no database of its own. | Yes |
| The [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on | Lets LanguageLab talk to Anki. | Yes |
| An [OpenRouter](https://openrouter.ai/) key | Runs the AI that writes Drafts, and makes the voices by default. | Yes |
| An Azure Speech key and region | Pronunciation scoring, and Azure voices such as Canadian French. | No |
| [Tailscale](https://tailscale.com/download) | Use LanguageLab from your phone or another computer. | No |

## 1. Install uv

uv is a small tool that installs and runs Python apps. LanguageLab is started with `uvx`, which
comes with uv: it downloads a release, sets it up in uv's cache and runs it. Nothing to clone,
nothing to build, no Python to install yourself.

On macOS or Linux, in a terminal:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Or, on macOS with Homebrew:

```sh
brew install uv
```

On Windows, in PowerShell:

```sh
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close the terminal and open a new one, so it finds the new commands. Check that it worked:

```sh
uv --version
```

It should print 0.12 or newer. If it is older, update it with `uv self update` (or
`brew upgrade uv` if you installed it with Homebrew). If the terminal says `command not found`,
see uv's [installation guide](https://docs.astral.sh/uv/getting-started/installation/).

## 2. Install Anki and AnkiConnect

1. Install Anki Desktop from [apps.ankiweb.net](https://apps.ankiweb.net/) and open it.
2. If you already use Anki, back up your collection first: File → Create Backup.
3. In Anki, open Tools → Add-ons → Get Add-ons and enter the code `2055492159`
   ([AnkiConnect](https://ankiweb.net/shared/info/2055492159)).
4. Restart Anki. Keep it open whenever you use LanguageLab.

AnkiConnect has no password: keep it listening on `127.0.0.1`, as it does by default. See
[Anki](docs/anki.md) for why, and in the app, Help → **Anki and AnkiConnect**.

## 3. Get an OpenRouter key

1. Sign up at [openrouter.ai](https://openrouter.ai/).
2. Add some credits to your account.
3. Open Keys and choose Create key. Copy the key; you paste it in the next step.

In the app: Help → **OpenRouter key**.

## 4. Start LanguageLab

```sh
uvx --from https://github.com/shapovalex/language-learner/releases/download/v1.16.0/language_lab-1.16.0-py3-none-any.whl language-lab
```

The first start asks for the OpenRouter key (it isn't shown as you type; press Enter to skip and
set it later on the Setup screen). It saves your settings in `~/.config/language-lab/.env` and
prints the address to open:

```
LanguageLab running at http://127.0.0.1:8787/
```

Open <http://127.0.0.1:8787/> in a browser. LanguageLab runs for as long as the terminal stays
open; press Ctrl+C to stop it, and run the same command to start it again. More in
[Install](docs/install.md).

## 5. Run Setup

1. Make sure Anki is open.
2. In LanguageLab, open **Setup**. The "Ready to go?" card checks that Anki and the OpenRouter key
   are working, and shows how to fix anything that isn't.
3. Under **Your language**, pick the language you want meanings and explanations in (Russian by
   default). See [Native language](docs/configuration.md#native-language).
4. Read "What will change in Anki", then click **Apply setup**. It creates LanguageLab's decks and
   note types in Anki, under `LanguageLab`.

More in [Setup](docs/setup.md).

## 6. Make your first card

1. On **Captures**, jot down a word or phrase you want to learn.
2. Turn the Capture into an Item: the AI writes a Draft, which you check, edit and save.
3. In Anki, on your computer or phone, study the `LanguageLab::Study` deck. Never study the
   `LanguageLab` root deck (see [Study only the Study deck](docs/anki.md#study-only-the-study-deck)).

In the app, Help → **Using LanguageLab** explains how Items turn into cards, and the topics under
**Learning** explain the method and how to rate your answers.

## Optional extras

- **Pronunciation scoring and Azure voices.** Get an Azure Speech key and region, and paste them in
  Setup → Configuration. Help → **Azure Speech key (optional)** walks you through it step by step.
- **Your phone or tablet.** Put LanguageLab behind Tailscale Serve, which gives it HTTPS, so the
  microphone works in the browser. See [Remote access](docs/remote-access.md).
- **A new release.** Stop LanguageLab and start the new release's command. If it changes Anki, run
  Setup again. See [Upgrade to a new release](docs/setup.md#upgrade-to-a-new-release).
