"""Deterministic UI regression for out-of-order administrative contact reads."""
from pathlib import Path
import subprocess
import unittest


class ContactsUIRequestTests(unittest.TestCase):
    def test_latest_contact_intent_wins(self):
        source = (Path(__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        # Run the real click/action and loading functions; replace only DOM,
        # transport and the startup network request.
        source = source[:source.index("api('config').then(")]
        harness = r"""
const assert = require('node:assert/strict');
const callbacks = {};
const window = {};
const focuses = [];
const document = {
    querySelector(selector) { return {addEventListener() {}, focus() { focuses.push(selector); }}; },
    addEventListener(name, callback) { callbacks[name] = callback; }
};
const requests = [], rendered = [];
function complete(index, result) { requests[index].resolve(result); }
function fail(index) { requests[index].reject(new Error('offline')); }
function detail(id) { return {contact: {id}}; }
"""
        cases = r"""
api = path => new Promise((resolve, reject) => requests.push({path, resolve, reject}));
render = () => rendered.push(page === 'Personas' ? contactDetail?.contact.id ?? 'list' : page);
state = {records: []};
page = 'Personas';
(async () => {
    let old = action('contact-show:1');
    let latest = action('contact-show:2');
    complete(1, detail(2)); await latest;
    complete(0, detail(1)); await old;
    assert.equal(contactDetail.contact.id, 2);
    assert.deepEqual(rendered, [2]);
    assert.deepEqual(focuses, ['main']);

    old = action('contact-show:1');
    latest = action('contacts-list');
    complete(3, {contacts: [{id: 2}]}); await latest;
    complete(2, detail(1)); await old;
    assert.equal(contactDetail, null);
    assert.deepEqual(contactItems, [{id:2}]);

    old = action('contacts-list');
    latest = action('contact-show:2');
    complete(5, detail(2)); await latest;
    complete(4, {contacts: [{id:1}]}); await old;
    assert.equal(contactDetail.contact.id, 2);

    old = action('contact-show:1');
    await action('page:Inicio');
    latest = action('page:Personas');
    complete(7, {contacts: [{id:2}]}); await latest;
    const before = [rendered.length, focuses.length];
    complete(6, detail(1)); await old;
    assert.equal(contactDetail, null);
    assert.deepEqual([rendered.length, focuses.length], before);

    old = action('contact-show:1');
    latest = action('contact-show:2');
    complete(9, detail(2)); await latest;
    fail(8); await old;
    assert.equal(contactDetail.contact.id, 2);
    latest = action('contact-show:1');
    fail(10); await assert.rejects(latest, /offline/);

    old = action('contact-show:1');
    state = {records: []};
    complete(11, detail(1)); await old;
    assert.equal(contactDetail.contact.id, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(["node", "-"], input=harness + source + cases,
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
