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
            page.route("**/api/banter/comments",lambda r:r.fulfill(json=[{"id":1,"body":"球迷測試留言","created":"2026-12-01"}]))
            page.route("**/api/banter/comments/1/report",lambda r:r.fulfill(status=201,json={"ok":True}))
            page.route("**/api/banter/admin/comments",lambda r:r.fulfill(json=[{"id":1,"body":"球迷測試留言","state":"approved","created":"2026-12-01","report_count":1,"can_mute":1,"muted_until":None}]))
            page.route("**/api/banter/admin/comments/1/reports",lambda r:r.fulfill(json=[{"reason":"attack","total":1}]))
            page.route("**/api/banter/admin/mutes",lambda r:r.fulfill(json=[{"mute_id":"a"*64,"until_stamp":4102444800}]))
            page.route("**/api/preview-status",lambda r:r.fulfill(json={"edition":"7.7-rc1","community_configured":False,"global_goat_configured":False}))
            for path in ("preview.html","learn.html","roles.html","team.html","banter.html","banter-admin.html","goat.html"):
                page.goto(base+"/"+path)
                assert page.locator("h1").is_visible(),path
                assert page.locator("body.intel").count()==1,path
                assert page.locator(".intel-hero h1").is_visible(),path
                assert page.locator(".intel-nav a").count()==7,path
                assert page.locator(".intel-nav a[href=\"/\"]").is_visible(),path
                assert page.locator(".intel-hero").evaluate("(e)=>getComputedStyle(e).borderRadius") in ("16px","20px"),path
                if path!="banter-admin.html":
                    assert page.locator(".intel-nav a[aria-current=page]").count()==1,path
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),(width,path)
                if path=="preview.html":
                    page.get_by_text("公開留言：未開放",exact=True).wait_for()
                    assert page.get_by_text("全球助力：未開放",exact=True).is_visible()
                    assert page.get_by_role("link",name="42種角色百科").is_visible()
                if path=="goat.html":
                    page.locator("#mute").check()
                    page.locator("#messi").click()
                    page.locator("#ronaldo").click()
                    assert "梅西 1" in page.locator("#personal").inner_text()
                    assert "C羅 1" in page.locator("#personal").inner_text()
                    page.locator("#volume").fill("0.2")
                    page.reload()
                    assert page.locator("#mute").is_checked()
                    assert float(page.locator("#volume").input_value())==0.2
                if path=="roles.html":
                    assert page.locator("#out article").count()==42
                    for button in page.locator("#out article .role-play").all():
                        button.click()
                    assert page.locator("#out article svg animateMotion").count()==42
                    assert page.locator("#out svg [data-highlight]").count()==42
                    assert page.locator("#out svg [data-opponent]").count()==42*11
                    assert page.locator("#out svg [data-response]").count()==42*2
                    page.locator("#q").fill("False Nine")
                    assert page.locator("#out article").count()==1
                    page.locator("#roleSpeed").select_option("6")
                    page.locator(".role-play").click()
                    assert page.locator("animateMotion").get_attribute("dur")=="6s"
                    page.get_by_role("button",name="暫停",exact=True).click()
                    svg=page.locator("#out svg")
                    assert svg.evaluate("(s)=>s.animationsPaused()")
                    assert svg.evaluate("""s=>{const c=s.querySelector('animateMotion').parentNode;s.setCurrentTime(0);const a=c.getCTM().e;s.setCurrentTime(3);return Math.abs(c.getCTM().e-a)>1}""")
                    page.get_by_role("button",name="重播",exact=True).click()
                    assert not svg.evaluate("(s)=>s.animationsPaused()")
                if path=="banter-admin.html":
                    page.locator("#token").fill("test-token")
                    page.locator("#load").click()
                    page.get_by_role("button",name="查看檢舉原因").click()
                    page.get_by_text("人身攻擊 1 則",exact=True).wait_for()
                    assert page.get_by_role("button",name="禁言24小時").is_visible()
                    page.locator("#loadMutes").click()
                    page.get_by_role("button",name="解除此禁言").wait_for()
                    page.locator("#logout").click()
                    assert page.locator("#muteList article").count()==0
                    assert page.locator("#list article").count()==0
                if path=="banter.html":
                    page.locator("#publicComments select").select_option("attack")
                    page.locator("#publicComments button").click()
                    page.get_by_text("已送交站長審查",exact=True).wait_for()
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
                    assert "零封取勝率" in page.locator("#details").inner_text()
                    assert page.locator(".team-form-strip .form-result").count()==4
                    assert page.get_by_role("img",name="選定樣本累計場均積分曲線").count()==2
                if path=="learn.html":
                    assert page.locator("#sport").input_value()=="soccer"
                    page.locator("#demoChapters button").nth(2).click()
                    assert "階段 3 / 4" in page.locator("#demoPhase").inner_text()
                    assert page.locator("#demoChapters button[aria-pressed=true]").count()==1
                    page.locator("#clubChapters button").nth(1).click()
                    assert "階段 2 / 4" in page.locator("#clubStep").inner_text()
                    # Sample exact event boundaries and 101 frames for all authored scenarios.
                    check=page.evaluate("""() => {
                        const E=window.V77Coaching,keys=Object.keys(E.scenes);
                        const dist=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
                        for(const k of keys){
                            const sc=E.scenes[k];let prev=sc.initial;
                            for(const e of sc.events){
                                if(e.from.join()!==prev.join())return 'broken possession '+k;
                                if(dist(E.sample(k,e.start-1e-7).ball,E.sample(k,e.start+1e-7).ball)>.001)return 'jump at pass start '+k;
                                if(dist(E.sample(k,e.end-1e-7).ball,E.sample(k,e.end+1e-7).ball)>.001)return 'jump at reception '+k;
                                prev=e.to;
                            }
                            for(let i=0;i<=100;i++){
                                const v=E.sample(k,i/100);
                                if(k==='psg'&&i===50&&dist(v.a[9],E.sample('narrow',.5).a[9])<5)return 'PSG striker lacks distinct drop';
                                if(k==='psg'&&i===100&&(v.holder[0]!=='blue'||v.holder[1]!==8||v.a[10][1]<85||v.a[2][0]>40))return 'PSG width or rest defence missing';
                                if(k==='arsenal'&&i===100&&(v.holder[0]!=='blue'||v.holder[1]!==6))return 'missing Arsenal recovery outlet';
                                if(k==='arsenal'&&i===75&&dist(v.a[1],E.sample('press',.75).a[1])<5)return 'Arsenal fullback lacks distinct support';
                                if(v.a.length!==11||v.b.length!==11||!v.cover.length)return 'bad shape '+k;
                                if([...v.a,...v.b,v.ball].some(p=>p.some(x=>!Number.isFinite(x)||x<0||x>100)))return 'out of bounds '+k;
                                if(!v.active&&dist(v.ball,(v.holder[0]==='blue'?v.a:v.b)[v.holder[1]])>.001)return 'ball not attached '+k;
                            }
                        }
                        for(const k of ['counter','press','real','arsenal']){
                            if(E.sample(k,0).holder[0]!=='red'||E.sample(k,1).holder[0]!=='blue')return 'no turnover '+k;
                        }
                        return keys.length;
                    }""")
                    assert check==9,check
                    page.locator("#sport").select_option("soccer")
                    page.locator("#term").select_option("counter")
                    page.locator("#demoProgress").evaluate("(e)=>{e.value=0;e.dispatchEvent(new Event('input'))}")
                    assert "紅隊持球" in page.locator("#demoPhase").inner_text()
                    page.locator("#demoProgress").evaluate("(e)=>{e.value=100;e.dispatchEvent(new Event('input'))}")
                    assert "藍隊持球" in page.locator("#demoPhase").inner_text()
                    if width==390:
                        Path("v77-visual").mkdir(exist_ok=True)
                        page.locator("#basics").screenshot(path="v77-visual/academy-counter-mobile.png")
                        for pct in (0,22,38,64,100):
                            page.locator("#demoProgress").evaluate("(e,n)=>{e.value=n;e.dispatchEvent(new Event(\"input\"))}",pct)
                            page.locator("#pitch").screenshot(path=f"v77-visual/counter-{pct:03d}.png")
                    page.locator("#demoSpeed").select_option("2")
                    for term in ("counter","press","wide","narrow","utility"):
                        page.locator("#term").select_option(term)
                        for sport in ("soccer","basket","base"):
                            page.locator("#sport").select_option(sport)
                            page.locator("#demoProgress").evaluate("(e)=>{e.value=65;e.dispatchEvent(new Event(\"input\"))}")
                            assert "階段 3 / 4" in page.locator("#demoPhase").inner_text()
                    page.locator("#reset").click()
                    assert "階段 1 / 4" in page.locator("#demoPhase").inner_text()
                    for club in ("psg","city","real","arsenal"):
                        page.locator("#club").select_option(club)
                        page.locator("#phase").select_option("0")
                        assert page.locator("#clubPitch [data-player]").count()==11
                        assert page.locator("#clubPitch [data-opponent]").count()==11
                        assert page.locator("#clubPitch [data-ball]").count()==1
                        assert "階段 1 / 4" in page.locator("#clubStep").inner_text()
                        before=page.locator("#clubPitch [data-player]").evaluate_all("(xs)=>xs.map(x=>[x.getAttribute('cx'),x.getAttribute('cy')])")
                        page.locator("#phase").select_option("1")
                        after=page.locator("#clubPitch [data-player]").evaluate_all("(xs)=>xs.map(x=>[x.getAttribute('cx'),x.getAttribute('cy')])")
                        assert before!=after
                        assert "階段 4 / 4" in page.locator("#clubStep").inner_text()
                    if width==390:
                        page.locator("#club-tactics").screenshot(path="v77-visual/club-tactics-mobile.png")
                    page.locator("#clubReset").click()
                    page.locator("#clubPlay").click()
                    page.wait_for_function("Number(document.getElementById('clubProgress').value)>10")
                    page.locator("#clubPause").click()
                    value=page.locator("#clubProgress").input_value()
                    page.wait_for_timeout(100)
                    assert page.locator("#clubProgress").input_value()==value
                    page.locator("#clubReset").click()
                    assert float(page.locator("#clubProgress").input_value())==0
                    page.locator("#player").select_option("cam")
                    page.locator("#position").select_option("LB")
                    assert "公開證據" in page.locator("#positionFit").inner_text()
                    page.locator("#player").select_option("stones")
                    page.locator("#position").select_option("CB")
                    assert "公開證據" in page.locator("#positionFit").inner_text()
                    page.locator("#lessonAnswers button").first.click()
                    assert "答對了" in page.locator("#lessonFeedback").inner_text()
                    page.locator("#lessonNext").click()
                    assert "2 / 12" in page.locator("#lessonQuestion").inner_text()
                    for i in range(1,12):
                        page.locator("#lessonAnswers button").first.click()
                        if i<11:
                            page.locator("#lessonNext").click()
                    assert "完成 1 次" in page.locator("#lessonBest").inner_text()
                    page.reload()
                    assert "完成 1 次" in page.locator("#lessonBest").inner_text()
                    page.locator("#lessonClear").click()
                    assert "完成 0 次" in page.locator("#lessonBest").inner_text()
                    page.locator("#compareA").select_option("val")
                    page.locator("#compareB").select_option("arda")
                    page.locator("#comparePosition").select_option("RB")
                    assert page.locator("#positionCompare article").count()==1
                    assert "公開角色證據" in page.locator("#positionCompare").inner_text()
                    assert "N/A" in page.locator("#positionCompare").inner_text()
                    page.locator("#comparePosition").select_option("")
                    assert page.locator("#positionCompare article").count()==8
                    assert "僅 A 有收錄證據" in page.locator("#compareSummary").inner_text()
                    assert "未收錄不代表不能踢該位置" in page.locator("#compareSummary").inner_text()
                    page.locator("#player").select_option("kimmich")
                    page.locator("#position").select_option("RB")
                    assert "公開證據" in page.locator("#positionFit").inner_text()
                    page.locator("#player").select_option("saka")
                    page.locator("#position").select_option("LB")
                    assert "公開證據" in page.locator("#positionFit").inner_text()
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
