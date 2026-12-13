"""Server tests, including a simulated OpenAI-compatible streaming backend."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from app import main as backend


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)
        patcher=patch.multiple(backend, DATA=self.db, ROOT=self.db/'studio', keyring=None,
                               ATTACH_DIR=self.db/'attachments', DB_PATH=self.db/'test.sqlite3', CONFIG_PATH=self.db/'config.json')
        patcher.start();self.addCleanup(patcher.stop)
        self.client=TestClient(backend.app,base_url="http://127.0.0.1:8765")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None,None,None)

    def test_ui_and_health(self):
        self.assertEqual(self.client.get('/').status_code,200)
        self.assertIn('Splash Studio',self.client.get('/').text)
        self.assertEqual(self.client.get('/app.js').status_code,200)
        self.assertEqual(self.client.get('/assets/prism/prism-python.min.js').status_code,200)
        self.assertTrue(self.client.get('/api/health').json()['ok'])

    def test_settings_validate_and_no_secret_egress(self):
        self.assertEqual(self.client.put('/api/settings',json={'settings':{'temperature':.2,'api_url':'http://evil.example:1337/v1'}}).status_code,422)
        self.assertEqual(self.client.put('/api/settings',json={'settings':{'temperature':3}}).status_code,422)
        r=self.client.put('/api/settings',json={'settings':{'temperature':.4,'thinking_budget':3072}})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.get('/api/settings').json()['settings']['thinking_budget'],3072)
        self.assertNotIn('api_key',backend.CONFIG_PATH.read_text())

    def test_restored_endpoint_and_invalid_settings(self):
        backend.CONFIG_PATH.write_text('{"api_url":"https://example.com/v1"}')
        with patch.object(backend.httpx, 'AsyncClient') as client:
            response = self.client.get('/api/models')
            self.assertFalse(response.json()['connected'])
            self.assertIn('no-store', response.headers['cache-control'])
            client.assert_not_called()
        for body in ({'settings':{'theme':[]}}, {'settings':{'temperature':1}, 'api_key':'bad\nkey'}):
            self.assertEqual(self.client.put('/api/settings',json=body).status_code,422)
        self.assertEqual(backend.read_config()['temperature'], .3)

    def test_key_source_follows_actual_precedence(self):
        with patch.dict(backend.os.environ, {'ATOMIC_CHAT_API_KEY':'', 'SPLASH_API_KEY':''}), \
                patch.multiple(backend, _session_key='', _key_persisted=False):
            response = self.client.put('/api/settings', json={'api_key':'fake-session-token'})
            self.assertEqual(response.json()['key_store'], 'session')
            self.assertNotIn('fake-session-token', response.text)
            backend.os.environ['SPLASH_API_KEY'] = 'fake-env-token'
            response = self.client.get('/api/settings')
            self.assertEqual(response.json()['key_store'], 'environment')
            self.assertNotIn('fake-env-token', response.text)

    def test_csrf_origin(self):
        r=self.client.post('/api/chats',headers={'Origin':'https://evil.example'},json={'title':'x'})
        self.assertEqual(r.status_code,403)
        r=self.client.post('/api/chats',headers={'Origin':'http://127.0.0.1:8765'},json={'title':'x'})
        self.assertEqual(r.status_code,200)

    def test_lifecycle_and_search(self):
        a=self.client.post('/api/chats',json={'title':'Qwen4 Python'}).json()
        self.assertEqual(a['title'],'Qwen4 Python')
        self.assertEqual(len(self.client.get('/api/chats?search=Qwen4').json()),1)
        self.assertEqual(self.client.patch(f'/api/chats/{a["id"]}',json={'title':'Cryptographie','pinned':True}).json()['pinned'],1)
        self.assertEqual(len(self.client.get('/api/chats?search=Qwen4').json()),0)
        self.assertEqual(self.client.get('/api/chats').json()[0]['title'],'Cryptographie')
        self.assertEqual(self.client.patch(f'/api/chats/{a["id"]}',json={'archived':True}).status_code,200)
        self.assertEqual(len(self.client.get('/api/chats').json()),0)
        self.assertEqual(len(self.client.get('/api/chats?archived=true').json()),1)
        self.assertEqual(self.client.delete(f'/api/chats/{a["id"]}').status_code,200)
        self.assertEqual(len(self.client.get('/api/chats?archived=true').json()),0)

    def test_markdown_safety(self):
        html=backend.markdown_html("# Bonjour\n\n```python\nprint(12)\n```\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))")
        self.assertIn('language-python',html)
        self.assertIn('<h1>',html)
        self.assertNotIn('<script>',html)
        self.assertNotIn('href="javascript:',html)
        self.assertTrue(self.client.post('/api/render',json={'content':'|a|b|\n|-|-|\n|1|2|'}).json()['html'].find('<table>')>=0)

    def test_presets(self):
        p=self.client.post('/api/presets',json={'name':'Python','settings':{'temperature':.1,'max_tokens':8192}}).json()
        self.assertEqual(p['settings']['temperature'],.1)
        self.assertEqual(len(self.client.get('/api/presets').json()),1)
        self.client.delete('/api/presets/'+p['id'])
        self.assertEqual(self.client.get('/api/presets').json(),[])

    def test_export_backup(self):
        chat=self.client.post('/api/chats',json={'title':'Test export'}).json()
        data=self.client.get(f'/api/chats/{chat["id"]}/export?format=json')
        self.assertEqual(data.status_code,200)
        self.assertEqual(data.json()['chat']['title'],'Test export')
        backup=self.client.get('/api/backup')
        self.assertEqual(backup.status_code,200)
        self.assertTrue(backup.content.startswith(b'SQLite format 3'))

    def test_upstream_stream_persistence(self):
        chunks = [
          {'choices':[{'delta':{'reasoning_content':'Think '}}]},
          {'choices':[{'delta':{'reasoning_content':'carefully'}}]},
          {'choices':[{'delta':{'content':'# Answer\n\n```python\nprint(42)\n```'}}]},
          {'choices':[{'delta':{},'finish_reason':'stop'}], 'usage':{'prompt_tokens':21,'completion_tokens':45,'completion_tokens_details':{'reasoning_tokens':12}}, 'timings':{'predicted_per_second':40.5}},
        ]
        stream=b''.join(b'data: '+json.dumps(c).encode()+b'\n\n' for c in chunks)+b'data: [DONE]\n\n'
        def handler(req):
            if req.url.path.endswith('/chat/completions'):
                self.assertEqual(req.headers.get('authorization'),'Bearer mock-key')
                sent=json.loads(req.content)
                self.assertEqual(sent['thinking_token_budget'],4096)
                self.assertEqual(sent['max_tokens'],16000)
                self.assertEqual(sent['repetition_penalty'],1.05)
                return httpx.Response(200,content=stream,headers={'content-type':'text/event-stream'})
            if req.url.path.endswith('/models'):
                return httpx.Response(200,json={'data':[{'id':'qwen4-splash'}]})
            return httpx.Response(404)
        real=httpx.AsyncClient
        transport=httpx.MockTransport(handler)
        def fake_async_client(*a,**kw):
            kw['transport']=transport
            return real(*a,**kw)
        chat=self.client.post('/api/chats',json={'title':'Nouvelle conversation','model':'qwen4-splash'}).json()
        with patch.object(backend,'get_key',return_value='mock-key'),patch.object(backend.httpx,'AsyncClient',side_effect=fake_async_client):
            self.assertEqual(self.client.get('/api/models').json()['models'][0]['id'],'qwen4-splash')
            result=self.client.post(f'/api/chats/{chat["id"]}/generate',json={
                'content':'Explain padding oracle.', 'model':'qwen4-splash',
                'params':{'effort':'high','thinking_budget':4096,'max_tokens':16000}})
        self.assertEqual(result.status_code,200,result.text[:500])
        events=[json.loads(line) for line in result.text.splitlines() if line.strip()]
        self.assertEqual(events[0]['type'],'start')
        self.assertTrue(any(x['type']=='delta' and x['data']['kind']=='reasoning' for x in events))
        last=events[-1];self.assertEqual(last['type'],'done')
        self.assertEqual(last['data']['status'],'done')
        self.assertEqual(last['data']['metrics']['tokens_per_second'],40.5)
        self.assertIn('language-python',last['data']['html'])
        loaded=self.client.get(f'/api/chats/{chat["id"]}').json()
        self.assertEqual(len(loaded['messages']),2)
        self.assertEqual(loaded['messages'][-1]['reasoning'],'Think carefully')
        self.assertEqual(loaded['messages'][-1]['usage']['completion_tokens'],45)
        self.assertEqual(loaded['chat']['title'],'Explain padding oracle.')

    def test_import_idempotence(self):
        folder = self.db/'resultats_splash'
        run = folder/'example'
        run.mkdir(parents=True)
        (run/'metrics.json').write_text('{"model":"demo"}')
        (run/'answer.md').write_text('Imported message')
        malformed = folder/'broken'
        malformed.mkdir()
        (malformed/'metrics.json').write_text('[]')
        self.assertEqual(self.client.post('/api/import-cli').json()['imported'], 1)
        self.assertEqual(self.client.post('/api/import-cli').json()['imported'], 0)
        self.assertEqual((run/'answer.md').read_text(), 'Imported message')


if __name__=='__main__':unittest.main()
