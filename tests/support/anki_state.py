"""An Anki collection in memory, answered as AnkiConnect would, for the Setup preview tests.

`managed_collection(manifest)` is a Prefix that Setup has already applied; `stock_collection()`
is an Anki with nothing LanguageLab manages. Tests change one thing in either, then replay it
through `collection_replies()` into an `AnkiConnectReplay`.

The reply shapes are the recorded ones from tests/fixtures/anki/ (spike 2.2): a preset is the
recorded `getDeckConfig` result with its id, name and bury flags replaced, and a full model is
shaped like the recorded `createModel` result. By default only reads are answered: a write
action gets AnkiConnect's "unsupported action" error, and the replay's `.sent` shows that it was
sent. With `writes=True` the collection also answers the writes Setup's apply sends
(`WRITE_ACTIONS`) and changes itself the way AnkiConnect changes Anki (story 2.7).

Notes (story 2.8): `add_note()` puts a note in the collection, and `managed_note()` puts one of
a manifest note type with its `SchemaVersion` field set. `findNotes` answers an exact
`note:"<type>"` query, `notesInfo` answers in the recorded shape, and with `writes=True` the
collection also answers `addNote` and `updateNoteFields` (`NOTE_WRITE_ACTIONS`).

Captures (story 3.1): `addNote` gives the new note one card per template of its model, all in
the note's deck, as Anki does. It refuses a note whose first field is empty, and, unless
`options.allowDuplicate` is true, one whose first field another note of that model already has,
with AnkiConnect's error texts. `capture_note()` puts a Capture in the collection as Create
Capture leaves it.

Save Item (story 4.1): `item_note()` puts an Item in the collection as Save leaves it, its four
cards in their Study and Pronunciation decks. The real Anki's `changeDeck` and
`updateNoteFields` replies are hand-built from AnkiConnect's documented ones; story 4.4's
acceptance run checks them.

Delete Capture (story 3.3): with `writes=True`, `deleteNotes` removes the notes and their cards
and answers `null`, ignoring an id it doesn't have. The reply is hand-built from AnkiConnect's
documented one; story 3.4's acceptance run did not record it (see deferred-work.md).

Migrations (story 2.9): with `writes=True`, `modelFieldAdd` adds the field to the model, at
`index` or at the end, and to each of its notes, empty.

Cards and media (story 2.11): `add_card()` gives a note a card of an ord in a deck, suspended or
not, and `collection.media` holds media file names. `findCards` answers an exact
`note:"<type>"` query, `cardsInfo` answers in AnkiConnect's documented shape (the spike recorded
none), and `getMediaFilesNames` matches its `pattern` case-sensitively (spike 2.2 Surprises).
With `writes=True` the collection also answers `changeDeck`, `suspend`, `unsuspend` and
`deleteMediaFile` (`REPAIR_WRITE_ACTIONS`; `unsuspend` is what including an Item in Pronunciation
again sends).

Card flags: a card holds Anki's `flags` (0 none, 1-7 a colour), set by `add_card(flags=...)` or
`flag_card()`. `cardsInfo` answers it, `findNotes` also answers `note:"<type>" -flag:0` (the
notes of that type with any flagged card), and with `writes=True` the collection answers
`setSpecificValueOfCard` (`CARD_VALUE_WRITE_ACTIONS`) for `flags` as the installed add-on does:
an integer 0-7 is set and answers `[true]`, anything else (a string, a bool, a float, out of
range) answers `[[false, <message>]]` and sets nothing, an unknown card is an error.
`findCards` with `-flag:0` answers only the flagged cards, as Anki does.

Card generation (example card): as Anki does, a note gets a card for a template only when the
template's front renders non-empty. The simulator reads that from the front's outer
`{{#Field}}…{{/Field}}` sections: each wrapping field must hold something (a front with no
outer section always renders). `addNote` and `item_note()` make only those cards; with
`writes=True`, `updateNoteFields` and `modelTemplateAdd` make the cards that newly render, in
the deck of the note's first card (Anki's behaviour). `modelTemplateAdd` refuses a template
naming a field the model lacks, as Anki refuses to save it.

Study lock: a note holds Anki's `tags` (`notesInfo` answers them) and a card whether it was ever
answered (`reviewed`: `cardsInfo` answers `type` 2 and `queue` 2, or -1 when suspended, rather
than new). A card's `interval` (days) is answered too, and `learning` makes it a (re)learning
card (`type` and `queue` 1, never new) for the Progress read. `addNote` keeps its `tags`,
`item_note(..., tags=, reviewed_ords=)` and `review_card()` set them, `findNotes` also answers
`note:"<type>" tag:<tag> card:1 -is:new` (the notes of that type carrying the tag whose ord 0
card is not new), and with `writes=True` the collection answers `removeTags`
(`TAG_WRITE_ACTIONS`) with `null`, ignoring a tag a note lacks.

French reading rules: `apply_manifest()` also puts every seeded rule in the collection as Setup
leaves it (`reading_rule_note()`): its note, its card in the Reading Rules deck and its three
media files. With `writes=True` the collection answers `storeMediaFile` too
(`MEDIA_WRITE_ACTIONS`), as the recorded reply does: stored and answered under the lowercased
name.
"""

