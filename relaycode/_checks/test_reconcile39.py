import unittest
from relaycode import httpcheck, httprepair, testintent

ROUTER="""from service import checkout_book, update_book, return_book
import sqlite3
def handle_request(request):
    method,parts,payload=request
    try:
        if parts == ['checkout'] and method == 'POST':
            result=checkout_book(int(payload['book_id']), int(payload['borrower_id']), str(payload['due_date']))
            return {'status':201,'body':result}
        if parts == ['return'] and method == 'POST':
            result=return_book(int(payload['loan_id']))
            return {'status':200,'body':result}
        if method == 'PUT':
            result=update_book(book_id,payload)
    except ValueError:
        return {'status':400}
"""
SERVICE="""import sqlite3
def checkout_book(book_id,borrower_id,due_date):
    if not book_id: raise sqlite3.IntegrityError('Book not found')
    if not borrower_id: raise sqlite3.IntegrityError('Borrower not found')
    return {'loan_id':book_id}
def return_book(loan_id):return loan_id
def update_book(book_id,payload):raise ValueError('Book not found')
"""
class Local(unittest.TestCase):
    def setUp(self):
        self.files={"router.py":ROUTER,"service.py":SERVICE}
        self.saved=dict(plan=httpcheck.library(),results=["bad"]*18)

    def test_alias(self):
        changes,_=httprepair.propose(self.files,self.saved)
        self.assertEqual(set(changes),{"router.py"})
        new=changes["router.py"]
        self.assertIn("['checkout']",new)
        self.assertIn("['loans']",new)
        self.assertIn("return_book(int(parts[1]))",new)
        self.assertIn("raise KeyError",new)
        self.assertIn("result['loan_id']",new)
        self.assertFalse(httprepair.propose({**self.files,**changes},self.saved)[0])

    def test_no_pin(self):
        self.assertFalse(httprepair.propose(self.files,None)[0])

    def test_clean(self):
        self.saved["results"]=[""]*18
        self.assertFalse(httprepair.propose(self.files,self.saved)[0])

    def test_custom(self):
        self.saved["plan"]["env"]="OTHER_DB_PATH"
        self.assertFalse(httprepair.propose(self.files,self.saved)[0])

    def test_missing_service(self):
        del self.files["service.py"]
        self.assertFalse(httprepair.propose(self.files,self.saved)[0])

    def test_service_mismatch(self):
        self.files["service.py"]=SERVICE.replace("loan_id","record_id")
        self.assertFalse(httprepair.propose(self.files,self.saved)[0])

    def test_warning(self):
        source="""import unittest, sqlite3
class Case(unittest.TestCase):
    def test_create(self):self.key=3
    def test_read(self):
        with self.assertRaises(sqlite3.Row):getattr(self,"key",None)
"""
        warnings=testintent.warnings({"test_case.py":source})
        self.assertEqual(len(warnings),2)
        fixed=source.replace("test_create","setUp").replace("sqlite3.Row","ValueError")
        self.assertEqual(testintent.warnings({"test_case.py":fixed}),[])
