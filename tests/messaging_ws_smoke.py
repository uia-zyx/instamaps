"""Standard-library RFC6455 integration proof; call check_ws() from social_smoke.

Uses existing authenticated synthetic CI accounts to avoid more login/register calls.
No dependency or token in the URL or handshake headers.
"""
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import time
import urllib.parse
import uuid

from integration_smoke import BASE, request, sql


class Socket:
    def __init__(self, *, origin=None, path='/api/v1/messages/ws', status=101):
        target = urllib.parse.urlsplit(BASE)
        assert target.scheme in ('http', 'https')
        port = target.port or (443 if target.scheme == 'https' else 80)
        sock = socket.create_connection((target.hostname, port), timeout=10)
        if target.scheme == 'https':
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=target.hostname)
        self.sock, self.buf = sock, bytearray()
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        origin = origin or f'{target.scheme}://{target.netloc}'
        headers = (
            f'GET {path} HTTP/1.1\r\nHost: {target.netloc}\r\nUpgrade: websocket\r\n'
            f'Connection: Upgrade\r\nOrigin: {origin}\r\nSec-WebSocket-Key: {key}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        self.sock.sendall(headers.encode('ascii'))
        try:
            while b'\r\n\r\n' not in self.buf:
                chunk = self.sock.recv(4096)
                assert chunk and len(self.buf) < 32768, 'Invalid HTTP upgrade'
                self.buf.extend(chunk)
            head, rest = bytes(self.buf).split(b'\r\n\r\n', 1)
            self.buf = bytearray(rest)
            lines = head.decode('latin1').split('\r\n')
            assert int(lines[0].split()[1]) == status, lines[0]
            if status == 101:
                expected = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()).decode('ascii')
                response_headers = dict(line.split(': ', 1) for line in lines[1:] if ': ' in line)
                assert {k.lower(): v for k, v in response_headers.items()}.get('sec-websocket-accept') == expected
        except BaseException:
            self.sock.close()
            raise

    def close(self):
        try:
            self.send(8, struct.pack('!H', 1000))
        except OSError:
            pass
        self.sock.close()

    def send(self, opcode, data=b''):
        assert len(data) < 65536
        mask = os.urandom(4)
        head = bytes((0x80 | opcode, 0x80 | len(data))) if len(data) < 126 else bytes((0x80 | opcode, 0xfe)) + struct.pack('!H',len(data))
        self.sock.sendall(head + mask + bytes(v ^ mask[i%4] for i,v in enumerate(data)))

    def json(self, value):
        self.send(1, json.dumps(value, separators=(',', ':')).encode())

    def _read_to(self, size):
        while len(self.buf) < size:
            chunk = self.sock.recv(max(4096,size-len(self.buf)))
            assert chunk, 'Connection closed unexpectedly'
            self.buf.extend(chunk)

    def recv(self, timeout=10):
        self.sock.settimeout(timeout)
        # Preserve partial frames when a deadline triggers; use offsets before consuming bytes.
        self._read_to(2)
        b0, b1 = self.buf[:2]
        assert b0 & 0x80 and not b1 & 0x80, 'Unexpected fragmented/masked server frame'
        n, offset = b1 & 0x7f, 2
        if n == 126:
            self._read_to(4); n = struct.unpack('!H',self.buf[2:4])[0]; offset=4
        elif n == 127:
            self._read_to(10); n = struct.unpack('!Q',self.buf[2:10])[0]; offset=10
        assert n <= 8192, 'Server frame exceeds bound'
        self._read_to(offset+n)
        data = bytes(self.buf[offset:offset+n])
        del self.buf[:offset+n]
        return b0 & 0xf, data

    def auth(self, token):
        self.json({'type':'auth','token':token})
        assert self.event()['type'] == 'authenticated'

    def event(self, timeout=10):
        deadline = time.monotonic() + timeout
        while True:
            opcode, data = self.recv(max(0.01, deadline-time.monotonic()))
            if opcode == 9:
                self.send(10,data); continue
            assert opcode == 1, (opcode, data[:100])
            return json.loads(data)


def expected_event(ws, kind, cid, mid):
    deadline = time.monotonic()+15
    while time.monotonic() < deadline:
        event = ws.event(max(0.01, deadline-time.monotonic()))
        if event.get('type') == 'resync':
            continue
        if event.get('conversation_id') == cid and event.get('message_id') == mid:
            assert event == {'type':kind,'conversation_id':cid,'message_id':mid}, event
            return
    raise AssertionError(f'No {kind} notification')


