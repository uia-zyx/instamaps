#!/usr/bin/env python3
"""Real Chromium/MapLibre globe smoke. CI uses actual Rust API and generated test photos.

Basemap requests are fulfilled from an original local PNG grid, never public OSM
or another live tile provider. Optional local DEM test requires a frontend built
with VITE_MAP_TERRAIN_URL=/terrain-fixture/{z}/{x}/{y}.png and nonempty attribution.
Set INSTAMAPS_MAP3D_SYNTHETIC_API=1 only for isolated frontend testing; CI must not.
"""
import json
import math
import os
import struct
import zlib
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('INSTAMAPS_TEST_URL', 'http://127.0.0.1:8080').rstrip('/')
BASE_ORIGIN = urlparse(BASE).netloc
SYNTHETIC = os.environ.get('INSTAMAPS_MAP3D_SYNTHETIC_API') == '1'
SCREENS = Path(os.environ.get('INSTAMAPS_MAP3D_SCREENSHOTS', Path(__file__).parent / 'screenshots'))
SCREENS.mkdir(parents=True, exist_ok=True)
FIXTURE = Path(os.environ.get('INSTAMAPS_TEST_FIXTURE', '/tmp/instamaps-ci-fixture.json'))

locations = [
 ('Тестовая Лиссабон', -9.14, 38.72), ('Тестовый Рим', 12.49, 41.90),
 ('Тестовый Осло', 10.75, 59.91), ('Тестовый Каир', 31.24, 30.04),
 ('Тестовый Стамбул', 28.98, 41.01), ('Тестовый Дубай', 55.27, 25.20),
 ('Тестовый Кейптаун', 18.42, -33.92), ('Тестовый Рейкьявик', -21.94, 64.14),
]
local_posts = []
for i, (title, lng, lat) in enumerate(locations, 1):
    image = f'/fixture-photo/{i}.svg'
    local_posts.append(dict(id=i,title=title,description='Synthetic UI fixture',status='published',
        location={'type':'Point','coordinates':[lng,lat]},place_name='Local test',
        author={'id':1,'username':'fixture'},images=[{'id':str(i),'thumb_url':image,'preview_url':image,'full_url':image}],
        views=0,likes_count=0,comments=[],created_at='2026-12-29T12:00:00Z'))
fixture = {'title': locations[0][0]} if SYNTHETIC else json.loads(FIXTURE.read_text())


