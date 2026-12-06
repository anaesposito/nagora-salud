"""Browser smoke tests against the actual local Nagora Salud server."""
import asyncio
import os
import json
from pathlib import Path
from playwright.async_api import async_playwright, expect

BASE = os.getenv("NAGORA_TEST_URL", "http://127.0.0.1:8000")
OUT = Path(os.getenv("NAGORA_SCREENSHOT_DIR", "artifacts/visual"))
OUT.mkdir(parents=True, exist_ok=True)

async def audit_accessibility(page, name):
    if os.getenv('NAGORA_AXE_PATH'):
        await page.evaluate(Path(os.environ['NAGORA_AXE_PATH']).read_text(encoding='utf-8'))
        audit = await page.evaluate("async () => await axe.run(document, {runOnly: {type:'tag', values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}})")
        (OUT / f'accessibility-{name}.json').write_text(json.dumps(audit, ensure_ascii=False), encoding='utf-8')
        assert not audit['violations'], [(v['id'], v['help']) for v in audit['violations']]

async def first_use(browser):
    page=await browser.new_page(viewport={'width':390,'height':844})
    async def state(): return await page.evaluate("async()=>await(await fetch('/api/state')).json()")
    await page.goto(BASE)
    await page.get_by_role('button',name='Entrar a la demo').click()
    primary=page.locator('.home-overview button.primary')
    await expect(primary).to_be_visible()
    assert await page.evaluate('scrollY')==0
    b=await primary.bounding_box(); assert b['y']+b['height']<=844
    initial=await state()
    await primary.click()
    await page.locator('[data-action="source:2"]').click()
    form=page.locator('dialog form')
    await expect(page.get_by_text('Cargar con voz',exact=True)).to_have_count(0)
    await form.locator('[name="concept"]').fill('QA recorrido único')
    await form.locator('[name="amount"]').fill('12000')
    await form.locator('[name="paid"][value="off"]').check()
    await form.locator('details summary').click()
    await form.locator('[name="due"]').fill(initial['records'][0]['day'])
    await form.get_by_role('button',name='Guardar ingreso').click()
    await expect(page.get_by_text('QA recorrido único',exact=True).first).to_be_visible()
    s=await state(); row=next(x for x in s['records'] if x['concept']=='QA recorrido único'); ident=row['id']
    assert (row['cash'],row['balance'])==(0,1200000)
    await page.locator(f'[data-action="show:{ident}"]').click()
    modal=page.get_by_role('dialog')
    await modal.get_by_role('button',name='Registrar cobro').click()
    await modal.locator('[name="amount"]').fill('4000')
    await modal.get_by_role('button',name='Guardar',exact=True).click()
    await expect(modal).not_to_be_visible()
    await expect(page.get_by_text('QA recorrido único', exact=True).first).to_be_visible()
    s=await state(); row=next(x for x in s['records'] if x['id']==ident); assert (row['cash'],row['balance'])==(400000,800000)
    await page.locator(f'[data-action="show:{ident}"]').click()
    await modal.get_by_role('button',name='Modificar cobro').click()
    await modal.get_by_label('Monto en pesos').fill('3500')
    await modal.get_by_label('Motivo').fill('Corrección ficticia')
    await modal.get_by_role('button',name='Guardar corrección').click()
    await expect(modal.get_by_role('status')).to_have_text('Cobro corregido.')
    await page.locator('dialog [data-action="close"]').click()
    await page.locator('[data-action="page:Inicio"]').first.click()
    await page.locator('.home-next details summary').click()
    await page.locator('[data-action="expense"]').first.click()
    form=page.locator('dialog form')
    await form.locator('[name="concept"]').fill('QA gasto único')
    await form.locator('[name="amount"]').fill('1000')
    await form.locator('[name="paid"]').check()
    await form.get_by_role('button',name='Guardar gasto').click()
    await expect(page.get_by_text('QA gasto único',exact=True).first).to_be_visible()
    before=await state()
    await page.reload()
    await expect(page.locator('.home-overview')).to_be_visible()
    await page.screenshot(path=str(OUT / 'first-use-mobile-reload.png'), full_page=True)
    after=await state()
    assert before==after
    assert len(after['records'])==len(initial['records'])+2
    assert after['totals']['net']-initial['totals']['net']==250000
    assert after['totals']['pending']-initial['totals']['pending']==850000
    assert after['projection']['estimate']-initial['projection']['estimate']==1100000
    await page.close()
    print('PASS mobile: one pending, partial collection, correction, expense, reload; deltas cash 2500, pending 8500, estimate 11000')

