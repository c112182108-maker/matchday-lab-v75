"""Headless Chromium against a dedicated server with an empty test database."""
from datetime import date
import os

import httpx
from playwright.sync_api import expect, sync_playwright


def main():
    base = os.getenv('MATCHDAY_BROWSER_URL', 'http://127.0.0.1:3100')
    token = os.getenv('MATCHDAY_BROWSER_TOKEN', '')
    with httpx.Client(base_url=base, timeout=10) as client:
        health = client.get('/api/ready').raise_for_status().json()
        assert len(health['trained']) == 6
        epl = client.get('/api/teams?league=EPL').raise_for_status().json()
        upcoming = epl['fixtures']
        ratings = epl['elo_rankings']
        assert set(epl['crests']) == set(epl['teams'])
        credits = client.get('/api/crest-credits').raise_for_status().json()
        assert not credits['missing'] and credits['total'] == len(credits['clubs'])
        assert credits['editorial_count'] > 0
        for crest in credits['clubs'].values():
            assert (crest['source'].startswith(('https://commons.wikimedia.org/wiki/File:',
                                                'https://football-logos.cc/'))
                    or crest['source'] == 'user supplied')
            assert crest['license'] and crest['url'].startswith('/crests/')
            asset = client.get(crest['url']).raise_for_status()
            assert asset.headers['content-type'].split(';')[0] in ('image/png','image/jpeg')
            assert asset.content.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff'))
        for code in ('EPL','LaLiga','SerieA','Bundesliga','Ligue1','UCL'):
            data = client.get('/api/teams', params={'league':code}).raise_for_status().json()
            assert set(data['crests']) == set(data['teams'])
            assert all(crest and crest['url'].startswith('/crests/') for crest in data['crests'].values()), code
            standings = client.get('/api/standings', params={'league':code}).raise_for_status().json()
            assert standings['crests']
            assert all(crest and crest['url'].startswith('/crests/') for crest in standings['crests'].values()), code
        crest_league, crest_team = 'EPL', 'Chelsea FC'
        image_url = epl['crests'][crest_team]['url']
        assert epl['crests'][crest_team]['provider'] == 'football-logos.cc'
        assert len(ratings) == len(epl['teams']) and {r['team'] for r in ratings} == set(epl['teams'])
        scored = [r for r in ratings if r['elo'] is not None]
        assert scored and scored[0]['tier'] == 'S'
        assert all(a['elo'] >= b['elo'] for a,b in zip(scored, scored[1:]))
        assert all(r['tier'] in 'SABCDE' for r in scored)
        fixture_index = next((i for i, f in enumerate(upcoming) if date.fromisoformat(f['date']) > date.fromisoformat(health['today'])
                              and client.post('/api/predict', json={'league': 'EPL', 'home': f['home'], 'away': f['away'], 'match_date': f['date']}).is_success), None)
        assert fixture_index is not None, 'requires a real upcoming EPL fixture in the snapshot'
        ucl = client.get('/api/teams?league=UCL').raise_for_status().json()
        ucl_index = next((i for i, f in enumerate(ucl['fixtures'])
                          if client.post('/api/predict', json={'league': 'UCL', 'home': f['home'], 'away': f['away'], 'match_date': f['date']}).is_success), None)
        assert ucl_index is not None, 'requires a real upcoming UCL fixture in the snapshot'

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('MATCHDAY_CHROMIUM') or None)
        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        def navigate(view):
            page.locator('#nav-'+view).click()
            expect(page.locator('#view-'+view)).to_be_visible()
            expect(page.locator('#nav-'+view)).to_have_attribute('aria-current','page')
            assert page.locator('[data-pane]:visible').count()==1

        def check_crest_size(images, size):
            assert images.evaluate_all("""(images, size) => images.length > 0 && images.every(img => {
                const frame = img.parentElement.getBoundingClientRect();
                const art = img.getBoundingClientRect();
                return img.naturalWidth > 0 && getComputedStyle(img).objectFit === 'contain' &&
                    frame.width === size && frame.height === size &&
                    art.width === size - 6 && art.height === size - 6 &&
                    art.left === frame.left + 3 && art.top === frame.top + 3;
            })""", size)

        page.goto(base, wait_until='domcontentloaded')
        expect(page.locator('#view-prediction')).to_be_visible()
        expect(page.locator('#view-prediction #squads')).to_be_visible()
        expect(page.locator('#view-prediction #predict')).to_be_visible()
        expect(page.locator('#view-standings')).not_to_be_visible()
        expect(page.locator('#backtest tbody tr')).to_have_count(6)
        expect(page.locator('#standings-source')).to_have_attribute('href', 'https://www.espn.com/soccer/standings/_/league/eng.1')
        expect(page.locator('#standings-table tbody tr')).to_have_count(len(ratings))
        expect(page.locator('#standings-status')).to_contain_text('非即時官方排名')
        expect(page.locator('#elo-tier-board .tier-team')).to_have_count(len(ratings))
        expect(page.locator('#elo-tier-board .club-crest')).to_have_count(len(ratings))
        expect(page.locator('#match-crests .club-crest')).to_have_count(2)
        page.locator('#open-tactics').click()
        expect(page.locator('#page-title')).to_be_focused()
        expect(page.locator('#nav-tactics')).to_have_attribute('aria-current','page')
        home_board = page.locator('#tactics-boards [data-side="home"]')
        away_board = page.locator('#tactics-boards [data-side="away"]')
        expect(page.locator('#tactics-boards .tactical-pitch:visible')).to_have_count(2)
        expect(page.locator('#tactics-boards .pitch-box:visible')).to_have_count(4)
        expect(home_board.locator('h2')).to_contain_text(page.locator('#home').input_value())
        expect(away_board.locator('h2')).to_contain_text(page.locator('#away').input_value())
        layouts = home_board.locator('[data-formation] option').all_text_contents()
        assert len(set(layouts)) >= 15
        for layout in layouts:
            home_board.locator('[data-formation]').select_option(layout)
            expect(home_board.locator('[data-slot]')).to_have_count(11)
        expect(away_board.locator('[data-formation]')).to_have_value('4-4-2')
        player = home_board.locator('[data-player]')
        expect(player).to_be_enabled()
        name = player.select_option(index=1)[0]
        expect(home_board.locator('[data-slot="0"]')).to_contain_text(name)
        expect(home_board.locator('[data-player-card]')).to_contain_text(name)
        home_board.locator('[data-tactical-absence]').click()
        expect(page.locator('#view-prediction')).to_be_visible()
        expect(page.locator('#absences .absence')).to_have_count(1)
        expect(page.locator('#absences .name')).to_have_value(name)
        expect(page.locator('#absences .side')).to_have_value('home')
        page.locator('#absences .absence button').click()
        navigate('tactics')
        home_board.locator('[data-slot="1"]').click()
        expect(player.locator('option:disabled')).to_have_text(name + '（已上場）')
        expect(away_board.locator('[data-slot] b')).to_have_count(0)
        for width in (375, 390, 430):
            page.set_viewport_size({'width': width, 'height': 844})
            expect(page.locator('#nav-tactics')).to_be_in_viewport()
            assert page.locator('.sidebar').evaluate('(el) => el.getBoundingClientRect().bottom === innerHeight')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            home_board.locator('[data-slot="10"]').click()
            expect(home_board.locator('[data-slot="10"]')).to_have_attribute('aria-pressed', 'true')
        navigate('prediction')
        navigate('tactics')
        expect(home_board.locator('[data-slot="0"]')).to_contain_text(name)
        page.locator('#tactics-match').click()
        page.locator('#home').select_option(page.locator('#away').input_value())
        navigate('tactics')
        expect(page.locator('#tactics-boards section')).to_have_count(0)
        navigate('prediction')
        page.route('**/api/squads?*', lambda route: route.fulfill(status=503, json={'detail': '資料不足'}))
        page.locator('#home').select_option(index=0)
        navigate('tactics')
        expect(home_board.locator('[data-player]')).to_be_disabled()
        expect(home_board).to_contain_text('名單資料不足')
        expect(home_board.locator('[data-slot] b')).to_have_count(0)
        page.unroute('**/api/squads?*')
        page.set_viewport_size({'width': 1280, 'height': 900})
        navigate('tiers')
        page.locator('#tier-edit summary').click()
        own = page.locator('#tier-editor select').first
        team = own.get_attribute('data-team')
        own.select_option('E')
        expect(page.locator('#personal-tier-board .tier-row').nth(5)).to_contain_text(team)
        expect(page.locator('#personal-tier-board .tier-team .club-crest')).to_have_count(len(ratings))
        page.goto(base + '/?view=tactics', wait_until='domcontentloaded')
        expect(page.locator('#nav-tactics')).to_have_attribute('aria-current','page')
        expect(page.locator('#tactics-boards .tactical-pitch:visible')).to_have_count(2)
        navigate('prediction')
        desktop_crests = page.locator('#match-crests .crest-loaded img')
        expect(desktop_crests).to_have_count(2)
        check_crest_size(desktop_crests, 36)
        navigate('tiers')
        expect(page.locator('#personal-tier-board .tier-row').nth(5)).to_contain_text(team)
        navigate('backtest')
        page.locator('#split').select_option('validation')
        expect(page.locator('#backtest tbody tr.selected')).to_have_count(1)
        navigate('prediction')
        page.locator('#fixture').select_option(str(fixture_index))
        expect(page.locator('#squads button[data-absence]')).to_have_count(4)
        # Roster buttons act as reversible toggles; matching is side-specific.
        home_toggle = page.locator('#squads button[data-absence]').first
        away_toggle = page.locator('#squads button[data-absence]').nth(2)
        expect(home_toggle).to_have_attribute('aria-pressed','false')
        original_label = home_toggle.inner_text()
        original_color = home_toggle.evaluate('(el) => getComputedStyle(el).backgroundColor')
        home_toggle.click()
        expect(home_toggle).to_have_attribute('aria-pressed','true')
        expect(home_toggle).to_have_text('取消缺席')
        assert home_toggle.evaluate('(el) => getComputedStyle(el).backgroundColor') != original_color
        expect(page.locator('#absences .absence')).to_have_count(1)
        expect(away_toggle).to_have_attribute('aria-pressed','false')
        home_toggle.click()
        expect(home_toggle).to_have_attribute('aria-pressed','false')
        expect(home_toggle).to_have_text(original_label)
        assert home_toggle.evaluate('(el) => getComputedStyle(el).backgroundColor') == original_color
        expect(page.locator('#absences .absence')).to_have_count(0)
        home_toggle.click()
        page.locator('#absences .absence button').click()
        expect(home_toggle).to_have_attribute('aria-pressed','false')
        page.locator('#squads select[data-roster-select]').first.select_option(index=1)
        expect(page.locator('#absences .name')).to_have_value('Test Keeper')
        expect(page.locator('#absences .position')).to_have_value('gk')
        expect(home_toggle).to_have_attribute('aria-pressed','true')
        page.locator('#clear').click()
        expect(home_toggle).to_have_attribute('aria-pressed','false')
        page.set_viewport_size({'width': 390, 'height': 844})
        home_toggle.click()
        expect(home_toggle).to_have_attribute('aria-pressed','true')
        home_toggle.click()
        expect(home_toggle).to_have_attribute('aria-pressed','false')
        expect(page.locator('#absences .absence')).to_have_count(0)
        page.set_viewport_size({'width': 1280, 'height': 900})
        page.locator('#predict').click()
        expect(page.locator('#results')).to_be_visible()
        expect(page.locator('#match .club-crest')).to_have_count(2)
        expect(page.locator('#squads h3 .club-crest')).to_have_count(2)
        expect(page.locator('#heat td')).to_have_count(36)
        expect(page.locator('#models tbody tr')).to_have_count(6)
        expect(page.locator('#score-outcome')).to_contain_text('最可能賽果')
        expect(page.locator('#global-score')).to_contain_text('全局最高機率比分')
        expect(page.locator('#score-probability')).to_contain_text('此單一比分機率')
        expect(page.locator('#prob .prob-leading')).to_have_count(1)
        labels=['主勝','和局','客勝']
        h,a=map(int,page.locator('#score').inner_text().split(':'))
        assert labels[0 if h>a else 1 if h==a else 2] in page.locator('#score-outcome').inner_text()
        for row in page.locator('#models tbody tr').all():
            cells=row.locator('td').all_text_contents()
            h,a=map(int,cells[2].split(':'))
            assert cells[1]==labels[0 if h>a else 1 if h==a else 2], cells
        expect(page.locator('#top')).to_contain_text('全局前五比分')
        expect(page.locator('#recent svg')).to_have_count(2)
        expect(page.locator('#match-context')).to_be_visible()
        expect(page.locator('#season-stats')).to_contain_text('近期對手平均 Elo')
        expect(page.locator('#h2h')).to_contain_text('最近五次交手')
        expect(page.locator('#season-stats tbody tr')).to_have_count(9)
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        navigate('standings')
        expect(page.locator('#view-prediction')).not_to_be_visible()
        for code,slug,count in [('LaLiga','esp.1',20),('SerieA','ita.1',20),('Bundesliga','ger.1',18),('Ligue1','fra.1',18),('UCL','uefa.champions',36),('EPL','eng.1',len(ratings))]:
            page.locator('#league').select_option(code)
            expect(page.locator('#standings-source')).to_have_attribute('href','https://www.espn.com/soccer/standings/_/league/'+slug)
            expect(page.locator('#standings-table tbody tr')).to_have_count(count)
            expect(page.locator('#standings-table img.club-crest-image')).to_have_count(count)
            navigate('tiers')
            expect(page.locator('#elo-tier-board')).to_be_visible()
            assert page.locator('#league').input_value()==code
            navigate('standings')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        navigate('prediction')
        page.locator('#home').select_option('AFC Bournemouth')
        page.locator('#away').select_option('Arsenal FC')
        expect(page.locator('#match-crests img.club-crest-image')).to_have_count(2)
        expect(page.locator('#match-crests .crest-loaded')).to_have_count(2)
        check_crest_size(page.locator('#match-crests .crest-loaded img'), 32)
        assert page.locator('#match-crests img').evaluate_all('(imgs) => imgs.every(i=>i.complete && i.naturalWidth>0)')
        page.locator('#home').select_option('Chelsea FC')
        page.locator('#away').select_option('Manchester City FC')
        expect(page.locator('#match-crests .crest-loaded')).to_have_count(2)
        expect(page.locator('#match-crests img').first).to_have_attribute('src', image_url)
        expect(page.locator('#match-crests img').last).to_have_attribute('src', epl['crests']['Manchester City FC']['url'])
        navigate('standings')
        chelsea = page.locator('#standings-table tbody tr').filter(has=page.get_by_text('Chelsea FC', exact=True))
        chelsea.scroll_into_view_if_needed()
        expect(chelsea.locator('.crest-loaded img')).to_have_attribute('src', image_url)
        navigate('prediction')
        page.locator('#fixture').select_option(str(fixture_index))
        expect(page.locator('#squads button[data-absence]')).to_have_count(4)
        page.locator('#add').click()
        expect(page.locator('#save')).to_be_disabled()
        expect(page.locator('#predict')).to_be_disabled()
        expect(page.locator('#absences select.name')).to_be_visible()
        expect(page.locator('#absences input.manual-name')).not_to_be_visible()
        page.locator('#absences select.name').select_option('Test Keeper')
        expect(page.locator('#absences .position')).to_have_value('gk')
        page.locator('#absences .side').select_option('away')
        expect(page.locator('#absences .name')).to_have_value('')
        page.locator('#absences select.name').select_option('Test Forward')
        expect(page.locator('#absences .position')).to_have_value('attack')
        # A versatile player may occupy a different role in this match.
        page.locator('#absences .position').select_option('mid')
        expect(page.locator('#absences .name')).to_have_value('Test Forward')
        expect(page.locator('#absences .position')).to_have_value('mid')
        navigate('standings')
        navigate('prediction')
        expect(page.locator('#absences .name')).to_have_value('Test Forward')
        expect(page.locator('#absences .position')).to_have_value('mid')
        with page.expect_request(lambda req: req.url.endswith('/api/predict') and req.method == 'POST') as sent:
            page.locator('#predict').click()
        actual = sent.value.post_data_json['absences'][0]
        assert (actual['name'], actual['side'], actual['position']) == ('Test Forward', 'away', 'mid'), actual
        expect(page.locator('#results')).to_be_visible()
        expect(page.locator('#impact-panel')).to_be_visible()
        expect(page.locator('#impact-players')).to_contain_text('Test Forward')
        expect(page.locator('#impact-comparison')).to_contain_text('缺席情境')
        expect(page.locator('#models-heading')).to_contain_text('各模型缺席情境預測')
        page.locator('#clear').click()
        if token:
            page.locator('#record-token').fill(token)
        page.locator('#save').click()
        expect(page.locator('#status')).to_contain_text('已保存')
        expect(page.locator('#records tbody tr')).to_have_count(1)
        page.locator('#save').click()
        expect(page.locator('#status')).to_contain_text('已有相同')
        navigate('records')
        expect(page.locator('#records tbody tr')).to_have_count(1)
        navigate('prediction')
        expect(page.locator('#results')).to_be_visible()
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#league').select_option('UCL')
        expect(page.locator('#standings-source')).to_have_attribute('href', 'https://www.espn.com/soccer/standings/_/league/uefa.champions')
        expect(page.locator('#standings-table tbody tr')).to_have_count(36)
        expect(page.locator('#standings-table')).to_contain_text('歐冠聯賽階段')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        expect(page.locator('#status')).to_contain_text(ucl['report']['serving_data_end'])
        expect(page.locator('#evaluation-context')).to_contain_text('2026-05-30')
        expect(page.locator('#backtest tbody tr')).to_have_count(6)
        page.locator('#fixture').select_option(str(ucl_index))
        page.locator('#predict').click()
        expect(page.locator('#models tbody tr')).to_have_count(6)
        def target_tile():
            navigate('tiers')
            # A league change replaces the entire board asynchronously. Match the
            # real API team, wait for its league response and for the board to show.
            league = page.locator('#league')
            expect(page.locator('#tier-section')).to_be_visible()
            if league.input_value() != crest_league:
                with page.expect_response(lambda res: res.url.endswith('/api/teams?league=' + crest_league) and res.ok):
                    league.select_option(crest_league)
            expect(league).to_have_value(crest_league)
            expect(page.locator('#tier-section')).to_be_visible()
            tile = page.locator('#elo-tier-board .tier-team').filter(
                has=page.get_by_text(crest_team, exact=True))
            expect(tile).to_have_count(1)
            expect(tile).to_be_visible()
            return tile

        team_tile = target_tile()
        team_tile.scroll_into_view_if_needed()
        crest_image = team_tile.locator('img.club-crest-image')
        expect(crest_image).to_have_attribute('src', image_url)
        expect(crest_image.locator('..')).to_have_class('club-crest has-image crest-loaded')
        check_crest_size(crest_image, 24)
        assert crest_image.evaluate('(img) => img.complete && img.naturalWidth > 0')
        print(f'Browser loaded actual crest for {crest_team} at 390px', flush=True)

        aborted = []
        def fail_crest(route):
            aborted.append(route.request.url)
            route.abort()
        page.route('**'+image_url, fail_crest)
        page.reload(wait_until='domcontentloaded')
        failed_tile = target_tile()
        failed_tile.scroll_into_view_if_needed()
        expect(failed_tile.locator('.crest-fallback')).to_be_visible()
        expect(failed_tile.locator('img')).to_have_count(0)
        assert aborted, 'the actual crest request must have been intercepted'
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        print(f'Browser verified actual image failure fallback for {crest_team} at 390px', flush=True)
        assert not errors, errors
        browser.close()
    print('Browser passed: six-model comparison, squad links, fixture selection, heatmap, Elo, saving, duplicate and mobile layout')


if __name__ == '__main__':
    main()
