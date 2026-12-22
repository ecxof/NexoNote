"""Flashcard contract tests, pinned to the behaviour of electron/database.cjs."""
from server.api.routers import flashcards as cards
from server.tests.test_api import ApiTestCase


class FlashcardTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.note = self.make_note()

    def make_card(self, **fields):
        return cards.flashcards_create(cards.FlashcardCreate(noteId=self.note["id"], **fields))

    def update(self, card, **fields):
        return cards.flashcards_update(card["id"], cards.FlashcardUpdate(**fields))


class ClearFields(FlashcardTestCase):
    def setUp(self):
        super().setUp()
        self.card = self.make_card(
            prompt="Q", back="A", explanation="Because", topicId="topic",
            lastReviewDate="2026-01-01T00:00:00.000Z", nextReviewDate="2026-01-02T00:00:00.000Z",
        )

    def test_null_clears_nullable_fields(self):
        card = self.update(
            self.card, explanation=None, topicId=None, lastReviewDate=None, nextReviewDate=None
        )
        self.assertEqual(card["explanationText"], "")
        for field in ("topicId", "lastReviewDate", "nextReviewDate"):
            self.assertIsNone(card[field], field)

    def test_empty_text_clears(self):
        self.assertEqual(self.update(self.card, explanation="")["explanationText"], "")
        self.assertEqual(self.update(self.card, prompt="", back="")["prompt"], "")

    def test_text_aliases(self):
        card = self.update(self.card, questionText="Q2", answerText="A2", explanationText="E2")
        self.assertEqual((card["prompt"], card["back"], card["explanationText"]), ("Q2", "A2", "E2"))

    def test_omitted_fields_are_left_alone(self):
        card = self.update(self.card, status="SAVED")
        for field in ("prompt", "back", "explanationText", "topicId", "lastReviewDate", "nextReviewDate"):
            self.assertEqual(card[field], self.card[field], field)


class MultipleChoice(FlashcardTestCase):
    OPTIONS = [{"text": ""}, {"text": "wrong"}, {"text": "right"}]

    def assert_right(self, card):
        self.assertEqual(card["correctOptionText"], "right")
        self.assertEqual(card["correctOptionIndex"], 1)
        self.assertEqual([o["isCorrect"] for o in card["options"]], [False, True])

    def test_create_with_a_blank_option(self):
        self.assert_right(self.make_card(type="mcq", prompt="Q", options=self.OPTIONS, correctOptionIndex=2))

    def test_update_with_a_blank_option(self):
        card = self.make_card(type="mcq", prompt="Q", options=[{"text": "x", "isCorrect": True}])
        self.assert_right(self.update(card, options=self.OPTIONS, correctOptionIndex=2))

    def test_unrelated_update_keeps_the_answer(self):
        card = self.make_card(type="mcq", prompt="Q", options=self.OPTIONS, correctOptionIndex=2)
        self.assert_right(self.update(card, prompt="Q2"))

    def test_no_option_marked_correct(self):
        card = self.make_card(type="mcq", prompt="Q", options=[{"text": "a"}, {"text": "b"}])
        self.assertIsNone(card["correctOptionIndex"])


class CreateAndDelete(FlashcardTestCase):
    def test_topic_defaults_to_the_notes_folder(self):
        self.assertEqual(self.make_card(prompt="Q", back="A")["topicId"], self.parent["id"])

    def test_delete_result(self):
        card = self.make_card(prompt="Q", back="A")
        self.assertEqual(cards.flashcards_delete(card["id"]), {"ok": True})
        self.assertEqual(cards.flashcards_delete(card["id"]), {"ok": False})
