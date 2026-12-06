"""The AnkiStore port (AD-1, AD-5): every Anki use case a feature can ask for.

Each method is one complete use case that the adapter runs under the Anki lock: readiness, sync,
the SetupState, the Setup preview and apply, Create, List, Get and Delete Capture, Save and Delete
Item, the Item reads, the Pronunciation queue and Rating, excluding an Item from
Pronunciation, clearing an Item's Anki flags, the example audio backfill, unlocking the
Study cards of Items whose Understand card has been answered, and the learning progress read.
Later entries add methods here, to the AnkiConnect adapter and to the fake in tests/fakes/ together.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Protocol

from language_lab.domain.captures import Capture
from language_lab.domain.catalog import Category, Language
from language_lab.domain.items import AudioIntent, Item, ItemContent
from language_lab.domain.progress import LanguageProgress
from language_lab.domain.pronunciation import PronunciationQueue, Rating
from language_lab.domain.setup import SetupPreview, SetupState
from language_lab.domain.sync import SyncOutcome


class AnkiStore(Protocol):
    async def reachable(self) -> bool:
        """Whether AnkiConnect answers. Raises `AppError(ANKI_BUSY)` when the lock wait runs out."""
        ...

    async def setup_state(self) -> SetupState:
        """Whether Anki is ready for feature writes (AD-19), from reads only under the lock.
        Raises `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def setup_preview(self) -> SetupPreview:
        """What Setup would change in Anki, from reads only (FR-6, AD-3): the plan items, the
        unrecognized content under the Prefix, the opt-in repair rows (`repairs`, entry 11),
        and the SetupState (AD-19), which only the items decide. Raises
        `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def setup_apply(self, plan_hash: str, repairs: Collection[str] = ()) -> SetupPreview:
        """Apply the confirmed plan and verify it (FR-6, AD-3), under one lock hold.

        Re-reads and diffs Anki, and raises `AppError(PLAN_CHANGED)` before any write when
        `plan_hash` isn't the fresh plan's: its items plus the offered repair rows whose key is
        in `repairs` (a key no longer offered drops out, so the hash differs). Then raises
        `AppError(SETUP_REQUIRED)` when Anki was set up by a newer release (`newer_schema`).
        Runs every Create and Repair item, then, for a Migrate item, the migrations and the
        SchemaVersion rewrite of older notes, then each checked repair; a write that fails
        doesn't end the run. Returns a fresh diff as the verification: its items are the
        discrepancies, its repairs every row still offered, with its fresh SetupState. Raises
        `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def sync(self) -> SyncOutcome:
        """Sync Anki with AnkiWeb to its end and return how it ended (`OK`, `AUTH_REQUIRED` or
        `ANKIWEB_UNREACHABLE`). Raises `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def unlock_answered_items(self) -> int:
        """Unlock the Study cards of every locked Item whose Understand card (ord 0) has been
        answered at least once, under one lock hold. Save locks a new Item: its note carries the
        manifest's lock tag (`<Prefix>::Locked`) and its Produce, Write and Example cards start
        suspended. Only notes carrying the tag are touched, found per Item note type with the
        exact scope plus fixed literals (AD-4): their suspended Produce and Write cards are
        unsuspended, the Example card only when `ExampleAudio` holds something, then the tag is
        removed. Prefix guarded and Setup gated. Returns how many Items were unlocked. Raises
        `AppError(SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def create_capture(self, capture_id: str, text: str, created_at: datetime) -> Capture:
        """Create the Capture `capture_id`, or return the one already stored (AD-20), under one
        lock hold. A new one is added to `<Prefix>::Captures` with `text` and `created_at` and
        its card suspended (AD-6); a stored one comes back unchanged and nothing is written. The
        CaptureId is matched in Python, never in a query (AD-4). Raises
        `AppError(SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def list_captures(self) -> list[Capture]:
        """Every Capture of the Prefix, its fields decoded through the codec, newest first by
        CreatedAt (equal times by CaptureId, descending), from reads only under one lock hold;
        not gated (AD-19). Raises `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def get_capture(self, capture_id: str) -> Capture:
        """The Capture `capture_id`, matched in Python and never in a query (AD-4), from reads
        only under one lock hold; not gated (AD-19). Raises
        `AppError(NOT_FOUND | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def delete_capture(self, capture_id: str) -> None:
        """Delete the Capture `capture_id`, its note and card, under one lock hold. The
        CaptureId is matched in Python and never in a query (AD-4); a CaptureId no Capture holds
        is already deleted, so nothing is written and the call succeeds. Raises
        `AppError(SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def save_item(
        self,
        item_id: str,
        language: Language,
        content: ItemContent,
        audio: AudioIntent = AudioIntent.KEEP,
        *,
        audio_bytes: bytes | None = None,
        example_audio_bytes: bytes | None = None,
    ) -> None:
        """Save the Item `item_id`, create-or-update by ItemId (AD-20), under one lock hold. The
        ItemId is matched in Python, never in a query (AD-4). A new one is added to its
        Language/Category Pronunciation deck with the lock tag, then cards 0-2 move to their
        Study decks (AD-6) and its Produce, Write and Example cards are suspended until
        `unlock_answered_items` frees them (on a locked note, example audio leaves the Example
        card suspended); a
        stored one has its fields updated, with Audio preserved for `keep`. `replace` stores
        exact MP3 bytes before the note and deletes differing old managed media after the
        note write and card placement succeed. `remove` stores nothing, writes an empty Audio
        field, then deletes the old managed media; a failure stops without compensation and
        leaves any leftover clip for Setup's `orphanMedia` repair. `example_audio_bytes`
        (a Vocabulary Item only, else `VALIDATION_FAILED`) is stored the same way as its
        `ExampleAudio`, and the Example card (ord 4) Anki then makes goes to its Study deck,
        unsuspended; a Vocabulary Item saved with a blank Example or ExampleRussian, or with
        another Example and no new bytes, has `ExampleAudio` emptied, its old clip deleted and
        its Example card suspended. A clip either audio field still names is never deleted. Raises
        `AppError(VALIDATION_FAILED | SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def store_example_audio(
        self, language: Language, item_id: str, example: str, audio_bytes: bytes
    ) -> bool:
        """Give the Vocabulary Item `item_id` of `language` its example audio (the backfill),
        under one lock hold: store the MP3 by its AD-7 name, write `ExampleAudio`, and move the
        Example card to its Study deck. Nothing is written, and False comes back, when the Item
        is gone, its Example is no longer `example`, its ExampleRussian is blank or its
        `ExampleAudio` already holds something. Prefix guarded and Setup gated. Raises
        `AppError(VALIDATION_FAILED | SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def get_media(self, name: str) -> bytes:
        """Read managed media under the lock, independent of the Setup write gate."""
        ...

    async def item_candidates(
        self, language: Language, category: Category, *, with_flags: bool = False
    ) -> list[Item]:
        """Every Item of `language` and `category`, its fields decoded through the codec, in note
        order, from the exact scope of that note type only, under one lock hold; not gated
        (AD-19). The duplicate check matches on them in the service (AD-12): no user text is in
        the query (AD-4). Each Item's `flagged` is False unless `with_flags` is given; then it is
        whether any of its cards carries an Anki flag (any colour, any ord), read under the same
        lock hold with the fixed `-flag:0` literal in the same exact scope. Without `with_flags`
        the reads are unchanged (the duplicate check and backfill never ask for it). Raises
        `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def get_item(self, language: Language, item_id: str) -> Item:
        """The Item `item_id` of either Category of `language`, matched in Python and never in a
        query (AD-4), from reads only under one lock hold; not gated (AD-19). Its
        `pronunciation_excluded` is whether its Pronounce Card (ord 3) is suspended, its
        `flagged` whether any of its cards carries an Anki flag. Raises
        `AppError(NOT_FOUND | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def delete_item(self, language: Language, item_id: str) -> None:
        """Delete the Language's matching Item notes and Cards, then matching managed media,
        under one lock hold. Cleanup runs even when the notes are already absent, so a retry
        finishes partial cleanup. Every write is Prefix guarded and Setup gated; the first
        failure stops the sequence without compensation. Raises
        `AppError(SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def pronunciation_queue(self, language: Language) -> PronunciationQueue:
        """The Language's new and due, unsuspended (and unburied) Pronounce Cards (ord 3) in its
        Pronunciation decks, from the exact manifest scopes only, under one lock hold; not gated
        (AD-19). Due Cards first, oldest due first, then new Cards in creation order (FR-30,
        AD-6), each Target decoded through the codec (AD-9) and marked new or not. Raises
        `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def answer_card(
        self, language: Language, card_id: int, reps: int, rating: Rating
    ) -> bool:
        """Answer the Pronounce Card `card_id` of `language` with `rating` through Anki's
        scheduler, under one lock hold (FR-34). When Anki's `reps` for it is no longer `reps`,
        the Rating already landed: nothing is sent and True (alreadyAnswered) comes back (AD-20).
        The answer is Prefix guarded and Setup gated. Raises `AppError(NOT_FOUND)` for a card
        outside the Language's Pronounce scope, and
        `AppError(SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def set_pronunciation_excluded(
        self, language: Language, item_id: str, excluded: bool
    ) -> None:
        """Exclude the Item `item_id` of `language` from Pronunciation (suspend its Pronounce
        Card, ord 3), or include it again (unsuspend it), under one lock hold. The Item is found
        in the exact scopes of both Categories, its ItemId matched in Python (AD-4); the flag
        lives in Anki only (AD-13). Only that one card is written, Prefix guarded and Setup
        gated, and only when its state differs: a flag that already matches writes nothing.
        The Study cards (ords 0-2) are never touched. Raises
        `AppError(NOT_FOUND | SETUP_REQUIRED | ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...

    async def clear_flag(self, language: Language, item_id: str) -> None:
        """Clear the Anki flag of every flagged card of the Item `item_id` of `language` (set it to
        0), under one lock hold. The Item is found in the exact scopes of both Categories, its
        ItemId matched in Python (AD-4); the flag lives in Anki only (AD-13). Only cards whose
        flag isn't 0 are written, Prefix guarded and Setup gated: an Item with no flagged card
        writes nothing. Raises `AppError(NOT_FOUND | SETUP_REQUIRED | ANKI_UNAVAILABLE |
        ANKI_BUSY)`.
        """
        ...

    async def progress(self) -> tuple[LanguageProgress, ...]:
        """The learning progress of every Language, in Language order, each with its
        Categories in Category order, from Anki's card states only (AD-13): one `findCards` per
        Item note type (its exact scope, AD-4) and one `cardsInfo` for every card found, under one
        lock hold; reads only, not gated (AD-19). Captures and French Reading Rules are not
        counted. Raises `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`.
        """
        ...
