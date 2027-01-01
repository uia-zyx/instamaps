"""Actual Chromium async upload/panorama UI with synthetic API/media fixtures.
No remote traffic; this is UI behavior, not a backend processing benchmark.
"""
import json,os,re,subprocess,tempfile,uuid
from pathlib import Path
from email.parser import BytesParser
from email.policy import default
from playwright.sync_api import sync_playwright,expect
from PIL import Image,ImageDraw
BASE=os.environ.get('INSTAMAPS_FIXTURE_URL','http://127.0.0.1:5187')
OUT=Path(os.environ.get('INSTAMAPS_FIXTURE_OUTPUT','/tmp/instamaps-async-media-shots'));OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    directory=Path(tmp); photo=directory/'mountains.jpg'; video=directory/'river.webm'; pano=directory/'panorama.jpg'; wide=directory/'wide.jpg'
    im=Image.new('RGB',(480,320),'#9eb1c5');d=ImageDraw.Draw(im);d.polygon([(0,260),(100,70),(210,245),(340,40),(480,265)],fill='#4c776b');d.rectangle((0,260,480,320),fill='#2d6272');im.save(photo)
    world=Image.new('RGB',(640,320),'#d0bfa1');d=ImageDraw.Draw(world)
    for x,col in [(0,'#c24a52'),(160,'#527c9c'),(320,'#4e8d67'),(480,'#e3b36a')]:d.rectangle((x,0,x+159,320),fill=col);d.ellipse((x+38,120,x+122,204),fill='#e5edf0')
    world.save(pano);world.save(wide)
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=0x326e88:s=320x240:r=10:d=1','-c:v','libvpx-vp9','-an',str(video)],check=True)
    mp4=directory/'river.mp4';subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-i',str(video),'-c:v','libx264','-pix_fmt','yuv420p',str(mp4)],check=True)
    user={'id':1,'username':'fixture','email':'fixture@example.test','bio':'Синтетический тест'}
    album={'id':5,'owner_id':1,'title':'Путешествие','description':'Тестовый альбом','visibility':'private','created_at':'2027-01-01T10:00:00Z','updated_at':'2027-01-01T10:00:00Z','posts_count':0}
    medias={};jobs={};by_client={};posts=[];calls=[];membership=[];first_upload=[True];first_pano=[True];created=[];media_requests=[]
    def route_handler(r):
        req=r.request;path=req.url.split('?')[0];method=req.method
        def respond(x,status=200):r.fulfill(status=status,json=x)
        if '/api/v1/' not in path:
            if '/media/' in path:
                media_requests.append(path[len(BASE):]);key=Path(path).name.split('.')[0].replace('-preview','').replace('-thumb','')
                item=medias.get(key);content=mp4.read_bytes() if path.endswith('.mp4') else pano.read_bytes() if item and item['projection']=='equirectangular' else photo.read_bytes()
                r.fulfill(status=200,content_type='video/mp4' if path.endswith('.mp4') else 'image/jpeg',body=content);return
            if req.url.startswith(BASE):r.continue_()
            else:r.abort()
            return
        if path.endswith('/auth/users/me'):respond(user)
        elif path.endswith('/users/1/albums'):respond({'albums':[album],'has_more':False,'next_cursor':None})
        elif path.endswith('/media/jobs') and method=='POST':
            data=req.post_data_buffer or b'';boundary=req.headers['content-type']
            msg=BytesParser(policy=default).parsebytes(b'Content-Type: '+boundary.encode()+b'\r\n\r\n'+data)
            fields={part.get_param('name',header='content-disposition'):part for part in msg.iter_parts()}
            filename=fields['file'].get_filename();projection=fields['projection'].get_content().strip();client=fields['client_id'].get_content().strip();uuid.UUID(client)
            calls.append((filename,projection,client))
            if filename=='mountains.jpg' and first_upload[0]:first_upload[0]=False;respond({'detail':'Тестовая ошибка сервера'},503);return
            if client in by_client:respond(jobs[by_client[client]]['job'],202);return
            jid=str(uuid.uuid4());mid=str(uuid.uuid4());is_video=filename.endswith('.webm');flat_wide=filename=='wide.jpg';w,h=(640,320) if projection=='equirectangular'or flat_wide else (320,240) if is_video else (480,320)
            item={'id':mid,'kind':'video' if is_video else 'image','mime_type':'video/mp4' if is_video else 'image/jpeg','width':w,'height':h,'projection':projection,'duration_ms':1000 if is_video else None,'thumb_url':'/media/'+mid+'-thumb.jpg','preview_url':'/media/'+mid+'-preview.jpg','full_url':'/media/'+mid+('.mp4' if is_video else '.jpg'),'video_url':'/media/'+mid+'.mp4' if is_video else None}
            fail=projection=='equirectangular' and first_pano[0]
            if fail:first_pano[0]=False
            medias[mid]=item;by_client[client]=jid;jobs[jid]={'job':{'id':jid,'status':'queued','media':None,'error':None},'item':item,'read':0,'fail':fail,'filename':filename};respond(jobs[jid]['job'],202)
        elif '/media/jobs/' in path and method=='GET':
            j=jobs[path.rsplit('/',1)[1]];j['read']+=1
            if j['fail'] and j['read']>=2:j['job'].update(status='failed',error='processing_failed')
            elif j['read']>=3:j['job'].update(status='ready',media=j['item'])
            else:j['job'].update(status='processing')
            respond(j['job'])
        elif path.endswith('/posts') and method=='POST':
            body=req.post_data_json;created.append(body);post={**body,'id':12,'images':[medias[i] for i in body['image_ids']],'author':user,'views':0,'likes_count':0,'created_at':'2027-01-01T10:00:00Z'};posts.append(post);respond(post,201)
        elif path.endswith('/albums/5/posts/12') and method=='PUT':membership.append(12);album['posts_count']=1;respond({'album_id':5,'post_id':12,'added':True})
        elif path.endswith('/albums/5'):respond({'album':album,'posts':posts if membership else [],'has_more':False,'next_cursor':None})
        elif path.endswith('/posts/12'):respond(posts[0])
        elif path.endswith('/comments'):respond([])
        elif path.endswith('/posts'):respond({'posts':posts,'total_count':len(posts),'total_pages':1})
        elif path.endswith('/users/1'):respond(user)
        elif path.endswith('/social'):respond({'followers_count':0,'following_count':0,'following_by_me':False})
        elif path.endswith('/conversations'):respond({'conversations':[]})
        else:respond({})
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/tmp/rustmap-browser-package/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader'])
        context=browser.new_context(viewport={'width':1360,'height':950});context.add_init_script("sessionStorage.setItem('instamaps.session','fixture-token')")
        context.route('**/*',route_handler)
        page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(BASE+'/publish?album=5')
        page.get_by_label('Загрузить фотографии и видео').set_input_files([str(photo),str(video),str(wide)])
        photo_card=page.locator('.media-upload-item').filter(has_text='mountains.jpg')
        video_card=page.locator('.media-upload-item').filter(has_text='river.webm')
        expect(photo_card.get_by_text('Тестовая ошибка сервера')).to_be_visible(timeout=30000)
        expect(page.get_by_role('button',name='Опубликовать',exact=True)).to_be_disabled()
        # A retry after uncertain network delivery reuses the same client UUID.
        photo_card.get_by_role('button',name='Повторить',exact=True).click()
        # Accepted video can be paused locally without canceling its server job or re-uploading.
        expect(video_card.get_by_text(re.compile('На сервере|Сжатие и создание превью'))).to_be_visible(timeout=30000)
        video_card.get_by_role('button',name='Остановить ожидание файла 2').click(timeout=30000)
        expect(video_card.get_by_text('Ожидание остановлено',exact=False)).to_be_visible()
        video_card.get_by_role('button',name='Проверить',exact=True).click()
        expect(page.locator('.media-upload-item').filter(has_text='Готово')).to_have_count(3,timeout=30000)
        imgs=[x for x in calls if x[0]=='mountains.jpg'];assert len(imgs)==2 and imgs[0][2]==imgs[1][2],calls
        assert len([x for x in calls if x[0]=='river.webm'])==1 and next(x[1] for x in calls if x[0]=='wide.jpg')=='flat',calls
        # Reject malformed panorama locally; wide ordinary photo was not treated as 360°.
        before=len(calls);page.get_by_label('Загрузить панорамы 360°').set_input_files(str(photo))
        invalid=page.locator('.media-upload-item').last;expect(invalid.get_by_text('Панорама 360° должна быть',exact=False)).to_be_visible();assert len(calls)==before
        invalid.get_by_role('button',name='Убрать файл 4').click()
        page.get_by_label('Загрузить панорамы 360°').set_input_files(str(pano))
        pano_card=page.locator('.media-upload-item').filter(has_text='panorama.jpg')
        expect(pano_card.get_by_text('Сервер не смог обработать файл')).to_be_visible(timeout=30000)
        pano_card.get_by_role('button',name='Повторить',exact=True).click();expect(pano_card.get_by_text('Готово',exact=True)).to_be_visible(timeout=30000)
        panoramas=[x for x in calls if x[0]=='panorama.jpg'];assert len(panoramas)==2 and panoramas[0][2]!=panoramas[1][2] and all(x[1]=='equirectangular' for x in panoramas),calls
        for index in (4,3,2):page.get_by_label(f'Переместить файл {index} раньше').click()
        page.locator('input[placeholder="Название вашего кадра"]').fill('Синтетическая поездка')
        page.get_by_label('Широта').fill('43.7');page.get_by_label('Долгота').fill('7.4')
        expect(page.get_by_role('button',name='Опубликовать',exact=True)).to_be_enabled()
        page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(OUT/'desktop-async-upload.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844});page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(OUT/'mobile-async-upload.png'),full_page=True);assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        page.get_by_role('button',name='Опубликовать',exact=True).click();page.wait_for_url('**/post/12')
        assert len(created[0]['image_ids'])==4 and medias[created[0]['image_ids'][0]]['projection']=='equirectangular' and membership==[12]
        first_media=medias[created[0]['image_ids'][0]]
        expect(page.locator('.detail-photo img')).to_have_attribute('src',first_media['preview_url'])
        page.wait_for_timeout(300)
        assert first_media['full_url'] not in media_requests,'large panorama fetched before opening viewer'
        page.get_by_role('button',name='Открыть панораму 360°').click();viewer=page.get_by_role('dialog',name='Просмотр фотографий');expect(viewer).to_be_visible()
        expect(viewer.get_by_role('button',name='Плоское фото')).to_be_visible()
        expect(viewer.locator('.panorama-canvas')).to_be_visible(timeout=30000)
        page.screenshot(path=str(OUT/'mobile-panorama.png'));viewer.get_by_role('button',name='Плоское фото').click();expect(viewer.get_by_role('button',name='Увеличить 2×')).to_be_visible();viewer.get_by_role('button',name='Увеличить 2×').click();page.keyboard.press('Escape');expect(viewer).not_to_be_visible()
        page.goto(BASE+'/albums/5');expect(page.get_by_role('heading',name='Путешествие')).to_be_visible();expect(page.get_by_role('link',name='Синтетическая поездка')).to_be_visible()
        page.screenshot(path=str(OUT/'mobile-album.png'),full_page=True)
        page.goto(BASE+'/feed');launch=page.locator('.post-card').get_by_role('button',name='Открыть панораму 360°');expect(launch).to_be_visible(timeout=20000);launch.click();expect(viewer.locator('.panorama-canvas')).to_be_visible(timeout=30000);page.keyboard.press('Escape');expect(viewer).not_to_be_visible()
        page.goto(BASE+'/map');page.locator('.map-result-button').first.click(timeout=20000);page.locator('.map-selected').get_by_role('button',name='Открыть панораму 360°').click();expect(viewer.locator('.panorama-canvas')).to_be_visible(timeout=30000);page.screenshot(path=str(OUT/'mobile-map-panorama.png'));page.keyboard.press('Escape');expect(viewer).not_to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        assert not errors,errors
        print('PASS: async 202 jobs, independent transfer/poll, same UUID on uncertain retry, local stop + resume no upload, terminal retry new UUID, explicit valid panorama only, ordered ready media + album, native WebGL panorama/flat zoom, mobile; synthetic API fixture.')
        browser.close()
