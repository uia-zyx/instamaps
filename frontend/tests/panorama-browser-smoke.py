"""Actual WebGL projection/browser input smoke using only authored local grid.
Run a Vite dev server from frontend, then:
  python tests/panorama-browser-smoke.py http://127.0.0.1:4179
"""
import io, os, sys
from pathlib import Path
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

base=sys.argv[1].rstrip('/')
url=base+'/tests/panorama-fixture.html'
out=os.environ.get('PANORAMA_SCREENSHOT_DIR')
if out: Path(out).mkdir(parents=True,exist_ok=True)
def take(canvas, name):
    canvas.page.wait_for_timeout(120)
    data=canvas.screenshot()
    if out:Path(out,name+'.png').write_bytes(data)
    return Image.open(io.BytesIO(data)).convert('RGB')
def centre(im):
    x,y=im.width//2,im.height//2
    pts=[im.getpixel((x+a,y+b)) for a in range(-2,3) for b in range(-2,3)]
    return tuple(sum(p[i] for p in pts)//len(pts) for i in range(3))
def wait_ready(page):
    page.wait_for_function("document.querySelector('.panorama-canvas').style.visibility==='visible'")

def main():
  with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
    page=browser.new_page(viewport={'width':960,'height':750})
    outside=[];errors=[]
    page.on('request',lambda r:outside.append(r.url) if not r.url.startswith((base,'blob:','data:')) else None)
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(url);wait_ready(page)
    canvas=page.locator('.panorama-canvas')
    root=page.locator('.panorama-viewer')
    initial=take(canvas,'initial')
    r,g,_=centre(initial);assert abs(r-128)<12 and abs(g-128)<12,(r,g)
    canvas.focus()
    for _ in range(12):page.keyboard.press('ArrowRight')
    page.wait_for_function("Number(document.querySelector('.panorama-viewer').dataset.yaw)===90")
    turned=take(canvas,'yaw90')
    r,g,_=centre(turned);assert abs(r-191)<12 and abs(g-128)<12,(r,g)
    assert ImageChops.difference(initial,turned).getbbox()
    for _ in range(6):page.keyboard.press('ArrowUp')
    pitched=take(canvas,'pitch45')
    r,g,_=centre(pitched);assert abs(r-191)<12 and abs(g-191)<12,(r,g)
    page.keyboard.press('Home')
    reset=take(canvas,'reset');assert centre(reset)==centre(initial)
    box=canvas.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+110,y+50,steps=6);page.mouse.up()
    drag=take(canvas,'drag')
    assert abs(float(root.get_attribute('data-yaw')))>5 and abs(float(root.get_attribute('data-pitch')))>2
    assert ImageChops.difference(initial,drag).getbbox()
    old=float(root.get_attribute('data-fov'));page.mouse.wheel(0,-250)
    page.wait_for_function(f"Number(document.querySelector('.panorama-viewer').dataset.fov)<{old}")
    zoomed=take(canvas,'zoomed');assert ImageChops.difference(drag,zoomed).getbbox()
    page.get_by_role('button',name='Открыть на весь экран').click()
    page.wait_for_function("document.querySelector('.panorama-viewer').classList.contains('expanded')")
    take(canvas,'fullscreen')
    page.get_by_role('button',name='Выйти из полноэкранного режима').click()
    page.wait_for_function("!document.querySelector('.panorama-viewer').classList.contains('expanded')")
    page.get_by_role('button',name='Invalid panorama').click()
    page.get_by_text('Этот снимок не имеет формата панорамы 2:1.').wait_for()
    assert page.locator('.panorama-fallback img').is_visible()
    page.get_by_role('button',name='Unsafe URL').click()
    page.get_by_text('Не удалось загрузить панораму.').wait_for()
    page.get_by_role('button',name='Valid panorama',exact=True).click();wait_ready(page)
    # No external URL can reach browser networking.
    assert not outside,outside
    assert not errors,errors
    # Actual unavailable-WebGL path still displays static local image.
    fallback=browser.new_page(viewport={'width':390,'height':844})
    fallback.add_init_script("""(() => {const old=HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext=function(t,...a){return t==='webgl'||t==='webgl2'?null:old.call(this,t,...a)}})()""")
    fallback.goto(url);fallback.get_by_text('WebGL недоступен. Можно просмотреть обычное изображение.').wait_for()
    assert fallback.locator('.panorama-fallback img').is_visible()
    if out:fallback.locator('.panorama-viewer').screenshot(path=str(Path(out,'fallback.png')))
    # Genuine Chromium touch events (two-finger pinch).
    mobile=browser.new_page(viewport={'width':390,'height':844},has_touch=True,is_mobile=True,device_scale_factor=1)
    mobile.goto(url);wait_ready(mobile)
    stage=mobile.locator('.panorama-canvas');b=stage.bounding_box();mx=b['x']+b['width']/2;my=b['y']+b['height']/2
    cdp=mobile.context.new_cdp_session(mobile)
    cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':mx-35,'y':my,'id':0},{'x':mx+35,'y':my,'id':1}]})
    cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':mx-75,'y':my,'id':0},{'x':mx+75,'y':my,'id':1}]})
    cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
    mobile.wait_for_function("Number(document.querySelector('.panorama-viewer').dataset.fov)<60")
    take(stage,'mobile-pinch')
    browser.close()
    print('PASS: actual WebGL spherical projection (known longitude/latitude), keyboard, drag, wheel, touch pinch, fullscreen, source validation and static fallback')

if __name__=='__main__':main()
