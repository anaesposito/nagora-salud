"""Synthetic keyboard/Chromium AX test; optionally exercise actual Orca under Xvfb.

No personal data, no remote browser, and no production URL.
"""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

BASE = os.getenv('NAGORA_TEST_URL', 'http://127.0.0.1:8000')
OUT = Path(os.getenv('NAGORA_READER_OUT', 'artifacts/reader-qa'))
OUT.mkdir(parents=True, exist_ok=True)
HEADFUL = os.getenv('NAGORA_READER_HEADFUL') == '1'
OS_KEYS = os.getenv('NAGORA_READER_OS_KEYS') == '1'


def value(node, key):
    return node.get(key, {}).get('value')


def by_name(nodes, role, name):
    matches = [n for n in nodes if not n.get('ignored') and value(n,'role') == role and value(n,'name') == name]
    assert matches, f'Missing accessible {role}: {name!r}'
    return matches[0]


def props(node):
    return {item['name']: item['value'].get('value') for item in node.get('properties',[])}


async def ax_dump(cdp, name):
    result = await cdp.send('Accessibility.getFullAXTree')
    nodes = result['nodes']
    (OUT / (name+'.json')).write_text(json.dumps(nodes,indent=2,ensure_ascii=False),encoding='utf-8')
    return nodes


