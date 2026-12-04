"""Verify actual Chromium tab zoom, not CSS scaling or viewport emulation."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.async_api import async_playwright, expect

BASE = os.getenv('NAGORA_TEST_URL', 'http://127.0.0.1:8000')
OUT = Path(os.getenv('NAGORA_SCREENSHOT_DIR', 'artifacts/visual'))

async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        extension = root / 'test-extension'
        extension.mkdir()
        (extension / 'manifest.json').write_text(json.dumps({
            'name': 'Nagora synthetic native zoom test', 'version': '1.0',
            'manifest_version': 3, 'permissions': ['tabs'],
            'background': {'service_worker': 'worker.js'},
        }))
        (extension / 'worker.js').write_text("chrome.runtime.onInstalled.addListener(() => {});")
        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                str(root / 'profile'), channel='chromium', headless=True,
                no_viewport=True, args=['--window-size=1280,900',
                f'--disable-extensions-except={extension}', f'--load-extension={extension}'])
            try:
                worker = context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(BASE)
                await page.get_by_role('button', name='Entrar a la demo').click()
                await expect(page.locator('.home-overview')).to_be_visible()
                before = await page.evaluate('({width: innerWidth, dpr: devicePixelRatio})')
                # Use Chromium's native browser tab zoom API, verifying the value as returned by Chrome.
                zoom = await worker.evaluate("""async url => {
                    const tab = (await chrome.tabs.query({})).find(t => t.url === url);
                    if (!tab) throw new Error('Test tab not found');
                    await chrome.tabs.setZoom(tab.id, 2);
                    return chrome.tabs.getZoom(tab.id);
                }""", page.url)
                assert zoom == 2, zoom
                await page.wait_for_function('before => devicePixelRatio >= before.dpr * 1.99 && innerWidth <= before.width * .51', arg=before)
                after = await page.evaluate('({width: innerWidth, dpr: devicePixelRatio, scale: visualViewport.scale})')
                assert after['scale'] == 1, after
                for section in ('Inicio','Ingresos','Gastos'):
                    await page.locator(f'[data-action="page:{section}"]').first.press('Enter')
                    await expect(page.locator('main')).to_be_focused()
                    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), section
                    await page.screenshot(path=OUT / f'native-200-{section.lower()}.png', full_page=True)
                await page.locator('[data-action="page:Inicio"]').first.press('Enter')
                action = page.locator('main [data-action="income"]')
                for _ in range(40):
                    if await action.evaluate('el => el === document.activeElement'):
                        break
                    await page.keyboard.press('Tab')
                await expect(action).to_be_focused()
                await action.press('Enter')
                await expect(page.get_by_role('dialog')).to_be_visible()
                await page.keyboard.press('Escape')
                await expect(page.get_by_role('dialog')).not_to_be_visible()
                print(f'PASS native browser tab zoom 200%: {before} -> {after}; no overflow, keyboard access')
            finally:
                await context.close()

if __name__ == '__main__':
    asyncio.run(main())
