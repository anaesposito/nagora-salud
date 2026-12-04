import unittest
import test_app
from test_app import Client


class AdministrativeContactApiTests(unittest.TestCase):
    setUp=test_app.NagoraTests.setUp
    tearDown=test_app.NagoraTests.tearDown
    state=test_app.NagoraTests.state
    movement=test_app.NagoraTests.movement

    def test_authenticated_search_history_and_no_duplicate_financial_records(self):
        self.client.call('/api/contacts',{'name':'Álvaro Ficticio','key':'same-create'})
        self.client.call('/api/contacts',{'name':'Álvaro Ficticio','key':'same-create'})
        contacts=self.client.call('/api/contacts?q=%C3%81LVARO')['contacts']
        self.assertEqual(len(contacts),1)
        contact=contacts[0]['id']
        path=f'/api/contacts/{contact}'
        movement=self.movement(amount='100,10')
        ledger=self.state()
        self.assertEqual(self.client.call(path)['available_movements'][0]['id'],movement)
        self.client.call(path+'/link',{'movement':movement})
        result=self.client.call(path)
        self.assertEqual(result['pending'],{'particular':10010,'financiador':0,'otro':0})
        self.assertEqual(result['movements'][0]['id'],movement)
        self.assertEqual(result['available_movements'],[])
        self.assertEqual(self.state(),ledger)
        payment_path=f'/api/movements/{movement}'
        self.client.call(payment_path+'/settle',{'amount':'25,01','day':self.when,'reason':'Pago'})
        result=self.client.call(path)
        self.assertEqual(result['pending']['particular'],7509)
        payment=result['movements'][0]['settlements'][0]['id']
        self.client.call(payment_path+f'/payments/{payment}/reverse',{'version':0,'note':'Reversión ficticia'})
        self.assertEqual(self.client.call(path)['pending']['particular'],10010)
        another=Client(self.server)
        another.call('/api/login',self.credentials)
        self.assertEqual(another.call(path),self.client.call(path))
        self.client.call(path+'/archive',{})
        self.assertEqual(self.client.call('/api/contacts')['contacts'],[])
        self.assertEqual(self.client.call('/api/contacts?archived=1')['contacts'][0]['archived'],1)
        self.assertEqual(self.client.call(path)['pending']['particular'],10010)
        self.client.call(path+'/restore',{})
        self.assertEqual(self.client.call('/api/contacts')['contacts'][0]['archived'],0)
        self.client.call(path+'/unlink',{'movement':movement})
        self.assertEqual(self.client.call(path)['movements'],[])
        self.assertEqual(self.state()['records'][0]['id'],movement)

    def test_isolation_csrf_and_payload_validation(self):
        self.client.call('/api/contacts',{'contact':'a@example.test'})
        contact=self.client.call('/api/contacts')['contacts'][0]['id']
        path=f'/api/contacts/{contact}'
        movement=self.movement()
        guest=Client(self.server)
        guest.call('/api/contacts',expected=401)
        guest.call(path,expected=401)
        other=Client(self.server)
        other.call('/api/register',dict(self.credentials,email='other@example.test'))
        other.call('/api/contacts',{'name':'Otro'})
        other_id=other.call('/api/contacts')['contacts'][0]['id']
        self.assertEqual(other.call('/api/contacts?q=a%40example.test')['contacts'],[])
        other.call(path,expected=404)
        other.call(path+'/edit',{'name':'Intrusión'},expected=404)
        other.call(path+'/archive',{},expected=404)
        other.call(f'/api/contacts/{other_id}/link',{'movement':movement},expected=404)
        self.client.call(path+'/link',{'movement':movement},origin='https://example.test',expected=403)
        self.client.call(path+'/edit',{'name':'Nuevo','diagnosis':'No'},expected=400)
        self.client.call('/api/contacts',{'name':'','contact':''},expected=400)
        self.client.call(path+'/link',{'movement':True},expected=400)
        self.client.call(path+'/link',{'movement':movement})
        self.client.call('/api/contacts',{'name':'Segunda ficha'})
        second=next(c['id'] for c in self.client.call('/api/contacts')['contacts'] if c['name']=='Segunda ficha')
        self.client.call(f'/api/contacts/{second}/link',{'movement':movement},expected=400)
        self.assertEqual(self.client.call(path)['movements'][0]['id'],movement)

if __name__=='__main__':
    unittest.main()