import base64
import copy
import fnmatch
import itertools
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from language_lab.adapters.anki.manifest import Manifest
from language_lab.domain.audio import media_name as stored_media_name
from language_lab.domain.reading_rules import ReadingRule
from tests.support.anki_connect import UNSUPPORTED, StubReply, anki_fixture

DEFAULT_DECK = "Default"
DEFAULT_PRESET = "Default"

# Every read the simulator answers. A preview may send these and nothing else (AC-5).
READ_ACTIONS = frozenset(
    {
        "version",
        "deckNames",
        "deckNamesAndIds",
        "modelNames",
        "modelNamesAndIds",
        "modelFieldNames",
        "modelTemplates",
        "modelStyling",
        "findModelsByName",
        "getDeckConfig",
        "findNotes",
        "findCards",
        "notesInfo",
        "cardsInfo",
        "getMediaFilesNames",
        "multi",
    }
)


# Every write the simulator answers with `collection_replies(..., writes=True)` (story 2.7)
WRITE_ACTIONS = frozenset(
    {
        "createDeck",
        "createModel",
        "updateModelTemplates",
        "updateModelStyling",
        "modelTemplateAdd",
        "modelFieldAdd",
        "cloneDeckConfigId",
        "setDeckConfigId",
        "saveDeckConfig",
    }
)


# The note writes the simulator answers with `writes=True` (stories 2.8, 3.3): what features send
NOTE_WRITE_ACTIONS = frozenset({"addNote", "updateNoteFields", "deleteNotes"})


# The writes of the opt-in repairs the simulator answers with `writes=True` (story 2.11)
REPAIR_WRITE_ACTIONS = frozenset({"changeDeck", "suspend", "unsuspend", "deleteMediaFile"})


# The media write Setup's reading rule Create sends, answered with `writes=True`
MEDIA_WRITE_ACTIONS = frozenset({"storeMediaFile"})


# The card value write clearing an Item's flag sends, answered with `writes=True`
CARD_VALUE_WRITE_ACTIONS = frozenset({"setSpecificValueOfCard"})


# The tag write unlocking an Item's Study cards sends, answered with `writes=True`
TAG_WRITE_ACTIONS = frozenset({"removeTags"})


@dataclass
class Model:
    fields: list[str]
    templates: dict[str, dict[str, str]]  # card name -> {"Front", "Back"}, in ord order
    css: str


@dataclass
class Collection:
    decks: dict[str, str] = field(default_factory=dict)  # deck name -> its preset's name
    # a key (the preset's name, unless two share one) -> deck config
    presets: dict[str, dict[str, Any]] = field(default_factory=dict)
    models: dict[str, Model] = field(default_factory=dict)
    notes: dict[int, Note] = field(default_factory=dict)  # note id -> note
    cards: dict[int, Card] = field(default_factory=dict)  # card id -> card
    media: set[str] = field(default_factory=set)  # media file names


@dataclass
class Note:
    model: str
    fields: dict[str, str]  # field name -> stored content, in the model's field order
    tags: list[str] = field(default_factory=list)


@dataclass
class Card:
    note: int  # its note's id
    ord: int
    deck: str
    suspended: bool = False
    flags: int = 0  # Anki's flag colour, 0 none
    reviewed: bool = False  # answered at least once: no longer new
    interval: int = 0  # days, as `cardsInfo` answers it (a review card's)
    learning: bool = False  # in (re)learning: `type` and `queue` 1


_STOCK_MODELS = tuple(anki_fixture("modelNames")["response"]["result"])
_ids = itertools.count(1792093019000)


def preset_config(name: str, **overrides: Any) -> dict[str, Any]:
    """The recorded deck config (`getDeckConfig.json`), renamed, with every bury flag off.

    `overrides` sets keys by dotted path, e.g. `**{"rev.bury": True, "new.perDay": 50}`.
    """
    config = copy.deepcopy(anki_fixture("getDeckConfig")["response"]["result"])
    config["id"] = next(_ids)
    config["name"] = name
    config["new"]["bury"] = False
    config["rev"]["bury"] = False
    config["buryInterdayLearning"] = False
    for path, value in overrides.items():
        set_path(config, path, value)
    return config


