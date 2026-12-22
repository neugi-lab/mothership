"""RustXNG experimental loopback local search (PARTIAL, OFF)."""
import json, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from mothership_gateway.settings import SETTINGS_SCHEMA
from web_research import probe_rustxng_local

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body=json.dumps({"results":[{"title":"t","url":"https://example.com/","content":"c","engine":"wiby"}]}).encode()
        self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self,*a): pass

class RustXNG(unittest.TestCase):
    def test_setting_default_off_and_agpl_wording(self):
        self.assertFalse(SETTINGS_SCHEMA["experimental_searxng_local"]["default"])
        self.assertIn("RustXNG", SETTINGS_SCHEMA["experimental_searxng_local"]["label"])
        self.assertIn("AGPL", SETTINGS_SCHEMA["searxng_local_url"]["help"])
    def test_probe_loopback_fixture(self):
        srv=HTTPServer(("127.0.0.1",0),H); t=threading.Thread(target=srv.serve_forever,daemon=True); t.start()
        try:
            out=probe_rustxng_local(f"http://127.0.0.1:{srv.server_port}")
            self.assertTrue(out["ok"]); self.assertEqual(out["provider"],"rustxng_local"); self.assertEqual(out["engines"],["wiby"])
        finally: srv.shutdown()
    def test_probe_refuses_non_loopback(self):
        with self.assertRaises(Exception): probe_rustxng_local("https://example.com")
if __name__=="__main__": unittest.main()
