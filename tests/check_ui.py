"""Development-only browser smoke check using an isolated journal, never real data.

Run after installing playwright and its Chromium browser. Screenshots stay in data/ui-check.
"""
import os
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        audio_assets = [ROOT / 'models' / filename for filename in ('birdnet-2.4.tflite', 'birdnet-labels.txt', 'birdnet-names.json')]
        reference = ROOT / 'data/audio-validation/Pica-pica-reference.wav'
        test_real_demo = reference.exists() and all(path.exists() for path in audio_assets)
        if test_real_demo:
            (home / 'config.local.json').write_text(json.dumps(dict(zip(('audio_model_path', 'audio_labels_path', 'audio_names_path'), map(str, audio_assets)))))
            cache = home / 'data/audio-validation'
            cache.mkdir(parents=True)
            shutil.copyfile(reference, cache / reference.name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = os.environ.copy()
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
        os.environ["PATH"] = env["PATH"]
        process = subprocess.Popen([sys.executable, "-m", "bird.cli", "_serve", "--home", str(home), "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=os.name != 'nt')
        url = f"http://127.0.0.1:{port}"
        output = ROOT / "data" / "ui-check"
        output.mkdir(parents=True, exist_ok=True)
        try:
            for _ in range(100):
                try:
                    if httpx.get(url + "/api/status").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("App did not start")
            video = home / "sample.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=640x480:r=10", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], env=env, check=True)
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 1100})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url)
                page.get_by_text("Good things come to those who watch.").wait_for()
                manifest = httpx.get(url + page.locator('link[rel=manifest]').get_attribute('href')).json()
                assert manifest['name'] == manifest['short_name'] == page.title() == 'blinkybird'
                expect(page.locator('.brand')).to_have_text('blinkybird')
                assert manifest['display'] == 'standalone' and manifest['start_url'] == '/'
                for icon in manifest['icons']:
                    assert httpx.get(url + icon['src']).content.startswith(b'\x89PNG')
                page.wait_for_function("async () => !!(await navigator.serviceWorker.getRegistration())?.active")
                page.screenshot(path=str(output / "desktop-empty.png"), full_page=True)
                page.locator('#setup-start').click()
                expect(page.locator('#setup-title')).to_have_text('Connect your Pi')
                page.locator('#setup-next').click()
                expect(page.locator('#setup-result')).to_contain_text('No saved Blink sign-in')
                page.locator('#setup-next').click()
                expect(page.locator('#setup-discover')).to_be_disabled()
                page.locator('#setup-camera').fill('Feeder')
                page.locator('#setup-finish').click()
                expect(page.locator('#setup-guide')).to_be_hidden()
                assert httpx.get(url + '/api/settings').json()['live_camera'] == 'Feeder'
                page.locator('[data-page=settings]').click()
                page.locator('[data-section=system]').click()
                expect(page.locator('#pi-health-status')).to_have_text('Queue clear')
                expect(page.locator('#pi-readings dt')).to_have_count(4)
                page.locator('#setup-reopen').click()
                expect(page.locator('#setup-title')).to_have_text('Connect your Pi')
                page.locator('#setup-close').click()
                page.locator('[data-page=journal]').click()
                page.locator('#upload').set_input_files(str(video))
                page.get_by_role('button', name='Watch visit').wait_for()
                for _ in range(100):
                    visits = httpx.get(url + '/api/visits').json()['visits']
                    if visits and visits[0]['status'] == 'needs_model' and visits[0]['thumb_url']:
                        break
                    time.sleep(.1)
                else:
                    raise AssertionError('Clip did not finish video preparation')
                page.locator('.latest-image[src^="/media/"]').wait_for()
                page.get_by_role('button', name='Settings & connection').click()
                expect(page.locator('[name=name]')).to_have_value('The backyard')
                expect(page.locator('[name=blinkpi_url]')).to_have_count(0)
                expect(page.locator('#capture-title')).to_have_text('Capture runs on your Pi')
                expect(page.locator('[name=capture_enabled]')).not_to_be_checked()
                expect(page.locator('[name=audio_enabled]')).not_to_be_checked()
                expect(page.locator('[name=audio_max_cpu_percent]')).to_have_value('60')
                page.locator('[name=name]').fill("Dad's backyard")
                page.locator('#profile-camera').fill('Feeder')
                page.locator('#profile-custom-crop').check()
                canvas = page.locator('#crop-canvas')
                expect(canvas).to_be_visible()
                canvas.scroll_into_view_if_needed()
                page.wait_for_function("document.querySelector('#crop-canvas').width === 960")
                box = canvas.bounding_box()
                page.mouse.move(box['x'] + .2 * box['width'], box['y'] + .2 * box['height'])
                page.mouse.down()
                page.mouse.move(box['x'] + .8 * box['width'], box['y'] + .8 * box['height'], steps=8)
                page.mouse.up()
                page.locator('#stage-profile').click()
                page.locator('#profile-camera').fill('Side yard')
                page.locator('#profile-role').fill('Wide view')
                page.locator('#profile-mode').select_option('archive')
                page.locator('#stage-profile').click()
                expect(page.locator('#profile-list')).to_contain_text('Side yard')
                page.locator('[name=usb_retention_days]').fill('14')
                page.get_by_role('button', name='Save settings', exact=True).click()
                expect(page.locator('#garden-name')).to_have_text("Dad's backyard")
                assert httpx.get(url + '/api/settings').json()['usb_retention_days'] == 14
                assert httpx.get(url + '/api/settings').json()['camera_profiles']['Side yard']['mode'] == 'archive'
                crop = httpx.get(url + '/api/settings').json()['camera_profiles']['Feeder']['crop']
                assert all(abs(value - target) < .02 for value, target in zip(crop, [.2, .2, .8, .8]))
                expect(page.locator('#health-cameras')).to_contain_text('Wide view')
                page.locator('[data-section=storage]').click()
                page.locator('#preview-cleanup').click()
                expect(page.locator('#cleanup-dialog')).to_be_visible()
                expect(page.locator('#confirm-cleanup')).to_be_disabled()
                page.locator('#cancel-cleanup').click()
                page.get_by_role('button', name='Feeder journal').click()
                page.get_by_role('button', name='Watch visit').click()
                expect(page.locator('#detail-video')).to_have_js_property('readyState', 4)
                page.locator('#mark-no-bird').click()
                expect(page.locator('#latest-content h3')).to_have_text('No bird identified')
                page.get_by_role('button', name='Watch visit').click()
                page.locator('#change-guess').click()
                expect(page.locator('#correction')).to_be_focused()
                page.locator('#correction').fill('Northern Cardinal')
                page.get_by_role('button', name='Save identification', exact=True).click()
                page.locator('#visit-dialog').wait_for(state='hidden')
                page.locator('#latest-content h3').filter(has_text='Northern Cardinal').wait_for()
                cards = page.locator('#visits .visit-card')
                expect(cards).to_have_count(1)
                expect(page.locator('#filter-species')).to_be_hidden()
                page.locator('#advanced-filters summary').click()
                page.locator('#filter-species').fill('Northern Cardinal')
                expect(cards).to_have_count(1)
                page.locator('#filter-species').fill('Eurasian Magpie')
                expect(cards).to_have_count(0)
                page.locator('#advanced-filters summary').click()
                expect(page.locator('#active-filter-count')).to_have_text('1 active')
                expect(cards).to_have_count(0)
                page.locator('#advanced-filters summary').click()
                page.locator('#reset-filters').click()
                expect(cards).to_have_count(1)
                page.locator('#filter-modality').select_option('audio')
                expect(cards).to_have_count(0)
                page.locator('#filter-modality').select_option('video')
                expect(cards).to_have_count(1)
                page.locator('#filter-from').fill('2099-01-01')
                expect(cards).to_have_count(0)
                page.locator('#reset-filters').click()
                expect(cards).to_have_count(1)
                page.locator('#filter-to').fill('2000-01-01')
                expect(cards).to_have_count(0)
                page.locator('#reset-filters').click()
                expect(cards).to_have_count(1)
                page.locator('#filter-favorites').check()
                expect(cards).to_have_count(0)
                page.locator('#filter-favorites').uncheck()
                expect(cards).to_have_count(1)
                cards.first.click()
                page.locator('#toggle-favorite').click()
                expect(page.locator('#toggle-favorite')).to_have_attribute('aria-pressed', 'true')
                page.locator('#close-dialog').click()
                page.locator('#filter-favorites').check()
                expect(cards).to_have_count(1)
                page.locator('#reset-filters').click()
                page.locator('button[data-page=recap]').click()
                expect(page.locator('#recap-species')).to_contain_text('Northern Cardinal')
                expect(page.locator('#recap-highlights .visit-card')).to_have_count(1)
                expect(page.locator('#recap-discoveries')).to_contain_text('Northern Cardinal')
                recap_day = page.locator('#recap-date').input_value()
                page.locator('#recap-date').fill('2000-01-01')
                expect(page.locator('#recap-highlights .visit-card')).to_have_count(0)
                expect(page.locator('#recap-species')).to_contain_text('No identified birds')
                page.locator('#recap-date').fill(recap_day)
                expect(page.locator('#recap-highlights .visit-card')).to_have_count(1)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Desktop recap overflow'
                page.screenshot(path=str(output / 'desktop-recap.png'), full_page=True)
                page.get_by_role('button', name='Feeder journal').click()
                page.screenshot(path=str(output / 'desktop-visit.png'), full_page=True)
                page.get_by_role('button', name='Species collection').click()
                page.locator('.species-card').filter(has_text='Northern Cardinal').wait_for()
                page.get_by_role('button', name='Feeder journal').click()
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile overflow'
                page.screenshot(path=str(output / 'mobile.png'), full_page=True)
                page.locator('button[data-page=recap]').click()
                expect(page.locator('#recap-species')).to_contain_text('Northern Cardinal')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile recap overflow'
                page.screenshot(path=str(output / 'mobile-recap.png'), full_page=True)
                page.get_by_role('button', name='Settings & connection').click()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Settings overflow'
                page.screenshot(path=str(output / 'mobile-settings.png'), full_page=True)
                before_restore = httpx.get(url + '/api/visits').json()['visits']
                page.locator('[data-section=storage]').click()
                page.locator('#create-backup').click()
                expect(page.locator('#backup-status')).to_contain_text('Backup ready')
                with page.expect_download() as download_info:
                    page.get_by_role('link', name='Download ZIP', exact=True).first.click()
                backup_file = home / 'downloaded-backup.zip'
                download_info.value.save_as(backup_file)
                assert backup_file.stat().st_size > 0
                page.locator('#restore-file').set_input_files(backup_file)
                expect(page.locator('#restore-dialog')).to_be_visible()
                expect(page.locator('#restore-preview')).to_contain_text('real journal')
                expect(page.locator('#restore-preview')).to_contain_text('1 visits')
                page.locator('#confirm-restore').click()
                expect(page.locator('#restore-dialog')).to_be_hidden()
                expect(page.locator('#backup-status')).to_contain_text('Restored 0 missing visits')
                after_restore = httpx.get(url + '/api/visits').json()['visits']
                assert [(v['id'], v['correction'], v['favorite']) for v in after_restore] == [(v['id'], v['correction'], v['favorite']) for v in before_restore], 'Merge restore changed existing visits or manual metadata'
                tail = dict(state='https', url='https://feeder.example.ts.net', platform='Linux', port=8088)
                page.route('**/api/tailscale', lambda route: route.fulfill(json=tail))
                page.locator('[data-section=system]').click()
                expect(page.locator('#tail-url')).to_have_value(tail['url'])
                expect(page.locator('#tail-open')).to_have_attribute('href', tail['url'])
                tail.update(state='missing', url=None)
                page.locator('#tail-refresh').click()
                expect(page.locator('#tail-command')).to_contain_text('sudo tailscale up')
                expect(page.locator('#tail-address')).to_be_hidden()
                page.locator('.demo-tucked > summary').click()
                page.get_by_role('button', name='Enter demo mode', exact=True).click()
                expect(page.locator('#demo-banner')).to_be_visible()
                page.get_by_role('button', name='Feeder journal').click()
                expect(page.locator('#visits .visit-card')).to_have_count(6)
                page.emulate_media(color_scheme='dark')
                expect(page.locator('body')).to_have_css('background-color', 'rgb(18, 28, 23)')
                page.get_by_role('button', name='Light mode', exact=True).click()
                page.reload()
                expect(page.locator('body')).to_have_css('background-color', 'rgb(248, 247, 241)')
                page.get_by_role('button', name='Dark mode', exact=True).click()
                expect(page.locator('body')).to_have_css('background-color', 'rgb(18, 28, 23)')
                page.set_viewport_size({"width": 1440, "height": 960})
                page.locator('#visits .visit-card').first.click()
                expect(page.locator('#recording-count')).to_have_text('Recording 1 of 6')
                expect(page.locator('#scientific-name')).to_have_text('Cardinalis cardinalis')
                expect(page.locator('#predictions progress').first).to_be_visible()
                page.screenshot(path=str(output / 'recording-dark.png'))
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.locator('#visit-dialog').evaluate('d => d.scrollWidth <= d.clientWidth')
                page.screenshot(path=str(output / 'recording-mobile.png'))
                page.set_viewport_size({"width": 1440, "height": 1100})
                page.locator('#expand-visit').click()
                expect(page.locator('#expand-visit')).to_have_attribute('aria-pressed', 'true')
                with page.expect_download() as exported:
                    page.locator('#share-photo').click()
                assert exported.value.suggested_filename.startswith('blinkybird-')
                assert exported.value.path().read_bytes().startswith(b'\xff\xd8')
                first = page.locator('#detail-time').inner_text()
                page.locator('#next-visit').click()
                expect(page.locator('#detail-time')).not_to_have_text(first)
                page.locator('#visit-dialog').evaluate("""dialog => {
                  for (const [type, x] of [['touchstart',20],['touchend',220]]) {
                    const touch = new Touch({identifier:1, target:dialog, clientX:x, clientY:100});
                    dialog.dispatchEvent(new TouchEvent(type, {touches:[touch], changedTouches:[touch]}));
                  }
                }""")
                expect(page.locator('#detail-time')).to_have_text(first)
                page.locator('#close-dialog').click()
                page.get_by_role('button', name='Follow system', exact=True).click()
                page.set_viewport_size({"width": 390, "height": 844})
                page.emulate_media(color_scheme='light')
                expect(page.locator('body')).to_have_css('background-color', 'rgb(248, 247, 241)')
                camera = page.locator('#filter-camera')
                latest_name = page.locator('#latest-content h3')
                camera.select_option('Garden')
                expect(page.locator('#visits .visit-card')).to_have_count(3)
                expect(latest_name).to_have_text('Blue Jay')
                expect(page.locator('#stat-species')).to_have_text('2')
                expect(page.locator('#stat-review')).to_have_text('1')
                page.locator('[data-page=collection]').click()
                expect(page.locator('.species-card')).to_have_count(2)
                expect(page.locator('#life-list details')).to_be_visible()
                page.locator('.species-card').first.click()
                expect(page.locator('#bird-profile')).to_be_visible()
                expect(page.locator('#bird-history')).to_contain_text('Seen')
                page.locator('#close-bird').click()
                page.locator('[data-page=cameras]').click()
                expect(page.locator('.camera-tile')).to_have_count(2)
                page.locator('[data-browse=Garden]').click()
                expect(camera).to_have_value('Garden')
                page.locator('[data-page=recap]').click()
                expect(page.locator('#recap-species')).not_to_contain_text('Northern Cardinal')
                expect(page.locator('#weekly-insights .activity-map td')).to_have_count(168)
                page.locator('#calendar summary').click()
                page.locator('#days .visited').last.click()
                expect(page.locator('#days')).to_be_hidden()
                page.locator('[data-page=journal]').click()
                camera.select_option('Feeder')
                expect(latest_name).to_have_text('Northern Cardinal')
                expect(page.locator('#stat-review')).to_have_text('0')
                camera.select_option('')
                expect(page.locator('#visits .visit-card')).to_have_count(6)
                expect(page.locator('#stat-species')).to_have_text('3')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.locator('[data-page=cameras]').click()
                page.locator('[data-feed=Garden]').click()
                expect(page.locator('#live-description')).to_contain_text('Garden')
                expect(page.locator('#demo-video')).to_have_js_property('readyState', 4)
                page.locator('#stop-live').click()
                camera.select_option('')
                page.get_by_role('button', name='Play demo feeder').click()
                expect(page.locator('#demo-video')).to_have_js_property('readyState', 4)
                expect(page.locator('#live-badge')).to_have_text('DEMO PLAYBACK')
                page.screenshot(path=str(output / 'demo-mobile.png'), full_page=True)
                page.set_viewport_size({'width': 1440, 'height': 1100})
                page.screenshot(path=str(output / 'demo-desktop.png'), full_page=True)
                if test_real_demo:
                    page.get_by_role('button', name='Stop watching', exact=True).click()
                    page.get_by_role('button', name='Try real birdsong', exact=True).click()
                    expect(page.locator('#detail-title')).to_have_text('Birdsong listening test')
                    expect(page.locator('#detail-audio-status')).to_contain_text('calculate a fresh identification')
                    expect(page.locator('#audio-detections')).to_be_empty()
                    expect(page.locator('#correction-form')).to_be_visible()
                    page.get_by_role('button', name='Run BirdNET on this clip', exact=True).click()
                    expect(page.locator('#audio-detections')).to_contain_text('Eurasian Magpie', timeout=30000)
                    expect(page.locator('#detail-title')).to_have_text('Eurasian Magpie')
                    expect(page.locator('#detail-confidence .confidence-badge')).to_have_attribute('data-confidence-grade', 'high')
                    expect(page.locator('#detail-confidence')).to_contain_text('Heard')
                    page.screenshot(path=str(output / 'real-birdsong-demo.png'), full_page=True)
                    page.locator('#close-dialog').click()
                    page.locator('[data-page=collection]').click()
                    page.locator('[data-source=audio]').click()
                    page.locator('.species-card').filter(has_text='Eurasian Magpie').click()
                    page.locator('#bird-calls button').first.click()
                    expect(page.locator('#profile-player')).to_have_js_property('paused', False)
                    page.locator('#close-bird').click()
                    page.locator('[data-page=journal]').click()
                page.get_by_role('button', name='Exit demo', exact=True).click()
                expect(page.locator('#demo-banner')).to_be_hidden()
                expect(page.locator('#latest-content h3')).to_have_text('Northern Cardinal')
                # Show the real approval dialog using a simulated available Git update;
                # cancelling it must never call the installation endpoint.
                install_requests = []
                page.on('request', lambda request: install_requests.append(request.url) if request.url.endswith('/api/updates/install') else None)
                update = {'state': 'available', 'current': '1'*40, 'target': '2'*40, 'branch': 'main', 'can_install': True, 'supervised': True, 'commits': [{'sha': '2222222', 'subject': 'A sample journal update'}]}
                page.route('**/api/updates', lambda route: route.fulfill(json=update))
                page.route('**/api/updates/review', lambda route: route.fulfill(json={'target': '2'*40, 'token': 'test-approval', 'commits': update['commits']}))
                page.get_by_role('button', name='Settings & connection').click()
                page.locator('[data-section=system]').click()
                page.get_by_role('button', name='Review & install', exact=True).click()
                expect(page.locator('#update-dialog')).to_be_visible()
                expect(page.locator('#approved-commits')).to_contain_text('A sample journal update')
                page.get_by_role('button', name='Not now', exact=True).click()
                expect(page.locator('#update-dialog')).to_be_hidden()
                assert install_requests == [], 'Cancelling an update must not install anything'
                visit_rows = httpx.get(url + '/api/visits').json()
                visit_rows['visits'][0]['audio'] = {'status': 'ready', 'analyzed_seconds': 2,
                    'error': None, 'detections': [{'species': 'Pica pica (Eurasian Magpie)',
                    'confidence': .97, 'start_seconds': .5, 'end_seconds': 1.5}]}
                page.route('**/api/visits', lambda route: route.fulfill(json=visit_rows))
                page.route('**/api/visits/' + visit_rows['visits'][0]['id'], lambda route: route.fulfill(json=visit_rows['visits'][0]))
                page.get_by_role('button', name='Feeder journal').click()
                page.locator('#latest-play').click()
                expect(page.locator('#audio-detections')).to_contain_text('Eurasian Magpie')
                expect(page.locator('#detail-title')).to_have_text('Northern Cardinal')
                page.locator('#audio-detections .heard-detection').click()
                assert page.locator('#detail-video').evaluate('(video) => video.currentTime') >= .4
                page.screenshot(path=str(output / 'audio-evidence.png'), full_page=True)
                page.locator('#close-dialog').click()
                blink_status = httpx.get(url + '/api/status').json()
                blink_status['live'].update(configured=True, default_camera='Feeder')
                page.route('**/api/status', lambda route: route.fulfill(json=blink_status))
                page.route('**/api/live/cameras', lambda route: route.fulfill(json={'cameras': ['Feeder', 'Side yard']}))
                expect(page.locator('#live-camera')).to_be_visible()
                page.locator('#refresh-cameras').click()
                page.locator('#live-camera').select_option('Side yard')
                def start_mock_live(route):
                    assert route.request.post_data_json == {'camera': 'Side yard'}
                    blink_status['live'].update(state='connecting', camera='Side yard',
                                                cameras=['Feeder', 'Side yard'])
                    route.fulfill(json=blink_status['live'])
                page.route('**/api/live/start', start_mock_live)
                page.locator('#start-live').click()
                expect(page.locator('#live-description')).to_contain_text('Side yard')
                expect(page.locator('#live-camera')).to_be_disabled()
                assert not errors, errors
                browser.close()
                print('Browser checks passed: library species/date/modality and favorite filters, daily recap, backup download/preview/merge restore, desktop/mobile, demo, update approval and audio evidence playback; no JavaScript errors.')
        finally:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
            else:
                import signal
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            if process.stderr:
                process.stderr.close()


if __name__ == '__main__':
    main()
