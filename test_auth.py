import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import auth_server


class AuthServerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.sent = []
        self.db_path = Path(self.td.name) / "users.sqlite3"
        self.srv = auth_server.create_auth_server(
            self.db_path,
            host="127.0.0.1",
            port=0,
            send_fn=lambda email, code: self.sent.append((email, code)),
            secure_cookie=False,
        )
        self.port = self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(self.srv.server_close)

    def _req(self, method, path, body=None, cookie=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8")), resp.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8")), e.headers.get("Set-Cookie")
            finally:
                e.close()

    def test_full_otp_login_watchlist_and_merge_flow(self):
        st, d, _ = self._req("GET", "/api/user/health")
        self.assertEqual((st, d["status"]), (200, "ok"))

        st, d, _ = self._req("GET", "/api/user/me")
        self.assertEqual(st, 200)
        self.assertFalse(d["authenticated"])

        # Send code
        st, d, _ = self._req("POST", "/api/user/send-code", {"email": "Investor@Example.com"})
        self.assertEqual(st, 200)
        self.assertEqual(len(self.sent), 1)
        email, code = self.sent[0]
        self.assertEqual(email, "investor@example.com")
        self.assertEqual(len(code), 6)

        # Cooldown blocks immediate resend
        st2, _, _ = self._req("POST", "/api/user/send-code", {"email": "investor@example.com"})
        self.assertEqual(st2, 400)

        # Wrong code fails
        st_bad, _, _ = self._req("POST", "/api/user/verify-code", {"email": "investor@example.com", "code": "000000"})
        self.assertEqual(st_bad, 400)

        # Correct code logs in and sets HttpOnly session cookie
        st_ok, d_ok, set_cookie = self._req("POST", "/api/user/verify-code", {"email": "investor@example.com", "code": code})
        self.assertEqual(st_ok, 200)
        self.assertTrue(d_ok["authenticated"])
        self.assertIn("atlas_session=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        cookie_kv = set_cookie.split(";", 1)[0]

        # Watchlist upsert + merge
        st_w, d_w, _ = self._req("PUT", "/api/user/watchlist", {"project_id": "p1", "watched": True, "note": "约聊"}, cookie=cookie_kv)
        self.assertEqual(st_w, 200)
        self.assertIn("p1", d_w["watchlist"])

        st_m, d_m, _ = self._req(
            "POST",
            "/api/user/watchlist/merge",
            {"items": [{"project_id": "p2", "watched": True, "note": "本地"}, {"project_id": "p1", "watched": True, "note": ""}]},
            cookie=cookie_kv,
        )
        self.assertEqual(st_m, 200)
        self.assertEqual(set(d_m["watchlist"].keys()), {"p1", "p2"})
        self.assertEqual(d_m["watchlist"]["p1"]["note"], "约聊")

        # Unwatch p1
        st_u, d_u, _ = self._req("PUT", "/api/user/watchlist", {"project_id": "p1", "watched": False}, cookie=cookie_kv)
        self.assertEqual(st_u, 200)
        self.assertEqual(set(d_u["watchlist"].keys()), {"p2"})

        # Update display_name and verify in /api/user/me
        st_pr, d_pr, _ = self._req("POST", "/api/user/profile", {"display_name": "Lucas"}, cookie=cookie_kv)
        self.assertEqual(st_pr, 200)
        self.assertEqual(d_pr["display_name"], "Lucas")
        st_me1, d_me1, _ = self._req("GET", "/api/user/me", cookie=cookie_kv)
        self.assertEqual(st_me1, 200)
        self.assertEqual(d_me1["display_name"], "Lucas")

        # Submit user feedback (both logged-in and guest)
        st_fb, d_fb, _ = self._req("POST", "/api/user/feedback", {"message": "希望机构追踪增加按轮次筛选", "page_view": "investors"}, cookie=cookie_kv)
        self.assertEqual(st_fb, 200)
        self.assertTrue(d_fb["ok"])

        # Logout clears session
        st_lo, _, _ = self._req("POST", "/api/user/logout", {}, cookie=cookie_kv)
        self.assertEqual(st_lo, 200)
        st_me, d_me, _ = self._req("GET", "/api/user/me", cookie=cookie_kv)
        self.assertEqual(st_me, 200)
        self.assertFalse(d_me["authenticated"])


if __name__ == "__main__":
    unittest.main()
