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
        mock=patch.multiple(b,DATA=folder,DB_PATH=folder/'store.sqlite3',CONFIG_PATH=folder/'settings.json',ATTACH_DIR=folder/'attachments')
        mock.start();self.addCleanup(mock.stop)
        b.ATTACH_DIR.mkdir()
        b.init_db()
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
        full=self.client.get('/api/backup-full')
        self.assertEqual(full.status_code,200)
        z=zipfile.ZipFile(io.BytesIO(full.content))
        self.assertIn('data/studio.sqlite3',z.namelist())
        self.assertIn('data/attachments/'+a['id']+'.bin',z.namelist())
        self.assertEqual(z.read('data/attachments/'+a['id']+'.bin'),b'hello private file')
        self.assertNotIn(b'sk-atomic-',full.content)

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

if __name__=='__main__':unittest.main()