def media_name(prefix: str) -> str:
    """An AD-7 managed media name: `<prefix lowercased>_<ItemId>_<sha256[:12]>.mp3`."""
    return f"{prefix.lower()}_{uuid.uuid4()}_{uuid.uuid4().hex[:12]}.mp3"


def set_path(config: dict[str, Any], path: str, value: Any) -> None:
    """Set a dotted key (`"rev.bury"`) in a deck config."""
    *parents, leaf = path.split(".")
    node = config
    for key in parents:
        node = node[key]
    node[leaf] = value


def _stock_model() -> Model:
    return Model(
        ["Front", "Back"], {"Card 1": {"Front": "{{Front}}", "Back": "{{Back}}"}}, ".card {}"
    )


def stock_collection() -> Collection:
    """An Anki with only its own deck, preset and note types: nothing LanguageLab manages."""
    return Collection(
        decks={DEFAULT_DECK: DEFAULT_PRESET},
        presets={DEFAULT_PRESET: preset_config(DEFAULT_PRESET)},
        models={name: _stock_model() for name in _STOCK_MODELS},
    )


def apply_manifest(
    collection: Collection, manifest: Manifest, *, reading_rules: bool = True
) -> Collection:
    """`collection` with everything `manifest` declares, as a finished Setup leaves it.

    `reading_rules=False` leaves out the seeded reading rule notes, as if the user deleted them
    all: the SetupState stays `ready`, so feature tests that compare a collection's exact notes,
    cards or media use it.
    """
    collection.presets[manifest.preset.name] = preset_config(manifest.preset.name)
    for deck in manifest.decks:
        on_preset = deck in manifest.preset.decks
        collection.decks[deck] = manifest.preset.name if on_preset else DEFAULT_PRESET
    for note_type in manifest.note_types:
        collection.models[note_type.name] = Model(
            fields=[f.name for f in note_type.fields],
            templates={t.name: {"Front": t.front, "Back": t.back} for t in note_type.templates},
            css=note_type.css,
        )
    for rule in manifest.reading_rules if reading_rules else ():
        reading_rule_note(collection, manifest, rule)
    return collection


def reading_rule_fields(manifest: Manifest, rule: ReadingRule) -> dict[str, str]:
    """A reading rule note's stored fields as Setup's apply writes them (no markup to escape)."""
    fields = {
        "Combination": rule.combination,
        "Transcription": rule.transcription,
        "Note": rule.note,
    }
    for n, example in enumerate(rule.examples, 1):
        name = stored_media_name(manifest.prefix, rule.id, example.audio)
        fields |= {f"Example{n}": example.word, f"Example{n}Audio": f"[sound:{name}]"}
    return fields | {"RuleId": rule.id, "SchemaVersion": str(manifest.schema_version)}


def reading_rule_note(collection: Collection, manifest: Manifest, rule: ReadingRule) -> int:
    """Put `rule` in `collection` as Setup's apply leaves it: its note, its one card in the
    Reading Rules deck, and its example media; return the note id.
    """
    model = manifest.reading_rule_note_type
    note_id = add_note(collection, model, reading_rule_fields(manifest, rule))
    add_card(collection, note_id, 0, manifest.card_deck(model, 0))
    collection.media |= {
        stored_media_name(manifest.prefix, rule.id, example.audio) for example in rule.examples
    }
    return note_id


def managed_collection(manifest: Manifest, *, reading_rules: bool = True) -> Collection:
    """A stock Anki in which Setup has applied `manifest` (`reading_rules`: `apply_manifest`)."""
    return apply_manifest(stock_collection(), manifest, reading_rules=reading_rules)


def reading_rule_media(manifest: Manifest) -> set[str]:
    """The media names of every seeded reading rule's examples."""
    return {
        stored_media_name(manifest.prefix, rule.id, example.audio)
        for rule in manifest.reading_rules
        for example in rule.examples
    }


def add_note(
    collection: Collection, model: str, fields: dict[str, str], tags: list[str] | None = None
) -> int:
    """Put a note of `model` with `fields` (stored content) and `tags` in `collection`; return
    its id.
    """
    note_id = next(_ids)
    collection.notes[note_id] = Note(model, dict(fields), list(tags or []))
    return note_id


def managed_note(
    collection: Collection, manifest: Manifest, note_type: str, schema_version: str
) -> int:
    """Put a note of the manifest's `note_type` in `collection`, every field empty but
    `SchemaVersion`, stored as `schema_version` exactly (markup included); return its id.
    """
    declared = next(nt for nt in manifest.note_types if nt.name == note_type)
    fields = {f.name: "" for f in declared.fields}
    fields["SchemaVersion"] = schema_version
    return add_note(collection, note_type, fields)


