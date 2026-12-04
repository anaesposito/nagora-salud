"""Browser acceptance on temporary accounts with injected memory-only delivery."""
import asyncio
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.async_api import async_playwright, expect
from test_email_recovery import MemoryTransport
from test_email_recovery_http import recovery_server

OUT = ROOT / 'artifacts' / 'visual'


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        transport = MemoryTransport()
        with recovery_server(Path(folder) / 'browser-reset.sqlite', transport) as server:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch()
                for width in (375, 1280):
                    page = await browser.new_page(viewport={'width':width,'height':900})
                    email = f'browser-{width}@example.test'
                    old_password = 'fictional original password'
                    new_password = 'fictional replacement password'
                    await page.goto(server.origin, wait_until='networkidle')
                    await page.locator('[data-action="register"]').click()
                    await page.locator('form input[name="name"]').fill('Cuenta de prueba')
                    await page.locator('.auth form input[name="email"]').fill(email)
                    await page.locator('.auth form input[name="password"]').fill(old_password)
                    await page.locator('.auth form button.primary').click()
                    await page.locator('nav').wait_for()
                    await page.evaluate("""async () => {
                      const response = await fetch('/api/logout', {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
                      if (!response.ok) throw Error('No cerró la sesión de prueba');
                    }""")
                    await page.reload(wait_until='networkidle')
                    await page.locator('[data-action="reset"]').click()
                    await page.locator('dialog input[name="email"]').fill(email)
                    await page.keyboard.press('Escape')
                    await page.locator('dialog').wait_for(state='hidden')
                    await expect(page.locator('dialog input')).to_have_count(0)
                    await page.locator('[data-action="reset"]').click()
                    await page.locator('dialog input[name="email"]').fill(email)
                    assert await page.locator('dialog button.primary').count() == 1
                    await page.screenshot(path=str(OUT / f'email-request-{width}.png'), full_page=True)
                    await page.locator('dialog button.primary').click()
                    await page.locator('dialog input[name="code"]').wait_for()
                    assert await page.get_by_text('Si el correo está registrado',exact=False).is_visible()
                    assert await page.locator('dialog button.primary').count() == 1
                    assert await page.locator('dialog input[name="code"]').evaluate('(node) => node === document.activeElement')
                    await page.screenshot(path=str(OUT / f'email-reset-{width}.png'), full_page=True)
                    # Code never appears in screenshot or network response; test has direct
                    # access only to the memory fake injected into this Python process.
                    recipient, code, _ = transport.outbox[-1]
                    assert recipient == email
                    await page.locator('dialog input[name="code"]').fill('invalid-code')
                    await page.locator('dialog input[name="password"]').fill(new_password)
                    await page.locator('dialog button.primary').click()
                    await expect(page.locator('dialog .error')).to_contain_text('incorrecto o venció')
                    assert await page.locator('dialog input[name="password"]').input_value() == new_password
                    await page.locator('dialog input[name="code"]').fill(code)
                    await page.locator('dialog button.primary').click()
                    await page.locator('dialog').wait_for(state='hidden')
                    assert await page.locator('dialog input').count() == 0
                    await page.locator('.auth form input[name="email"]').fill(email)
                    await page.locator('.auth form input[name="password"]').fill(new_password)
                    await page.locator('.auth form button.primary').click()
                    await page.locator('nav').wait_for()
                    print(f'PASS email recovery, invalid code, updated sign-in at {width}px')
                    await page.close()
                await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
