"""Optional Playwright screenshot smoke test with an isolated fake API.

Usage: python3 tests/browser_smoke.py
Requires `pip install playwright` plus an installed Chromium binary.
The script never calls the user's actual model.
"""
import asyncio
import re
from pathlib import Path
from playwright.async_api import async_playwright
W=Path(__file__).resolve().parents[1]/'web'
h=(W/'index.html').read_text()
h=h.replace('<link rel="stylesheet" href="/app.css" />','<style>'+(W/'app.css').read_text()+'</style>')
h=h.replace('<link rel="stylesheet" href="/assets/prism/prism-tomorrow.min.css" />','')
h=re.sub(r'<script src="/assets/prism/[^\"]+" defer></script>','',h)
h=re.sub(r'<script>document.documentElement.dataset.theme=localStorage.*?</script>','',h)
h=h.replace('<script type="module" src="/app.js"></script>','')
backend='''
Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem:k=>({ 'splash-studio-theme':'dark' }[k]||null),setItem(){},removeItem(){}}});
window.history.pushState=()=>{};window.history.replaceState=()=>{};
window.fetch=async (url, opts={})=>{
 let u=String(url), data={};
 if(u.includes('/api/settings')) data={settings:{api_url:'http://127.0.0.1:1337/v1',default_model:'qwen4-splash',theme:'dark',temperature:0.3,top_p:0.8,top_k:20,min_p:0.05,repeat_penalty:1.05,frequency_penalty:0,presence_penalty:0,effort:'high',thinking_budget:4096,max_tokens:16000},has_key:true,key_store:'keychain',data_dir:'/Users/example/Documents/LLM/atomic_splash_studio/data'};
 else if(u.includes('/api/models'))data={connected:true,models:[{id:'atomic-splash-qwen4-uncensored-text'}]};
 else if(u.includes('/api/presets'))data=[];
 else if(u.includes('/api/chats/'))data={chat:{id:'mock-demo',title:'Nouvelle conversation',model:'qwen4-splash',created_at:new Date().toISOString()},messages:[],has_more:false};
 else if(u.includes('/api/chats'))data=[];
 else data={};
 if(u.includes('/api/chats')&&opts.method==='POST')data={id:'mock-demo',title:'Nouvelle conversation',model:'qwen4-splash',created_at:new Date().toISOString(),updated_at:new Date().toISOString()};
 return new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}})
};
'''

async def page_setup(page):
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    await page.set_content(h,wait_until='load')
    await page.evaluate(backend)
    await page.add_script_tag(content=(W/'app.js').read_text())
    await page.wait_for_timeout(250)
    return errors

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True,executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-dev-shm-usage'])
        page=await browser.new_page(viewport={'width':1512,'height':940},device_scale_factor=1)
        errors=await page_setup(page)
        assert await page.locator('#topModel').input_value()=='qwen4-splash'
        await page.locator('#newChat').click()
        await page.wait_for_timeout(200)
        assert not errors,errors
        await page.locator('#openInspector').click()
        await page.get_by_role('tab',name='Réglages').click()
        assert await page.locator('[name=temperature]').input_value()=='0.3'
        await page.screenshot(path='/mnt/data/atomic_splash_studio_settings.png',full_page=True)
        await page.locator('#openInspector').click()
        await page.screenshot(path='/mnt/data/atomic_splash_studio_desktop.png',full_page=True)
        mobile=await browser.new_page(viewport={'width':390,'height':844},device_scale_factor=1,is_mobile=True,has_touch=True)
        merrors=await page_setup(mobile)
        await mobile.locator('#openSidebar').click()
        await mobile.wait_for_timeout(300)
        assert not merrors,merrors
        assert not await mobile.evaluate('document.documentElement.scrollWidth > innerWidth')
        await mobile.screenshot(path='/mnt/data/atomic_splash_studio_mobile_sidebar.png',full_page=True)
        await mobile.mouse.click(375,400)
        await mobile.screenshot(path='/mnt/data/atomic_splash_studio_mobile.png',full_page=True)
        await browser.close()
        print('Browser smoke tests OK: desktop, inspector, mobile, sidebar, no JS exceptions.')

if __name__=='__main__':asyncio.run(main())