def capture_note(
    collection: Collection,
    manifest: Manifest,
    capture_id: str,
    text: str,
    created_at: str,
    *,
    suspended: bool = True,
) -> int:
    """Put a Capture note of `manifest` in `collection`, as Create Capture leaves it: `text`,
    `created_at` and `capture_id` stored exactly (markup included), the manifest's
    SchemaVersion, and one card in `<Prefix>::Captures`; return its id.
    """
    note_type = f"{manifest.prefix} Capture"
    fields = {
        "Text": text,
        "CreatedAt": created_at,
        "CaptureId": capture_id,
        "SchemaVersion": str(manifest.schema_version),
    }
    note_id = add_note(collection, note_type, fields)
    add_card(collection, note_id, 0, f"{manifest.prefix}::Captures", suspended=suspended)
    return note_id


def item_note(
    collection: Collection,
    manifest: Manifest,
    note_type: str,
    item_id: str,
    fields: dict[str, str],
    *,
    tags: list[str] | None = None,
    reviewed_ords: tuple[int, ...] = (),
    suspended_ords: tuple[int, ...] = (),
) -> int:
    """Put an Item note of the manifest's `note_type` in `collection`, as Save leaves it:
    `fields` stored exactly (markup included), every other field empty, `item_id`, the
    manifest's SchemaVersion, and four cards, each in the deck its ord belongs in; return its id.
    `tags` are the note's; the cards of `reviewed_ords` were answered, those of `suspended_ords`
    are suspended.
    """
    declared = next(nt for nt in manifest.note_types if nt.name == note_type)
    stored = {f.name: "" for f in declared.fields}
    stored.update(fields)
    stored["ItemId"] = item_id
    stored["SchemaVersion"] = str(manifest.schema_version)
    note_id = add_note(collection, note_type, stored, tags)
    for template in declared.templates:
        if front_renders(template.front, stored):
            card_id = add_card(
                collection,
                note_id,
                template.ord,
                manifest.card_deck(note_type, template.ord),
                suspended=template.ord in suspended_ords,
            )
            collection.cards[card_id].reviewed = template.ord in reviewed_ords
    return note_id


_OUTER_SECTION = re.compile(r"\{\{#([^}]+)\}\}(.*)\{\{/\1\}\}", re.DOTALL)
_FIELD_REF = re.compile(r"\{\{[#^/]?([^}#^/]+)\}\}")
_SPECIAL_FIELDS = frozenset({"FrontSide", "Tags", "Type", "Deck", "Subdeck", "Card", "CardFlag"})


def front_renders(front: str, fields: dict[str, str]) -> bool:
    """Whether Anki would make a card of a template with this `front` for a note's `fields`:
    every outer `{{#Field}}` section must hold something.
    """
    text = front.strip()
    while (match := _OUTER_SECTION.fullmatch(text)) is not None:
        if not fields.get(match.group(1), "").strip():
            return False
        text = match.group(2).strip()
    return True


def _generate_cards(collection: Collection, note_id: int) -> None:
    """Give note `note_id` a card for each template whose front now renders and has none, in
    the deck of the note's first card (Anki's behaviour).
    """
    note = collection.notes[note_id]
    model = collection.models[note.model]
    cards = _cards_of(collection, note_id)
    if not cards:
        return
    have = {collection.cards[i].ord for i in cards}
    deck = collection.cards[cards[0]].deck
    for ord, sides in enumerate(model.templates.values()):
        if ord not in have and front_renders(sides["Front"], note.fields):
            add_card(collection, note_id, ord, deck)


def add_card(
    collection: Collection,
    note_id: int,
    ord: int,
    deck: str,
    *,
    suspended: bool = False,
    flags: int = 0,
) -> int:
    """Give note `note_id` a card of `ord` in `deck` (which must exist); return its id."""
    assert deck in collection.decks, deck
    card_id = next(_ids)
    collection.cards[card_id] = Card(note_id, ord, deck, suspended, flags)
    return card_id


def flag_card(collection: Collection, note_id: int, ord: int, flags: int = 1) -> int:
    """Flag the card of `ord` of note `note_id` with colour `flags`, as the user does in
    Anki's reviewer; return its id.
    """
    card_id = next(i for i, c in collection.cards.items() if c.note == note_id and c.ord == ord)
    collection.cards[card_id].flags = flags
    return card_id


