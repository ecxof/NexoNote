"""Flashcard contract tests, pinned to the behaviour of electron/database.cjs."""
from server.api import db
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

    def test_chosen_topic_is_kept(self):
        self.assertEqual(self.make_card(prompt="Q", back="A", topicId="mine")["topicId"], "mine")

    def test_delete_result(self):
        card = self.make_card(prompt="Q", back="A")
        self.assertEqual(cards.flashcards_delete(card["id"]), {"ok": True})
        self.assertEqual(cards.flashcards_delete(card["id"]), {"ok": False})


class TrueFalse(FlashcardTestCase):
    def stored_answer(self, card):
        with db.get_conn() as c:
            row = c.execute("SELECT answer_text FROM flashcards WHERE id = ?", (card["id"],)).fetchone()
        return card["correctAnswer"], row["answer_text"]

    def test_answer_follows_the_edit(self):
        card = self.make_card(type="true_false", prompt="Q", correctAnswer=True)
        self.assertEqual(self.stored_answer(card), (True, "True"))
        self.assertEqual(self.stored_answer(self.update(card, correctAnswer=False)), (False, "False"))
        self.assertEqual(self.stored_answer(self.update(card, correctAnswer=True)), (True, "True"))

    def test_unrelated_update_keeps_the_answer(self):
        card = self.make_card(type="true_false", prompt="Q", correctAnswer=False)
        self.assertEqual(self.stored_answer(self.update(card, prompt="Q2")), (False, "False"))


class ReviewSchedule(FlashcardTestCase):
    """Expected values were checked against computeSm2State in database.cjs."""

    NOW = "2026-01-31T10:00:00.000Z"

    def review(self, rating, difficulty=None, **card):
        card = self.make_card(prompt="Q", back="A", **card)
        body = cards.ReviewBody(rating=rating, reviewedAt=self.NOW, reviewMeta={"difficulty": difficulty})
        return cards.flashcards_review(card["id"], body)["flashcard"]

    def test_each_button_sets_its_own_delay(self):
        for rating, difficulty, due in (
            (0, "again", self.NOW),
            (3, "hard", "2026-01-31T13:00:00.000Z"),
            (4, "good", "2026-02-01T10:00:00.000Z"),
            (5, "easy", "2026-02-02T10:00:00.000Z"),
        ):
            with self.subTest(difficulty):
                # A long interval, so the button's delay cannot match it by chance.
                card = self.review(rating, difficulty, intervalDays=10, repetitionCount=3)
                self.assertEqual(card["nextReviewDate"], due)

    def test_failed_card_starts_over(self):
        card = self.review(2, intervalDays=10, repetitionCount=3)
        self.assertEqual((card["repetitionCount"], card["intervalDays"]), (0, 1))
        self.assertEqual(card["nextReviewDate"], "2026-02-01T10:00:00.000Z")
        self.assertAlmostEqual(card["easinessFactor"], 2.18)

    def test_passed_card_waits_longer_each_time(self):
        for repetitions, interval, expected in ((0, 0, 1), (1, 1, 6), (2, 6, 15)):
            with self.subTest(repetitions=repetitions):
                card = self.review(4, intervalDays=interval, repetitionCount=repetitions)
                self.assertEqual((card["repetitionCount"], card["intervalDays"]), (repetitions + 1, expected))

    def test_half_days_round_up(self):
        card = self.review(4, intervalDays=5, repetitionCount=2)  # 5 * 2.5 = 12.5
        self.assertEqual(card["intervalDays"], 13)
