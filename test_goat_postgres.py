import os
import unittest
from urllib.parse import urlsplit
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI
from fastapi.testclient import TestClient
from goat_clicks import router, database

@unittest.skipUnless(os.getenv("GOAT_TEST_DATABASE") == "1", "isolated CI database required")
class GoatIntegration(unittest.TestCase):
    def setUp(self):
        url = urlsplit(os.getenv("BANTER_DATABASE_URL", ""))
        if (url.hostname, url.path, url.username) not in {
            ("localhost", "/goat_test", "goat_test"),
            ("127.0.0.1", "/goat_test", "goat_test"),
        }:
            self.fail("Destructive integration tests require the isolated local goat_test database")
        app = FastAPI()
        app.include_router(router)
        self.api = TestClient(app)
        with database() as c:
            c.execute("TRUNCATE v77_goat_batches, v77_goat_totals")
    def batch(self, player="messi", count=10, client=None):
        return dict(client=str(client or uuid4()), batch=str(uuid4()), player=player, count=count)
    def post(self,b):
        return self.api.post("/api/goat/clicks",json=b)
    def test_shared_and_replay(self):
        b=self.batch()
        self.assertEqual(self.post(b).status_code,200)
        self.assertEqual(self.post(b).status_code,200)
        self.assertEqual(self.post(dict(b,count=11)).status_code,409)
        self.assertEqual(self.post(self.batch("ronaldo",7)).status_code,200)
        self.assertEqual(self.api.get("/api/goat/totals").json(),{"messi":10,"ronaldo":7})
    def test_concurrent(self):
        batches=[self.batch(count=3) for _ in range(12)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(lambda b:self.post(b).status_code,batches)),[200]*12)
        self.assertEqual(self.api.get("/api/goat/totals").json()["messi"],36)
    def test_limits(self):
        client=uuid4()
        for _ in range(4):
            self.assertEqual(self.post(self.batch(count=30,client=client)).status_code,200)
        self.assertEqual(self.post(self.batch(count=1,client=client)).status_code,429)
        self.assertEqual(self.post(self.batch(count=31)).status_code,422)
        self.assertEqual(self.api.get("/api/goat/totals").json()["messi"],120)
    def test_banter_postgres_lifecycle(self):
        from unittest.mock import patch
        from banter_store import router as banter_router, db
        app=FastAPI()
        app.include_router(banter_router)
        api=TestClient(app)
        with db() as c:
            c.execute("DELETE FROM comments")
            c.execute("DELETE FROM v77_banter_events")
            for table in ("v77_banter_authors","v77_banter_reports","v77_banter_mutes"):
                c.execute("DELETE FROM "+table)
        with patch.dict(os.environ, {"BANTER_ADMIN_TOKEN":"ci-moderator","BANTER_SUBMISSIONS_ENABLED":"1"}):
            auth={"Authorization":"Bearer ci-moderator"}
            self.assertEqual(api.post("/api/banter/comments",json={"body":"球技討論"}).status_code,201)
            self.assertEqual(api.get("/api/banter/comments").json(),[])
            self.assertEqual(api.get("/api/banter/admin/comments").status_code,403)
            rows=api.get("/api/banter/admin/comments",headers=auth).json()
            self.assertEqual(len(rows),1)
            path="/api/banter/admin/comments/"+str(rows[0]["id"])
            self.assertEqual(api.post(path+"/approve",headers=auth).status_code,200)
            self.assertEqual(len(api.get("/api/banter/comments").json()),1)
            report_path="/api/banter/comments/"+str(rows[0]["id"])+"/report"
            self.assertEqual(api.post(report_path,json={"reason":"attack"}).status_code,201)
            self.assertEqual(api.post(report_path,json={"reason":"attack"}).status_code,409)
            self.assertEqual(api.post(path+"/mute").status_code,403)
            self.assertEqual(api.post(path+"/mute",headers=auth).status_code,200)
            self.assertEqual(api.post("/api/banter/comments",json={"body":"禁言測試"}).status_code,403)
            self.assertEqual(api.delete(path,headers=auth).status_code,200)
            self.assertEqual(api.get("/api/banter/admin/mutes").status_code,403)
            mutes=api.get("/api/banter/admin/mutes",headers=auth).json()
            self.assertEqual(len(mutes),1)
            self.assertEqual(api.delete("/api/banter/admin/mutes/"+mutes[0]["mute_id"],headers=auth).status_code,200)
            self.assertEqual(api.get("/api/banter/comments").json(),[])
            self.assertEqual(api.post("/api/banter/comments",json={"body":"球技討論"}).status_code,409)
            for i in range(4):
                self.assertEqual(api.post("/api/banter/comments",json={"body":"觀點"+str(i)}).status_code,201)
            self.assertEqual(api.post("/api/banter/comments",json={"body":"額外留言"}).status_code,429)
if __name__=="__main__":
    unittest.main()