async def movement_network_retry(browser):
    page = await browser.new_page(viewport={"width":390,"height":844})
    await page.goto(BASE)
    await page.get_by_role("button", name="Entrar a la demo").click()
    await page.locator(".home-overview button.primary").click()
    await page.locator('[data-action="source:2"]').click()
    form = page.locator("dialog form")
    concept = "Ingreso ficticio tras interrupción"
    await form.locator('[name="concept"]').fill(concept)
    await form.locator('[name="amount"]').fill("12340")
    button = form.get_by_role("button", name="Guardar ingreso")
    async def records():
        return await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
    initial = await records()
    async def interrupt(route):
        if route.request.method == "POST":
            await route.abort("internetdisconnected")
        else:
            await route.continue_()
    await page.route("**/api/movements", interrupt)
    await button.click()
    alert = form.get_by_role("alert")
    await expect(alert).to_have_text(
        "No pudimos confirmar si se guardó por un problema de conexión. "
        "Tus datos siguen acá. Revisá tu conexión y volvé a intentar.")
    await expect(alert).to_be_focused()
    await expect(form.locator('[name="concept"]')).to_have_value(concept)
    await expect(form.locator('[name="amount"]')).to_have_value("12340")
    await expect(button).to_be_enabled()
    assert await records() == initial
    await page.unroute("**/api/movements", interrupt)
    await button.click()
    await expect(page.get_by_text(concept, exact=True).first).to_be_visible()
    await page.reload()
    await expect(page.locator(".home-overview")).to_be_visible()
    final = await records()
    matches = [row for row in final if row["concept"] == concept]
    assert len(final) == len(initial) + 1 and len(matches) == 1 and matches[0]["amount"] == 1234000
    await page.close()
    print("PASS mobile: connection failure keeps inputs and focuses actionable notice; retry saves once")