async def xdo(*args):
    process=await asyncio.create_subprocess_exec('xdotool',*args,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
    output=await asyncio.wait_for(process.communicate(), timeout=8)
    assert process.returncode==0,output[0].decode(errors='replace')

async def press(page,key):
    if OS_KEYS:
        await xdo('key','--clearmodifiers',{'Control+a':'ctrl+a','ArrowRight':'Right','Escape':'Escape','Enter':'Return'}.get(key,key))
    else:
        await page.keyboard.press(key)

async def type_text(page,text):
    if OS_KEYS:
        await xdo('type','--clearmodifiers',text)
    else:
        await page.keyboard.type(text)

async def tab_to(page, locator, limit=55):
    for _ in range(limit):
        if await locator.evaluate('e => e === document.activeElement'):
            return
        await press(page,'Tab')
        if HEADFUL:
            await asyncio.sleep(.35)
    raise AssertionError(f'Could not keyboard-focus {locator}')


async def activate(page, locator):
    await tab_to(page,locator)
    await press(page,'Enter')
    if HEADFUL:
        await asyncio.sleep(.8)


async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=not HEADFUL,args=['--force-renderer-accessibility'])
        page=await browser.new_page(viewport={'width':1280,'height':900})
        cdp=await page.context.new_cdp_session(page)
        await cdp.send('Accessibility.enable')
        await page.goto(BASE)
        if OS_KEYS:
            await page.bring_to_front()
            await xdo('search','--onlyvisible','--name','Nagora Salud','windowactivate','--sync')
            await asyncio.sleep(2)
        demo=page.get_by_role('button',name='Entrar a la demo',exact=True)
        await activate(page,demo)
        await expect(page.locator('.home-overview')).to_be_visible()
        nodes=await ax_dump(cdp,'01-home')
        by_name(nodes,'button','Registrar ingreso')
        assert any(value(n,'role')=='heading' and 'Hola' in (value(n,'name') or '') for n in nodes)
        assert any(value(n,'role')=='StaticText' and value(n,'name')=='Ya cobraste este mes' for n in nodes)
        assert any(value(n,'role')=='StaticText' and value(n,'name')=='Te falta cobrar' for n in nodes)
        primary=page.locator('main [data-action="income"]')
        await activate(page,primary)
        modal=page.get_by_role('dialog',name='Registrar ingreso')
        await expect(modal).to_be_visible()
        nodes=await ax_dump(cdp,'02-dialog')
        by_name(nodes,'dialog','Registrar ingreso')
        source=modal.get_by_role('button',name='Particular',exact=True)
        await activate(page,source)
        await expect(source).to_have_attribute('aria-pressed','true')
        nodes=await ax_dump(cdp,'03-income-fields')
        by_name(nodes,'textbox','Concepto o prestación')
        by_name(nodes,'textbox','Monto en pesos')
        by_name(nodes,'group','Estado')
        assert props(by_name(nodes,'button','Particular')).get('pressed') in (True,'true')
        assert props(by_name(nodes,'radio','Cobrado')).get('checked') in (True,'true')
        assert props(by_name(nodes,'radio','Por cobrar')).get('checked') in (False,'false')

        concept=modal.get_by_role('textbox',name='Concepto o prestación')
        amount=modal.get_by_role('textbox',name='Monto en pesos')
        await tab_to(page,concept)
        if HEADFUL: await asyncio.sleep(1.5)
        await type_text(page,'QA accesibilidad alfa')
        await tab_to(page,amount)
        if HEADFUL: await asyncio.sleep(1.5)
        # Invalid numeric value passes required checks but triggers server message.
        await type_text(page,'0')
        cobrado=modal.get_by_role('radio',name='Cobrado')
        pending=modal.get_by_role('radio',name='Por cobrar')
        await tab_to(page,cobrado)
        if OS_KEYS:
            # GNOME Orca documents Orca+A to toggle browse/focus; Desktop modifier is Insert.
            # Some controls already enter focus mode when reached with Tab. Observe the
            # reader's actual mode message so we do not assume which initial mode applies.
            debug=OUT/'orca-debug.log'
            mode_events=[]
            for attempt in range(2):
                offset=debug.stat().st_size if debug.exists() else 0
                await xdo('key','--clearmodifiers','Insert+a')
                await asyncio.sleep(1.6)
                with debug.open('rb') as stream:
                    stream.seek(offset)
                    recent=stream.read().decode(errors='replace')
                speech=[line for line in recent.splitlines() if 'SPEECH OUTPUT:' in line]
                focus=[line for line in speech if 'focus mode' in line.casefold() or 'browse mode' in line.casefold()]
                mode_events.extend(focus)
                print(f'Orca+A attempt {attempt+1}, mode speech:',focus)
                if focus and 'browse mode' in focus[-1].casefold():
                    continue
                if not await cobrado.evaluate('e => e === document.activeElement'):
                    await tab_to(page,cobrado)
                await press(page,'ArrowRight')
                await asyncio.sleep(1.6)
                if await pending.is_checked():
                    break
            (OUT/'mode-events.txt').write_text('\n'.join(mode_events),encoding='utf-8')
        else:
            await press(page,'ArrowRight')
        await expect(pending).to_be_checked()
        if HEADFUL: await asyncio.sleep(2)
        print('PASS native radio selected Por cobrar')
        nodes=await ax_dump(cdp,'04-radio-changed')
        assert props(by_name(nodes,'radio','Por cobrar')).get('checked') in (True,'true')
        submit=modal.get_by_role('button',name='Guardar ingreso')
        await activate(page,submit)
        error=modal.get_by_role('alert')
        await expect(error).not_to_be_empty()
        await expect(error).to_be_focused()
        if HEADFUL: await asyncio.sleep(2)
        nodes=await ax_dump(cdp,'05-alert')
        alert=by_name(nodes,'alert','')
        assert props(alert).get('live')=='assertive',props(alert)
        message=await error.inner_text()
        assert any(value(n,'role')=='StaticText' and value(n,'name')==message for n in nodes)
        await tab_to(page,amount)
        await press(page,'Control+a')
        await type_text(page,'12340')
        await activate(page,submit)
        heading=page.get_by_role('heading',name='Ingresos y honorarios',exact=True)
        await expect(heading).to_be_focused()
        await expect(page.get_by_role('status')).to_have_text('Guardado. Tus registros están actualizados.')
        if HEADFUL: await asyncio.sleep(1.5)
        nodes=await ax_dump(cdp,'06-saved')
        status=by_name(nodes,'status','')
        assert props(status).get('live')=='polite',props(status)
        assert any(value(n,'role')=='StaticText' and 'Guardado.' in (value(n,'name') or '') for n in nodes)
        if HEADFUL: await asyncio.sleep(2)
        row=page.get_by_role('button').filter(has_text='QA accesibilidad alfa')
        await activate(page,row)
        await expect(page.get_by_role('dialog')).to_be_visible()
        nodes=await ax_dump(cdp,'07-movement-detail')
        by_name(nodes,'button','Registrar cobro')
        await press(page,'Escape')
        await expect(page.get_by_role('dialog')).not_to_be_visible()
        print('PASS accessibility tree: role/name/pressed/checked; keyboard create/error/retry; assertive alert, polite status, focused heading and detail, Escape')
        # Real screen reader script can verify AT-SPI app presence while browser is alive.
        if HEADFUL:
            await asyncio.sleep(2)
            process=await asyncio.create_subprocess_exec('/usr/bin/python3','-c',
                'import pyatspi; d=pyatspi.Registry.getDesktop(0); print([a.name for a in d])',
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
            raw=await process.communicate()
            text=raw[0].decode(errors='replace')
            print('AT-SPI desktop applications:',text)
            (OUT/'at-spi-applications.txt').write_text(text,encoding='utf-8')
            assert process.returncode==0 and any(x in text.lower() for x in ('chromium','chrome')),text
        await browser.close()


if __name__=='__main__':
    asyncio.run(main())
