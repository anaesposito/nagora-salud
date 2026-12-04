import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from unittest.mock import patch

from domain import connect, repeat_expenses
import test_app


class FinancialEdges(unittest.TestCase):
    setUp = test_app.NagoraTests.setUp
    tearDown = test_app.NagoraTests.tearDown
    state = test_app.NagoraTests.state
    movement = test_app.NagoraTests.movement

    def test_concurrent_same_payment_is_applied_once(self):
        ident = self.movement(amount='100,03')
        data = dict(key='parallel-payment', amount='33,01', day=self.when, reason='Pago')
        def pay(_):
            client = test_app.Client(self.server)
            client.cookie = self.client.cookie
            return client.call(f'/api/movements/{ident}/settle', data)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(pay, range(4)))
        record = self.state()['records'][0]
        self.assertEqual(record['cash'], 3301)
        self.assertEqual(record['balance'], 6702)
        self.assertEqual(len(record['settlements']), 1)

    def test_cash_month_differs_from_service_month(self):
        ident = self.movement(amount='100,03', day='2020-01-31')
        self.client.call(f'/api/movements/{ident}/settle', dict(amount='33,01', day='2020-02-01', reason='Pago'))
        self.client.call(f'/api/movements/{ident}/settle', dict(amount='0,02', day='2020-02-02', reason='Descuento'))
        january = self.client.call('/api/state?month=2020-01')['totals']
        february = self.client.call('/api/state?month=2020-02')['totals']
        self.assertEqual((january['received'], january['activity']), (0, 10003))
        self.assertEqual((february['received'], february['activity']), (3301, -2))
        self.assertEqual(february['pending'], 6700)

    def test_leap_year_recurrence_and_repeated_materialization(self):
        with patch('domain.today', return_value=date(2024, 2, 10)):
            self.movement(kind='expense', source='Alquiler', amount='0,01', day='2024-01-31', recurrence=True)
            rows = self.state()['records']
            self.assertEqual(sorted(r['day'] for r in rows), ['2024-01-31','2024-02-29','2024-03-31'])
            with closing(connect(self.path)) as db, db:
                repeat_expenses(db, 1)
                repeat_expenses(db, 1)
            self.assertEqual(len(self.state()['records']), 3)

    def test_failed_settlement_can_retry_same_idempotency_key(self):
        ident = self.movement(amount='0,03')
        path = f'/api/movements/{ident}/settle'
        self.client.call(path, dict(key='retry', amount='0,04', day=self.when, reason='Pago'), 400)
        self.client.call(path, dict(key='retry', amount='0,03', day=self.when, reason='Pago'))
        self.assertEqual(self.state()['records'][0]['balance'], 0)

    def test_current_month_projection_uses_effective_balances(self):
        def december():
            return self.client.call('/api/state?month=2026-12')

        def check(cash, income, expense):
            snapshot = december()
            self.assertEqual(snapshot['totals']['net'], cash)
            self.assertEqual(snapshot['projection'], dict(income=income, expense=expense,
                             undated=0, overdue=0, estimate=8300000))

        with patch('server.today', return_value=date(2026, 12, 15)), patch('domain.today', return_value=date(2026, 12, 15)):
            common = dict(day='2026-12-15', paid_day='2026-12-15')
            self.movement(**common, amount='80000', paid=True)
            self.movement(**common, kind='expense', source='Otros', amount='10000', paid=True)
            income = self.movement(**common, amount='20000', due='2026-12-20')
            expense = self.movement(**common, kind='expense', source='Otros', amount='7000', due='2026-12-22')
            check(7000000, 2000000, 700000)
            self.movement(**common, amount='9000', due='2027-01-05')
            self.client.call(f'/api/movements/{income}/remind', dict(day='2026-12-18', note='Recordatorio'))
            check(7000000, 2000000, 700000)
            for month in ('2026-11', '2027-01'):
                self.assertIsNone(self.client.call('/api/state?month='+month)['projection'])

        with patch('server.today', return_value=date(2026, 12, 17)), patch('domain.today', return_value=date(2026, 12, 17)):
            self.client.call(f'/api/movements/{income}/settle', dict(amount='5000', day='2026-12-16', reason='Pago'))
            check(7500000, 1500000, 700000)
            def income_record():
                return next(r for r in december()['records'] if r['id'] == income)
            payment = income_record()['settlements'][0]['id']
            self.client.call(f'/api/movements/{income}/payments/{payment}/reverse', dict(version=0, note='Cobro duplicado'))
            check(7000000, 2000000, 700000)
            self.assertEqual([(e['payment'], e['version'], e['amount']) for e in income_record()['payment_history']],
                             [(payment, 0, 500000), (payment, 1, None)])
            self.client.call(f'/api/movements/{expense}/settle', dict(amount='2000', day='2026-12-16', reason='Pago'))
            check(6800000, 2000000, 500000)
            self.movement(day='2026-12-17', amount='123,45')
            self.movement(day='2026-12-17', amount='234,56', due='2026-12-16')
            snapshot = december()
            self.assertEqual(snapshot['totals']['net'], 6800000)
            self.assertEqual(snapshot['projection'], dict(income=2000000, expense=500000, undated=1,
                                                         overdue=1, estimate=None))

    def test_projection_counts_only_materialized_recurring_expenses_due_this_month(self):
        with patch('server.today', return_value=date(2026, 12, 15)), patch('domain.today', return_value=date(2026, 12, 15)):
            self.movement(kind='expense', source='Alquiler', amount='7000,01', day='2026-11-22',
                          due='2026-11-22', recurrence=True, paid=True, paid_day='2026-11-22')
            projection = self.client.call('/api/state?month=2026-12')['projection']
            self.assertEqual(projection, dict(income=0, expense=700001, undated=0, overdue=0, estimate=-700001))

    def test_pilot_exact_cash_pending_and_estimate(self):
        with patch('server.today', return_value=date(2026, 12, 15)), patch('domain.today', return_value=date(2026, 12, 15)):
            income = self.movement(day='2026-12-15', amount='11000', due='2026-12-31')
            self.client.call(f'/api/movements/{income}/settle', dict(amount='2500', day='2026-12-15', reason='Pago'))
            def verify(cash, pending, estimate):
                snapshot = self.client.call('/api/state?month=2026-12')
                self.assertEqual((snapshot['totals']['net'], snapshot['totals']['pending'],
                                  snapshot['projection']['estimate']), (cash, pending, estimate))
                return snapshot
            snapshot = verify(250000, 850000, 1100000)
            payment = next(r for r in snapshot['records'] if r['id'] == income)['settlements'][0]['id']
            self.client.call(f'/api/movements/{income}/payments/{payment}/correct',
                             dict(version=0, note='Corrección ficticia', amount='3000', day='2026-12-15'))
            verify(300000, 800000, 1100000)
            self.movement(day='2026-12-15', paid_day='2026-12-15', kind='expense', source='Otros', amount='500', paid=True)
            verify(250000, 800000, 1050000)
