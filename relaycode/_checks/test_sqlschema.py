import unittest
from relaycode import sqlschema
class SchemaTests(unittest.TestCase):
    def test_required(self):
        schema=sqlschema.describe('sql="CREATE TABLE books (id INTEGER PRIMARY KEY, copies INTEGER NOT NULL CHECK (copies >= 0), title TEXT NOT NULL, x TEXT DEFAULT \'a,b\')"')
        self.assertEqual(schema['books']['copies'],'INTEGER NOT NULL CHECK (copies >= 0)')
        self.assertEqual(len(sqlschema.missing_columns('sql="INSERT INTO books (title) VALUES (?)"',schema)),1)
    def test_import(self):
        source='"doc"\nfrom __future__ import annotations\ndef f():\n    return sqlite3.IntegrityError\n'
        result=sqlschema.repair_import(source,"NameError: name 'sqlite3' is not defined")
        self.assertIn('annotations\nimport sqlite3',result)
        self.assertIsNone(sqlschema.repair_import(result,"NameError: name 'sqlite3' is not defined"))
    def test_no_guess(self):
        self.assertIsNone(sqlschema.repair_import('x=1',"NameError: name 'sqlite3' is not defined"))
