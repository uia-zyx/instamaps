"""Exact native app CORS and authenticated WebSocket over the actual CI gateway."""
import urllib.request
import urllib.error
from integration_smoke import BASE
from messaging_ws_smoke import Socket


def call(path,method,headers,expected):
    req=urllib.request.Request(BASE+path,method=method,headers=headers)
    try:response=urllib.request.urlopen(req,timeout=10)
    except urllib.error.HTTPError as error:response=error
    with response:
        assert response.status in expected,(method,path,response.status)
        response.read()
        return response.headers


def check_native_origins(token):
    for origin in ('https://localhost','capacitor://localhost'):
        pre=call('/api/v1/auth/users/me','OPTIONS',{
            'Origin':origin,'Access-Control-Request-Method':'GET',
            'Access-Control-Request-Headers':'Authorization, Content-Type'},(204,))
        assert pre.get('Access-Control-Allow-Origin')==origin
        assert 'authorization' in pre.get('Access-Control-Allow-Headers','').lower()
        assert pre.get('Access-Control-Allow-Credentials') is None
        assert 'Origin' in ','.join(pre.get_all('Vary',[]))
        denied=call('/api/v1/auth/users/me','GET',{'Origin':origin},(401,))
        assert denied.get('Access-Control-Allow-Origin')==origin
        ok=call('/api/v1/auth/users/me','GET',{'Origin':origin,'Authorization':'Bearer '+token},(200,))
        assert ok.get('Access-Control-Allow-Origin')==origin
        sock=Socket(origin=origin)
        try:sock.auth(token)
        finally:sock.close()
    for origin in ('null','https://localhost.evil.test','http://localhost'):
        response=call('/api/v1/auth/users/me','GET',{'Origin':origin},(401,))
        assert response.get('Access-Control-Allow-Origin') is None
        denied=Socket(origin=origin,status=403);denied.sock.close()
    invalid=call('/api/v1/auth/users/me','OPTIONS',{
        'Origin':'https://localhost','Access-Control-Request-Method':'GET',
        'Access-Control-Request-Headers':'X-Forwarded-Proto'},(403,))
    assert invalid.get('Access-Control-Allow-Origin') is None
    print('PASS: exact native origins for authenticated HTTP and WebSocket; unknown origins denied.')
