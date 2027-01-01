"""Actual Chromium UI smoke with synthetic API/media fixtures; no remote traffic."""
import base64, json, os, re, subprocess, tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from PIL import Image,ImageDraw
BASE=os.environ.get('INSTAMAPS_FIXTURE_URL','http://127.0.0.1:5187')
OUT=Path(os.environ.get('INSTAMAPS_FIXTURE_OUTPUT','/tmp/instamaps-media-ux-fixtures'));OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    directory=Path(tmp); photo=directory/'mountains.jpg'; video=directory/'river.webm'
    im=Image.new('RGB',(480,320),'#9eb1c5');d=ImageDraw.Draw(im);d.polygon([(0,260),(100,70),(210,245),(340,40),(480,265)],fill='#4c776b');d.rectangle((0,260,480,320),fill='#2d6272');im.save(photo)
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=0x326e88:s=320x240:r=10:d=1','-c:v','libvpx-vp9','-an',str(video)],check=True)
    mp4=directory/'river.mp4';subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-i',str(video),'-c:v','libx264','-pix_fmt','yuv420p',str(mp4)],check=True)
    user={'id':1,'username':'fixture','email':'fixture@example.test','bio':'Синтетический тест'}
    album={'id':5,'owner_id':1,'title':'Путешествие','description':'Тестовый альбом','visibility':'private','created_at':'2027-01-01T10:00:00Z','updated_at':'2027-01-01T10:00:00Z','posts_count':0}
    media=[];posts=[];calls=[];membership=[];failure=[True];created=[]
    def route_handler(r):
        req=r.request;path=req.url.split('?')[0];method=req.method
        def respond(x,status=200):r.fulfill(status=status,json=x)
        if '/api/v1/' not in path:
            if '/media/' in path:
                r.fulfill(status=200,content_type='video/mp4' if path.endswith('.mp4') else 'image/jpeg',body=mp4.read_bytes() if path.endswith('.mp4') else photo.read_bytes());return
            if req.url.startswith(BASE):r.continue_()
            else:r.abort()
            return
        if path.endswith('/auth/users/me'):respond(user)
        elif path.endswith('/users/1/albums'):respond({'albums':[album],'has_more':False,'next_cursor':None})
        elif path.endswith('/media') and method=='POST':
            data=req.post_data_buffer or b'';is_video=b'filename="river.webm"' in data;calls.append('video' if is_video else 'image')
            if is_video and failure[0]:failure[0]=False;respond({'detail':'Тестовая ошибка сервера'},503);return
            n='video-fixture' if is_video else 'image-fixture';item={'id':n,'kind':'video' if is_video else 'image','mime_type':'video/mp4' if is_video else 'image/jpeg','width':320,'height':240,'duration_ms':1000 if is_video else None,'thumb_url':'/media/'+n+'.jpg','preview_url':'/media/'+n+'.jpg','full_url':'/media/'+n+('.mp4' if is_video else '.jpg'),'video_url':'/media/'+n+'.mp4' if is_video else None};media.append(item);respond(item,201)
        elif path.endswith('/posts') and method=='POST':
            body=req.post_data_json;created.append(body);post={**body,'id':12,'images':[next(m for m in media if m['id']==i) for i in body['image_ids']],'author':user,'views':0,'likes_count':0,'created_at':'2027-01-01T10:00:00Z'};posts.append(post);respond(post,201)
        elif path.endswith('/albums/5/posts/12') and method=='PUT':membership.append(12);album['posts_count']=1;respond({'album_id':5,'post_id':12,'added':True})
        elif path.endswith('/albums/5'):respond({'album':album,'posts':posts if membership else [],'has_more':False,'next_cursor':None})
        elif path.endswith('/posts/12'):respond(posts[0])
        elif path.endswith('/comments'):respond([])
        elif path.endswith('/posts'):respond({'posts':posts,'total_count':len(posts),'total_pages':1})
        elif path.endswith('/users/1'):respond(user)
        elif path.endswith('/social'):respond({'followers_count':0,'following_count':0,'following_by_me':False})
        elif path.endswith('/conversations'):respond({'conversations':[]})
        else:respond({})
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/tmp/rustmap-browser-package/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--disable-webgl'])
        context=browser.new_context(viewport={'width':1360,'height':950});context.add_init_script("sessionStorage.setItem('instamaps.session','fixture-token')")
        context.route('**/*',route_handler)
        page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(BASE+'/publish?album=5')
        page.get_by_label('Загрузить фотографии и видео').set_input_files([str(photo),str(video)])
        expect(page.get_by_text('Тестовая ошибка сервера')).to_be_visible(timeout=30000)
        expect(page.get_by_role('button',name='Опубликовать',exact=True)).to_be_disabled()
        page.get_by_role('button',name='Повторить',exact=True).click()
        expect(page.locator('.media-upload-item').filter(has_text='Готово')).to_have_count(2,timeout=30000)
        assert calls==['image','video','video'],calls
        page.get_by_label('Переместить файл 2 раньше').click()
        page.locator('input[placeholder="Название вашего кадра"]').fill('Синтетическая поездка')
        page.get_by_label('Широта').fill('43.7');page.get_by_label('Долгота').fill('7.4')
        expect(page.get_by_role('button',name='Опубликовать',exact=True)).to_be_enabled()
        page.evaluate('window.scrollTo(0,0)');page.wait_for_timeout(200)
        page.screenshot(path=str(OUT/'desktop-mixed-upload.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        page.evaluate('window.scrollTo(0,0)');page.wait_for_timeout(200)
        page.screenshot(path=str(OUT/'mobile-mixed-upload.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        page.get_by_role('button',name='Опубликовать',exact=True).click();page.wait_for_url('**/post/12')
        assert created[0]['image_ids']==['video-fixture','image-fixture'] and membership==[12]
        expect(page.locator('video[controls]')).to_be_visible(timeout=20000)
        assert page.locator('video[controls]').get_attribute('autoplay') is None
        page.goto(BASE+'/albums/5');expect(page.get_by_role('heading',name='Путешествие')).to_be_visible();expect(page.get_by_role('link',name='Синтетическая поездка')).to_be_visible()
        page.screenshot(path=str(OUT/'mobile-album.png'),full_page=True)
        assert not errors,errors
        print('PASS: photo/video upload, 503 retry only failed file, real ordered request, album assignment, actual video element, mobile no overflow; synthetic API fixture. Upload calls:',calls)
        browser.close()
