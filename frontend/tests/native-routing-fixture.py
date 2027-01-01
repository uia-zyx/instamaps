"""Browser simulation of local native bundle + separate HTTPS API origin.
This is not an Android/iOS device test. Build with VITE_NATIVE_APP=1
VITE_API_URL=https://api.example.test and serve the native bundle via localhost.
"""
import base64,os,json
from playwright.sync_api import sync_playwright,expect
APP=os.getenv('INSTAMAPS_NATIVE_FIXTURE_URL','http://127.0.0.1:5189')
API='https://api.example.test'
USER={'id':1,'username':'fixture','email':'fixture@example.test','bio':'fixture'}
POST={'id':42,'title':'Фото native fixture','description':'Synthetic fixture','status':'published','author':USER,'images':[{'id':'synthetic','thumb_url':'/media/synthetic.jpg','preview_url':'/media/synthetic.jpg','full_url':'/media/synthetic.jpg','kind':'image'}],'location':{'type':'Point','coordinates':[7.4,43.7]},'views':0,'likes_count':0,'liked_by_me':False,'created_at':'2027-01-01T10:00:00Z'}
# Tiny deterministic image, no network image provider.
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/tmp/rustmap-browser-package/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--disable-webgl'])
    c=browser.new_context(viewport={'width':390,'height':844})
    c.add_init_script("sessionStorage.setItem('instamaps.session','native-fixture-token');Object.defineProperty(navigator,'share',{value:async d=>{window.shared=d}});")
    calls=[];frames=[];errors=[]
    def handler(r):
        req=r.request;url=req.url;path=url[len(API):].split('?')[0];method=req.method
        if url.startswith(APP):r.continue_();return
        if not url.startswith(API):r.abort();return
        hdr={'access-control-allow-origin':APP,'access-control-allow-headers':'authorization,content-type','access-control-allow-methods':'GET,POST,PUT,PATCH,DELETE,OPTIONS'}
        if method=='OPTIONS':r.fulfill(status=204,headers=hdr);return
        calls.append((path,req.headers.get('authorization')))
        if path.startswith('/media/'):r.fulfill(status=200,headers=hdr,content_type='image/png',body=PNG);return
        value=USER if path.endswith('/auth/users/me') else POST if path.endswith('/posts/42') else [] if path.endswith('/comments') else {'posts':[POST],'total_count':1,'total_pages':1} if path.endswith('/posts') else {'conversations':[]} if path.endswith('/conversations') else {}
        r.fulfill(status=200,headers=hdr,json=value)
    c.route('**/*',handler)
    page=c.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    def ws(socket):
        def message(value):
            frames.append(value)
            socket.send('{"type":"authenticated"}')
        socket.on_message(message)
    page.route_web_socket('wss://api.example.test/api/v1/messages/ws',ws)
    page.goto(APP+'/#/feed');expect(page.get_by_text(POST['title'],exact=True).first).to_be_visible(timeout=20000)
    assert page.evaluate("document.documentElement.dataset.nativeApp==='true'")
    assert any(path=='/api/v1/auth/users/me' and token=='Bearer native-fixture-token' for path,token in calls)
    expect(page.locator('.post-image img')).to_have_attribute('src',API+'/media/synthetic.jpg')
    page.locator('.post-title').first.click();expect(page.get_by_role('heading',name=POST['title'])).to_be_visible(timeout=20000)
    assert '#/post/42' in page.url
    page.get_by_role('button',name='Поделиться',exact=True).click()
    page.wait_for_function("window.shared?.url==='https://api.example.test/post/42'")
    page.reload();expect(page.get_by_role('heading',name=POST['title'])).to_be_visible(timeout=20000)
    # The reactive session starts the actual WS client. Route only the exact
    # WSS URL without a token query and verify the protocol's auth frame.
    for _ in range(20):
        if frames:break
        page.wait_for_timeout(100)
    assert frames and json.loads(frames[0])=={'type':'auth','token':'native-fixture-token'},frames
    assert not errors,errors
    assert any(path=='/api/v1/posts/42' and token=='Bearer native-fixture-token' for path,token in calls)
    print('PASS native bundle simulation: hash navigation/reload, HTTPS gateway auth/media URLs, canonical HTTPS share, no local gateway requests.')
    print('WS auth first frame routed to wss HTTPS gateway (no URL token).')
    browser.close()
