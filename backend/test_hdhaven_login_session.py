import threading, time, unittest
from unittest.mock import patch
from backend import hdhaven_login as hl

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
    def test_login_queue_single(self):
        active=0; peak=0; lock=threading.Lock()
        def fake(u,p):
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
