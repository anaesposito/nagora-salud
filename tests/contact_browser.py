"""Browser acceptance for #16, synthetic records only."""
import asyncio
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

BASE = os.getenv('NAGORA_TEST_URL', 'http://127.0.0.1:8000')
OUT = Path('artifacts/contact-visual')
OUT.mkdir(parents=True, exist_ok=True)


async def go_contacts(page):
    await page.locator('.nav-more summary').click()
    await page.locator('[data-action="page:Personas"]').click()
    await expect(page.get_by_role('heading',name='Personas',exact=True)).to_be_visible()


async def search(page, query):
    await page.get_by_label('Buscar por nombre o contacto').fill(query)
    await page.get_by_role('button',name='Buscar',exact=True).click()


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        for width,height in ((375,812),(1280,900)):
            page=await browser.new_page(viewport={'width':width,'height':height})
            errors=[]
            page.on('pageerror',lambda error: errors.append(str(error)))
            await page.goto(BASE,wait_until='networkidle')
            await page.get_by_role('button',name='Entrar a la demo').click()
            await page.locator('.home-overview').wait_for()
            await go_contacts(page)
            await expect(page.get_by_text('No encontramos fichas.',exact=False)).to_be_visible()
            await page.get_by_role('button',name='Agregar ficha',exact=True).click()
            form=page.locator('dialog form')
            await form.get_by_role('button',name='Guardar ficha').click()
            await expect(form.get_by_role('alert')).to_contain_text('Completá al menos')
            await form.get_by_label('Nombre o alias').fill('Persona ficticia Álvarez')
            await form.get_by_label('Contacto (teléfono o correo)').fill('contacto@example.test')
            await form.get_by_role('button',name='Guardar ficha').click()
            await expect(page.get_by_role('heading',name='Persona ficticia Álvarez')).to_be_visible()
            await search(page,'NO COINCIDE')
            await expect(page.get_by_text('No encontramos fichas.',exact=False)).to_be_visible()
            await search(page,'ÁLVAREZ')
            await page.get_by_role('button',name='Ver ficha').click()
            await expect(page.get_by_role('heading',name='Historial financiero')).to_be_visible()
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            await page.get_by_role('button',name='Vincular ingreso').click()
            await expect(form.get_by_label('Ingreso')).to_be_visible()
            movement=int(await form.get_by_label('Ingreso').input_value())
            await form.get_by_role('button',name='Vincular ingreso').click()
            await expect(page.get_by_role('button',name='Ver movimiento')).to_be_visible()
            contacts=await page.evaluate("async ()=> (await (await fetch('/api/contacts')).json()).contacts")
            detail=await page.evaluate("async id=> await (await fetch('/api/contacts/'+id)).json()",contacts[0]['id'])
            assert [m['id'] for m in detail['movements']]==[movement]
            await page.screenshot(path=OUT/f'contact-history-{width}.png',full_page=True)
            await page.get_by_role('button',name='Ver movimiento').click()
            await expect(page.get_by_role('dialog')).to_be_visible()
            await page.get_by_role('dialog').get_by_role('button',name='Cerrar',exact=True).click()
            await page.reload()
            await page.locator('.home-overview').wait_for()
            await go_contacts(page)
            await page.get_by_role('button',name='Ver ficha').click()
            await expect(page.get_by_role('button',name='Desvincular',exact=True)).to_be_visible()
            await page.get_by_role('button',name='Archivar ficha',exact=True).click()
            await form.get_by_role('button',name='Archivar ficha',exact=True).click()
            await expect(page.get_by_text('Ficha archivada',exact=True)).to_be_visible()
            await expect(page.get_by_role('button',name='Ver movimiento')).to_be_visible()
            await page.get_by_role('button',name='Volver a fichas').click()
            await expect(page.get_by_text('No encontramos fichas.',exact=False)).to_be_visible()
            await page.get_by_label('Mostrar fichas archivadas').check()
            await page.get_by_role('button',name='Buscar',exact=True).click()
            await expect(page.get_by_role('heading',name='Persona ficticia Álvarez')).to_be_visible()
            await page.screenshot(path=OUT/f'contact-list-{width}.png',full_page=True)
            assert not errors, errors
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            print(f'PASS #16 browser {width}x{height}: optional fields, search, linking, reload, archive')
            await page.close()
        await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