def check_ws(owner, peer, stranger, cid):
    # Reject hostile origins and query parameters before any upgrade.
    denied = Socket(origin='https://invalid.example',status=403); denied.sock.close()
    denied = Socket(path='/api/v1/messages/ws?token=not-a-secret',status=403); denied.sock.close()
    invalid = Socket()
    try:
        invalid.json({'type':'auth','token':'not-a-jwt'})
        opcode, payload = invalid.recv()
        assert opcode == 8 and struct.unpack('!H',payload[:2])[0] == 1008
    finally:
        invalid.sock.close()

    a,b,c = Socket(),Socket(),Socket()
    try:
        a.auth(owner); b.auth(peer); c.auth(stranger)
        created = request(f'/api/v1/conversations/{cid}/messages','POST',{'body':'Synthetic WebSocket test','client_id':str(uuid.uuid4())},
                          token=owner,expected=(200,201))
        mid=int(created['id'])
        expected_event(a,'message.created',cid,mid)
        expected_event(b,'message.created',cid,mid)
        # Outsider must receive neither message IDs for this thread nor its body.
        deadline=time.monotonic()+1.0
        while time.monotonic()<deadline:
            try: event=c.event(max(0.01,deadline-time.monotonic()))
            except TimeoutError: break
            assert event.get('conversation_id') != cid, 'Outsider received private conversation notification'
        assert created['reactions'] == []
        reaction_path=f'/api/v1/conversations/{cid}/messages/{mid}/reaction'
        owner_id=int(created['sender_id'])
        peer_id=int(request('/api/v1/auth/users/me',token=peer)['id'])
        stranger_id=int(request('/api/v1/auth/users/me',token=stranger)['id'])
        request(reaction_path,'PUT',{'emoji':'👍'},expected=(401,))
        request(reaction_path,'DELETE',expected=(401,))
        request(reaction_path,'PUT',{'emoji':'👍'},token=stranger,expected=(403,404))
        request(reaction_path,'DELETE',token=stranger,expected=(403,404))
        request(reaction_path,'PUT',{'emoji':'unsupported'},token=owner,expected=(400,422))
        def reactions(msg):
            return {int(r['user_id']):r['emoji'] for r in msg['reactions']}
        def assert_no_reaction_signal(ws):
            deadline=time.monotonic()+0.5
            while time.monotonic()<deadline:
                try: event=ws.event(max(0.01,deadline-time.monotonic()))
                except TimeoutError: break
                assert event.get('conversation_id') != cid, 'Unexpected reaction notification'
        result=request(reaction_path,'PUT',{'emoji':'👍'},token=peer)
        assert reactions(result)=={peer_id:'👍'}
        for ws in (a,b): expected_event(ws,'message.updated',cid,mid)
        assert_no_reaction_signal(c)
        assert reactions(request(reaction_path,'PUT',{'emoji':'👍'},token=peer))=={peer_id:'👍'}
        for ws in (a,b): assert_no_reaction_signal(ws)
        assert reactions(request(reaction_path,'PUT',{'emoji':'❤️'},token=owner))=={peer_id:'👍',owner_id:'❤️'}
        for ws in (a,b): expected_event(ws,'message.updated',cid,mid)
        assert reactions(request(reaction_path,'PUT',{'emoji':'🔥'},token=peer))=={peer_id:'🔥',owner_id:'❤️'}
        for ws in (a,b): expected_event(ws,'message.updated',cid,mid)
        assert reactions(request(reaction_path,'DELETE',token=peer))=={owner_id:'❤️'}
        for ws in (a,b): expected_event(ws,'message.updated',cid,mid)
        assert reactions(request(reaction_path,'DELETE',token=peer))=={owner_id:'❤️'}
        for ws in (a,b): assert_no_reaction_signal(ws)
        listed=request(f'/api/v1/conversations/{cid}/messages',token=peer)['messages']
        assert reactions(next(row for row in listed if int(row['id'])==mid))=={owner_id:'❤️'}
        # Direct SQL cannot add arbitrary emoji or outsider rows, even with a valid message ID.
        for uid,emoji in [(stranger_id,'👍'),(peer_id,'invalid')]:
            sql(f"""DO $$ BEGIN
                BEGIN
                    INSERT INTO instamaps_v3.message_reactions(conversation_id,message_id,user_id,emoji)
                        VALUES({cid},{mid},{uid},'{emoji}');
                    RAISE EXCEPTION 'expected reaction constraint';
                EXCEPTION WHEN check_violation THEN NULL; END;
            END $$""")
        assert sql(f'SELECT count(*) FROM instamaps_v3.message_reactions WHERE message_id={mid}')=='1'
        assert_no_reaction_signal(c)
        request(f'/api/v1/conversations/{cid}/read','POST',{'message_id':mid},token=peer,expected=(200,204))
        expected_event(a,'conversation.read',cid,mid)
        expected_event(b,'conversation.read',cid,mid)
        request(f'/api/v1/conversations/{cid}/messages/{mid}','DELETE',token=owner,expected=(200,204))
        expected_event(a,'message.deleted',cid,mid)
        expected_event(b,'message.deleted',cid,mid)
        assert sql(f'SELECT count(*) FROM instamaps_v3.message_reactions WHERE message_id={mid}')=='0'
        request(reaction_path,'PUT',{'emoji':'👍'},token=peer,expected=(409,))
        request(reaction_path,'DELETE',token=peer,expected=(409,))
        deleted=next(row for row in request(f'/api/v1/conversations/{cid}/messages',token=owner)['messages'] if int(row['id'])==mid)
        assert deleted['reactions']==[] and deleted['deleted_at'] is not None
        sql(f"""DO $$ BEGIN
            BEGIN
                INSERT INTO instamaps_v3.message_reactions(conversation_id,message_id,user_id,emoji)
                    VALUES({cid},{mid},{peer_id},'👍');
                RAISE EXCEPTION 'expected deleted message constraint';
            EXCEPTION WHEN check_violation THEN NULL; END;
        END $$""")
        assert_no_reaction_signal(c)

        print('PASS: WebSocket Origin/auth, private participant signals, IDs-only delivery, read/delete notifications')
    finally:
        a.close(); b.close(); c.close()