def encode_png(rows, width=256, height=256):
    def chunk(name, data):
        payload = name + data
        return struct.pack('!I', len(data)) + payload + struct.pack('!I', zlib.crc32(payload) & 0xffffffff)
    head = struct.pack('!2I5B', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', head) + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b'')


def grid_tile():
    rows = []
    for y in range(256):
        row = bytearray(b'\x00')
        for x in range(256):
            row.extend((154,171,184) if x%32==0 or y%32==0 else (193,216,218))
        rows.append(row)
    return encode_png(rows)

GRID = grid_tile()


@lru_cache(maxsize=1)
def dem_tile():
    """Continuous synthetic height field encoded as Mapbox RGB; not measured DEM."""
    rows = []
    for py in range(256):
        row = bytearray(b'\x00')
        for px in range(256):
            # Repeated periodic tile fixture; encoding is real, elevations are synthetic.
            height = 1100 + 850*math.sin(px*math.tau/256)*math.cos(py*math.tau/256)
            value = max(0, min(0xffffff, round((height + 10000)*10)))
            row.extend(((value>>16)&255, (value>>8)&255, value&255))
        rows.append(row)
    return encode_png(rows)


DEM_TILE=dem_tile()

def install_routes(page, fail_base=False, fail_dem=False):
    counts = {'basemap': 0, 'dem': 0, 'external_blocked': 0}
    style = {'version':8,'sources':{'local':{'type':'raster','tiles':[BASE+'/tile-fixture/{z}/{x}/{y}.png'],'tileSize':256,
             'attribution':'Synthetic local basemap grid','maxzoom':19}},
             'layers':[{'id':'background','type':'background','paint':{'background-color':'#bdced5'}},
                       {'id':'local','type':'raster','source':'local'}]}
    def route_handler(route):
        parsed = urlparse(route.request.url)
        path = parsed.path
        if parsed.netloc == 'tile.openstreetmap.org' or path.startswith('/tile-fixture/'):
            counts['basemap'] += 1
            if fail_base:
                route.fulfill(status=503, body='Intentional fixture failure')
            else:
                route.fulfill(content_type='image/png', body=GRID)
            return
        if path.startswith('/terrain-fixture/'):
            counts['dem'] += 1
            if fail_dem:
                route.fulfill(status=503, body='Intentional DEM fixture failure')
            else:
                route.fulfill(content_type='image/png', body=DEM_TILE)
            return
        if path == '/map-performance-style.json':
            route.fulfill(json=style)
            return
        if parsed.netloc != BASE_ORIGIN:
            counts['external_blocked'] += 1
            route.abort()
            return
        if SYNTHETIC and path == '/api/v1/posts':
            q = parse_qs(parsed.query)
            offset = int(q.get('offset',['0'])[0])
            limit = int(q.get('limit',['100'])[0])
            route.fulfill(json={'posts':local_posts[offset:offset+limit],'total_count':len(local_posts),'total_pages':math.ceil(len(local_posts)/limit)})
            return
        if SYNTHETIC and path.startswith('/fixture-photo/'):
            n = int(path.split('/')[-1].split('.')[0])
            c = ['#6c8c9c','#9c8276','#536c64','#8b8b91'][n%4]
            route.fulfill(content_type='image/svg+xml',body=f'''<svg xmlns="http://www.w3.org/2000/svg" width="160" height="120"><rect width="160" height="120" fill="{c}"/><path d="M0 94 40 31 77 82 110 20 160 90V120H0Z" fill="#354d5c"/><circle cx="128" cy="27" r="13" fill="#efcb97"/><text x="5" y="115" font-size="9" fill="#fff">TEST FIXTURE</text></svg>''')
            return
        if SYNTHETIC and path.startswith('/api/'):
            route.fulfill(status=404,json={'detail':'local fixture'})
            return
        route.continue_()
    page.route('**/*', route_handler)
    return counts


def map_frame(page):
    return page.locator('.map-main .map-frame')


def camera(page):
    return json.loads(map_frame(page).get_attribute('data-camera'))


def assert_camera_close(a,b):
    assert abs(a['zoom']-b['zoom']) < 0.001, (a,b)
    for k in ('pitch','bearing'):
        assert abs(a[k]-b[k]) < 0.01, (a,b)
    for x,y in zip(a['center'],b['center']):
        # Coordinates have continuous wrapping. Compare longitudes modulo 360.
        delta = abs(x-y)
        assert min(delta, abs(delta-360)) < 0.001, (a,b)


def label_and_screenshot(page, name, dem=False):
    # Test-only provenance annotation. This is actual native MapLibre rendering,
    # not a real geographic basemap or measured terrain.
    page.evaluate("""dem => {
      let label=document.getElementById('map-3d-ci-provenance');
      if(!label){label=document.createElement('span');label.id='map-3d-ci-provenance';
        label.style.cssText='position:absolute;z-index:5;left:8px;bottom:8px;padding:5px 8px;border-radius:6px;background:#111827;color:white;font:11px system-ui;pointer-events:none';
        document.querySelector('.map-main .map-frame').append(label)}
      label.textContent=dem?'CI · локальная тестовая подложка и синтетический DEM':'CI · локальная тестовая подложка';
    }""", dem)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 2'), 'horizontal overflow'
    page.screenshot(path=str(SCREENS / f'{name}.png'), animations='disabled', full_page=False)


def launch(browser):
    context = browser.new_context(viewport={'width':1440,'height':1000}, reduced_motion='reduce', device_scale_factor=1)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    return context,page,errors


def live_map(browser):
    context,page,errors = launch(browser)
    counts = install_routes(page)
    page.goto(BASE+'/map')
    expect(page.get_by_role('button',name='Глобус 3D',exact=True)).to_be_enabled(timeout=25000)
    frame=map_frame(page)
    expect(frame).to_have_attribute('data-projection','mercator')
    expect(page.locator('.map-canvas .maplibregl-marker.map-pin').first).to_be_attached(timeout=20000)
    expect(page.locator('.offline-grid')).to_have_count(0)
    assert counts['basemap']>0, counts
    before=camera(page)
    # Store only real visible DOM handles; this is not a private MapLibre/JS hook.
    pinned = page.locator('.map-canvas .maplibregl-marker.map-pin').element_handles()
    initial_images = [x.query_selector('img') for x in pinned]
    expect(page.get_by_role('button',name='Рельеф 3D',exact=True)).to_have_count(1 if os.environ.get('INSTAMAPS_MAP3D_EXPECT_DEM')=='1' else 0)
    page.get_by_role('button',name='Глобус 3D',exact=True).click()
    expect(frame).to_have_attribute('data-projection','globe',timeout=15000)
    expect(frame).to_have_attribute('data-view-mode','globe')
    expect(frame).to_have_attribute('data-terrain-source','')
    assert camera(page)['zoom'] <= 2.0, camera(page)
    assert counts['dem']==0
    page.wait_for_timeout(600)
    label_and_screenshot(page,'desktop-3d-globe-local-tile-fixture')
    # Identity remains unchanged through native projection migration.
    for original,image in zip(pinned,initial_images):
        assert original.evaluate('(el) => el.isConnected')
        if image:
            assert original.evaluate('(el,img)=>el.querySelector("img")===img',image)
    # Select a real server-seeded post on the globe, and verify native camera.
    result=page.locator('.map-result-button').filter(has_text=fixture['title'])
    expect(result).to_be_visible(timeout=15000)
    result.click()
    expect(page.locator('.map-selected')).to_be_visible()
    page.wait_for_function("() => JSON.parse(document.querySelector('.map-main .map-frame').dataset.camera).zoom >= 7.99")
    tilt=page.get_by_role('slider',name='Наклон 3D карты')
    tilt.evaluate("(el)=>{el.value='35';el.dispatchEvent(new Event('change',{bubbles:true}))}")
    page.wait_for_function("() => Math.abs(JSON.parse(document.querySelector('.map-main .map-frame').dataset.camera).pitch-35)<0.05")
    rotate=page.get_by_role('slider',name='Поворот 3D карты')
    rotate.evaluate("(el)=>{el.value='42';el.dispatchEvent(new Event('change',{bubbles:true}))}")
    page.wait_for_function("() => Math.abs(JSON.parse(document.querySelector('.map-main .map-frame').dataset.camera).bearing-42)<0.05")
    label_and_screenshot(page,'desktop-3d-photo-location-local-tile-fixture')
    page.get_by_role('button',name='Плоская карта 2D',exact=True).click()
    expect(frame).to_have_attribute('data-projection','mercator',timeout=15000)
    assert_camera_close(before,camera(page))
    # With a separately configured user-supplied DEM, render native Mercator
    # terrain instead of incorrectly combining DEM with the pinned globe.
    if os.environ.get('INSTAMAPS_MAP3D_EXPECT_DEM')=='1':
        # The optional DEM screenshot is intentionally smaller: software WebGL
        # terrain readback at 1440px can exceed browser screenshot timeouts.
        page.set_viewport_size({'width':1000,'height':660})
        terrain_before=camera(page)
        page.get_by_role('button',name='Рельеф 3D',exact=True).click()
        expect(frame).to_have_attribute('data-view-mode','terrain')
        expect(frame).to_have_attribute('data-projection','mercator')
        expect(frame).to_have_attribute('data-terrain-source','instamaps-ui-terrain')
        expect(page.get_by_text('Рельеф загружен',exact=True)).to_be_visible(timeout=25000)
        assert counts['dem']>0
        assert camera(page)['pitch'] >= 40
        page.wait_for_timeout(500)
        label_and_screenshot(page,'desktop-3d-terrain-synthetic-dem-fixture',dem=True)
        page.get_by_role('button',name='Плоская карта 2D',exact=True).click()
        expect(frame).to_have_attribute('data-terrain-source','')
        assert_camera_close(terrain_before,camera(page))
    assert not errors, errors
    assert counts['external_blocked']==0, counts
    print('PASS native globe/2D camera/marker identity, selected actual post, pitch/bearing; local tile counts:', counts)
    context.close()


def offline_map(browser):
    context,page,errors=launch(browser)
    counts=install_routes(page,fail_base=True)
    page.goto(BASE+'/map')
    expect(page.locator('.offline-grid')).to_be_visible(timeout=25000)
    expect(page.get_by_role('button',name='Глобус 3D',exact=True)).to_be_disabled()
    expect(page.get_by_text('3D недоступно в резервном режиме.',exact=True)).to_be_visible()
    assert counts['basemap']>0 and counts['dem']==0
    assert not errors, errors
    assert counts['external_blocked']==0,counts
    context.close()
    print('PASS offline grid honestly disables 3D')


def unavailable_terrain(browser):
    context,page,errors=launch(browser)
    page.set_viewport_size({'width':1000,'height':660})
    counts=install_routes(page,fail_dem=True)
    page.goto(BASE+'/map')
    expect(page.get_by_role('button',name='Рельеф 3D',exact=True)).to_be_enabled(timeout=25000)
    page.get_by_role('button',name='Глобус 3D',exact=True).click()
    expect(map_frame(page)).to_have_attribute('data-projection','globe')
    page.get_by_role('button',name='Рельеф 3D',exact=True).click()
    expect(page.get_by_text('Не удалось загрузить рельеф. Глобус сохранён.',exact=True)).to_be_visible(timeout=25000)
    expect(map_frame(page)).to_have_attribute('data-projection','globe')
    expect(map_frame(page)).to_have_attribute('data-terrain-source','')
    expect(page.locator('.offline-grid')).to_have_count(0)
    assert counts['dem']>0 and counts['basemap']>0, counts
    assert not errors,errors
    assert counts['external_blocked']==0,counts
    context.close()
    print('PASS unavailable DEM falls back to native globe; successful basemap retained')


def seed_real_globe_fixture():
    # CI-only synthetic geographic test points, created through the actual API
    # after regular UI smoke. Reuse an existing authorized synthetic image.
    if SYNTHETIC:return
    import time
    from integration_smoke import request
    time.sleep(3)
    token=request('/api/v1/auth/login','POST',{'email':fixture['email'],'password':fixture['password']})['access_token']
    source=request(f"/api/v1/posts/{int(fixture['post_id'])}",token=token)
    image_id=source['images'][0]['id']
    for title,longitude,latitude in locations:
        request('/api/v1/posts','POST',{'title':title,'description':'Синтетическая географическая тестовая отметка',
          'status':'published','image_ids':[image_id],
          'location':{'type':'Point','coordinates':[longitude,latitude]}},
          token=token,expected=(200,201))

seed_real_globe_fixture()

with sync_playwright() as p:
    kwargs={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']}
    if os.environ.get('CHROMIUM'):
        kwargs['executable_path']=os.environ['CHROMIUM']
    browser=p.chromium.launch(**kwargs)
    try:
        live_map(browser)
        offline_map(browser)
        if os.environ.get('INSTAMAPS_MAP3D_EXPECT_DEM')=='1':
            unavailable_terrain(browser)
    finally:
        browser.close()
