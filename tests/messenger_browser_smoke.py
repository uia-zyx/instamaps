#!/usr/bin/env python3
"""Two independent real browser sessions against actual Rust/WebSocket/PostGIS."""
import json, os, time, re
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE=os.getenv('INSTAMAPS_TEST_URL','http://127.0.0.1:8080').rstrip('/')
F=json.loads(Path('/tmp/instamaps-social-ci-fixture.json').read_text())
OUT=Path(__file__).parent/'screenshots';OUT.mkdir(exist_ok=True)


def sign_in(page,email):
    page.goto(BASE+'/auth')
    page.locator('input[type=email]').fill(email)
    page.locator('input[type=password]').fill(F['password'])
    page.locator('form').get_by_role('button',name='Войти',exact=True).click()
    page.wait_for_url('**/profile',timeout=20000)
    page.goto(BASE+'/messages')


def open_chat(page,peer):
    row=page.get_by_role('button',name=f'Диалог с {peer}',exact=True)
    expect(row).to_be_visible(timeout=20000)
    row.click()
    expect(page.get_by_role('textbox',name='Текст сообщения')).to_be_visible(timeout=15000)


def send(page,text):
    page.get_by_role('textbox',name='Текст сообщения').fill(text)
    page.get_by_role('button',name='Отправить сообщение',exact=True).click()
    expect(page.get_by_text(text,exact=True).last).to_be_visible(timeout=15000)


def snap(page,name):
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 2')
    page.screenshot(path=str(OUT/(name+'.png')),animations='disabled')


with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,args=['--no-sandbox','--enable-unsafe-swiftshader','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream'])
    a=browser.new_context(viewport={'width':1440,'height':1000},reduced_motion='reduce')
    b=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce',is_mobile=True,has_touch=True)
    a.grant_permissions(['camera','microphone'],origin=BASE)
    owner=a.new_page();peer=b.new_page();errors=[]
    for page in [owner,peer]:
        page.on('pageerror',lambda e: errors.append(str(e)))
    time.sleep(3);sign_in(owner,F['owner_email'])
    time.sleep(3);sign_in(peer,F['peer_email'])
    open_chat(owner,F['peer_username']);open_chat(peer,F['owner_username'])
    text='Live browser message across two sessions'
    send(owner,text)
    expect(peer.get_by_text(text,exact=True).last).to_be_visible(timeout=20000)
    send(peer,'Real mobile reply')
    expect(owner.get_by_text('Real mobile reply',exact=True).last).to_be_visible(timeout=20000)
    # Real durable reaction in one browser, read through participant WS/API in the other.
    reply_row=owner.locator('.message-row[data-message-id]').filter(has_text='Real mobile reply').last
    expect(reply_row).to_be_visible()
    reply_row.hover()
    reply_row.get_by_role('button',name=re.compile(r'^Реакция на сообщение ')).click()
    expect(reply_row.get_by_role('group',name='Выберите реакцию')).to_be_visible()
    snap(owner,'desktop-messenger-reactions')
    reply_row.get_by_role('button',name='Нравится',exact=True).click()
    expect(reply_row.get_by_role('button',name='Нравится · 1')).to_have_attribute('aria-pressed','true',timeout=15000)
    peer_row=peer.locator('.message-row[data-message-id]').filter(has_text='Real mobile reply').last
    expect(peer_row.get_by_role('button',name='Нравится · 1')).to_be_visible(timeout=20000)
    # Private in-chat search and context navigation to a real stored message.
    owner.get_by_role('button',name='Поиск в диалоге').click()
    owner.get_by_role('textbox',name='Найти сообщение').fill(text)
    result=owner.locator('.message-search-result').filter(has_text=text)
    expect(result).to_be_visible(timeout=15000)
    snap(owner,'desktop-messenger-search')
    result.click()
    expect(owner.get_by_text('Просмотр истории',exact=True)).to_be_visible(timeout=15000)
    expect(owner.locator('.message-row.highlighted').filter(has_text=text)).to_be_visible()
    expect(owner.get_by_role('textbox',name='Текст сообщения')).to_have_count(0)
    owner.get_by_role('button',name='К последним сообщениям').click()
    expect(owner.get_by_role('textbox',name='Текст сообщения')).to_be_visible(timeout=15000)
    # Real Chromium MediaRecorder with synthetic camera/microphone device;
    # no physical camera or iOS hardware is needed or claimed.
    owner.get_by_role('button',name='Записать видеосообщение').click()
    owner.get_by_role('button',name='Начать запись').click()
    stop=owner.get_by_role('button',name='Остановить',exact=True)
    expect(stop).to_be_visible(timeout=15000)
    owner.wait_for_timeout(1600)
    stop.click()
    rec=owner.locator('.video-note-recorder')
    expect(rec.get_by_role('button',name='Отправить',exact=True)).to_be_visible(timeout=15000)
    snap(owner,'desktop-video-note-preview')
    rec.get_by_role('button',name='Отправить',exact=True).click()
    expect(owner.locator('.video-note-bubble').last).to_be_visible(timeout=120000)
    bubble=peer.locator('.video-note-bubble').last
    expect(bubble).to_be_visible(timeout=120000)
    bubble.get_by_role('button',name='Загрузить и воспроизвести видеосообщение').click()
    expect(bubble.locator('video')).to_be_visible(timeout=15000)
    assert bubble.locator('video').get_attribute('src').startswith('blob:')
    snap(peer,'mobile-video-note')
    # Reload both sessions: message history lives in PostgreSQL, not in browser data.
    owner.reload();open_chat(owner,F['peer_username'])
    expect(owner.get_by_text('Real mobile reply',exact=True).last).to_be_visible(timeout=15000)
    expect(owner.locator('.message-row[data-message-id]').filter(has_text='Real mobile reply').last.get_by_role('button',name='Нравится · 1')).to_have_attribute('aria-pressed','true')
    snap(owner,'desktop-messenger');snap(peer,'mobile-messenger')
    # Follow the real owner's account from the mobile browser and render its actual
    # published post in the personal feed; recipient sees a durable notification.
    peer.goto(BASE+'/profile/'+str(F['owner_id']))
    follow=peer.get_by_role('button',name='Подписаться',exact=True)
    expect(follow).to_be_visible(timeout=15000)
    follow.click()
    expect(peer.get_by_role('button',name='Вы подписаны',exact=True)).to_be_visible(timeout=15000)
    peer.goto(BASE+'/feed')
    peer.get_by_role('button',name='Подписки',exact=True).click()
    expect(peer.get_by_text(F['post_title'],exact=True).first).to_be_visible(timeout=15000)
    snap(peer,'mobile-following-feed')
    owner.goto(BASE+'/notifications')
    expect(owner.get_by_role('heading',name='Уведомления.')).to_be_visible(timeout=10000)
    expect(owner.get_by_text(F['peer_username'],exact=True).first).to_be_visible(timeout=15000)
    expect(owner.get_by_text('Непрочитанных: 1',exact=True)).to_be_visible(timeout=15000)
    snap(owner,'desktop-notifications')
    owner.get_by_role('button',name='Прочитать все').click()
    expect(owner.get_by_text('Все уведомления прочитаны',exact=True)).to_be_visible(timeout=15000)
    assert not errors,errors
    a.close();b.close();browser.close()
print('PASS: actual two-user browser messenger, live delivery, mobile view, durable reload')
