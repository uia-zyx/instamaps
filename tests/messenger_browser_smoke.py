#!/usr/bin/env python3
"""Two independent real browser sessions against actual Rust/WebSocket/PostGIS."""
import json, os, time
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
    browser=p.chromium.launch(headless=True,args=['--no-sandbox','--enable-unsafe-swiftshader'])
    a=browser.new_context(viewport={'width':1440,'height':1000},reduced_motion='reduce')
    b=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce',is_mobile=True,has_touch=True)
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
    # Reload both sessions: message history lives in PostgreSQL, not in browser data.
    owner.reload();open_chat(owner,F['peer_username'])
    expect(owner.get_by_text('Real mobile reply',exact=True).last).to_be_visible(timeout=15000)
    snap(owner,'desktop-messenger');snap(peer,'mobile-messenger')
    assert not errors,errors
    a.close();b.close();browser.close()
print('PASS: actual two-user browser messenger, live delivery, mobile view, durable reload')