async def confirmed_income_after_refresh_failure(browser):
    page = await browser.new_page(viewport={'width': 390, 'height': 844})
    await page.goto(BASE)
    await page.get_by_role('button', name='Entrar a la demo').click()
    await page.locator('.home-overview button.primary').click()
    await page.locator('dialog [data-action="source:2"]').click()
    form = page.locator('dialog form')
    concept = 'QA ingreso confirmado con listado pendiente'
    await form.locator('[name="concept"]').fill(concept)
    await form.locator('[name="amount"]').fill('12340')
    posts = []
    page.on('response', lambda response: posts.append(response.status)
            if response.url.endswith('/api/movements') and response.request.method == 'POST' else None)
    state_requests = []

    async def refresh_response(route):
        state_requests.append(route.request.method)
        if len(state_requests) <= 2:
            await route.abort('internetdisconnected')
        else:
            await route.continue_()

    await page.route('**/api/state*', refresh_response)
    await form.get_by_role('button', name='Guardar ingreso').click()
    saved = page.get_by_role('status').filter(has_text='El ingreso se guardó.')
    retry = page.get_by_role('button', name='Actualizar listado')
    await expect(saved).to_be_visible()
    await expect(retry).to_be_focused()
    await page.keyboard.press('Enter')
    await expect(page.get_by_role('status').filter(has_text='El listado sigue sin actualizarse.')).to_be_visible()
    await expect(retry).to_be_enabled()
    await expect(retry).to_be_focused()
    await expect(saved).to_be_visible()
    await page.keyboard.press('Enter')
    await expect(page.locator('.income-list').get_by_text(concept, exact=True)).to_have_count(1)
    await expect(saved).to_have_count(0)
    assert posts == [200] and state_requests == ['GET', 'GET', 'GET'], (posts, state_requests)
    await page.unroute('**/api/state*', refresh_response)
    rows = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
    assert [r['amount'] for r in rows if r['concept'] == concept] == [1234000]
    await page.close()


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        for width, height in [(320, 800), (360, 800), (375, 812), (390, 844), (768, 1024), (1280, 900), (1366, 900)]:
            page = await browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            await page.goto(BASE, wait_until="networkidle")
            demo = page.get_by_role("button", name="Entrar a la demo")
            if await demo.count():
                await demo.click()
                await page.locator(".home-overview").wait_for(timeout=15000)
            else:
                raise AssertionError("Demo mode not available; run server with NAGORA_DEMO_ONLY=1")
            if width <= 390:
                primary = page.locator(".home-overview button.primary")
                await expect(primary).to_have_count(1)
                await expect(primary).to_have_text("Registrar ingreso")
                assert await page.evaluate("scrollY") == 0, "Expected a fresh Home viewport"
                box = await primary.bounding_box()
                assert box and box["y"] >= 0 and box["y"] + box["height"] <= height, (
                    f"Initial income action is not fully visible at {width}px: {box}")
                print(f"PASS first Home action visible without scrolling at {width}px")
            await page.screenshot(path=str(OUT / f"home-{width}.png"), full_page=True)
            if width in (390, 1280):
                detail = page.locator('.closing-projection')
                await detail.locator('summary').click()
                await expect(detail.get_by_text('Cobrado este mes:', exact=False)).to_be_visible()
                await expect(detail.get_by_text('Por pagar hasta fin de mes:', exact=False)).to_be_visible()
                await expect(detail.locator('strong')).to_be_visible()
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
                await detail.screenshot(path=str(OUT / f'closing-projection-{width}.png'))
                await detail.locator('summary').click()
            metrics = await page.evaluate("""() => ({
                viewport: innerWidth,
                documentWidth: document.documentElement.scrollWidth,
                mainWidth: document.querySelector('main')?.getBoundingClientRect().width,
                homeTop: document.querySelector('.home-overview')?.getBoundingClientRect().top,
                kpiAmountsFit: [...document.querySelectorAll('.home-metrics .card strong')].every(el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().height < 55),
                navFits: [...document.querySelectorAll('.shell nav button')].every(el => el.getBoundingClientRect().right <= document.querySelector('.shell aside').getBoundingClientRect().right + 1)
            })""")
            assert metrics["documentWidth"] <= metrics["viewport"] + 1, f"Horizontal overflow at {width}: {metrics}"
            assert metrics["navFits"], f"Sidebar navigation overlaps content at {width}: {metrics}"
            assert metrics["kpiAmountsFit"], f"Financial amounts wrap or overflow at {width}: {metrics}"
            assert not errors, f"JavaScript errors at {width}: {errors}"
            print(f"PASS {width}px: {metrics}")
            await audit_accessibility(page, f'home-{width}')
            for section in ('Ingresos', 'Gastos'):
                await page.locator(f'[data-action="page:{section}"]').first.click()
                await page.screenshot(path=str(OUT / f'{section.lower()}-{width}.png'), full_page=True)
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'{section} overflows at {width}'
                await audit_accessibility(page, f'{section.lower()}-{width}')
            assert not errors, f'JavaScript errors after navigation at {width}: {errors}'
            await page.locator('.nav-more > summary').click()
            for section in ('Pendientes','Convenios','Resultado','Calendario','Perfil'):
                assert await page.locator(f'.nav-more [data-action="page:{section}"]').is_visible()
            await page.close()

        # Functional smoke: persist an income and expense through the UI.
        page = await browser.new_page(viewport={"width": 390, "height": 844})
        await page.goto(BASE, wait_until="networkidle")
        await page.get_by_role("button", name="Entrar a la demo").click()
        await page.locator(".home-overview").wait_for(timeout=15000)
        before = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records.length")
        await page.locator('[data-action="income"]').first.click()
        await page.locator('[data-action="source:2"]').click()
        form = page.locator('dialog form[data-endpoint="movements"]')
        await form.locator('[name="concept"]').fill("QA ingreso navegador")
        await form.locator('[name="amount"]').fill("12500")
        await form.get_by_role("button", name="Guardar ingreso").click()
        await page.get_by_text("QA ingreso navegador").first.wait_for(timeout=15000)
        await page.locator('[data-action="page:Inicio"]').first.click()
        await page.locator(".home-next details summary").click()
        await page.locator('[data-action="expense"]').first.click()
        form = page.locator('dialog form[data-endpoint="movements"]')
        await form.locator('[name="concept"]').fill("QA gasto navegador")
        await form.locator('[name="amount"]').fill("2300")
        await form.locator('[name="paid"]').check()
        await form.get_by_role("button", name="Guardar gasto").click()
        await page.get_by_text("QA gasto navegador").first.wait_for(timeout=15000)
        after = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
        assert len(after) == before + 2, f"Expected two persisted movements, got {len(after) - before}"
        assert any(x["concept"] == "QA ingreso navegador" and x["kind"] == "income" for x in after)
        assert any(x["concept"] == "QA gasto navegador" and x["kind"] == "expense" for x in after)
        await page.screenshot(path=str(OUT / "expenses-after-create-390.png"), full_page=True)
        print("PASS income and expense persisted through UI")
        # Reject invalid amounts without creating an extra movement.
        await page.locator('[data-action="page:Inicio"]').first.click()
        await page.locator(".home-next details summary").click()
        await page.locator('[data-action="expense"]').first.click()
        invalid_form = page.locator('dialog form[data-endpoint="movements"]')
        await invalid_form.locator('[name="concept"]').fill("QA monto inválido")
        await invalid_form.locator('[name="amount"]').fill("0")
        await invalid_form.get_by_role("button", name="Guardar gasto").click()
        await expect(invalid_form.locator('[role="alert"]')).not_to_be_empty(timeout=10000)
        await expect(invalid_form.locator('[role="alert"]')).to_be_focused(timeout=10000)
        await audit_accessibility(page, 'expense-error-390')
        invalid_state = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
        assert len(invalid_state) == len(after), "Invalid amount unexpectedly persisted"
        assert not any(x["concept"] == "QA monto inválido" for x in invalid_state)
        await page.locator('[data-action="close"]').first.click()
        print("PASS invalid zero amount rejected without persistence")

        # Edit the saved expense and verify that its amount changed in storage.
        await page.locator('[data-action="page:Gastos"]').first.click()
        expense = next(x for x in after if x["concept"] == "QA gasto navegador")
        expense_entry = page.locator("article.entry").filter(has_text="QA gasto navegador")
        await expense_entry.locator("summary").click()
        await page.locator(f'[data-action="edit:{expense["id"]}"]').first.click()
        edit_form = page.locator(f'dialog form[data-endpoint="movements/{expense["id"]}/edit"]')
        await edit_form.locator('[name="amount"]').fill("3400")
        await edit_form.get_by_role("button", name="Guardar cambios").click()
        edited = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
        assert next(x for x in edited if x["id"] == expense["id"])["amount"] == 340000, "Expense edit not persisted"
        print("PASS expense amount edited and persisted")

        # Verify the browser workflow for a partial collection (PR #32).
        await page.set_viewport_size({"width": 640, "height": 450})
        await page.locator('[data-action="page:Inicio"]').first.press('Enter')

        async def tab_to(selector):
            for _ in range(40):
                if await page.locator(selector).evaluate('el => el === document.activeElement'):
                    return
                await page.keyboard.press('Tab')
            raise AssertionError(f'Keyboard did not reach {selector}')

        await tab_to('main [data-action="income"]')
        await page.keyboard.press('Enter')
        await tab_to('dialog [data-action="source:2"]')
        await page.keyboard.press('Enter')
        await tab_to('dialog [name="concept"]')
        await page.keyboard.type('QA cobro parcial')
        await tab_to('dialog [name="amount"]')
        await page.keyboard.type('10000')
        await tab_to('dialog [name="paid"][value="on"]')
        await page.keyboard.press('ArrowRight')
        await expect(page.locator('dialog [name="paid"][value="off"]')).to_be_checked()
        await tab_to('dialog form button.primary')
        await page.keyboard.press('Enter')
        income_heading = page.get_by_role('heading', name='Ingresos y honorarios', exact=True)
        await expect(income_heading).to_be_focused()
        await expect(income_heading).to_be_in_viewport(ratio=1)
        await page.set_viewport_size({"width": 390, "height": 844})
        await expect(page.get_by_text('QA cobro parcial', exact=True).first).to_be_visible()
        unpaid = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
        income = next(record for record in unpaid if record['concept'] == 'QA cobro parcial')
        assert (income['cash'], income['balance'], income['state']) == (0, 1000000, 'Por cobrar')
        await page.locator('[data-action="page:Inicio"]').first.click()
        await page.get_by_role('button', name='Revisar cobros pendientes', exact=True).click()
        await expect(page.get_by_role('heading', name='Dinero que me deben', exact=True)).to_be_visible()
        partial_entry = page.locator('main article.entry').filter(has=page.get_by_role('heading', name='QA cobro parcial', exact=True))
        await partial_entry.get_by_role('button', name='Registrar cobro', exact=True).click()
        payment_form = page.locator(f'dialog form[data-endpoint="movements/{income["id"]}/settle"]')
        await payment_form.locator('[name="amount"]').fill('4000')
        await payment_form.get_by_role('button', name='Guardar', exact=True).click()
        await expect(partial_entry.get_by_text('Parcialmente cobrado', exact=True)).to_be_visible()
        collected = await page.evaluate("async () => (await (await fetch('/api/state')).json()).records")
        result = next(record for record in collected if record['id'] == income['id'])
        assert (result['cash'], result['balance'], result['state']) == (400000, 600000, 'Parcialmente cobrado')
        print('PASS partial collection: 4000 paid, 6000 pending, correct status')

        # Distinguish filtered-out incomes from an empty month (#19).
        await page.locator('[data-action="page:Ingresos"]').first.click()
        income_list = page.locator('.income-list')
        month = page.locator('[name="month"]')
        selected_month = await month.input_value()
        await expect(income_list.get_by_text('QA cobro parcial', exact=True)).to_be_visible()
        other_income = page.locator('[data-action="origin:3"]')
        status_filter = page.locator('[name="filter-state"]')
        await other_income.click()
        await status_filter.select_option(label='Anulado')
        no_matches = income_list.get_by_text('No hay ingresos que coincidan con estos filtros.', exact=True)
        clear_filters = income_list.get_by_role('button', name='Quitar filtros', exact=True)
        await expect(no_matches).to_be_visible()
        await clear_filters.click()
        await expect(month).to_have_value(selected_month)
        await expect(other_income).to_have_attribute('aria-pressed', 'false')
        await expect(status_filter).to_have_value('')
        await expect(income_list.get_by_text('QA cobro parcial', exact=True)).to_be_visible()
        await expect(page.locator('main')).to_be_focused()
        await status_filter.select_option(label='Anulado')
        await month.fill('2000-01')
        await expect(income_list.get_by_text('Todavía no hay movimientos para mostrar.', exact=True)).to_be_visible()
        await expect(clear_filters).to_have_count(0)
        print('PASS filtered income empty state and clear filters without changing month')

        await first_use(browser)
        await movement_network_retry(browser)
        await confirmed_income_after_refresh_failure(browser)
        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
