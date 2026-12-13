"""Extension tests: uploads, isolation, local tool use, streaming rounds and web opt-in."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from app import main as b
from app import extensions as e


class FeatureTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        mock=patch.multiple(b,keyring=None,DATA=folder,DB_PATH=folder/'store.sqlite3',CONFIG_PATH=folder/'settings.json',ATTACH_DIR=folder/'attachments')
        mock.start();self.addCleanup(mock.stop)
        self.client=TestClient(b.app,base_url='http://127.0.0.1:8765');self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.chat=self.client.post('/api/chats',json={'model':'qwen4-splash'}).json()['id']

    def upload(self,filename='code.py',data=b'print(123)'):
        return self.client.post(f'/api/chats/{self.chat}/attachments',files={'file':(filename,data)})

    def test_text_upload_and_persistence_and_download(self):
        r=self.upload('proof.py',b'print(42)')
        self.assertEqual(r.status_code,200,r.text)
        a=r.json()
        self.assertEqual(a['chars_extracted'],9)
        dest=self.client.get(f'/api/chats/{self.chat}/attachments/{a["id"]}/download')
        self.assertEqual(dest.content,b'print(42)')
        self.assertEqual(dest.headers['x-content-type-options'],'nosniff')
        self.assertEqual(self.client.delete(f'/api/chats/{self.chat}/attachments/{a["id"]}').status_code,200)
        self.assertEqual(self.client.get(f'/api/chats/{self.chat}/attachments/{a["id"]}/download').status_code,404)

    def test_complete_backup_contains_attachments_without_credentials(self):
        import io, zipfile
        a=self.upload('notes.txt',b'hello private file').json()
        b.CONFIG_PATH.write_text('{"api_key":"sk-atomic-test","temperature":0.6}')
        full=self.client.get('/api/backup-full')
        self.assertEqual(full.status_code,200)
        z=zipfile.ZipFile(io.BytesIO(full.content))
        self.assertIn('data/studio.sqlite3',z.namelist())
        self.assertIn('data/attachments/'+a['id']+'.bin',z.namelist())
        self.assertEqual(z.read('data/attachments/'+a['id']+'.bin'),b'hello private file')
        config=json.loads(z.read('data/config.json'))
        self.assertNotIn('api_key',config)
        self.assertEqual(config['temperature'],0.6)

    def test_bad_files_and_isolation(self):
        self.assertEqual(self.upload('malware.exe',b'evil').status_code,422)
        self.assertEqual(self.upload('image.png',b'not png').status_code,422)
        self.assertEqual(self.upload('too-big.txt',b'x'*(8*1024*1024+1)).status_code,413)
        a=self.upload().json()
        other=self.client.post('/api/chats',json={}).json()['id']
        self.assertEqual(self.client.get(f'/api/chats/{other}/attachments/{a["id"]}/download').status_code,404)
        self.assertEqual(self.client.delete(f'/api/chats/{other}/attachments/{a["id"]}').status_code,404)
        self.assertNotIn(a['id'],self.client.get(f'/api/chats/{other}/export?format=json').text)

    def test_tools_calculator_sandbox(self):
        self.assertEqual(e.calculate('(17*3)/4'),'12.75')
        for expr in ['__import__("os").system("date")','2**5000','2**50','2/0','[1,2]','some_var','abs(-1)']:
            with self.assertRaises((ValueError,ZeroDivisionError,OverflowError,SyntaxError)):
                e.calculate(expr)
        self.assertIn('calculator',[x['function']['name'] for x in e.tool_catalog(web=False,files=False)])
        self.assertNotIn('web_search',[x['function']['name'] for x in e.tool_catalog(web=False,files=False)])
        for url in ['http://127.0.0.1/','https://127.0.0.1/','https://localhost/a','file:///etc/passwd','https://10.0.0.1/a']:
            with self.assertRaises(ValueError):e._check_public_https(url)

    def test_web_prefetch_uses_direct_urls_and_followup_context(self):
        target = 'https://github.com/LukasMFR/atomic-splash-studio'
        self.assertEqual(e.prefetch_for_prompt('Vas voir ce dépôt : '+target),
                         ('read_webpage', {'url': target}))
        self.assertEqual(e.prefetch_for_prompt('Cherche bien partout !!!',
                    [{'role':'user','content':'Ouvre '+target}]),
                    ('read_webpage', {'url': target}))
        name, args = e.prefetch_for_prompt('Cherche sur le web les spécifications de Python 3.12')
        self.assertEqual(name, 'web_search')
        self.assertIn('Python 3.12',args['query'])
        self.assertNotIn('Cherche sur le web',args['query'])

    def test_github_repo_api_response_without_search_index(self):
        target = 'https://github.com/LukasMFR/atomic-splash-studio'
        calls = []
        def handler(req):
            calls.append(str(req.url))
            if req.url.path.endswith('/contents'):
                return httpx.Response(200,json=[{'name':'app','type':'dir'},
                                                {'name':'README.md','type':'file'}])
            if req.url.path.endswith('/readme'):
                return httpx.Response(200,text='# Atomic Splash Studio',
                                      headers={'content-type':'text/plain; charset=utf-8'})
            return httpx.Response(200,json={'full_name':'LukasMFR/atomic-splash-studio',
                                            'html_url':target,'description':'Local AI workbench',
                                            'visibility':'public','default_branch':'main',
                                            'language':'Python','updated_at':'2026-12-13T00:00:00Z'})
        real=httpx.Client
        mock_transport=httpx.MockTransport(handler)
        def make(*args,**kwargs):
            kwargs['transport']=mock_transport
            return real(*args,**kwargs)
        with patch.object(e, '_check_public_https',side_effect=lambda url:url), \
             patch.object(e.httpx,'Client',side_effect=make):
            data=e.read_webpage(target)
        self.assertEqual(data['name'],'LukasMFR/atomic-splash-studio')
        self.assertEqual(data['readme'],'# Atomic Splash Studio')
        self.assertEqual(data['files'][0]['name'],'app')
        self.assertEqual(len(calls),3)

    def test_github_fallback_to_french_readme(self):
        """The actual user's repository has LISEZ_MOI.md rather than README.md."""
        import base64
        target = 'https://github.com/LukasMFR/atomic-splash-studio'
        calls = []
        text = '# Atomic Splash Studio\n\nApplication web locale pour Qwen4.'
        def handler(req):
            calls.append(str(req.url))
            if req.url.path.endswith('/contents'):
                return httpx.Response(200, json=[
                    {'name': 'app', 'type': 'dir'},
                    {'name': 'LISEZ_MOI.md', 'type': 'file',
                     'html_url': target + '/blob/main/LISEZ_MOI.md'}])
            if req.url.path.endswith('/readme'):
                return httpx.Response(404, json={'message': 'Not Found'})
            if req.url.path.endswith('/contents/LISEZ_MOI.md'):
                return httpx.Response(200, json={
                    'name': 'LISEZ_MOI.md', 'type': 'file', 'encoding': 'base64',
                    'content': base64.b64encode(text.encode()).decode('ascii')})
            return httpx.Response(200, json={
                'full_name': 'LukasMFR/atomic-splash-studio',
                'html_url': target, 'description': 'Local AI workbench',
                'default_branch': 'main', 'language': 'Python'})
        real = httpx.Client
        mock_transport = httpx.MockTransport(handler)
        def make(*a, **kw):
            kw['transport'] = mock_transport
            return real(*a, **kw)
        with patch.object(e, '_check_public_https', side_effect=lambda url: url), \
             patch.object(e.httpx, 'Client', side_effect=make):
            result = e.read_webpage(target)
        self.assertEqual(result['readme'], text)
        self.assertEqual(result['readme_file'], 'LISEZ_MOI.md')
        self.assertEqual(result['readme_url'], target + '/blob/main/LISEZ_MOI.md')
        self.assertEqual(len(calls), 4)

    def test_github_readme_json_base64(self):
        import base64
        target = 'https://github.com/LukasMFR/atomic-splash-studio'
        text = '# README\nAn actual description.'
        def handler(req):
            if req.url.path.endswith('/contents'):
                return httpx.Response(200, json=[{'name': 'README.md', 'type':'file'}])
            if req.url.path.endswith('/readme'):
                return httpx.Response(200, json={'name':'README.md','type':'file',
                    'encoding':'base64', 'content': base64.b64encode(text.encode()).decode('ascii'),
                    'html_url': target + '/blob/main/README.md'})
            return httpx.Response(200, json={
                'full_name':'LukasMFR/atomic-splash-studio', 'html_url':target,
                'description':'Local AI workbench', 'default_branch':'main'})
        real=httpx.Client
        transport=httpx.MockTransport(handler)
        def make(*args, **kwargs):
            kwargs['transport'] = transport
            return real(*args, **kwargs)
        with patch.object(e, '_check_public_https', side_effect=lambda url:url), \
             patch.object(e.httpx, 'Client', side_effect=make):
            result=e.read_webpage(target)
        self.assertEqual(result['readme'], text)
        self.assertEqual(result['readme_file'], 'README.md')
        self.assertTrue(result['readme_url'].endswith('/README.md'))

    def generate_with(self, handler, **options):
        real = httpx.AsyncClient
        def client(**kwargs):
            return real(transport=httpx.MockTransport(handler), **kwargs)
        with patch.object(b, 'get_key', return_value='mock-key'), patch.object(b.httpx, 'AsyncClient', client):
            return self.client.post(f'/api/chats/{self.chat}/generate', json={'content':'Question', **options})

    def test_pending_files_are_visible_but_not_available_to_tools(self):
        item = self.upload().json()
        url = f'/api/chats/{self.chat}'
        self.assertEqual(self.client.get(url).json()['pending_attachments'][0]['id'], item['id'])
        requests = []
        def handler(req):
            requests.append(json.loads(req.content))
            return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n')
        with patch.object(b, 'now', return_value='2026-01-01T00:00:00Z'):
            self.generate_with(handler)
            self.generate_with(handler)
        self.assertNotIn('read_attachment', str(requests[0]['tools']))
        self.assertEqual([m['role'] for m in requests[1]['messages']], ['user','assistant','user'])
        page = self.client.get(url+'?limit=1').json()
        ids = []
        while True:
            ids.append(page['messages'][0]['id'])
            if not page['has_more']:
                break
            page = self.client.get(url+'?limit=1&before='+ids[-1]).json()
        exported = self.client.get(url+'/export?format=json').json()['messages']
        self.assertEqual(len(ids), 4)
        self.assertEqual(ids[::-1], [m['id'] for m in exported])

    def test_final_frame_and_ndjson(self):
        for prefix, separator in [(b'data: ', b'\n\n'), (b'', b'\n')]:
            data = separator.join(prefix + json.dumps({'choices':[{'delta':{'content':part}}]}).encode()
                                  for part in ('Bon', 'jour'))
            response = self.generate_with(lambda req: httpx.Response(200, content=data))
            self.assertIn('Bonjour', json.loads(response.text.splitlines()[-1])['data']['html'])

    def test_stream_error_is_redacted_and_not_retried(self):
        calls = []
        def handler(req):
            calls.append(req.url.path)
            return httpx.Response(200, content=b'data: {"error":{"message":"refused mock-key"}}\n\n')
        response = self.generate_with(handler)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('mock-key', response.text)
        self.assertEqual(json.loads(response.text.splitlines()[-1])['data']['status'], 'error')
        self.assertNotIn(self.chat, b.active)

    def test_stop_while_waiting_for_tokens(self):
        import asyncio
        async def run():
            stop = asyncio.Event()
            class Idle:
                async def aiter_lines(self):
                    stop.set()
                    await asyncio.sleep(10)
                    yield 'late'
            return [frame async for frame in b.model_frames(Idle(), stop)]
        self.assertEqual(asyncio.run(asyncio.wait_for(run(), 1)), [])

    def test_missing_image_does_not_consume_draft(self):
        item = self.upload('a.gif', b'GIF89a').json()
        (b.ATTACH_DIR / (item['id']+'.bin')).unlink()
        response = self.generate_with(None, attachment_ids=[item['id']], send_images=True)
        self.assertEqual(response.status_code, 409)
        data = self.client.get(f'/api/chats/{self.chat}').json()
        self.assertEqual(data['messages'], [])
        self.assertEqual(len(data['pending_attachments']), 1)

    def test_pdf_extract(self):
        import pypdf
        writer=pypdf.PdfWriter();writer.add_blank_page(width=250,height=200)
        import io
        f=io.BytesIO();writer.write(f)
        r=self.upload('one.pdf',f.getvalue())
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['mime'],'application/pdf')

    def test_stream_tool_calls_and_attached_content(self):
        attachment=self.upload('input.txt',b'hello from attached file').json()
        first=[
            {'choices':[{'delta':{'tool_calls':[{'index':0,'id':'call_calc_1','type':'function','function':{'name':'calculator','arguments':'{"expression":'}}]}}]},
            {'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'arguments':'"2 + 2"}'}}]}}]},
            {'choices':[{'delta':{},'finish_reason':'tool_calls'}]},
        ]
        second=[{'choices':[{'delta':{'reasoning_content':'Let us calculate. '}}]},
                {'choices':[{'delta':{'content':'The answer is **4**.'}}]},
                {'choices':[{'delta':{},'finish_reason':'stop'}], 'usage':{'prompt_tokens':14,'completion_tokens':11}}]
        state={'calls':0,'keys':[]}
        def handler(req):
            self.assertEqual(req.headers.get('authorization'),'Bearer mock-key')
            state['calls']+=1
            body=json.loads(req.content)
            self.assertIn('tools',body)
            self.assertIn('hello from attached file',str(body['messages']))
            if state['calls']==2:
                self.assertEqual(body['messages'][-1]['role'],'tool')
                self.assertIn('4',body['messages'][-1]['content'])
                self.assertEqual(body['messages'][-2]['role'],'assistant')
            events=first if state['calls']==1 else second
            return httpx.Response(200,content=b''.join(b'data: '+json.dumps(x).encode()+b'\n\n' for x in events)+b'data: [DONE]\n\n')
        real=httpx.AsyncClient
        transport=httpx.MockTransport(handler)
        def make(*a,**kw):kw['transport']=transport;return real(*a,**kw)
        with patch.object(b,'get_key',return_value='mock-key'),patch.object(b.httpx,'AsyncClient',side_effect=make):
            r=self.client.post(f'/api/chats/{self.chat}/generate',json={
                'content':'Read and calculate','attachment_ids':[attachment['id']],
                'tools_enabled':True,'web_enabled':False})
        self.assertEqual(r.status_code,200,r.text)
        events=[json.loads(line) for line in r.text.splitlines() if line.strip()]
        self.assertEqual(state['calls'],2)
        self.assertIn('tool_start',[x['type'] for x in events]);self.assertIn('tool_result',[x['type'] for x in events])
        self.assertEqual(events[-1]['data']['status'],'done',events)
        self.assertIn('4',events[-1]['data']['html'])
        chat=self.client.get(f'/api/chats/{self.chat}').json()
        self.assertEqual(len(chat['messages']),2)
        self.assertEqual(chat['messages'][0]['attachments'][0]['name'],'input.txt')
        self.assertEqual(chat['messages'][1]['tool_events'][0]['name'],'calculator')
        self.assertEqual(chat['messages'][1]['tool_events'][0]['result']['data']['result'],'4')
        self.assertEqual(self.client.delete(f'/api/chats/{self.chat}/attachments/{attachment["id"]}').status_code,409)

    def test_file_tool_reads_only_sent_files_and_prefetch_ignores_file_urls(self):
        sent = self.upload('a.txt', b'https://example.com/from-file').json()
        pending = self.upload('b.txt', b'private draft').json()
        def answer(req):
            return httpx.Response(200, json={'choices':[{'message':{'content':'OK'}}]})
        self.generate_with(answer, attachment_ids=[sent['id']])
        def handler(req):
            if json.loads(req.content)['messages'][-1]['role']=='tool':
                return answer(req)
            calls = [{'index':i, 'function':{'name':'read_attachment',
                     'arguments':json.dumps({'attachment_id':item['id']})}}
                     for i,item in enumerate((sent,pending))]
            return httpx.Response(200, json={'choices':[{'delta':{'tool_calls':calls}}]})
        with patch.object(e,'web_search',return_value={'results':[]}) as search, patch.object(e,'read_webpage') as read:
            response = self.generate_with(handler, content='Cherche encore', web_enabled=True)
        search.assert_called_once()
        read.assert_not_called()
        self.assertNotIn('private draft', response.text)
        events = json.loads(response.text.splitlines()[-1])['data']['tool_events']
        self.assertEqual(events[1]['result']['data']['text'], 'https://example.com/from-file')
        self.assertFalse(events[2]['result']['ok'])

    def test_direct_url_prefetch_reaches_model_and_followup(self):
        target = 'https://github.com/LukasMFR/atomic-splash-studio'
        seen = []
        def handler(req):
            body = json.loads(req.content)
            seen.append(body)
            self.assertTrue(any('github_repository' in str(m) for m in body['messages']))
            stream = b'data: ' + json.dumps({'choices':[{'delta':{'content':'Repo summary.'},
                                                         'finish_reason':'stop'}]}).encode() + b'\n\ndata: [DONE]\n\n'
            return httpx.Response(200,content=stream)
        real = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        def make(*a, **kw):
            kw['transport'] = transport
            return real(*a, **kw)
        def reader(url):
            self.assertEqual(url,target)
            return {'type':'github_repository','name':'LukasMFR/atomic-splash-studio',
                    'url':target,'description':'Local AI workbench'}
        with patch.object(e,'read_webpage',side_effect=reader) as fetch, \
             patch.object(b,'get_key',return_value=''), \
             patch.object(b.httpx,'AsyncClient',side_effect=make):
            response = self.client.post(f'/api/chats/{self.chat}/generate',
                json={'content':'Vas sur le web et dis moi y a quoi ici ? '+target,
                      'web_enabled':True,'tools_enabled':False})
            response2 = self.client.post(f'/api/chats/{self.chat}/generate',
                json={'content':'Cherche bien partout !!!',
                      'web_enabled':True,'tools_enabled':False})
        self.assertEqual(fetch.call_count,2)
        for response in (response,response2):
            events=[json.loads(line) for line in response.text.splitlines() if line.strip()]
            self.assertEqual(events[1]['data']['name'],'read_webpage')
            self.assertEqual(events[-1]['data']['status'],'done')
        self.assertEqual(len(seen),2)

    def test_search_opt_in_prefetch(self):
        def search(q,max_results=5):return {'query':q,'results':[{'title':'Source','url':'https://example.com','snippet':'Useful article'}],'count':1}
        def handler(req):
            obj=json.loads(req.content)
            self.assertTrue(any('https://example.com' in str(m) for m in obj['messages']))
            stream=b'data: '+json.dumps({'choices':[{'delta':{'content':'Answer with link.'},'finish_reason':'stop'}]}).encode()+b'\n\ndata: [DONE]\n\n'
            return httpx.Response(200,content=stream)
        real=httpx.AsyncClient;transport=httpx.MockTransport(handler)
        def make(*a,**kw):kw['transport']=transport;return real(*a,**kw)
        with patch.object(e,'web_search',side_effect=search),patch.object(b,'get_key',return_value=''),patch.object(b.httpx,'AsyncClient',side_effect=make):
            r=self.client.post(f'/api/chats/{self.chat}/generate',json={'content':'Latest news','web_enabled':True,'tools_enabled':False})
        events=[json.loads(line) for line in r.text.splitlines() if line.strip()]
        self.assertEqual(events[-1]['data']['status'],'done')
        self.assertEqual(events[1]['type'],'tool_start')
        self.assertEqual(events[2]['type'],'tool_result')
        self.assertIn('https://example.com',str(events[2]))


    def test_french_research_subject_and_malformed_urls(self):
        _, args = e.prefetch_for_prompt('Consignes\nSujet de recherche : météo spatiale\nDétails')
        self.assertEqual(args['query'], 'météo spatiale')
        self.assertEqual(e.first_web_url('https://[ puis https://example.com'), 'https://example.com')
        with self.assertRaises(ValueError):
            e._check_public_https('https://example.com\\@localhost')

    def test_long_research_prefetch_uses_subject(self):
        prompt = """You are a senior analyst. Perform a large investigation.

**Research topic: The state of local AI inference on Apple Silicon as of December 2026.**

### Tasks
Compare MLX and llama.cpp."""
        name, args = e.prefetch_for_prompt(prompt)
        self.assertEqual(name, 'web_search')
        self.assertIn('local AI inference', args['query'])
        self.assertNotIn('senior analyst', args['query'])
        self.assertLessEqual(len(args['query']), 240)

    def test_search_backend_fallback_and_empty_warning(self):
        import sys
        from types import SimpleNamespace
        seen=[]
        class FakeDDGS:
            def text(self, query, max_results=5, backend='auto'):
                seen.append(backend)
                if backend == 'bing':
                    return [{'title':'Official MLX','href':'https://github.com/ml-explore/mlx',
                             'body':'A framework for Apple silicon'},
                            {'href':'https://github.com/ml-explore/mlx#readme'}]
                return [{'href': 42}, {'url':'https://['}, {'href':'javascript:void(0)'}]
        with patch.dict(sys.modules, {'ddgs': SimpleNamespace(DDGS=FakeDDGS)}):
            result=e.web_search('Apple MLX inference',5)
        self.assertEqual(seen,['auto','bing'])
        self.assertEqual(result['count'],1)
        self.assertIsNone(result['warning'])
        class NoResults:
            def text(self, query, max_results=5, backend='auto'): return []
        with patch.dict(sys.modules, {'ddgs': SimpleNamespace(DDGS=NoResults)}):
            empty=e.web_search('Apple MLX inference',5)
        self.assertEqual(empty['count'],0)
        self.assertIn('ne prouve pas',empty['warning'])

    def test_twelve_tool_rounds_still_get_final_report(self):
        state={'calls':0,'tools_on_last':None}
        def handler(req):
            state['calls']+=1
            body=json.loads(req.content)
            if state['calls']<=12:
                self.assertIn('tools',body)
                self.assertEqual(body['tool_choice'],'auto')
                events=[{'choices':[{'delta':{'tool_calls':[{'index':0,
                          'id':f'call_calc_{state["calls"]}',
                          'type':'function','function':{'name':'calculator',
                          'arguments':'{"expression":"7*6"}'}}]}}]},
                        {'choices':[{'delta':{},'finish_reason':'tool_calls'}]}]
            else:
                state['tools_on_last']='tools' in body
                self.assertIn('Research phase complete',str(body['messages']))
                events=[{'choices':[{'delta':{'content':'Final report: 42, with limited evidence.'},
                           'finish_reason':'stop'}]}]
            return httpx.Response(200,content=b''.join(b'data: '+json.dumps(x).encode()+b'\n\n' for x in events)+b'data: [DONE]\n\n')
        real=httpx.AsyncClient
        transport=httpx.MockTransport(handler)
        def make(*a,**kw):kw['transport']=transport;return real(*a,**kw)
        with patch.object(b,'get_key',return_value=''), patch.object(b.httpx,'AsyncClient',side_effect=make):
            r=self.client.post(f'/api/chats/{self.chat}/generate',json={
                'content':'Research thoroughly then report','tools_enabled':True,'web_enabled':False})
        events=[json.loads(line) for line in r.text.splitlines() if line.strip()]
        self.assertEqual(r.status_code,200)
        self.assertEqual(state['calls'],13)
        self.assertFalse(state['tools_on_last'])
        self.assertEqual(len([v for v in events if v['type']=='tool_result']),12)
        self.assertEqual(events[-1]['data']['status'],'done',events[-1])
        self.assertIn('Final report',events[-1]['data']['html'])


    def test_final_xml_tool_markup_triggers_clean_retry(self):
        """Reproduces the user's 13-tool research run followed by raw XML."""
        state={'calls':0,'final_bodies':[]}
        xml='<tool_call>\n<function=read_webpage>\n<parameter=url>\nhttps://lmstudio.ai/blog\n</parameter>\n</function>\n</tool_call>'
        def handler(req):
            state['calls']+=1
            body=json.loads(req.content)
            if state['calls']<=12:
                self.assertIn('tools',body)
                events=[{'choices':[{'delta':{'tool_calls':[{'index':0,
                          'id':f'call_calc_{state["calls"]}',
                          'type':'function','function':{'name':'calculator',
                          'arguments':'{"expression":"7*6"}'}}]}}]},
                        {'choices':[{'delta':{},'finish_reason':'tool_calls'}]}]
            else:
                state['final_bodies'].append(body)
                self.assertNotIn('tools',body)
                self.assertFalse(any(m.get('role')=='tool' for m in body['messages']))
                self.assertIn('VERIFIED TOOL RESULTS',str(body['messages']))
                if state['calls']==13:
                    events=[{'choices':[{'delta':{'content':xml[:10]}}]},
                            {'choices':[{'delta':{'content':xml[10:]},'finish_reason':'stop'}]}]
                else:
                    events=[{'choices':[{'delta':{'content':'# Verified report\n'}}]},
                            {'choices':[{'delta':{'content':'Result: 42, backed by the calculator.'},'finish_reason':'stop'}]}]
            return httpx.Response(200,content=b''.join(b'data: '+json.dumps(x).encode()+b'\n\n' for x in events)+b'data: [DONE]\n\n')
        real=httpx.AsyncClient
        transport=httpx.MockTransport(handler)
        def make(*a,**kw):kw['transport']=transport;return real(*a,**kw)
        with patch.object(b,'get_key',return_value=''), patch.object(b.httpx,'AsyncClient',side_effect=make):
            r=self.client.post(f'/api/chats/{self.chat}/generate',json={
                'content':'Research thoroughly then report','tools_enabled':True,'web_enabled':False})
        events=[json.loads(line) for line in r.text.splitlines() if line.strip()]
        self.assertEqual(state['calls'],14)
        self.assertEqual(events[-1]['data']['status'],'done',events[-1])
        self.assertIn('Verified report',events[-1]['data']['html'])
        self.assertNotIn('<tool_call>',events[-1]['data']['html'])
        self.assertNotIn('<tool_call>',str([x['data'] for x in events if x['type']=='delta']))
        self.assertIn('previous attempt produced XML',str(state['final_bodies'][-1]['messages']))

    def test_final_repeated_tool_markup_reports_explicit_error(self):
        xml='<tool_call>\n<function=calculator><parameter=expression>7*6</parameter></function>\n</tool_call>'
        calls=[]
        def handler(req):
            calls.append(json.loads(req.content))
            if len(calls)==1:
                self.assertIn('tools',calls[-1])
            else:
                self.assertNotIn('tools',calls[-1])
            events=[{'choices':[{'delta':{'content':xml},'finish_reason':'stop'}]}]
            return httpx.Response(200,content=b'data: '+json.dumps(events[0]).encode()+b'\n\ndata: [DONE]\n\n')
        real=httpx.AsyncClient
        transport=httpx.MockTransport(handler)
        def make(*a,**kw):kw['transport']=transport;return real(*a,**kw)
        with patch.object(b,'get_key',return_value=''), patch.object(b.httpx,'AsyncClient',side_effect=make):
            r=self.client.post(f'/api/chats/{self.chat}/generate',json={
                'content':'Find evidence and report','tools_enabled':True,'web_enabled':False})
        events=[json.loads(line) for line in r.text.splitlines() if line.strip()]
        self.assertEqual(len(calls),3)
        self.assertEqual(events[-1]['data']['status'],'error')
        self.assertEqual(events[-1]['data']['metrics']['tool_calls'],0)
        self.assertIn('contin',events[-1]['data']['error'])
        self.assertEqual(events[-1]['data']['html'],'')
        self.assertIn('error',[x['type'] for x in events])

    def test_evidence_summary_does_not_repeat_large_untrusted_pages(self):
        source={'id':'tool1','name':'read_webpage','arguments':{'url':'https://example.com'},
                'status':'done','result':{'ok':True,'data':{
                    'url':'https://example.com','text':'x'*150000}}}
        summary=b._compact_research_evidence([source,source])
        self.assertLess(len(summary),3500)
        self.assertEqual(summary.count('https://example.com'),2)
        self.assertTrue(b._tool_markup_only('<tool_call><function=read_webpage><parameter=url>x</parameter></function></tool_call>'))
        self.assertFalse(b._tool_markup_only('Please read <tool_call> instead of stopping.'))


if __name__=='__main__':unittest.main()
