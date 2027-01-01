"""Actual Chromium UI with synthetic API responses. No external tile traffic."""
import json,os,time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
BASE=os.environ.get('INSTAMAPS_FIXTURE_URL','http://127.0.0.1:5187')
OUT=Path(os.environ.get('INSTAMAPS_FIXTURE_OUTPUT','/tmp/instamaps-empty-reactions-shots'));OUT.mkdir(parents=True,exist_ok=True)
user={'id':1,'username':'fixture','bio':'','email':'fixture@example.test'}
post={'id':42,'title':'Тестовое озеро','description':'Синтетический тест','status':'published','images':[{'id':'synthetic','thumb_url':'/fixture.svg','preview_url':'/fixture.svg','full_url':'/fixture.svg','kind':'image'}],'author':user,'location':{'type':'Point','coordinates':[7.4,43.7]},'place_name':'Тестовая область','views':0,'likes_count':0,'liked_by_me':False,'reactions':[],'my_reaction':None,'created_at':'2027-01-01T10:00:00Z'}
album={'id':8,'owner_id':1,'title':'Пустой альбом','description':'Тест','visibility':'private','posts_count':0,'created_at':'2027-01-01T10:00:00Z','updated_at':'2027-01-01T10:00:00Z'}
mode=['empty'];actions=[];errors=[]
svg='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200"><rect width="320" height="200" fill="#6c8bac"/><path d="M0 180L90 35 180 170 260 40 320 180Z" fill="#425f57"/><text x="14" y="188" fill="white">Synthetic UI fixture</text></svg>'
def route_handler(r):
    req=r.request;path=req.url.split('?')[0];method=req.method
    def respond(value,status=200):r.fulfill(status=status,json=value)
    if path.endswith('/fixture.svg'):r.fulfill(status=200,content_type='image/svg+xml',body=svg);return
    if not req.url.startswith(BASE):r.abort();return
    if '/api/' not in path:r.continue_();return
    if path.endswith('/auth/users/me'):respond(user)
    elif path.endswith('/posts/42/like'):
        post['liked_by_me']=method=='POST';post['likes_count']=int(post['liked_by_me']);actions.append(('like',method));respond({'likes_count':post['likes_count'],'liked_by_me':post['liked_by_me']})
    elif path.endswith('/posts/42/reaction'):
        emoji=req.post_data_json['emoji'] if method=='PUT' else None;post['my_reaction']=emoji;post['reactions']=[{'emoji':emoji,'count':1}] if emoji else [];actions.append(('reaction',method,emoji));respond({'reactions':post['reactions'],'my_reaction':emoji})
    elif path.endswith('/posts/42'):respond(post)
    elif path.endswith('/posts/42/comments'):respond([])
    elif path.endswith('/posts'):
        if mode[0]=='error':respond({'detail':'Ошибка тестового сервера'},503)
        else:respond({'posts':[post] if mode[0]=='post' else [],'total_count':int(mode[0]=='post'),'total_pages':1})
    elif path.endswith('/search'):respond({'type':req.post_data_json.get('type','posts'),'results':[],'total_count':0,'has_more':False})
    elif path.endswith('/albums/8'):respond({'album':album,'posts':[],'has_more':False,'next_cursor':None})
    elif path.endswith('/users/1/albums'):respond({'albums':[],'has_more':False,'next_cursor':None})
    elif path.endswith('/users/1'):respond(user)
    elif path.endswith('/social'):respond({'followers_count':0,'following_count':0,'following_by_me':False})
    elif path.endswith('/conversations'):respond({'conversations':[]})
    elif path.endswith('/notifications'):respond({'notifications':[],'has_more':False,'unread_count':0})
    else:respond({})
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/tmp/rustmap-browser-package/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--disable-webgl'])
    c=browser.new_context(viewport={'width':1360,'height':920},color_scheme='dark')
    c.add_init_script("sessionStorage.setItem('instamaps.session','fixture-token')")
    c.route('**/*',route_handler)
    p=c.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
    p.goto(BASE+'/feed');expect(p.get_by_text('Первый кадр за вами',exact=True)).to_be_visible(timeout=20000);expect(p.get_by_role('link',name='Создать публикацию')).to_be_visible();p.screenshot(path=str(OUT/'empty-feed.png'))
    mode[0]='error';p.goto(BASE+'/feed');expect(p.get_by_role('alert').get_by_text('Не удалось загрузить',exact=True)).to_be_visible(timeout=20000);expect(p.get_by_text('Первый кадр за вами',exact=True)).to_have_count(0)
    mode[0]='empty';p.get_by_role('button',name='Повторить').click();expect(p.get_by_text('Первый кадр за вами',exact=True)).to_be_visible(timeout=20000)
    p.goto(BASE+'/search?q=fiction');expect(p.get_by_text('Ничего не найдено',exact=True)).to_be_visible(timeout=20000);expect(p.get_by_role('button',name='Очистить запрос')).to_be_visible()
    p.goto(BASE+'/albums/8');expect(p.get_by_text('В альбоме пока нет публикаций',exact=True)).to_be_visible(timeout=20000)
    p.goto(BASE+'/map');expect(p.get_by_text('Нет отметок',exact=True)).to_be_visible(timeout=20000);expect(p.locator('.offline-pin')).to_have_count(0);p.screenshot(path=str(OUT/'empty-map.png'))
    mode[0]='post';p.goto(BASE+'/map');expect(p.locator('.map-result-button')).to_have_count(1,timeout=20000);p.locator('.map-result-button').click();selected=p.locator('.map-selected');expect(selected).to_be_visible()
    selected.get_by_role('button',name='Поставить лайк').click();expect(selected.get_by_role('button',name='Убрать лайк')).to_have_attribute('aria-pressed','true');expect(p.locator('.map-list-engage').get_by_role('button',name='Убрать лайк: Тестовое озеро')).to_have_attribute('aria-pressed','true')
    selected.get_by_role('button',name='Добавить реакцию').click();picker=p.get_by_role('group',name='Выберите реакцию');expect(picker).to_be_visible();p.screenshot(path=str(OUT/'map-reaction-picker.png'));picker.get_by_role('button',name='Огонь').click();expect(selected.get_by_role('button',name='Изменить реакцию: 🔥')).to_be_visible();expect(p.locator('.map-list-engage').get_by_role('button',name='Изменить реакцию: 🔥')).to_be_visible()
    p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(250)
    selected.get_by_role('button',name='Изменить реакцию: 🔥').click();expect(picker).to_be_visible();box=picker.bounding_box();assert box['x']>=0 and box['x']+box['width']<=390 and box['y']>=0 and box['y']+box['height']<=844,box
    p.screenshot(path=str(OUT/'map-reaction-mobile.png'));p.keyboard.press('Escape');expect(picker).not_to_be_visible()
    selected.get_by_role('button',name='Изменить реакцию: 🔥').click();picker.get_by_role('button',name='Огонь').click();expect(selected.get_by_role('button',name='Добавить реакцию')).to_be_visible()
    assert actions==[('like','POST'),('reaction','PUT','🔥'),('reaction','DELETE',None)],actions
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
    p.goto(BASE+'/post/42');expect(p.get_by_role('button',name='Добавить реакцию')).to_be_visible(timeout=20000)
    p.get_by_role('button',name='Добавить реакцию').click();picker.get_by_role('button',name='Люблю').click();expect(p.get_by_role('button',name='Изменить реакцию: ❤️')).to_be_visible()
    assert not errors,errors
    print('PASS empty/loading/error UX; map like and emoji set/delete, list/card synchronization, keyboard escape, native detail reaction, mobile popup in viewport; synthetic API fixture.')
    browser.close()
