from pathlib import Path
from threading import Thread
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
from playwright.sync_api import sync_playwright
from team_intelligence import summarize_team

server=ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=str(Path(__file__).parent/"static")))
Thread(target=server.serve_forever,daemon=True).start()
base=f"http://127.0.0.1:{server.server_port}"
try:
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for width in (375,390,430):
            page=browser.new_page(viewport={"width":width,"height":844},is_mobile=True,has_touch=True)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.route("**/api/leagues?*",lambda r:r.fulfill(json=[{"id":"test","name":"測試聯賽","ready":True}]))
            page.route("**/api/teams?*",lambda r:r.fulfill(json={"teams":["A","B"]}))
            rows=[("2026-01-01","A","B",2,0),("2026-01-02","B","A",1,1)]
            page.route("**/api/team-intelligence?*",lambda r:r.fulfill(json=summarize_team(rows,"B" if "team=B" in r.request.url else "A")))
            page.route("**/api/banter/comments",lambda r:r.fulfill(json=[]))
            for path in ("learn.html","roles.html","team.html","banter.html","banter-admin.html","goat.html"):
                page.goto(base+"/"+path)
                assert page.locator("h1").is_visible(),path
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),(width,path)
                if path=="goat.html":
                    page.locator("#mute").check()
                    page.locator("#messi").click()
                    page.locator("#ronaldo").click()
                    assert "梅西 1" in page.locator("#personal").inner_text()
                    assert "C羅 1" in page.locator("#personal").inner_text()
                if path=="roles.html":
                    assert page.locator("#out article").count()==42
                    for button in page.locator("#out article button").all():
                        button.click()
                    assert page.locator("#out article svg animateMotion").count()==42
                    page.locator("#q").fill("False Nine")
                    assert page.locator("#out article").count()==1
                if path=="banter.html":
                    page.locator("#m").click()
                    assert "梅西" in page.locator("#vote").inner_text()
                    assert page.locator("#xi select").count()==11
                    weights=page.locator("#goatmetrics input[type=range]")
                    assert weights.count()==8
                    weights.evaluate_all("(xs)=>xs.forEach(x=>{x.value=0;x.dispatchEvent(new Event('input'))})")
                    assert "請設定至少一項權重" in page.locator("#score").inner_text()
                    weights.nth(4).evaluate("(x)=>{x.value=100;x.dispatchEvent(new Event('input'))}")
                    assert "梅西 92.14" in page.locator("#score").inner_text()
                    assert "C羅 100.00" in page.locator("#score").inner_text()
                    page.locator("#resetWeights").click()
                    assert weights.evaluate_all("(xs)=>xs.every(x=>x.value==='50')")
                if path=="team.html":
                    page.locator("#details h2").first.wait_for()
                    assert "雙方進球率" in page.locator("#details").inner_text()
                    assert "近期走勢" in page.locator("#details").inner_text()
                    assert "單場進球分布" in page.locator("#details").inner_text()
                if path=="learn.html":
                    for club in ("psg","city","real","arsenal"):
                        page.locator("#club").select_option(club)
                        page.locator("#phase").select_option("0")
                        assert page.locator("#clubPitch [data-player]").count()==11
                        before=page.locator("#clubPitch [data-player]").evaluate_all("(xs)=>xs.map(x=>[x.getAttribute('cx'),x.getAttribute('cy')])")
                        page.locator("#phase").select_option("1")
                        after=page.locator("#clubPitch [data-player]").evaluate_all("(xs)=>xs.map(x=>[x.getAttribute('cx'),x.getAttribute('cy')])")
                        assert before!=after
                    page.locator("#player").select_option("val")
                    page.locator("#position").select_option("RB")
                    assert "公開證據" in page.locator("#positionFit").inner_text()
                    page.locator("#player").select_option("arda")
                    assert "N/A" in page.locator("#positionFit").inner_text()
                    page.locator("#position").select_option("CAM")
                    assert "教學假設" in page.locator("#positionFit").inner_text()
                    page.locator("#play").click()
                    page.locator("#pause").click()
            assert not errors,errors
            page.close()
        browser.close()
finally:
    server.shutdown()
