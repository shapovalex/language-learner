# LanguageLab

**New here? Start with the [Quick start](QUICKSTART.md):** installing uv, Anki and AnkiConnect,
getting the keys, and your first card, step by step.

A local web app for building and reviewing Anki language cards. It is a FastAPI server that
serves a plain HTML/CSS/JS front end and keeps no database of its own: it stores everything
in Anki via AnkiConnect.

The server binds to `127.0.0.1` only. To use it from other devices (iPhone, iPad, another
computer), put it behind [Tailscale Serve](https://tailscale.com/kb/1312/serve), which gives it
HTTPS. Browsers only allow microphone access over HTTPS.

## Requirements

- [uv](https://docs.astral.sh/uv/) 0.12 or newer. uv installs Python 3.14 for you if needed.
- [Anki](https://apps.ankiweb.net/) with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159)
  add-on, on the same machine. This release starts without it; the features that store data in
  Anki need it when they arrive.
- Optional, for remote access: [Tailscale](https://tailscale.com/download), logged in on the
  server machine and on every device you want to use.
- An OpenRouter API key: Drafts, helpers and speech use it.
- Optional: an Azure Speech key and region, for Pronunciation (scoring a recorded attempt) and for
  Azure voices such as Canadian French.

## Start the app

On the machine that hosts the app, with uv installed, start the current release:

```sh
uvx --from https://github.com/shapovalex/language-learner/releases/download/v1.16.0/language_lab-1.16.0-py3-none-any.whl language-lab
```

The first start asks for the OpenRouter key, creates `~/.config/language-lab/.env`, and prints the
address to open: <http://127.0.0.1:8787/>.

Meanings, example translations and grammar explanations are in Russian by default. To learn from
another language, pick it under **Your language** on the Setup screen (`NATIVE_LANGUAGE`): one
of 20, including Ukrainian, Spanish, German, Polish, Turkish, Arabic, Hindi, Chinese, Japanese
and Korean (see [Native language](docs/configuration.md#native-language)). Anki's note types keep
their `Russian` field names whichever you pick.

To work on the app, run it from a clone in dev mode, which reads `./.env` instead:

```sh
git clone git@github.com:shapovalex/language-learner.git
cd language-learner
uv sync
LANGUAGE_LAB_DEV=1 uv run language-lab
```

## Documentation

Inside the app, the Help screen (`/help`) has a page per topic: how the method works, recall
and repetition, memory and sleep, rating your answers, using LanguageLab, and how to get the
keys and Anki running. Keys changed on the Setup screen apply at once; only the server and Anki
settings need a restart (see [Configuration](docs/configuration.md#editing-from-setup)). Everything else is in [`docs/`](docs/README.md):

- [Install](docs/install.md): requirements, the start command, the first-start prompt, stopping.
- [Configuration](docs/configuration.md): where the `.env` lives, its permissions, every key.
- [Remote access](docs/remote-access.md): the one-time Tailscale Serve command.
- [Anki](docs/anki.md): the AnkiConnect warning, which deck to study, backups.
- [Setup](docs/setup.md): running Setup, upgrades and migrations, the full-sync upload.
- [Development](docs/development.md): dev mode, tests and lint.
- [Model evaluator](docs/evaluator.md): compare OpenRouter models on golden datasets, from the
  command line or a web page.

## License

MIT. See [LICENSE](LICENSE).
