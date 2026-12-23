"""Contract tests for the FastAPI routes, run against an in-memory database.

    python -m unittest discover -s server/tests -t .

Each case pins behaviour the Electron tier (electron/database.cjs) already has,
so the two implementations of the contract cannot drift apart unnoticed.
"""
import unittest
from unittest import mock

from fastapi import HTTPException

from server.api import db
from server.api.routers import folders, notes, pdfs


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        # Never touch a real database, whatever NEXONOTE_DATA_DIR is set to.
        for name, value in (("DATA_DIR", ""), ("DB_PATH", ":memory:")):
            patcher = mock.patch.object(db, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        db.close()
        db.init()
        self.addCleanup(db.close)
        self.parent = self.make_folder("Parent")

    def make_folder(self, name, parent_id=None):
        return folders.folders_create(folders.FolderCreate(name=name, parentId=parent_id))

    def make_note(self):
        return notes.notes_create(notes.NoteCreate(folderId=self.parent["id"]))

    def make_pdf(self):
        return pdfs.pdfs_add(
            pdfs.PdfCreate(filePath="a.pdf", title="A", folderId=self.parent["id"])
        )


class MoveToRoot(ApiTestCase):
    def test_note(self):
        note = self.make_note()
        moved = notes.notes_update(note["id"], notes.NoteUpdate(folderId=None))
        self.assertIsNone(moved["folderId"])

    def test_pdf(self):
        pdf = self.make_pdf()
        moved = pdfs.pdfs_update(pdf["id"], pdfs.PdfUpdate(folderId=None))
        self.assertIsNone(moved["folderId"])

    def test_folder(self):
        child = self.make_folder("Child", self.parent["id"])
        moved = folders.folders_update(child["id"], folders.FolderUpdate(parentId=None))
        self.assertIsNone(moved["parentId"])

    def test_omitted_folder_is_left_alone(self):
        note = notes.notes_update(self.make_note()["id"], notes.NoteUpdate(title="New"))
        pdf = pdfs.pdfs_update(self.make_pdf()["id"], pdfs.PdfUpdate(title="New"))
        child = self.make_folder("Child", self.parent["id"])
        child = folders.folders_update(child["id"], folders.FolderUpdate(name="New"))
        self.assertEqual(note["folderId"], self.parent["id"])
        self.assertEqual(pdf["folderId"], self.parent["id"])
        self.assertEqual(child["parentId"], self.parent["id"])


class FolderCycles(ApiTestCase):
    def assert_rejected(self, folder_id, parent_id):
        with self.assertRaises(HTTPException) as caught:
            folders.folders_update(folder_id, folders.FolderUpdate(parentId=parent_id))
        self.assertEqual(caught.exception.status_code, 400)

    def test_into_itself(self):
        self.assert_rejected(self.parent["id"], self.parent["id"])

    def test_into_a_descendant(self):
        child = self.make_folder("Child", self.parent["id"])
        grandchild = self.make_folder("Grandchild", child["id"])
        self.assert_rejected(self.parent["id"], grandchild["id"])

    def test_stored_loop_is_refused_rather_than_followed_forever(self):
        a, b, other = (self.make_folder(name) for name in ("A", "B", "Other"))
        with db.get_conn() as c:
            c.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (b["id"], a["id"]))
            c.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (a["id"], b["id"]))
        self.assert_rejected(other["id"], a["id"])

    def test_valid_move_is_allowed(self):
        other = self.make_folder("Other")
        moved = folders.folders_update(other["id"], folders.FolderUpdate(parentId=self.parent["id"]))
        self.assertEqual(moved["parentId"], self.parent["id"])


class DeleteResult(ApiTestCase):
    def test_existing(self):
        self.assertEqual(notes.notes_delete(self.make_note()["id"]), {"ok": True})
        self.assertEqual(pdfs.pdfs_remove(self.make_pdf()["id"]), {"ok": True})

    def test_missing(self):
        self.assertEqual(notes.notes_delete("missing"), {"ok": False})
        self.assertEqual(pdfs.pdfs_remove("missing"), {"ok": False})


if __name__ == "__main__":
    unittest.main()
