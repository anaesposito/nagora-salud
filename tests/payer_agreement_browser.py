"""Synthetic end-to-end acceptance for #17, no real account data."""
import asyncio
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

BASE=os.getenv('NAGORA_TEST_URL','http://127.0.0.1:8000')
OUT=Path(os.getenv('NAGORA_SCREENSHOT_DIR','artifacts/visual'))

async def read_state(page):
    return await page.evaluate("async()=>await(await fetch('/api/state')).json()")

async def run():
    OUT.mkdir(parents=True,exist_ok=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.getenv('NAGORA_TEST_CHROMIUM'))
        for width,height in ((390,844),(1280,900)):
            page=await browser.new_page(viewport={'width':width,'height':height})
            errors=[]
            page.on('pageerror',lambda error: errors.append(str(error)))
            await page.goto(BASE)
            await page.get_by_role('button',name='Entrar a la demo').click()
            await expect(page.locator('.home-overview')).to_be_visible()
            initial=await read_state(page)
            await page.locator('.nav-more > summary').click()
            await page.get_by_role('button',name='Convenios',exact=True).click()
            entity=page.locator('article.entry').filter(has=page.get_by_role('heading',name='Obra Social Ejemplo'))
            await expect(entity.get_by_text('Sin convenio vigente',exact=False)).to_be_visible()
            await entity.get_by_text('Ver convenios y plazos',exact=True).click()
            await entity.get_by_role('button',name='Agregar convenio').click()
            form=page.get_by_role('dialog')
            await expect(form.locator('[name=days]')).to_have_value('')
            await form.get_by_label('Vigente desde').fill(initial['today'])
            await form.get_by_label('Plazo esperado en días').fill('25')
            await form.get_by_text('Descuentos acordados (opcional)').click()
            await form.get_by_label('Porcentaje (%)').fill('1,25')
            await form.get_by_label('Monto fijo en pesos').fill('100,01')
            await page.screenshot(path=str(OUT/f'agreement-form-{width}.png'),full_page=True)
            await form.get_by_role('button',name='Guardar convenio').click()
            await expect(form).not_to_be_visible()
            entity=page.locator('article.entry').filter(has=page.get_by_role('heading',name='Obra Social Ejemplo'))
            await expect(entity.get_by_text('Plazo acordado: 25 días',exact=False)).to_be_visible()
            await entity.get_by_text('Ver convenios y plazos',exact=True).click()
            await expect(entity.get_by_text('Descuentos acordados: 1,25 % y $100,01')).to_be_visible()
            await page.screenshot(path=str(OUT/f'agreement-list-{width}.png'),full_page=True)
            await entity.get_by_role('button',name='Editar convenio').click()
            await form.get_by_label('Plazo esperado en días').fill('30')
            await form.get_by_role('button',name='Guardar convenio').click()
            await expect(form).not_to_be_visible()
            await page.reload()
            await expect(page.locator('.home-overview')).to_be_visible()
            state=await read_state(page)
            a=next(x for x in state['payers'] if x['kind']=='Obra social')['agreements'][0]
            assert (a['days'],a['discount_basis_points'],a['discount_fixed_cents'])==(30,125,10001)
            assert (state['records'],state['totals'])==(initial['records'],initial['totals'])
            assert not errors,errors
            print(f'PASS #17 {width}px: create, edit, reload, exact amounts, unchanged ledger')
            await page.close()
        await browser.close()

if __name__=='__main__':
    asyncio.run(run())
