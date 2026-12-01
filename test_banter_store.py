import os
import tempfile
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from banter_store import submit, public_comments, queue, approve, remove, Comment
class ModerationTests(unittest.TestCase):
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"BANTER_DB_PATH":d+"/comments.db","BANTER_ADMIN_TOKEN":"test-token","BANTER_SUBMISSIONS_ENABLED":"1"}):
            submit(Comment(body="足球討論"))
            self.assertEqual(public_comments(), [])
            with self.assertRaises(HTTPException):
                queue("Bearer wrong")
            auth="Bearer test-token"
            i=queue(auth)[0]["id"]
            with self.assertRaises(HTTPException):
                remove(i,"Bearer wrong")
            approve(i,auth)
            self.assertEqual(len(public_comments()),1)
            remove(i,auth)
            self.assertEqual(public_comments(),[])
    def test_disabled(self):
        with patch.dict(os.environ, {"BANTER_SUBMISSIONS_ENABLED":"0","BANTER_ADMIN_TOKEN":""}):
            with self.assertRaises(HTTPException):
                submit(Comment(body="test"))
            with self.assertRaises(HTTPException):
                queue("")

    def test_privacy_and_unicode_auth(self):
        with patch.dict(os.environ, {"BANTER_ADMIN_TOKEN":"test-token","BANTER_SUBMISSIONS_ENABLED":"1"}):
            for body in ("email: test@example.org", "電話 0912-345-678", "https://example.org"):
                with self.assertRaises(HTTPException) as e:
                    submit(Comment(body=body))
                self.assertEqual(e.exception.status_code,400)
            with self.assertRaises(HTTPException) as e:
                queue("Bearer 錯誤")
            self.assertEqual(e.exception.status_code,403)
