from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from contacts import (archive_contact, contact_history, get_contact, link_movement,
                      save_contact, search_contacts, unlink_movement)
from domain import connect, get_movement, initialize, revise_payment, save_movement, settle, snapshot


class AdministrativeContactTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'contacts.sqlite'
        initialize(self.path)
        self.db = connect(self.path)
        self.db.executemany('INSERT INTO account(id,email,name,secret) VALUES(?,?,?,?)',
                            [(1, 'a@example.test', 'Cuenta A', ''),
                             (2, 'b@example.test', 'Cuenta B', '')])
        self.db.execute("INSERT INTO payer(id,owner,name,kind,days,terms) VALUES(1,1,'Ficticia','Prepaga',30,'')")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.folder.cleanup()

    def income(self, owner=1, source='Particular', kind='income', amount='100,10', concept='Ficticio'):
        return save_movement(self.db, owner, dict(kind=kind,source=source,concept=concept,
            amount=amount,day='2020-01-01',payer=1 if source=='Prepaga' else None))

    def test_optional_fields_search_and_archival(self):
        a=save_contact(self.db,1,dict(name='Álvaro Ficticio'))
        b=save_contact(self.db,1,dict(contact='ejemplo@example.test'))
        self.assertIsNone(get_contact(self.db,1,a)['contact'])
        self.assertIsNone(get_contact(self.db,1,b)['name'])
        self.assertEqual([r['id'] for r in search_contacts(self.db,1,'ÁLVARO')],[a])
        self.assertEqual([r['id'] for r in search_contacts(self.db,1,'example.test')],[b])
        self.assertEqual(search_contacts(self.db,1,'%'),[])
        for data in ({},{'name':'  '},{'name':False},{'contact':'x'*161},{'name':'X','diagnosis':'x'}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                save_contact(self.db,1,data)
        save_contact(self.db,1,{'name':'Alias Ficticio','contact':'099999999'},a)
        archive_contact(self.db,1,a)
        self.assertEqual([r['id'] for r in search_contacts(self.db,1)],[b])
        self.assertEqual([r['id'] for r in search_contacts(self.db,1,'Alias',True)],[a])
        archive_contact(self.db,1,a,False)
        self.assertEqual(len(search_contacts(self.db,1)),2)
        for row in self.db.execute("SELECT details FROM audit WHERE action LIKE 'contact_%'"):
            self.assertNotIn('Ficticio',row[0])
            self.assertNotIn('099999999',row[0])

    def test_isolation_at_service_and_database(self):
        a=save_contact(self.db,1,dict(name='A Ficticia'))
        b=save_contact(self.db,2,dict(name='B Ficticia'))
        own=self.income()
        foreign_movement=self.income(2)
        self.assertEqual(search_contacts(self.db,2,'A Ficticia'),[])
        for fn,args in [(get_contact,(2,a)),(contact_history,(2,a)),
                        (save_contact,(2,{'name':'Cambio'},a)),(archive_contact,(2,a)),
                        (link_movement,(2,a,foreign_movement)),(link_movement,(2,b,own)),
                        (unlink_movement,(2,b,own))]:
            with self.subTest(fn=fn),self.assertRaises(LookupError):
                fn(self.db,*args)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('INSERT INTO administrative_contact_movement VALUES(?,?,?)',(1,b,own))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('INSERT INTO administrative_contact_movement VALUES(?,?,?)',(1,a,foreign_movement))
        expense=self.income(source='Alquiler',kind='expense')
        with self.assertRaises(ValueError):
            link_movement(self.db,1,a,expense)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('INSERT INTO administrative_contact_movement VALUES(?,?,?)',(1,a,expense))
        self.assertEqual(contact_history(self.db,1,a)['movements'],[])

    def test_history_reuses_ledger_partial_correction_reversal_and_archive(self):
        a=save_contact(self.db,1,dict(name='Ficha Ficticia'))
        individual=self.income()
        financed=self.income(source='Prepaga',amount='40,20')
        other=self.income(source='Otro',amount='5,00')
        unrelated=self.income(concept='Sin ficha',amount='10,00')
        before=snapshot(self.db,1,'2020-01')[1]
        for movement in (individual,financed,other):
            link_movement(self.db,1,a,movement)
        link_movement(self.db,1,a,individual)
        self.assertEqual(snapshot(self.db,1,'2020-01')[1],before)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM administrative_contact_movement').fetchone()[0],3)
        self.assertEqual(contact_history(self.db,1,a)['pending'],dict(particular=10010,financiador=4020,otro=500))
        settle(self.db,1,get_movement(self.db,1,individual),2501,'2020-01-02','Pago')
        payment=self.db.execute('SELECT id FROM settlement WHERE movement=?',(individual,)).fetchone()[0]
        self.assertEqual(contact_history(self.db,1,a)['pending']['particular'],7509)
        revise_payment(self.db,1,individual,payment,'correct',dict(key='c1',version=0,note='Corrección ficticia',amount='30,01',day='2020-01-02'))
        self.assertEqual(contact_history(self.db,1,a)['pending']['particular'],7009)
        revise_payment(self.db,1,individual,payment,'reverse',dict(key='c2',version=1,note='Reversión ficticia'))
        result=contact_history(self.db,1,a)
        self.assertEqual(result['pending']['particular'],10010)
        row=next(r for r in result['movements'] if r['id']==individual)
        self.assertEqual([(r['version'],r['amount']) for r in row['payment_history']],[(0,2501),(1,3001),(2,None)])
        self.assertNotIn(unrelated,[r['id'] for r in result['movements']])
        archive_contact(self.db,1,a)
        self.assertEqual(contact_history(self.db,1,a)['pending'],result['pending'])
        with self.assertRaises(ValueError):
            link_movement(self.db,1,a,unrelated)
        self.db.commit()
        initialize(self.path)
        with closing(connect(self.path)) as fresh:
            self.assertEqual(contact_history(fresh,1,a)['movements'],result['movements'])
            self.assertEqual(fresh.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_atomic_link_and_audit_rollback(self):
        a=save_contact(self.db,1,dict(name='Ficha Ficticia'))
        movement=self.income()
        self.db.commit()
        with self.assertRaises(RuntimeError):
            with self.db:
                link_movement(self.db,1,a,movement)
                raise RuntimeError('Fallo sintético')
        self.assertEqual(contact_history(self.db,1,a)['movements'],[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit WHERE action='contact_link'").fetchone()[0],0)

    def test_relink_and_unlink_preserve_movements(self):
        a=save_contact(self.db,1,dict(name='Ficha A'))
        b=save_contact(self.db,1,dict(name='Ficha B'))
        movement=self.income()
        before=snapshot(self.db,1,'2020-01')[1]
        link_movement(self.db,1,a,movement)
        link_movement(self.db,1,b,movement)
        self.assertEqual(contact_history(self.db,1,a)['movements'],[])
        self.assertEqual(len(contact_history(self.db,1,b)['movements']),1)
        unlink_movement(self.db,1,a,movement)
        self.assertEqual(len(contact_history(self.db,1,b)['movements']),1)
        unlink_movement(self.db,1,b,movement)
        self.assertEqual(contact_history(self.db,1,b)['movements'],[])
        self.assertEqual(snapshot(self.db,1,'2020-01')[1],before)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM audit WHERE action LIKE ?',( 'contact_link',)).fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM audit WHERE action LIKE ?',( 'contact_unlink',)).fetchone()[0],1)

if __name__=='__main__':
    unittest.main()