def review_card(collection: Collection, note_id: int, ord: int) -> int:
    """Answer the card of `ord` of note `note_id` once, as the user does in Anki's reviewer (it
    is no longer new); return its id.
    """
    card_id = next(i for i, c in collection.cards.items() if c.note == note_id and c.ord == ord)
    collection.cards[card_id].reviewed = True
    return card_id


_NOTE_QUERY = re.compile(r'note:"([^"]*)"( -flag:0| tag:(\S+) card:1 -is:new)?')


def _find_notes(collection: Collection, query: str) -> list[int]:
    """Ids for an exact `note:"<type>"` query, `note:"<type>" -flag:0` (only the notes with a
    flagged card), or `note:"<type>" tag:<tag> card:1 -is:new` (only the notes carrying the tag,
    case-insensitively as Anki matches it, whose ord 0 card was answered); any other query finds
    nothing.
    """
    match = _NOTE_QUERY.fullmatch(query)
    if match is None:
        return []
    found = sorted(i for i, note in collection.notes.items() if note.model == match.group(1))
    if match.group(2) == " -flag:0":
        flagged = {card.note for card in collection.cards.values() if card.flags}
        found = [i for i in found if i in flagged]
    elif match.group(3):
        tag = match.group(3).lower()
        answered = {
            c.note for c in collection.cards.values() if c.ord == 0 and (c.reviewed or c.learning)
        }
        found = [
            i
            for i in found
            if i in answered and tag in (t.lower() for t in collection.notes[i].tags)
        ]
    return found


def _find_cards(collection: Collection, query: str) -> list[int]:
    """Card ids for an exact `note:"<type>"` query (with `-flag:0`, only its flagged cards);
    any other query finds nothing.
    """
    notes = set(_find_notes(collection, query))
    flagged_only = query.endswith(" -flag:0")
    return sorted(
        i
        for i, card in collection.cards.items()
        if card.note in notes and (card.flags or not flagged_only)
    )


def _card_kind(card: Card) -> int:
    """A card's `type` (and unsuspended `queue`): 1 learning, 2 reviewed, else 0 new."""
    if card.learning:
        return 1
    return 2 if card.reviewed else 0


def _card_info(collection: Collection, card_id: int) -> dict[str, Any]:
    """A card as `cardsInfo` returns it (AnkiConnect's documented shape: the spike recorded no
    `cardsInfo`); `queue` -1 is suspended. `{}` for an id it doesn't have.
    """
    card = collection.cards.get(card_id)
    if card is None:
        return {}
    note = collection.notes[card.note]
    return {
        "cardId": card_id,
        "note": card.note,
        "modelName": note.model,
        "deckName": card.deck,
        "ord": card.ord,
        "queue": -1 if card.suspended else _card_kind(card),
        "type": _card_kind(card),
        "interval": card.interval,
        "flags": card.flags,
        "fields": {
            name: {"value": value, "order": order}
            for order, (name, value) in enumerate(note.fields.items())
        },
    }


def _note_info(note_id: int, note: Note, cards: list[int] | None = None) -> dict[str, Any]:
    """A note as `notesInfo` returns it, shaped like the recorded `notesInfo` result."""
    recorded = anki_fixture("notesInfo")["response"]["result"][0]
    return {
        **copy.deepcopy(recorded),
        "noteId": note_id,
        "tags": list(note.tags),
        "fields": {
            name: {"value": value, "order": order}
            for order, (name, value) in enumerate(note.fields.items())
        },
        "modelName": note.model,
        "cards": cards or [note_id],  # a note given no card by add_card() keeps the old answer
    }


def _is_duplicate(collection: Collection, model: str, first: str) -> bool:
    """Anki's duplicate check: a note of `model` whose first field is `first` already exists."""
    return any(
        note.model == model and next(iter(note.fields.values()), None) == first
        for note in collection.notes.values()
    )


def _answer_note_write(
    collection: Collection, action: str, params: dict[str, Any]
) -> dict[str, Any]:
    note = params.get("note", {})
    match action:
        case "addNote":
            model = collection.models.get(note.get("modelName", ""))
            deck = note.get("deckName")
            if model is None or deck not in collection.decks:
                return _error("model or deck was not found")
            fields = {name: note.get("fields", {}).get(name, "") for name in model.fields}
            first = fields[model.fields[0]]
            if not first.strip():
                return _error("cannot create note because it is empty")
            allow_duplicate = note.get("options", {}).get("allowDuplicate", False)
            if not allow_duplicate and _is_duplicate(collection, note["modelName"], first):
                return _error("cannot create note because it is a duplicate")
            tags = note.get("tags", [])
            note_id = add_note(collection, note["modelName"], fields, tags)
            # Anki gives the new note one card per template whose front renders, every one in
            # the note's deck
            for ord, sides in enumerate(model.templates.values()):
                if front_renders(sides["Front"], fields):
                    add_card(collection, note_id, ord, deck)
            return _ok(note_id)
        case "updateNoteFields":
            stored = collection.notes.get(note.get("id"))
            if stored is None:
                return _error("Note was not found")
            stored.fields.update(
                {k: v for k, v in note.get("fields", {}).items() if k in stored.fields}
            )
            _generate_cards(collection, note["id"])
            return _ok(None)
        case "deleteNotes":
            for note_id in params.get("notes", []):
                if collection.notes.pop(note_id, None) is not None:
                    for card_id in _cards_of(collection, note_id):
                        del collection.cards[card_id]
            return _ok(None)
    return dict(UNSUPPORTED)


