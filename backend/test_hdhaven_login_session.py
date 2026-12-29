import threading, time, unittest
from unittest.mock import patch
from core.infra.channels import hdhaven_login as hl

class FakeContext:
    def __init__(self): self.closed=False
    def new_page(self): return object()
    def close(self): self.closed=True

class SessionTest(unittest.TestCase):
    def test_no_prewarm(self):
        self.assertFalse(hasattr(hl,'prewarm'))
    def test_release_after_run_and_queue(self):
        contexts=[]
        def fake_launch(**kw):
            c=FakeContext(); contexts.append(c); return c
        order=[]; active=0; peak=0; lock=threading.Lock()
        def cb(page):
            nonlocal active,peak
            with lock:
                active+=1; peak=max(peak,active)
            time.sleep(0.05)
            with lock: active-=1
            return 'ok'
        with patch.dict('sys.modules',{}), patch.object(hl,'_mount_turnstile_page',lambda p:None):
            import sys, types
            mod=types.ModuleType('cloakbrowser'); mod.launch_context=fake_launch
            with patch.dict(sys.modules,{'cloakbrowser':mod}):
                threads=[threading.Thread(target=lambda: order.append(hl._SESSION.run(cb,5))) for _ in range(3)]
                [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(order,['ok']*3)
        self.assertEqual(peak,1)
        self.assertEqual(len(contexts),3)
        self.assertTrue(all(c.closed for c in contexts))
        self.assertIsNone(hl._SESSION._context)
    def test_keep_open_preserves_browser_until_explicit_close(self):
        contexts=[]
        def fake_launch(**kw):
            context=FakeContext(); contexts.append(context); return context
        with patch.object(hl,"_mount_turnstile_page",lambda page:None):
            import sys, types
            mod=types.ModuleType("cloakbrowser"); mod.launch_context=fake_launch
            with patch.dict(sys.modules,{"cloakbrowser":mod}):
                result=hl._SESSION.run(lambda page:"token",5,keep_open=True)
                self.assertEqual(result,"token")
                self.assertFalse(contexts[-1].closed)
                self.assertIsNotNone(hl._SESSION._context)
                hl._SESSION.close()
        self.assertTrue(contexts[-1].closed)
        self.assertIsNone(hl._SESSION._context)

    def test_login_queue_single(self):
        active=0; peak=0; lock=threading.Lock()
        def fake(u,p,solver_url="",solver_key=""):
            nonlocal active,peak
            with lock: active+=1; peak=max(peak,active)
            time.sleep(0.05)
            with lock: active-=1
            return 'c'
        with patch.object(hl,'_login_sync_locked',fake):
            ts=[threading.Thread(target=lambda: hl._login_sync('u','p')) for _ in range(3)]
            [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(peak,1)
if __name__=='__main__': unittest.main()

class TurnstileGatewayTest(unittest.TestCase):
    def test_site_login_uses_chrome_impersonation_session_and_keeps_cookie(self):
        class Response:
            status_code=200
            def json(self): return {"success":True}
        class Cookies:
            def items(self): return [("hdh_session","session-value"),("other","value")]
        class Client:
            def __init__(self, **kwargs): self.kwargs=kwargs; self.cookies=Cookies(); self.posts=[]
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def post(self, url, **kwargs): self.posts.append((url,kwargs)); return Response()
        clients=[]
        def factory(**kwargs):
            client=Client(**kwargs); clients.append(client); return client
        old_site_key=hl._site_key
        try:
            hl._site_key="test-site-key"
            with patch.object(hl,"CurlSession",side_effect=factory), \
                 patch.object(hl,"_mint_turnstile_token",return_value="turnstile-token"), \
                 patch.object(hl._SESSION,"close") as close_browser:
                cookie=hl._login_sync_locked("user", "fake-pw")
                close_browser.assert_called_once()
        finally:
            hl._site_key=old_site_key
        self.assertTrue(cookie.startswith("hdh_session="))
        self.assertIn("; other=value", cookie)
        self.assertEqual(clients[0].kwargs["impersonate"],"chrome")
        self.assertEqual(clients[0].kwargs["headers"]["sec-ch-ua-mobile"],"?0")
        self.assertEqual(clients[0].posts[0][1]["json"]["turnstile_token"],"turnstile-token")

    def test_gateway_endpoint_requires_https_or_loopback(self):
        self.assertEqual(hl._solver_url("https://solver.example/"), "https://solver.example")
        self.assertEqual(hl._solver_url("http://127.0.0.1:8090"), "http://127.0.0.1:8090")
        with self.assertRaises(hl.HdhavenLoginError):
            hl._solver_url("http://solver.example")
        with self.assertRaises(hl.HdhavenLoginError):
            hl._solver_url("https://user@solver.example")

    def test_gateway_sync_endpoint_returns_token_without_launching_browser(self):
        class Response:
            def raise_for_status(self): pass
            def json(self): return {"token": "gateway-token"}
        class Client:
            def __init__(self, **kwargs): self.calls=[]
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def post(self, url, **kwargs):
                self.calls.append((url, kwargs))
                return Response()
        created=[]
        def client_factory(**kwargs):
            client=Client(**kwargs); created.append(client); return client
        with patch.object(hl.httpx, "Client", side_effect=client_factory), \
             patch.object(hl._SESSION, "run", side_effect=AssertionError("local browser should not run")):
            token=hl._mint_turnstile_token("site-key", "https://solver.example", "solver-secret")
        self.assertEqual(token,"gateway-token")
        url, request=created[0].calls[0]
        self.assertEqual(url,"https://solver.example/solve")
        self.assertEqual(request["headers"]["X-API-Key"],"solver-secret")
        self.assertEqual(request["json"]["sitekey"],"site-key")
        self.assertNotIn("username", request["json"])

    def test_gateway_create_task_flow_returns_ready_token(self):
        class Response:
            def __init__(self, payload): self.payload=payload
            def raise_for_status(self): pass
            def json(self): return self.payload
        class Client:
            def __init__(self, **kwargs): self.calls=[]
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def post(self, url, **kwargs):
                self.calls.append((url,kwargs))
                if url.endswith("/solve"):
                    return Response({})
                if url.endswith("/createTask"):
                    return Response({"taskId":"task-1"})
                return Response({"status":"ready","solution":{"token":"task-token"}})
        created=[]
        def client_factory(**kwargs):
            client=Client(**kwargs); created.append(client); return client
        with patch.object(hl.httpx,"Client",side_effect=client_factory), patch.object(time,"sleep"):
            token=hl._external_turnstile_token("site-key","https://solver.example","solver-key")
        self.assertEqual(token,"task-token")
        self.assertEqual([call[0].rsplit("/",1)[-1] for call in created[0].calls],["solve","createTask","getTaskResult"])
        self.assertEqual(created[0].calls[1][1]["json"]["clientKey"],"solver-key")

    def test_gateway_task_result_accepts_nested_solution(self):
        self.assertEqual(hl._solver_token_from_result({"status":"ready","solution":{"token":"task-token"}}),"task-token")
        self.assertEqual(hl._solver_token_from_result({"status":"ready","solution":"task-token"}),"task-token")

    def test_gateway_failure_falls_back_to_local_browser(self):
        with patch.object(hl, "_external_turnstile_token", return_value=""), \
             patch.object(hl._SESSION, "run", return_value="local-token") as run:
            token=hl._mint_turnstile_token("site-key", "https://solver.example", "")
        self.assertEqual(token,"local-token")
        run.assert_called_once()
