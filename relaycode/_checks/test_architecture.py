import unittest
from relaycode import architecture as arch, linkage, focused

class Architecture(unittest.TestCase):
    def test_incomplete_plan(self):
        jobs={"a.py":dict(exports=["read"],needs=[]),"b.py":dict(needs=["a.py"],requires={"a.py":["write"]})}
        with self.assertRaises(ValueError): arch.plan(jobs,[])
        jobs["a.py"]["exports"].append("write")
        arch.plan(jobs,[])
    def test_coverage(self):
        self.assertEqual(len(arch.gaps({"a.py":dict(exports=["read","write"])},{"a.py":"def read(): pass"})),2)
    def test_ownership(self):
        issues=["shop.py imports missing storage.set_stock","shop.py calls missing storage.surprise"]
        src={"storage.py":"sql='CREATE TABLE stock(item,value)'"}
        self.assertEqual(arch.additions(issues,src,{"storage.py":{}}),{"storage.py":{"set_stock"}})
    def test_forward(self):
        files={"store.py":"def rows(*,city=None): return city\ndef export(*,sort=None): return rows(city=None)",
               "shop.py":"from store import export\nexport(city='Austin')"}
        issues,_=linkage.inspect_files(files)
        self.assertFalse(arch.forward(files,issues))
        files["store.py"]="def rows(*,city=None,sort=None): return city\ndef export(*,sort=None): return rows(sort=sort)"
        fixed=arch.forward(files,issues)
        self.assertIn("city=city",fixed["store.py"])
    def test_mapping(self):
        files={"shapes.py":'''from dataclasses import dataclass
@dataclass
class Score:
    """margin: points - penalty"""
    points:int
    penalty:int
    margin:int''',"rank.py":"from shapes import Score\ndef score(a,b): return Score(total_points=a,total_penalty=b,net=a-b)"}
        self.assertIn("margin=a - b",linkage.inspect_files(files)[1]["rank.py"])
        files["rank.py"]=files["rank.py"].replace("a-b","a+b")
        self.assertFalse(linkage.inspect_files(files)[1])
    def test_append(self):
        raw=focused.block("Here is the code.\n```python\ndef read(): return 3\n```\nDone")
        self.assertIn("def read",arch.append_api("x=1",raw,["read"]))
        with self.assertRaises(ValueError): arch.append_api("x=1",raw,["write"])
