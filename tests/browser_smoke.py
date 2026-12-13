"""Exercise the actual UI and FastAPI routes with an isolated model and database."""
import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient
from playwright.async_api import async_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def model(request):
    if request.url.path == '/v1/models':
        return httpx.Response(200, json={'data':[{'id':'studio-test-model-with-a-long-name'}]})
    frame = {
        'choices': [{'delta': {'content': '**Bonjour**'}, 'finish_reason': 'stop'}],
        'usage': {'completion_tokens': 313},
        'timings': {'predicted_per_second': 30.99745},
    }
    return httpx.Response(200, content='data: '+json.dumps(frame)+'\n\ndata: [DONE]\n\n')


async def exercise(browser, client, output):
    errors = []

    async def route_request(route):
        req = route.request
        url = urlsplit(req.url)
        assert url.netloc == '127.0.0.1:8765'
        headers = {k:v for k,v in req.headers.items() if k in ('content-type','origin')}
        result = await asyncio.to_thread(client.request, req.method, req.url,
                                         headers=headers, content=req.post_data_buffer)
        await route.fulfill(status=result.status_code, headers=dict(result.headers), body=result.content)

    async def new_page(width, height):
        page = await browser.new_page(viewport={'width':width,'height':height},
                                      color_scheme='dark' if width > 740 else 'light')
        page.on('pageerror', lambda error: errors.append(str(error)))
        await page.route('**/*', route_request)
        await page.goto('http://127.0.0.1:8765/')
        await page.select_option('#topModel', 'studio-test-model-with-a-long-name')
        return page

    page = await new_page(1440, 900)
    await page.click('#newChat')
    await expect(page.locator('.chat-row')).to_have_count(1)
    await page.fill('#prompt', 'Brouillon privé')
    await page.set_input_files('#fileInput', {'name':'notes.txt','mimeType':'text/plain','buffer':b'notes'})
    await expect(page.locator('.attachment-chip')).to_have_count(1)
    await page.click('#newChat')
    await expect(page.locator('.chat-row')).to_have_count(2)
    await expect(page.locator('#prompt')).to_have_value('')
    await expect(page.locator('.attachment-chip')).to_have_count(0)
    await page.click('.chat-row:not(.selected) .chat-title-btn')
    await expect(page.locator('#prompt')).to_have_value('Brouillon privé')
    await expect(page.locator('.attachment-chip')).to_have_count(1)
    async def reject(route):
        await route.fulfill(status=409, json={'detail':'Test de refus'})
    await page.route('**/generate', reject, times=1)
    await page.click('#sendButton')
    await expect(page.get_by_text('Erreur de génération : Test de refus')).to_be_visible()
    await expect(page.locator('.message')).to_have_count(0)
    await expect(page.locator('#prompt')).to_have_value('Brouillon privé')
    await page.press('#prompt', 'Enter')
    await expect(page.locator('.message-content strong')).to_have_text('Bonjour')
    footer = page.locator('.msg-state')
    await expect(footer).to_have_text(re.compile(r'^Terminé · stop · 31\s+tok/s · 313\s+tokens · \d+(?:,\d+)?\s+s au total$'))
    footer_text = await footer.inner_text()
    chat_url = page.url
    await expect(page.locator('#renameChat')).to_have_text('Brouillon privé')
    await page.get_by_role('tab', name='Réglages').click()
    await expect(page.locator('[name=temperature]')).to_have_value('0.3')
    await page.screenshot(path=output/'desktop.png')
    await page.close()
    for width,height in [(1024,768),(820,1180),(768,1024),(390,844),(320,640)]:
        page = await new_page(width,height)
        if width == 320:
            await page.goto(chat_url)
            await expect(page.locator('.msg-state')).to_have_text(footer_text)
        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await page.screenshot(path=output/f'{width}.png')
        if width <= 740:
            await page.click('#openSidebar')
            await expect(page.locator('#searchChats')).to_be_focused()
            await page.click('#closeSidebar')
            await expect(page.locator('#openSidebar')).to_be_focused()
        await page.click('#openInspector')
        await expect(page.get_by_role('tab', name='Réglages')).to_be_focused()
        await page.keyboard.press('ArrowRight')
        await expect(page.get_by_role('tab', name='Système')).to_be_focused()
        await expect(page.locator('#apiKey')).to_be_in_viewport()
        await page.keyboard.press('Escape')
        await expect(page.locator('#openInspector')).to_be_focused()
        assert await page.locator('#inspector').evaluate('el => el.inert')
        await page.close()
    assert not errors, errors


async def main():
    with tempfile.TemporaryDirectory() as work:
        os.environ['SPLASH_STUDIO_DATA'] = work
        from app import main as backend
        output = Path(tempfile.mkdtemp(prefix='studio-shots-'))
        real = httpx.AsyncClient
        def fake(**kwargs):
            return real(transport=httpx.MockTransport(model), **kwargs)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.getenv('STUDIO_CHROMIUM'))
            with TestClient(backend.app, base_url='http://127.0.0.1:8765') as client, \
                    patch.object(backend,'get_key',return_value='mock'), patch.object(httpx,'AsyncClient',fake):
                await exercise(browser, client, output)
            await browser.close()
        print('Browser smoke tests passed. Screenshots in', output)


if __name__ == '__main__':
    asyncio.run(main())
