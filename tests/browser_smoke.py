#!/usr/bin/env python3
"""Chromium navigation against the actual Compose gateway, with original CI fixtures."""
import json
import os
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright, expect

BASE = os.getenv('INSTAMAPS_TEST_URL', 'http://127.0.0.1:8080').rstrip('/')
FIXTURE = Path(os.getenv('INSTAMAPS_TEST_FIXTURE', '/tmp/instamaps-ci-fixture.json'))
SCREENSHOTS = Path(__file__).parent / 'screenshots'
SCREENSHOTS.mkdir(exist_ok=True)
fixture = json.loads(FIXTURE.read_text())


def clean_page(page):
    page.wait_for_load_state('domcontentloaded')
    page.locator('main').wait_for(state='visible')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 2'), 'horizontal overflow'


def snap(page, name):
    clean_page(page)
    page.screenshot(path=str(SCREENSHOTS / f'{name}.png'), animations='disabled', full_page=False)


def run(browser, viewport, prefix):
    context = browser.new_context(viewport=viewport, reduced_motion='reduce', device_scale_factor=1)
    page = context.new_page()
    runtime_errors = []
    api_errors = []
    page.on('pageerror', lambda e: runtime_errors.append(str(e)))
    page.on('response', lambda r: api_errors.append((r.status, r.url)) if r.url.startswith(BASE+'/api/') and r.status >= 500 else None)
    page.goto(BASE + '/feed')
    expect(page.get_by_text(fixture['title'], exact=True).first).to_be_visible(timeout=20000)
    # Reduced motion must not remove the static photo-map gradient.
    assert page.locator('.photo-hero h1').evaluate("el => getComputedStyle(el).backgroundImage.startsWith('linear-gradient')")
    expect(page.get_by_text('Тестовый закат над озером', exact=True).first).to_be_visible()
    snap(page, f'{prefix}-feed')
    page.goto(BASE+'/search?q='+quote(fixture['title']))
    expect(page.get_by_text(fixture['title'], exact=True).first).to_be_visible(timeout=15000)
    snap(page, f'{prefix}-search')
    # Exercise the real map and explicit offline recovery without bulk requests to public tiles.
    page.route('https://tile.openstreetmap.org/**', lambda route: route.abort())
    page.goto(BASE+'/map')
    expect(page.locator('.map-frame')).to_be_visible(timeout=20000)
    expect(page.locator('.offline-map')).to_be_visible(timeout=20000)
    expect(page.locator('.offline-map .offline-pin').first).to_be_visible(timeout=20000)
    expect(page.get_by_text('Подложка недоступна. Координатная сетка без картографических данных.')).to_be_visible()
    result=page.locator('.map-result-button').filter(has_text=fixture['title'])
    expect(result).to_be_visible(timeout=20000)
    result.click()
    expect(page.locator('.map-selected')).to_be_visible()
    snap(page, f'{prefix}-map')
    page.goto(BASE+'/post/'+str(fixture['post_id']))
    expect(page.get_by_text(fixture['title'], exact=True).first).to_be_visible(timeout=15000)
    expect(page.get_by_text('A real test comment', exact=True).first).to_be_visible(timeout=15000)
    snap(page, f'{prefix}-post')
    opener=page.get_by_role('button',name='Открыть фотографию на весь экран')
    opener.click()
    viewer=page.get_by_role('dialog',name='Просмотр фотографий')
    expect(viewer).to_be_visible(timeout=10000)
    viewer.get_by_role('button',name='Увеличить 2×').click()
    expect(viewer.get_by_role('button',name='По размеру экрана')).to_have_attribute('aria-pressed','true')
    snap(page,f'{prefix}-photo-viewer')
    page.keyboard.press('Escape')
    expect(viewer).not_to_be_visible()
    expect(opener).to_be_focused()
    page.goto(BASE+'/auth')
    snap(page, f'{prefix}-login')
    page.locator('input[type=email]').fill(fixture['email'])
    page.locator('input[type=password]').fill(fixture['password'])
    page.locator('form').get_by_role('button', name='Войти', exact=True).click()
    page.wait_for_url('**/profile', timeout=20000)
    expect(page.get_by_role('heading', name=fixture['username'], exact=True)).to_be_visible(timeout=15000)
    snap(page, f'{prefix}-profile')
    page.goto(BASE+'/publish')
    clean_page(page)
    expect(page.get_by_role('heading', name='Новая публикация.')).to_be_visible(timeout=10000)
    snap(page, f'{prefix}-publish')
    if prefix == 'desktop':
        from integration_smoke import png
        page.locator('input[type=file]').set_input_files({'name':'test-photo.png','mimeType':'image/png','buffer':png(640,420,2)})
        page.get_by_placeholder('Название вашего кадра').fill('Browser integration test')
        publish=page.get_by_role('button',name='Опубликовать',exact=True)
        expect(publish).to_be_disabled()
        page.get_by_label('Широта').fill('91')
        page.get_by_label('Долгота').fill('7.44')
        expect(publish).to_be_disabled()
        page.get_by_label('Широта').fill('43.75')
        expect(publish).to_be_enabled()
        page.get_by_role('button',name='Опубликовать',exact=True).click()
        page.wait_for_url('**/post/*',timeout=30000)
        expect(page.get_by_role('heading',name='Browser integration test',exact=True)).to_be_visible(timeout=15000)
        snap(page,'desktop-published-from-ui')
    assert not runtime_errors, runtime_errors
    assert not api_errors, api_errors
    context.close()


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox','--enable-unsafe-swiftshader'])
    run(browser, {'width': 1440, 'height': 1000}, 'desktop')
    run(browser, {'width': 390, 'height': 844}, 'mobile')
    browser.close()
print('PASS: actual gateway Chromium desktop and mobile routes, authentication, and API')
