from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from webagy import companion, setup
from webagy.desktop import Controller
from webagy.guard import Fault, ROOT
from webagy.store import Store


CONNECTOR="synthetic-connector-1234567890-not-a-secret"
ZONE={"name":"example.com","id":"a"*32,"account":{"id":"b"*32}}
TOKEN="cf-test-token-not-a-real-credential-1234567890"


def reply(result,code=200):
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        status=code
        def read(self,*args):return json.dumps({"success":True,"result":result}).encode()
    return Response()


class Opener:
    def __init__(self,results):self.results=list(results);self.calls=[]
    def open(self,request,timeout):
        self.calls.append((request.method,request.full_url,request.data))
        result=self.results.pop(0)
        if isinstance(result,Exception):raise result
        return reply(result)


class SetupTests(unittest.TestCase):
    def setUp(self):
        (ROOT/"out").mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"out")
        self.base=Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_inspect_requires_covering_zone(self):
        opener=Opener([[ZONE],[]])
        plan=setup.inspect(TOKEN,"webagy.example.com",opener=opener)
        self.assertEqual(plan["hostname"],"webagy.example.com")
        self.assertEqual(len(opener.calls),2)
        self.assertEqual(opener.calls[1][1].split("name=")[1],"webagy.example.com")
        with self.assertRaises(Fault) as caught:
            setup.inspect(TOKEN,"webagy.other.org",opener=Opener([[ZONE]]))
        self.assertEqual(caught.exception.code,"CF_ZONE")

    def test_existing_dns_is_never_replaced(self):
        with self.assertRaises(Fault) as caught:
            setup.inspect(TOKEN,"webagy.example.com",opener=Opener([[ZONE],[{"id":"existing"}]]))
        self.assertEqual(caught.exception.code,"CF_DNS")

    def test_hostname_and_token_validation(self):
        for value in ("example.com/path","https://example.com","example.com:443","-bad.example.com"):
            with self.assertRaises(Fault):setup.hostname(value)
        for value in ("",TOKEN.encode(),"short"):
            with self.assertRaises(Fault):setup.token_value(value)

    def test_existing_local_configuration_is_protected(self):
        (self.base/"owner.json").write_text("{}",encoding="utf8")
        with self.assertRaises(Fault) as caught:
            setup.create(TOKEN,{"hostname":"webagy.example.com","zone":{**ZONE,"account_id":ZONE["account"]["id"]},"dns_clear":True},self.base)
        self.assertEqual(caught.exception.code,"CF_EXISTS")

    def test_successful_create_saves_dpapi_token_and_fixed_ingress(self):
        calls=[]
        created={"id":"11111111-2222-3333-4444-555555555555","token":CONNECTOR}
        record={"id":"c"*32,"name":"webagy.example.com"}
        def request(method,path,token,body=None,opener=None):
            calls.append((method,path,body))
            if method=="GET":return []
            if path.endswith("/cfd_tunnel"):return created
            if path.endswith("/configurations"):return {"id":created["id"]}
            if method=="POST":return record
            raise AssertionError(path)
        with patch("webagy.setup._request",request):
            result=setup.create(TOKEN,{"hostname":"webagy.example.com","zone":{**ZONE,"account_id":ZONE["account"]["id"]},"dns_clear":True},self.base)
        self.assertTrue(result["configured"])
        owner=json.loads((self.base/"owner.json").read_text())
        self.assertEqual(owner["origin"],"https://webagy.example.com")
        self.assertNotIn(TOKEN,(self.base/"owner.json").read_text())
        self.assertNotIn(TOKEN,(self.base/"cloudflared.yml").read_text())
        self.assertGreater((self.base/"tunnel.dpapi").stat().st_size,50)
        import win32crypt
        self.assertEqual(win32crypt.CryptUnprotectData((self.base/"tunnel.dpapi").read_bytes(),None,None,None,1)[1],CONNECTOR.encode())
        ingress=next(body["config"]["ingress"] for _,_,body in calls if body and "config" in body)
        self.assertEqual(ingress,[{"hostname":"webagy.example.com","service":"http://127.0.0.1:17843"},{"service":"http_status:404"}])
        self.assertIn("no-autoupdate: true",(self.base/"cloudflared.yml").read_text())

    def test_missing_or_repeated_connector_never_persists_api_key(self):
        for secret in (None,TOKEN):
            with patch("webagy.setup._request",side_effect=[[],{"id":"1"*36,"token":secret},{}]) as request:
                with self.assertRaises(Fault):
                    setup.create(TOKEN,{"hostname":"webagy.example.com","zone":{**ZONE,"account_id":ZONE["account"]["id"]},"dns_clear":True},self.base)
                self.assertEqual(request.call_args.args[0],"DELETE")
                self.assertFalse((self.base/"tunnel.dpapi").exists())

    def test_local_write_failure_removes_new_files_and_dns(self):
        responses=[[],{"id":"1"*36,"token":CONNECTOR},{},{"id":"c"*32,"name":"webagy.example.com"},{},{}]
        with patch("webagy.setup._request",side_effect=responses) as request,patch.object(Path,"rename",side_effect=OSError()):
            with self.assertRaises(Fault) as error:
                setup.create(TOKEN,{"hostname":"webagy.example.com","zone":{**ZONE,"account_id":ZONE["account"]["id"]},"dns_clear":True},self.base)
        self.assertEqual(error.exception.code,"CF_ROLLBACK")
        self.assertFalse(list(self.base.glob("*.tmp")))
        self.assertEqual([c.args[0] for c in request.call_args_list[-2:]],["DELETE","DELETE"])

    def test_failed_dns_rolls_back_remote_and_local_state(self):
        deleted=[]
        def request(method,path,token,body=None,opener=None):
            if method=="GET":return []
            if path.endswith("/cfd_tunnel") and method=="POST":return {"id":"11111111-2222-3333-4444-555555555555","token":CONNECTOR}
            if path.endswith("/configurations"):return {}
            if path.endswith("/dns_records") and method=="POST":raise Fault("CF_FAILED","injected")
            if method=="DELETE":deleted.append(path);return {}
            raise AssertionError((method,path))
        with patch("webagy.setup._request",request):
            with self.assertRaises(Fault) as caught:
                setup.create(TOKEN,{"hostname":"webagy.example.com","zone":{**ZONE,"account_id":ZONE["account"]["id"]},"dns_clear":True},self.base)
        self.assertEqual(caught.exception.code,"CF_ROLLBACK")
        self.assertTrue(any("cfd_tunnel" in p for p in deleted))
        self.assertFalse((self.base/"owner.json").exists())
        self.assertFalse((self.base/"tunnel.dpapi").exists())

    def test_http_errors_do_not_echo_response_or_token(self):
        def error(*args,**kwargs):
            raise urllib.error.HTTPError("https://api.cloudflare.com",403,TOKEN,{},None)
        with patch("urllib.request.OpenerDirector.open",error):
            with self.assertRaises(Fault) as caught:setup.inspect(TOKEN,"webagy.example.com")
        self.assertNotIn(TOKEN,caught.exception.message)

    def test_preview_is_bound_to_token_and_plan(self):
        plan={"hostname":"webagy.example.com","zone":ZONE,"dns_clear":True}
        bundle=setup.verified_plan(plan,TOKEN)
        self.assertNotIn(TOKEN,json.dumps(bundle))
        self.assertEqual(setup.preview_verified(bundle,TOKEN),plan)
        changed=dict(plan);changed["hostname"]="other.example.com"
        with self.assertRaises(Fault):setup.preview_verified({**bundle,"plan":changed},TOKEN)
        with self.assertRaises(Fault):setup.preview_verified(bundle,TOKEN+"x")

    def test_async_controller_does_not_return_secret(self):
        controller=Controller(Store(self.base))
        def ready():controller.setup_busy=False;return {"ready":True,"hostname":"webagy.example.com","zone":"example.com"}
        with patch("webagy.setup.inspect",return_value={"hostname":"webagy.example.com","zone":ZONE}), \
             patch("webagy.setup.verified_plan",return_value={"plan":{},"proof":"x"}), \
             patch("webagy.desktop.threading.Thread",side_effect=lambda target,**kw:type("T",(),{"start":lambda self:target()})()):
            result=controller.handle("setup-preview",{"token":TOKEN,"hostname":"webagy.example.com"})
        self.assertTrue(result["busy"])
        self.assertNotIn(TOKEN,json.dumps(controller.setup_result))
        with self.assertRaises(Fault):controller.handle("setup-create",{"token":TOKEN,"hostname":"webagy.example.com","confirm":False})

    def test_native_manifest_is_checked_without_registration(self):
        manifest=ROOT/"local.webagy.companion.json"
        self.assertEqual(setup.prepare_installer_native(manifest),str(manifest))
        self.assertEqual(companion.KEY,r"Software\Google\Chrome\NativeMessagingHosts\local.webagy.companion")


if __name__=="__main__":
    unittest.main()
