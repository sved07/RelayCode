import os
import sys
import unittest
from unittest.mock import patch
import test_recovery
from relaycode.safety import command,redact
from relaycode.project import Project


class Safety(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_sensitive_names(self):
        for path in ("id_ed25519","cert.pfx","src/Secrets.yaml","test.env.local","bad\nname.py","data/credentials.json"):
            with self.assertRaises(ValueError):self.p.path(path)

    def test_hard_link(self):
        f=self.root/"safe.txt"
        f.write_text("original")
        os.link(f,self.root/"alias.txt")
        with self.assertRaises(ValueError):self.p.path("alias.txt")

    def test_commands(self):
        for argv in (["rm","x"],["/bin/sh","-c","true"],["git","clean","-f"],["cat","id_rsa"],
                     ["git","reset","--hard"],["sudo","true"],["cat","../outside"],["cat","/outside"],
                     ["find",".","-delete"],["cat",".env"]):
            with self.assertRaises(ValueError):command(argv)
        command([sys.executable,"-m","unittest","-v"])
        command(["git","diff"])

    def test_blocks_before_approval(self):
        self.p.state["mode"]="code"
        with self.assertRaises(ValueError):
            self.p.tool(dict(action="run",argv=["rm","example"]),lambda _:self.fail("unexpected prompt"))

    def test_outbound(self):
        with patch.dict(os.environ,{"HF_TOKEN":"local-test-value"}):
            self.tx.return_value=test_recovery.plain("ok")
            self.r.ask("code",[dict(role="user",content="data local-test-value")],agent=False)
            self.assertNotIn("local-test-value",str(self.tx.call_args))
            self.assertIn("[hidden]",str(self.tx.call_args))

    def test_key_block(self):
        self.assertEqual(redact("-----BEGIN PRIVATE KEY-----\nexample\n-----END PRIVATE KEY-----"),"[hidden]")
        self.assertEqual(redact("Bearer "+"A"*24),"[hidden]")

    def test_protected_edits(self):
        self.p.state["mode"]="code"
        with patch.dict(os.environ,{"HF_TOKEN":"local-test-value"}):
            with self.assertRaises(ValueError):
                self.p.tool(dict(action="create_file",path="copy.txt",content="local-test-value"),lambda _:True)
        self.assertFalse((self.root/"copy.txt").exists())

    def test_linked_session(self):
        home=self.root/"another"
        home.mkdir()
        (home/"sessions.db").symlink_to(self.home/"sessions.db")
        with self.assertRaises(ValueError):Project(self.root,home)

    def test_clean_child(self):
        self.p.state["mode"]="code"
        with patch.dict(os.environ,{"HF_TOKEN":"local-test-value"}):
            result=self.p.tool(dict(action="run",argv=[sys.executable,"-c","import os;print(os.getenv('HF_TOKEN'))"]),lambda _:True)
        self.assertTrue(result.endswith("None\n"))