def _answer_repair_write(
    collection: Collection, action: str, params: dict[str, Any]
) -> dict[str, Any]:
    """`changeDeck`, `suspend`, `unsuspend` and `deleteMediaFile` as AnkiConnect v6 documents
    them.
    """
    match action:
        case "changeDeck":
            ids = params.get("cards", [])
            if any(i not in collection.cards for i in ids):
                return _error("Card was not found")
            deck = params.get("deck", "")
            # AnkiConnect creates a missing deck, as createDeck does
            parts = deck.split("::")
            for depth in range(1, len(parts) + 1):
                collection.decks.setdefault("::".join(parts[:depth]), DEFAULT_PRESET)
            for i in ids:
                collection.cards[i].deck = deck
            return _ok(None)
        case "suspend":
            cards = [collection.cards[i] for i in params.get("cards", []) if i in collection.cards]
            changed = any(not card.suspended for card in cards)
            for card in cards:
                card.suspended = True
            return _ok(changed)  # false when every card was already suspended
        case "unsuspend":
            cards = [collection.cards[i] for i in params.get("cards", []) if i in collection.cards]
            changed = any(card.suspended for card in cards)
            for card in cards:
                card.suspended = False
            return _ok(changed)  # false when no card was suspended
        case "deleteMediaFile":
            collection.media.discard(params.get("filename", ""))
            return _ok(None)
        case "setSpecificValueOfCard":
            card = collection.cards.get(params.get("card"))
            if card is None:
                return _error("Card was not found")
            keys, values = params.get("keys", []), params.get("newValues", [])
            if keys != ["flags"] or not isinstance(values, list) or len(values) != 1:
                return _ok([[False, "only a single flags value is simulated"]])
            value = values[0]
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 7:
                return _ok([[False, f"{value!r} is not valid under the flag schema"]])
            card.flags = value
            return _ok([True])
        case "removeTags":
            # AnkiConnect takes the tags as one space-separated string
            gone = {t.lower() for t in params.get("tags", "").split()}
            for note_id in params.get("notes", []):
                stored = collection.notes.get(note_id)
                if stored is not None:
                    stored.tags = [t for t in stored.tags if t.lower() not in gone]
            return _ok(None)
        case "storeMediaFile":
            base64.b64decode(params.get("data", ""), validate=True)
            name = params.get("filename", "").lower()
            collection.media.add(name)
            return _ok(name)
    return dict(UNSUPPORTED)


def _full_model(name: str, model: Model) -> dict[str, Any]:
    """A model as `findModelsByName` returns it, shaped like the recorded `createModel` result."""
    recorded = anki_fixture("createModel")["response"]["result"]
    fld, tmpl = recorded["flds"][0], recorded["tmpls"][0]
    return {
        **copy.deepcopy(recorded),
        "name": name,
        "flds": [{**fld, "name": n, "ord": i} for i, n in enumerate(model.fields)],
        "tmpls": [
            {**tmpl, "name": card, "ord": i, "qfmt": sides["Front"], "afmt": sides["Back"]}
            for i, (card, sides) in enumerate(model.templates.items())
        ],
        "css": model.css,
    }


def _ok(result: Any) -> dict[str, Any]:
    return {"result": result, "error": None}


def _error(message: str) -> dict[str, Any]:
    return {"result": None, "error": message}


