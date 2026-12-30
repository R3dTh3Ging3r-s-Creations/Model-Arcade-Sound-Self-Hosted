import hashlib, json, secrets, socket, subprocess, sys, tempfile, time, urllib.request, wave, io
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)
    token=secrets.token_urlsafe(32)
    credentials=path/'fixture.tokens.json'
    credentials.write_text(json.dumps({token:{"owner":"internal","scopes":["read","submit","cancel"]}}))
    credentials.chmod(0o600)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    def call(route, recipe=None):
        headers={"Authorization":"Bearer "+token}
        if recipe:
            headers.update({"Content-Type":"application/json","Idempotency-Key":"restart-smoke"})
        with urllib.request.urlopen(urllib.request.Request(base+route, data=json.dumps(recipe).encode() if recipe else None,headers=headers),timeout=3) as res:
            return res.read()
    def check(first):
        p=subprocess.Popen([sys.executable,'-m','studio.http','--port',str(port),'--db',str(path/'test.sqlite'),'--tokens',str(credentials)])
        try:
            for _ in range(40):
                try:
                    assert json.loads(call('/health'))['mode']=='local'
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Fixture did not start')
            if first:
                assert b'Generate audio' in call('/')
                j=json.loads(call('/api/jobs',{"kind":"sfx","prompt":"Rain sample","model":"fixture"}))
            else:
                j=json.loads(call('/api/jobs'))['jobs'][0]
            for _ in range(40):
                if json.loads(call('/api/jobs/'+j['id']))['status']=='ready':
                    break
                time.sleep(.1)
            original = call('/api/jobs/'+j['id']+'/audio')
            with wave.open(io.BytesIO(original)) as wav:
                assert wav.getnframes()>0
            if first:
                take = json.loads(call('/api/library', {"job_id":j['id'], "title":"Rain", "tags":["Weather"]}))
                job_route = '/api/jobs/'+j['id']
                call(job_route+'/saved-edit', {"revision":0,"edit":{"start_frame":0,"end_frame":128}})
                call(job_route+'/keep-edit', {"revision":1})
                group = json.loads(call('/api/collections', {"name":"Weather"}))
                call('/api/collections/'+group['id']+'/members', {"take_id":take['id'],"included":True})
                take = json.loads(call('/api/library'))['takes'][0]
            else:
                group = json.loads(call('/api/collections'))['collections'][0]
                assert group['name']=='Weather'
                found = json.loads(call('/api/library?q=weather&collection='+group['id']))['takes']
                assert len(found)==1 and found[0]['title']=='Rain'
                take = found[0]
            assert call('/api/library/'+take['id']+'/audio') == original
            version=take['versions'][0]['id']
            edited=call('/api/library/'+take['id']+'/versions/'+version+'/audio')
            with wave.open(io.BytesIO(edited)) as wav:
                assert wav.getnframes()==128
            return j['id'], group['id'], take['id'], version, hashlib.sha256(edited).hexdigest()
        finally:
            p.terminate()
            p.wait(timeout=5)
    assert check(True)==check(False)
print('Two process starts: same job, collection membership, saved take, and byte-identical kept edit after restart')
