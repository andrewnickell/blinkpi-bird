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
                page.screenshot(path=str(output / "desktop-empty.png"), full_page=True)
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
                page.locator('[name=usb_retention_days]').fill('14')
                page.get_by_role('button', name='Save settings', exact=True).click()
                expect(page.locator('#garden-name')).to_have_text("Dad's backyard")
                assert httpx.get(url + '/api/settings').json()['usb_retention_days'] == 14
                page.get_by_role('button', name='Feeder journal').click()
                page.get_by_role('button', name='Watch visit').click()
                expect(page.locator('#detail-video')).to_have_js_property('readyState', 4)
                page.locator('#correction').fill('Northern Cardinal')
                page.get_by_role('button', name='Save identification', exact=True).click()
                page.locator('#visit-dialog').wait_for(state='hidden')
                page.locator('#latest-content h3').filter(has_text='Northern Cardinal').wait_for()
                page.screenshot(path=str(output / 'desktop-visit.png'), full_page=True)
                page.get_by_role('button', name='Species collection').click()
                page.locator('.species-card').filter(has_text='Northern Cardinal').wait_for()
                page.get_by_role('button', name='Feeder journal').click()
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile overflow'
                page.screenshot(path=str(output / 'mobile.png'), full_page=True)
                page.get_by_role('button', name='Settings & connection').click()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Settings overflow'
                page.screenshot(path=str(output / 'mobile-settings.png'), full_page=True)
                page.get_by_role('button', name='Enter demo mode', exact=True).click()
                expect(page.locator('#demo-banner')).to_be_visible()
                page.get_by_role('button', name='Feeder journal').click()
                expect(page.locator('.visit-card')).to_have_count(6)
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
                page.get_by_role('button', name='Feeder journal').click()
                page.locator('#latest-play').click()
                expect(page.locator('#audio-detections')).to_contain_text('Eurasian Magpie')
                expect(page.locator('#detail-title')).to_have_text('Northern Cardinal')
                page.locator('.heard-detection').click()
                assert page.locator('#detail-video').evaluate('(video) => video.currentTime') >= .4
                page.screenshot(path=str(output / 'audio-evidence.png'), full_page=True)
                page.locator('#close-dialog').click()
                assert not errors, errors
                browser.close()
                print('Browser checks passed: journal, desktop/mobile, demo, update approval, audio settings and separate heard-species evidence with timestamp playback; no JavaScript errors.')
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