def _answer(collection: Collection, action: str, params: dict[str, Any]) -> dict[str, Any]:
    models, decks = collection.models, collection.decks
    model = models.get(params.get("modelName", ""))
    match action:
        case "version":
            return _ok(6)
        case "deckNames":
            return _ok(sorted(decks))
        case "deckNamesAndIds":
            return _ok({name: i for i, name in enumerate(sorted(decks), start=1)})
        case "modelNames":
            return _ok(sorted(models))
        case "modelNamesAndIds":
            return _ok({name: i for i, name in enumerate(sorted(models), start=1)})
        case "modelFieldNames" | "modelTemplates" | "modelStyling" if model is None:
            return _error(f"model was not found: {params.get('modelName')}")
        case "modelFieldNames":
            return _ok(list(model.fields))
        case "modelTemplates":
            return _ok(copy.deepcopy(model.templates))
        case "modelStyling":
            return _ok({"css": model.css})
        case "findModelsByName":
            names = params.get("modelNames", [])
            if any(name not in models for name in names):
                return _error("model was not found")
            return _ok([_full_model(name, models[name]) for name in names])
        case "getDeckConfig":
            preset = decks.get(params.get("deck", ""))
            # AnkiConnect answers `false` for a deck that doesn't exist
            return _ok(copy.deepcopy(collection.presets[preset]) if preset else False)
        case "findNotes":
            return _ok(_find_notes(collection, params.get("query", "")))
        case "notesInfo":
            notes = collection.notes
            # AnkiConnect answers `{}` for an id it doesn't have
            return _ok(
                [
                    _note_info(i, notes[i], _cards_of(collection, i)) if i in notes else {}
                    for i in params.get("notes", [])
                ]
            )
        case "findCards":
            return _ok(_find_cards(collection, params.get("query", "")))
        case "cardsInfo":
            return _ok([_card_info(collection, i) for i in params.get("cards", [])])
        case "getMediaFilesNames":
            pattern = params.get("pattern", "*")
            return _ok(sorted(n for n in collection.media if fnmatch.fnmatchcase(n, pattern)))
    return dict(UNSUPPORTED)


def _cards_of(collection: Collection, note_id: int) -> list[int]:
    return sorted(i for i, card in collection.cards.items() if card.note == note_id)


def _preset_key(collection: Collection, config_id: Any) -> str | None:
    """The key of the preset whose config has `config_id`."""
    for key, config in collection.presets.items():
        if config["id"] == config_id:
            return key
    return None


def _answer_write(
    collection: Collection, action: str, params: dict[str, Any], *, refuse_save: bool
) -> dict[str, Any]:
    """A write as AnkiConnect v6 answers it (spike 2.2 reply shapes), applied to `collection`."""
    models, decks, presets = collection.models, collection.decks, collection.presets
    match action:
        case "createDeck":
            # Anki creates missing parents too, on the Default preset (config id 1)
            parts = params["deck"].split("::")
            for depth in range(1, len(parts) + 1):
                decks.setdefault("::".join(parts[:depth]), DEFAULT_PRESET)
            return _ok(next(_ids))
        case "createModel":
            name = params["modelName"]
            if name in models:
                return _error("Model name already exists")
            models[name] = Model(
                fields=list(params["inOrderFields"]),
                templates={
                    t["Name"]: {"Front": t["Front"], "Back": t["Back"]}
                    for t in params["cardTemplates"]
                },
                css=params.get("css", ""),
            )
            return _ok(_full_model(name, models[name]))
        case "updateModelTemplates" | "updateModelStyling":
            target = params["model"]
            model = models.get(target.get("name", ""))
            if model is None:
                return _error(f"model was not found: {target.get('name')}")
            if action == "updateModelStyling":
                model.css = target["css"]
                return _ok(None)
            # AnkiConnect updates the card templates that exist and ignores any other name
            for card, sides in target.get("templates", {}).items():
                if card in model.templates:
                    model.templates[card].update(
                        {side: sides[side] for side in ("Front", "Back") if side in sides}
                    )
            return _ok(None)
        case "modelTemplateAdd":
            model = models.get(params.get("modelName", ""))
            template = params["template"]
            if model is None:
                return _error(f"model was not found: {params.get('modelName')}")
            if template["Name"] in model.templates:
                return _error("template name already exists")
            refs = _FIELD_REF.findall(template["Front"] + template["Back"])
            named = {ref.split(":")[-1].strip() for ref in refs}  # `type:Target` names Target
            if named - set(model.fields) - _SPECIAL_FIELDS:
                return _error("Found a field reference with no field of that name")
            model.templates[template["Name"]] = {
                "Front": template["Front"],
                "Back": template["Back"],
            }
            for note_id, stored in list(collection.notes.items()):
                if stored.model == params["modelName"]:
                    _generate_cards(collection, note_id)
            return _ok(None)
        case "modelFieldAdd":
            # Spike 2.2: answers null; with `index` it inserts there, else it appends. Every
            # note of the model gains the field, empty
            model = models.get(params.get("modelName", ""))
            name = params.get("fieldName", "")
            if model is None:
                return _error(f"model was not found: {params.get('modelName')}")
            if name in model.fields:
                return _error("field name already exists")
            index = params.get("index", len(model.fields))
            model.fields.insert(index, name)
            for note in collection.notes.values():
                if note.model == params["modelName"]:
                    note.fields = {f: note.fields.get(f, "") for f in model.fields}
            return _ok(None)
        case "cloneDeckConfigId":
            # Without `cloneFrom` Anki clones config id 1, its Default preset
            clone_from = params.get("cloneFrom")
            source = DEFAULT_PRESET if clone_from is None else _preset_key(collection, clone_from)
            if source is None:
                return _ok(False)
            config = copy.deepcopy(presets[source])
            config["id"] = next(_ids)
            config["name"] = params["name"]
            # Anki allows two presets with one name; the second gets its own key here
            key = (
                config["name"]
                if config["name"] not in presets
                else f"{config['name']}#{config['id']}"
            )
            presets[key] = config
            return _ok(config["id"])
        case "setDeckConfigId":
            key = _preset_key(collection, params.get("configId"))
            targets = params.get("decks", [])
            if key is None or any(deck not in decks for deck in targets):
                return _ok(False)
            for deck in targets:
                decks[deck] = key
            return _ok(True)
        case "saveDeckConfig":
            config = params["config"]
            key = _preset_key(collection, config.get("id"))
            if refuse_save or key is None:
                return _ok(False)  # as spike 2.2 recorded: `false`, error null, nothing saved
            presets[key] = copy.deepcopy(config)
            return _ok(True)
    return dict(UNSUPPORTED)


