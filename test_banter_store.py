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

    def test_spam_limits_and_duplicate_after_delete(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"BANTER_DB_PATH":d+"/comments.db","BANTER_ADMIN_TOKEN":"test-token","BANTER_SUBMISSIONS_ENABLED":"1","BANTER_DATABASE_URL":""}):
            submit(Comment(body="球隊 Ａ"))
            remove(queue("Bearer test-token")[0]["id"],"Bearer test-token")
            with self.assertRaises(HTTPException) as e:
                submit(Comment(body="球隊 a"))
            self.assertEqual(e.exception.status_code,409)
            for i in range(4):
                submit(Comment(body="不同觀點 "+str(i)))
            with self.assertRaises(HTTPException) as e:
                submit(Comment(body="第六則留言"))
            self.assertEqual(e.exception.status_code,429)

    def test_reports_and_mute(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from banter_store import router
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"BANTER_DB_PATH":d+"/comments.db","BANTER_ADMIN_TOKEN":"test-token","BANTER_SUBMISSIONS_ENABLED":"1","BANTER_DATABASE_URL":""}):
            app=FastAPI()
            app.include_router(router)
            api=TestClient(app)
            auth={"Authorization":"Bearer test-token"}
            self.assertEqual(api.post("/api/banter/comments",json={"body":"球迷觀點"}).status_code,201)
            i=api.get("/api/banter/admin/comments",headers=auth).json()[0]["id"]
            public=f"/api/banter/comments/{i}/report"
            admin=f"/api/banter/admin/comments/{i}"
            self.assertEqual(api.post(public,json={"reason":"attack"}).status_code,404)
            self.assertEqual(api.post(admin+"/approve",headers=auth).status_code,200)
            self.assertEqual(api.post(public,json={"reason":"attack"}).status_code,201)
            self.assertEqual(api.post(public,json={"reason":"spam"}).status_code,409)
            self.assertEqual(api.get(admin+"/reports").status_code,403)
            self.assertEqual(api.get(admin+"/reports",headers=auth).json(),[{"reason":"attack","total":1}])
            self.assertEqual(api.post(admin+"/mute").status_code,403)
            self.assertEqual(api.post(admin+"/mute",headers=auth).status_code,200)
            self.assertEqual(api.post("/api/banter/comments",json={"body":"另一觀點"}).status_code,403)
            self.assertEqual(api.post(admin+"/unmute",headers=auth).status_code,200)
            self.assertEqual(api.post("/api/banter/comments",json={"body":"另一觀點"}).status_code,201)
            self.assertEqual(api.delete(admin,headers=auth).status_code,200)
            self.assertEqual(api.post(public,json={"reason":"attack"}).status_code,404)

    def test_mute_revocation_after_comment_deletion(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from banter_store import router
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"BANTER_DB_PATH":d+"/comments.db","BANTER_ADMIN_TOKEN":"test-token","BANTER_SUBMISSIONS_ENABLED":"1","BANTER_DATABASE_URL":""}):
            app=FastAPI()
            app.include_router(router)
            api=TestClient(app)
            auth={"Authorization":"Bearer test-token"}
            self.assertEqual(api.post("/api/banter/comments",json={"body":"測試留言"}).status_code,201)
            i=api.get("/api/banter/admin/comments",headers=auth).json()[0]["id"]
            path=f"/api/banter/admin/comments/{i}"
            self.assertEqual(api.post(path+"/mute",headers=auth).status_code,200)
            self.assertEqual(api.delete(path,headers=auth).status_code,200)
            self.assertEqual(api.get("/api/banter/admin/mutes").status_code,403)
            rows=api.get("/api/banter/admin/mutes",headers=auth).json()
            self.assertEqual(len(rows),1)
            mute_path="/api/banter/admin/mutes/"+rows[0]["mute_id"]
            self.assertEqual(api.delete(mute_path).status_code,403)
            self.assertEqual(api.post("/api/banter/comments",json={"body":"另一留言"}).status_code,403)
            self.assertEqual(api.delete(mute_path,headers=auth).status_code,200)
            self.assertEqual(api.get("/api/banter/admin/mutes",headers=auth).json(),[])
            self.assertEqual(api.post("/api/banter/comments",json={"body":"另一留言"}).status_code,201)

    def test_cloud_requires_database_and_independent_secret(self):
        with patch.dict(os.environ, {"MATCHDAY_CLOUD":"1","BANTER_SUBMISSIONS_ENABLED":"1","BANTER_ADMIN_TOKEN":"test-token","BANTER_RATE_SECRET":"","BANTER_DATABASE_URL":""}):
            with self.assertRaises(HTTPException) as e:
                submit(Comment(body="測試留言"))
            self.assertEqual(e.exception.status_code,503)
        with patch.dict(os.environ, {"MATCHDAY_CLOUD":"1","BANTER_SUBMISSIONS_ENABLED":"1","BANTER_ADMIN_TOKEN":"test-token","BANTER_RATE_SECRET":"test-token","BANTER_DATABASE_URL":"postgresql://unused.invalid/test"}):
            with self.assertRaises(HTTPException) as e:
                submit(Comment(body="測試留言"))
            self.assertEqual(e.exception.status_code,503)
