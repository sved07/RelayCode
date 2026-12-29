import io
import os
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock,patch
from relaycode import router as r
from relaycode.safety import redact
from test_relay import limit,answer

G="gemma-4-31b-it"
N="nvidia/nemotron-3-super-120b-a12b"
Q="qwen/qwen3.8-27b"
MSG=[dict(role="system",content="instructions"),dict(role="user",content="saved task")]


class Providers(unittest.TestCase):
    def setUp(self):
        for ctx in (redirect_stdout(io.StringIO()),patch.dict(os.environ,{
            **dict.fromkeys(r.KEYS.values(),""),
            "NVIDIA_API_KEY":"developer-key-for-nvidia",
            "GEMINI_API_KEY":"free-key-for-google"})):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__,None,None,None)
        self.tx=Mock()
        self.router=r.Router({},transport=self.tx,nvidia_free=True)

    def test_opt_in(self):
        router=r.Router({},transport=self.tx)
        router.refresh()
        self.tx.assert_not_called()
        self.assertFalse(router.routes)

    def test_discovery(self):
        self.tx.side_effect=lambda p:dict(data=[dict(id=m) for m in [N,G,"models/"+G,"gemini-pro","chat-only"]])
        self.router.refresh()
        self.assertEqual(self.router.routes,[("nvidia",N)])

    def test_google_removed(self):
        self.assertNotIn("google",r.KEYS)
        self.assertFalse(self.router.enabled("google"))
        self.assertFalse(list(r.eligible("google",[dict(id=G)])))
        self.router.routes=[("google",G)]
        self.assertIsNone(self.router.ask("code",MSG))
        self.tx.assert_not_called()

    def test_priced_and_inactive(self):
        for p,m in [("nvidia",N)]:
            rows=[dict(id=m,**meta) for meta in (dict(is_free=False),dict(paid_only=True),
                dict(pricing={"prompt":"0.01"}),dict(active=False),dict(output_modalities=["audio"]),dict(context_length=512))]
            self.assertFalse(list(r.eligible(p,rows)))

    def test_new_groq_model(self):
        self.assertEqual(list(r.eligible("groq",[dict(id=Q),dict(id="qwen/future"),dict(id="whisper")])),[Q])

    def test_free_alias(self):
        slug="qwen/new-name:free"
        row=dict(id=slug,pricing=dict(prompt="0",completion="0"),hugging_face_id="Qwen/Qwen3.8-27B")
        bad=[dict(row,id="other/name:free"),dict(row,id="qwen/new-name"),dict(row,pricing={}),
             dict(row,pricing=dict(prompt=0,completion=0,request=1)),dict(row,hugging_face_id="unknown")]
        self.assertEqual(list(r.eligible("openrouter",[row,*bad])),[slug])

    def test_free_routes(self):
        for m in (N,"z-ai/glm-5.3","nvidia/nemotron-3.5-lightning"):
            self.assertEqual(list(r.eligible("openrouter",[dict(id=m+":free",pricing=dict(prompt=0,completion=0))])),[m+":free"])

    def test_child_handoff(self):
        child=self.router.child()
        child.routes=[("nvidia",N),("openrouter","google/"+G+":free")]
        child.preferred["code"]=child.routes[0]
        self.tx.side_effect=[limit(),answer(action="done",text="finished")]
        self.assertEqual(json.loads(child.ask("code",MSG))["text"],"finished")
        self.assertGreater(self.router.wait("nvidia",N),0)
        self.assertEqual(self.router.wait("openrouter","google/"+G+":free"),0)
        self.assertEqual([c.args[0] for c in self.tx.call_args_list],["nvidia","openrouter"])
        sent=self.tx.call_args.args[1]["messages"]
        self.assertEqual(sent,MSG)
        self.assertEqual(self.tx.call_args.args[1]["provider"]["max_price"]["prompt"],0)
        self.assertEqual(MSG[0]["role"],"system")

    def test_nvidia_text_mode(self):
        self.router.routes=[("nvidia",r.BIG)]
        self.tx.return_value=answer(action="done")
        self.router.ask("code",MSG)
        data=self.tx.call_args.args[1]
        self.assertNotIn("tools",data)
        self.assertNotIn("reasoning_effort",data)
        self.assertEqual(data["messages"],MSG)

    def test_redaction(self):
        for key in ("NVIDIA_API_KEY","GEMINI_API_KEY"):
            self.assertEqual(redact(os.environ[key]),"[hidden]")
        for prefix in ("nvapi-","AIza"):
            self.assertEqual(redact(prefix+"A"*30),"[hidden]")

    def test_auth_isolation(self):
        for p,host in [("nvidia","integrate.api.nvidia.com/v1")]:
            for payload,suffix in [(None,"models"),({"model":N},"chat/completions")]:
                with patch.object(r.http,"build_opener") as opener:
                    response=opener.return_value.open.return_value.__enter__.return_value
                    response.read.return_value=b'{"data":[]}'
                    r.request(p,payload)
                    req=opener.return_value.open.call_args.args[0]
                    self.assertEqual(req.full_url,"https://"+host+"/"+suffix)
                    self.assertEqual(req.get_header("Authorization"),"Bearer "+os.environ[r.KEYS[p]])

    def test_provider_outage(self):
        os.environ["OPENROUTER_API_KEY"]="fixture"
        self.tx.side_effect=[OSError("offline"),dict(data=[dict(id=N)])]
        self.router.refresh()
        self.assertEqual(self.router.routes,[("nvidia",N)])
