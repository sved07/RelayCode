import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch
from relaycode import credentials as c, router, safety
from relaycode.__main__ import main

SECRET = "opaque-synthetic-value"

def args(**kwargs):
    return SimpleNamespace(**dict(dict(groq_free=False, nvidia_free=False, no_keyring=False), **kwargs))


class Credentials(unittest.TestCase):
    def setUp(self):
        self.data = {}
        self.store = Mock()
        self.store.get_password.side_effect = lambda s, a: self.data.get((s, a))
        self.store.set_password.side_effect = lambda s, a, v: self.data.__setitem__((s, a), v)
        self.store.delete_password.side_effect = lambda s, a: self.data.pop((s, a))
        self.log = io.StringIO()
        for ctx in (redirect_stdout(self.log), patch.dict(os.environ,dict.fromkeys(c.KEYS.values(),"")),
                    patch.object(c,"native_store",return_value=self.store),
                    patch.object(sys.stdin,"isatty",return_value=True),
                    patch.object(self.log,"isatty",return_value=True)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__,None,None,None)
        c.load()

    def tearDown(self):
        c.load(True)
        c._flags.clear()
        self.assertNotIn(SECRET,self.log.getvalue())

    def cli(self,*parts):
        with patch.object(sys,"argv",["relaycode",*parts]):
            main()

    def test_first_launch(self):
        with patch("builtins.input",side_effect=["y","1 3","y","y"]),patch.object(c,"hidden",return_value=SECRET):
            c.start(args(),wizard=True)
        flags=args()
        c.start(flags)
        self.assertTrue(flags.groq_free and flags.nvidia_free)
        self.assertEqual(c.token("groq"),SECRET)
        self.assertFalse(os.getenv("GROQ_API_KEY"))
        self.assertEqual(len(self.data),2)

    def test_config(self):
        c.save("hf",SECRET)
        for action,expected in [("disable",""),("enable",SECRET)]:
            with patch("builtins.input",side_effect=[action,"hf"]):
                self.cli("config")
            c.load()
            self.assertEqual(c.token("hf"),expected)

    def test_setup_and_logout(self):
        with patch.object(c.getpass,"getpass",return_value=SECRET):
            self.cli("setup","hf")
        with patch("builtins.input",return_value="y"):
            self.cli("logout","hf")
        self.assertFalse(self.data)
        self.assertFalse(c.token("hf"))

    def test_import_environment(self):
        os.environ["GROQ_API_KEY"]=SECRET
        with patch("builtins.input",side_effect=["y","y"]):
            self.cli("setup","groq")
        os.environ["GROQ_API_KEY"]="different-account"
        flags=args()
        c.start(flags)
        self.assertEqual(c.token("groq"),"different-account")
        self.assertFalse(flags.groq_free)
        self.assertNotIn(SECRET,safety.redact(SECRET))

    def test_decline_flags(self):
        with patch.object(c,"yes",return_value=False):
            self.assertFalse(c.save("nvidia",SECRET))
        self.assertFalse(self.data)

    def test_auth(self):
        c.save("openrouter",SECRET)
        with patch.object(router.http,"build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value=b'{"data":[]}'
            router.request("openrouter")
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header("Authorization"),"Bearer "+SECRET)
        self.assertEqual(safety.outbound({"text":SECRET}),{"text":"[hidden]"})

    def test_bypass(self):
        c.save("hf",SECRET)
        c.native_store.reset_mock()
        c.start(args(no_keyring=True),wizard=True)
        c.native_store.assert_not_called()
        self.assertFalse(c.token("hf"))

    def test_no_store(self):
        c.native_store.return_value=None
        os.environ["HF_TOKEN"]=SECRET
        c.start(args())
        self.assertEqual(c.token("hf"),SECRET)
        with patch.object(c,"hidden") as hidden:
            self.assertFalse(c.manage("setup","hf"))
            hidden.assert_not_called()

    def test_unreadable(self):
        self.store.get_password.side_effect=RuntimeError(SECRET)
        c.load()
        self.assertFalse(c.save("hf",SECRET))
        self.store.set_password.assert_not_called()

    def test_store_failure(self):
        self.store.set_password.side_effect=RuntimeError(SECRET)
        self.assertFalse(c.save("openrouter",SECRET))
        self.assertFalse(c.token("openrouter"))

    def test_delete_failure(self):
        c.save("hf",SECRET)
        self.store.delete_password.side_effect=RuntimeError(SECRET)
        self.assertFalse(c.remove("hf"))
        self.assertEqual(c.token("hf"),SECRET)

    def test_noninteractive(self):
        with patch.object(sys.stdin,"isatty",return_value=False),patch("builtins.input") as prompt:
            c.start(args(),wizard=True)
            self.assertFalse(c.manage("setup"))
            prompt.assert_not_called()

    def test_no_echo_fallback(self):
        with patch.object(c.getpass,"getpass",side_effect=c.getpass.GetPassWarning()):
            self.assertFalse(c.manage("setup","hf"))
        self.assertFalse(self.data)

    def test_logout_all(self):
        for p in ("hf","openrouter"):
            c.save(p,SECRET)
        with patch.object(c,"yes",return_value=True):
            self.cli("logout","all")
        self.assertFalse(self.data)

    def test_probe_scope(self):
        self.store.reset_mock()
        c.start(args(),only="hf")
        self.store.get_password.assert_called_once_with(c.service("hf"),c.ACCOUNT)

    def test_offline(self):
        c.native_store.reset_mock()
        self.cli("--benchmark","list")
        c.native_store.assert_not_called()

    def test_project_isolation_and_keys_command(self):
        import tempfile
        from pathlib import Path
        from relaycode.__main__ import Agent
        from relaycode.project import Project
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = Project(root, root/".local")
            try:
                r = router.Router({},transport=Mock(return_value={"data":[]}))
                project.state["mode"]="code"
                agent = Agent(project,r,lambda _:True)
                with patch("builtins.input",side_effect=["/keys","setup","openrouter","/exit"]), \
                        patch.object(c,"hidden",return_value=SECRET):
                    agent.loop()
                self.assertEqual(c.token("openrouter"),SECRET)
                self.assertNotIn(SECRET,project.memory())
                self.assertNotIn(SECRET,str(project.db.execute("SELECT * FROM sessions").fetchall()))
                os.environ["HF_TOKEN"]=SECRET
                with patch("relaycode.project.subprocess.run",return_value=SimpleNamespace(stdout=b"",returncode=0)) as run:
                    project.tool(dict(action="run",argv=["python3","--version"]),lambda _:True)
                self.assertFalse(set(c.KEYS.values()).intersection(run.call_args.kwargs["env"]))
            finally:
                project.db.close()

    def test_decline_replacement(self):
        c.save("openrouter",SECRET)
        with patch.object(c,"yes",return_value=False),patch.object(c,"hidden") as prompt:
            self.cli("setup","openrouter")
            prompt.assert_not_called()
        self.assertEqual(c.token("openrouter"),SECRET)