def collection_replies(
    collection: Collection, *, writes: bool = False, refuse_save: bool = False
) -> dict[str, StubReply]:
    """Replies for `AnkiConnectReplay`: every read in `READ_ACTIONS`, `multi` included.

    `writes=True` also answers `WRITE_ACTIONS`, `NOTE_WRITE_ACTIONS`, `REPAIR_WRITE_ACTIONS`,
    `MEDIA_WRITE_ACTIONS`, `CARD_VALUE_WRITE_ACTIONS` and `TAG_WRITE_ACTIONS`, changing
    `collection`.
    `refuse_save=True` makes `saveDeckConfig` answer `false` and save nothing, as it did in
    spike 2.2 (Q5).
    """

    def answer(action: str, params: dict[str, Any]) -> dict[str, Any]:
        if writes and action in WRITE_ACTIONS:
            return _answer_write(collection, action, params, refuse_save=refuse_save)
        if writes and action in NOTE_WRITE_ACTIONS:
            return _answer_note_write(collection, action, params)
        if (
            writes
            and action
            in REPAIR_WRITE_ACTIONS
            | MEDIA_WRITE_ACTIONS
            | CARD_VALUE_WRITE_ACTIONS
            | TAG_WRITE_ACTIONS
        ):
            return _answer_repair_write(collection, action, params)
        return _answer(collection, action, params)

    def reply_to(action: str) -> Callable[[Any], Any]:
        return lambda body: answer(action, body.get("params", {}))

    def multi(body: Any) -> dict[str, Any]:
        inner = body.get("params", {}).get("actions", [])
        return _ok([answer(a["action"], a.get("params", {})) for a in inner])

    all_writes = (
        WRITE_ACTIONS
        | NOTE_WRITE_ACTIONS
        | REPAIR_WRITE_ACTIONS
        | MEDIA_WRITE_ACTIONS
        | CARD_VALUE_WRITE_ACTIONS
        | TAG_WRITE_ACTIONS
    )
    actions = READ_ACTIONS | all_writes if writes else READ_ACTIONS
    replies: dict[str, StubReply] = {action: reply_to(action) for action in actions}
    replies["multi"] = multi
    return replies


def sent_actions(sent: list[Any]) -> list[str]:
    """The v6 action of every request in an `AnkiConnectReplay.sent`, `multi`'s inner ones
    included, in order.
    """
    actions: list[str] = []
    for request in sent:
        body = request.body
        actions.append(body.get("action", body.get("method")))
        if body.get("action") == "multi":
            actions += [a["action"] for a in body.get("params", {}).get("actions", [])]
    return actions


def sent_queries(sent: list[Any]) -> list[str]:
    """Every `query` parameter the adapter sent, `multi`'s inner ones included."""
    bodies = [request.body for request in sent]
    for body in list(bodies):
        if body.get("action") == "multi":
            bodies += body.get("params", {}).get("actions", [])
    return [b["params"]["query"] for b in bodies if "query" in b.get("params", {})]


def sent_writes(sent: list[Any]) -> list[str]:
    """`sent_actions()` without the reads: every write the adapter sent, in order."""
    return [action for action in sent_actions(sent) if action not in READ_ACTIONS]
