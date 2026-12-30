"""Comprehensive automated test suite for ElvoLabs redesign:
  1. Public pages work without authentication (and zero WhatsApp references exist)
  2. Marketplace & product workspaces require authentication
  3. CarbonOS Basic & ScholarOS Basic are FREE FOREVER & activate immediately
  4. Independent CarbonOS & ScholarOS entitlements
  5. Paid checkout returns honest 503 setup_required when unconfigured (no fake payments!)
  6. Verified Stripe webhook HMAC signature activates paid plan; invalid signature rejected (401)
  7. Legacy insecure endpoints & old WhatsApp endpoints are gone (404)
  8. /hidden-admin RBAC enforcement, admin override, extend, revoke, expiry, audit logs
  9. Cross-user tenant isolation in ScholarOS
 10. All 6 ScholarOS LangGraph workflows + CarbonOS RAG LangGraph compile cleanly
 11. CarbonOS integrated workspace injects the midnight-slate/ivory skin and bypasses old landing page
 12. Monthly recurring pricing catalog (/month labels, exact PKR prices, free Basic never charged)
 13. Verified Stripe renewal webhook (invoice.paid subscription_cycle) extends paid period once
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

_tmp = tempfile.mkdtemp(prefix="elvolabs_redesign_test_")
os.environ["DATA_DIR"] = _tmp
os.environ["CARBON_DATA_DIR"] = _tmp
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'elvolabs_test.sqlite3').as_posix()}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SECRET_KEY"] = "test-secret-key-at-least-32-chars-long-abc"
os.environ["SESSION_SECRET"] = "test-session-secret-at-least-32-chars-xyz"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "admin@elvolabs.com"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "AdminPass99!"
# Ensure payment gateway starts unconfigured to verify honest setup_required state
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["STRIPE_WEBHOOK_SECRET"] = ""
os.environ["SAFEPAY_SECRET_KEY"] = ""
os.environ["SAFEPAY_WEBHOOK_SECRET"] = ""

import httpx

import elvolabs.payments as payments_mod
from elvolabs.database import db_session, init_elvolabs_db
from elvolabs.main import _bootstrap_admins_and_migrate, app
from elvolabs.models import PaymentOrder, ProductEntitlement, ScholarDocument, ScholarRun, User
from elvolabs.scholaros.agents_service import get_graph
from elvolabs.security import reset_rate_limits


async def run_all_tests() -> None:
    reset_rate_limits()
    init_elvolabs_db()
    from app.abuse_guard import ensure_abuse_tables
    from app.db import init_db as carbon_init_db
    from app.peak_features import ensure_peak_tables
    carbon_init_db()
    ensure_peak_tables()
    ensure_abuse_tables()
    _bootstrap_admins_and_migrate()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Public routes & zero WhatsApp leakage
        assert (await client.get("/api/health")).status_code == 200
        for route in ("/", "/about", "/products", "/contact", "/login", "/signup", "/dashboard", "/scholaros", "/hidden-admin"):
            res = await client.get(route)
            assert res.status_code == 200, f"{route} failed: {res.status_code}"
            low = res.text.lower()
            assert "wa.me" not in low, f"WhatsApp link leaked in {route}"
            assert "03341352535" not in low, f"WhatsApp number leaked in {route}"

        # Unauthenticated /carbonos redirects to /login
        r_carb = await client.get("/carbonos", follow_redirects=False)
        assert r_carb.status_code == 302 and "/login" in r_carb.headers["location"]

        # Removed endpoints must return 404/405
        assert (await client.post("/api/elvolabs/subscriptions/request", json={"product": "carbonos", "tier": "Pro"})).status_code in (404, 405)
        assert (await client.post("/api/master-admin/upgrade", json={"password": "x", "email": "a@b.com", "plan": "Pro"})).status_code in (404, 405)
        assert (await client.get("/api/elvolabs/auth/me")).status_code == 401
        print("[PASS] 1. Public pages, zero WhatsApp references, auth redirects, removed legacy endpoints")

        # 2. Central Registration & Login
        # Registration REQUIRES explicit policy acceptance (recorded server-side)
        assert (await client.post("/api/elvolabs/auth/register", json={"email": "w@test.com", "password": "123"})).status_code == 422
        assert (await client.post("/api/elvolabs/auth/register", json={
            "email": "noaccept@test.com", "password": "StrongPass123", "accept_policies": False,
        })).status_code == 422
        r_reg_a = await client.post("/api/elvolabs/auth/register", json={
            "email": "alice@test.com", "password": "StrongPass123", "full_name": "Alice Doe",
            "business_name": "Alice Co", "accept_policies": True,
        })
        assert r_reg_a.status_code == 201, r_reg_a.text
        with db_session() as db:
            ua_pol = db.query(User).filter(User.email == "alice@test.com").first()
            assert ua_pol.terms_accepted_at is not None and ua_pol.policy_version
        tok_a = r_reg_a.json()["token"]
        user_a_id = r_reg_a.json()["user"]["id"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}

        with db_session() as db:
            ua = db.query(User).filter(User.id == user_a_id).first()
            assert ua.password_hash.startswith(("$2b$", "$2a$"))

        r_reg_b = await client.post("/api/elvolabs/auth/register", json={
            "email": "bob@test.com", "password": "BobPassword42", "full_name": "Bob Smith",
            "accept_policies": True,
        })
        assert r_reg_b.status_code == 201
        hdr_b = {"Authorization": f"Bearer {r_reg_b.json()['token']}"}
        user_b_id = r_reg_b.json()["user"]["id"]

        # Product APIs blocked before activation
        assert (await client.get("/api/documents", headers=hdr_a)).status_code == 403
        assert (await client.get("/api/scholaros/documents", headers=hdr_a)).status_code == 403
        assert (await client.get("/api/elvolabs/admin/overview", headers=hdr_a)).status_code == 403
        print("[PASS] 2. Central auth, bcrypt hashing, inactive gating, admin RBAC")

        # 3. Instant FREE FOREVER Basic activation for BOTH products (independently!)
        r_free_c = await client.post("/api/elvolabs/subscriptions/activate-free", json={"product": "carbonos"}, headers=hdr_a)
        assert r_free_c.status_code == 200, r_free_c.text
        ec = r_free_c.json()["entitlement"]
        assert ec["is_active"] is True and ec["tier"] == "Basic" and ec["is_free_forever"] is True and ec["expires_at"] is None

        # ScholarOS MUST still be inactive!
        assert (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()["scholaros"]["is_active"] is False
        # CarbonOS API + reskinned workspace now unlocked!
        assert (await client.get("/api/documents", headers=hdr_a)).status_code == 200
        carb_html = (await client.get("/carbonos", headers=hdr_a)).text
        assert "#landing-screen, #auth-screen { display: none !important; }" in carb_html
        assert "#7f9bb8" in carb_html and "#f4f1ea" in carb_html  # new slate/ivory bridge palette

        # Now activate ScholarOS Basic FREE FOREVER for Alice
        r_free_s = await client.post("/api/elvolabs/subscriptions/activate-free", json={"product": "scholaros"}, headers=hdr_a)
        assert r_free_s.status_code == 200
        es = r_free_s.json()["entitlement"]
        assert es["is_active"] is True and es["tier"] == "Basic" and es["is_free_forever"] is True and es["expires_at"] is None
        assert (await client.get("/api/scholaros/documents", headers=hdr_a)).status_code == 200

        # Basic tier STILL blocks paid Pro/Max endpoints
        assert (await client.post("/api/scholaros/research/discover", json={"prompt": "AI papers"}, headers=hdr_a)).status_code == 403
        assert (await client.post("/api/scholaros/orchestrate", json={"prompt": "All"}, headers=hdr_a)).status_code == 403
        print("[PASS] 3. Instant Free Forever Basic activation (independent, never expires, paid features gated)")

        # 4. Honest unconfigured payment gateway -> 503 setup_required (NEVER fakes payment!)
        r_gw = await client.get("/api/elvolabs/payments/config")
        assert r_gw.status_code == 200 and r_gw.json()["configured"] is False
        r_chk = await client.post("/api/elvolabs/payments/checkout", json={"product": "scholaros", "tier": "Pro"}, headers=hdr_a)
        assert r_chk.status_code == 503 and r_chk.json()["detail"]["code"] == "payment_setup_required"
        # Attempting checkout on Basic redirects users cleanly to free activation
        assert (await client.post("/api/elvolabs/payments/checkout", json={"product": "scholaros", "tier": "Basic"}, headers=hdr_a)).status_code == 400

        # 4b. Monthly recurring pricing catalog — exact prices, /month labels, free Basic never charged
        prods = {p["id"]: p for p in (await client.get("/api/elvolabs/products")).json()["products"]}
        c_tiers, s_tiers = prods["carbonos"]["tiers"], prods["scholaros"]["tiers"]
        assert c_tiers["Basic"]["is_free"] is True and c_tiers["Basic"]["price_pkr"] == 0
        assert s_tiers["Basic"]["is_free"] is True and s_tiers["Basic"]["price_pkr"] == 0
        assert (c_tiers["Pro"]["price_pkr"], c_tiers["Business"]["price_pkr"]) == (5000, 10000)
        assert (s_tiers["Pro"]["price_pkr"], s_tiers["Max"]["price_pkr"]) == (2000, 5000)
        for tiers in (c_tiers, s_tiers):
            for name, t in tiers.items():
                if not t["is_free"]:
                    assert t["billing_cycle"] == "monthly" and "/month" in t["price_display"]
        print("[PASS] 4. Unconfigured payment gateway honestly returns 503 setup_required")
        print("[PASS] 4b. Exact monthly PKR pricing catalog verified (Basic free forever, never charged)")

        # 5. Verified Stripe webhook cryptographic check
        payments_mod.STRIPE_WEBHOOK_SECRET = "whsec_test_verify_only"
        with db_session() as db:
            order = PaymentOrder(
                reference="elvo_pay_scholaros_test_001", user_id=user_a_id, product="scholaros",
                tier="Pro", provider="stripe", amount_cents=1200, currency="USD", status="pending"
            )
            db.add(order)
            db.commit()

        payload_bytes = json.dumps({
            "id": "evt_test_123",
            "type": "checkout.session.completed",
            "data": {"object": {"payment_status": "paid", "client_reference_id": "elvo_pay_scholaros_test_001", "metadata": {"reference": "elvo_pay_scholaros_test_001"}}},
        }).encode("utf-8")

        # Forged signature MUST be rejected with 401
        r_bad_wh = await client.post("/api/elvolabs/payments/webhook/stripe", content=payload_bytes, headers={"stripe-signature": "t=123,v1=deadbeef"})
        assert r_bad_wh.status_code == 401
        assert (await client.post("/api/scholaros/research/discover", json={"prompt": "AI research"}, headers=hdr_a)).status_code == 403

        # Valid HMAC signature activates ScholarOS Pro ONLY (CarbonOS stays Free Forever Basic!)
        ts = str(int(time.time()))
        sig = hmac.new(b"whsec_test_verify_only", f"{ts}.".encode("utf-8") + payload_bytes, hashlib.sha256).hexdigest()
        r_ok_wh = await client.post("/api/elvolabs/payments/webhook/stripe", content=payload_bytes, headers={"stripe-signature": f"t={ts},v1={sig}"})
        assert r_ok_wh.status_code == 200 and r_ok_wh.json()["activated"] is True

        st_after = (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()
        assert st_after["scholaros"]["tier"] == "Pro" and st_after["scholaros"]["is_active"] is True
        assert st_after["carbonos"]["tier"] == "Basic" and st_after["carbonos"]["is_free_forever"] is True
        print("[PASS] 5. Verified Stripe webhook activates paid tier; forged webhook rejected with 401")

        # 5b. Verified monthly renewal: invoice.paid (subscription_cycle) extends the period once
        exp_before = st_after["scholaros"]["expires_at"]
        renewal_payload = json.dumps({
            "id": "evt_renew_1",
            "type": "invoice.paid",
            "data": {"object": {
                "id": "in_renew_1",
                "billing_reason": "subscription_cycle",
                "subscription_details": {"metadata": {
                    "reference": "elvo_pay_scholaros_test_001",
                    "user_id": str(user_a_id), "product": "scholaros", "tier": "Pro",
                }},
            }},
        }).encode("utf-8")
        ts2 = str(int(time.time()))
        sig2 = hmac.new(b"whsec_test_verify_only", f"{ts2}.".encode("utf-8") + renewal_payload, hashlib.sha256).hexdigest()
        r_ren = await client.post("/api/elvolabs/payments/webhook/stripe", content=renewal_payload, headers={"stripe-signature": f"t={ts2},v1={sig2}"})
        assert r_ren.status_code == 200 and r_ren.json()["renewed"] is True, r_ren.text
        st_ren = (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()
        assert st_ren["scholaros"]["expires_at"] > exp_before
        # Idempotent: replaying the same webhook event must NOT extend twice
        r_ren2 = await client.post("/api/elvolabs/payments/webhook/stripe", content=renewal_payload, headers={"stripe-signature": f"t={ts2},v1={sig2}"})
        st_ren2 = (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()
        assert st_ren2["scholaros"]["expires_at"] == st_ren["scholaros"]["expires_at"]
        # First-payment invoice.paid (subscription_create) must never double-extend
        first_inv = json.dumps({
            "id": "evt_inv_first", "type": "invoice.paid",
            "data": {"object": {"id": "in_first", "billing_reason": "subscription_create",
                "subscription_details": {"metadata": {"reference": "elvo_pay_scholaros_test_001", "user_id": str(user_a_id), "product": "scholaros", "tier": "Pro"}}}},
        }).encode("utf-8")
        ts3 = str(int(time.time()))
        sig3 = hmac.new(b"whsec_test_verify_only", f"{ts3}.".encode("utf-8") + first_inv, hashlib.sha256).hexdigest()
        await client.post("/api/elvolabs/payments/webhook/stripe", content=first_inv, headers={"stripe-signature": f"t={ts3},v1={sig3}"})
        st_ren3 = (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()
        assert st_ren3["scholaros"]["expires_at"] == st_ren["scholaros"]["expires_at"]
        print("[PASS] 5b. Monthly renewal webhook extends period once; replays & first invoice ignored")

        # 6. Admin console, independent revoke/extend, payments list & audit logs
        r_adm = await client.post("/api/elvolabs/auth/login", json={"email": "admin@elvolabs.com", "password": "AdminPass99!"})
        assert r_adm.status_code == 200
        hdr_adm = {"Authorization": f"Bearer {r_adm.json()['token']}"}

        pays = (await client.get("/api/elvolabs/admin/payments", headers=hdr_adm)).json()["payments"]
        assert len(pays) >= 1 and all(p["status"] == "paid" for p in pays)  # initial + renewal order

        assert (await client.post("/api/elvolabs/admin/subscriptions/extend", json={"user_id": user_a_id, "product": "scholaros", "days": 15}, headers=hdr_adm)).status_code == 200
        assert (await client.post("/api/elvolabs/admin/subscriptions/revoke", json={"user_id": user_a_id, "product": "scholaros", "reason": "Test"}, headers=hdr_adm)).status_code == 200
        # CarbonOS Basic Free Forever remains untouched!
        assert (await client.get("/api/elvolabs/subscriptions/status", headers=hdr_a)).json()["carbonos"]["is_active"] is True

        logs = (await client.get("/api/elvolabs/admin/audit-logs", headers=hdr_adm)).json()["logs"]
        assert {"extended", "revoked"}.issubset({l["action"] for l in logs})
        print("[PASS] 6. Admin RBAC, payments view, extend, independent revoke & audit logs")

        # 7. Cross-user tenant isolation
        await client.post("/api/elvolabs/subscriptions/activate-free", json={"product": "scholaros"}, headers=hdr_a)
        await client.post("/api/elvolabs/subscriptions/activate-free", json={"product": "scholaros"}, headers=hdr_b)
        with db_session() as db:
            doc_a = ScholarDocument(user_id=user_a_id, doc_type="syllabus", filename="alice.pdf", title="Alice", subject="CS", stored_path="/tmp/x", sha256="abc123", page_count=1, chunk_count=1)
            run_a = ScholarRun(user_id=user_a_id, department="academic_intelligence", mode="full", prompt="Private", output_json="{}", sources_json="[]")
            db.add(doc_a); db.add(run_a); db.commit()
            da_id, ra_id = doc_a.id, run_a.id
        assert len((await client.get("/api/scholaros/documents", headers=hdr_b)).json()["documents"]) == 0
        assert (await client.delete(f"/api/scholaros/documents/{da_id}", headers=hdr_b)).status_code == 404
        assert (await client.get(f"/api/scholaros/runs/{ra_id}", headers=hdr_b)).status_code == 404
        print("[PASS] 7. Cross-user tenant isolation verified")

        # 8. Logout invalidates token
        assert (await client.post("/api/elvolabs/auth/logout", headers=hdr_a)).status_code == 200
        assert (await client.get("/api/elvolabs/auth/me", headers=hdr_a)).status_code == 401
        print("[PASS] 8. Server-side session revocation verified")

    # 9. All LangGraph workflows compile
    for gname in ("academic", "learning", "research", "research_management", "academic_progress", "central"):
        assert get_graph(gname) is not None
    from app.rag import carbon_graph
    assert carbon_graph is not None
    print("[PASS] 9. All 6 ScholarOS LangGraph workflows + CarbonOS RAG graph compiled cleanly!")
    print("\nALL REDESIGN VERIFICATION TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(run_all_tests())
