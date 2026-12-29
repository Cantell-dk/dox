import os
import sqlite3
import time
import unittest
from unittest.mock import patch, Mock
from datetime import datetime
import hashlib
import hmac
import json
import secrets

import billing
import payments
import server
import server_render
import uniconta_integration


class PaymentsTest(unittest.TestCase):
    def setUp(self):
        conn=sqlite3.connect(":memory:")
        conn.row_factory=sqlite3.Row
        self.addCleanup(conn.close)
        self.db=server.Database(conn)
        db=self.db
        for sql in ("CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT,email TEXT,role TEXT)",
                    "CREATE TABLE teams(owner_id INTEGER PRIMARY KEY,name TEXT)",
                    "CREATE TABLE team_members(user_id INTEGER,team_id INTEGER)",
                    "CREATE TABLE police_users(user_id INTEGER PRIMARY KEY)"):
            db.execute(sql)
        db.execute("INSERT INTO users VALUES (1,'Eksisterende','legacy@example.com','user')")
        billing.init(db)
        payments.init(db)
        for n in range(2,7):
            db.execute("INSERT INTO users VALUES (?,?,?,'user')",(n,"Ny",f"new{n}@example.com"))
        db.execute("UPDATE users SET role='admin' WHERE id=4")
        db.execute("INSERT INTO police_users VALUES (3)")
        billing.set_pilot(db,5,True)
        db.commit()

    def user(self,id):
        return {"id":id,"role":"user","police":False,"email":f"new{id}@example.com"}

    def test_free_legacy_pilot_admin_police_and_future_accounts(self):
        db=self.db
        billing.init(db)
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1"}):
            for uid,profile in ((1,"existing"),(3,"politi"),(4,"administrator"),(5,"pilot")):
                billing.configure_account(db,billing.scope(db,uid),"paused")
                self.assertEqual(billing.current(db,self.user(uid))["freeProfile"],profile)
                billing.record_final(db,self.user(uid),uid,secrets.token_hex(16),False)
            self.assertEqual(billing.current(db,self.user(2))["mode"],"pending")
            with self.assertRaises(billing.LimitError):
                billing.record_final(db,self.user(2),2,secrets.token_hex(16),False)
            billing.set_pilot(db,5,False)
            self.assertFalse(billing.current(db,self.user(5))["exempt"])
            self.assertTrue(billing.current(db,self.user(1))["exempt"])

    def order(self,plan="single",method="card"):
        data={"planId":plan,"quantity":1,"requestId":secrets.token_hex(16),"paymentMethod":method,
              "company":"Test ApS","invoiceEmail":"test@example.com","cvr":"12345678"}
        billing.request_order(self.db,self.user(2),data)
        return payments.order_by_id(self.db,data["requestId"])

    def test_stripe_signed_event_idempotent(self):
        secret="whsec_test"
        stamp=int(time.time())
        order=self.order()
        self.db.execute("INSERT INTO billing_checkouts(order_id,session_id,created) VALUES (?,?,?)",(order["id"],"cs_test_abc",stamp))
        event={"id":"evt_test_1","livemode":False,"type":"checkout.session.completed","data":{"object":{
            "id":"cs_test_abc","metadata":{"dox_order":order["id"]},"client_reference_id":order["id"],
            "currency":"dkk","amount_subtotal":order["price_ore"],"mode":"payment","payment_status":"paid",
            "payment_intent":"pi_test_abc","customer_details":{"address":{"country":"DK"}}}}}
        raw=json.dumps(event).encode()
        sig=hmac.new(secret.encode(),str(stamp).encode()+b"."+raw,hashlib.sha256).hexdigest()
        with self.assertRaises(ValueError): payments.verified_event(raw+b" ",f"t={stamp},v1={sig}",secret)
        with self.assertRaises(ValueError): payments.verified_event(raw,f"t={stamp},v1={sig}",secret,now=stamp+301)
        with patch.dict(os.environ,{"CANTELL_STRIPE_MODE":"test"}):
            for _ in range(2):
                payments.apply_stripe_event(self.db,payments.verified_event(raw,f"t={stamp},v1={sig}",secret))
            event["id"]="evt_test_duplicate"
            payments.apply_stripe_event(self.db,event)
        self.assertEqual(billing.current(self.db,self.user(2))["creditBalance"],1)
        self.assertEqual(payments.order_by_id(self.db,order["id"])["payment_state"],"paid")

    def test_stripe_subscription_renewal_requires_receipt(self):
        order=self.order("basis")
        start=int(time.time())-10
        end=start+30*86400
        self.db.execute("INSERT INTO billing_checkouts(order_id,created) VALUES (?,?)",(order["id"],start))
        event={"id":"evt_sub_1","livemode":False,"type":"invoice.paid","data":{"object":{
            "id":"in_test_1","subscription":"sub_test_1","subscription_details":{"metadata":{"dox_order":order["id"]}},
            "paid":True,"status":"paid","currency":"dkk","amount_paid":order["price_ore"],
            "customer_address":{"country":"DK"},"lines":{"data":[{"amount":order["price_ore"],"period":{"start":start,"end":end}}]}}}}
        with patch.dict(os.environ,{"CANTELL_STRIPE_MODE":"test","CANTELL_COMMERCIAL_ENABLED":"1"}):
            self.assertEqual(billing.current(self.db,self.user(2))["mode"],"pending")
            payments.apply_stripe_event(self.db,event)
            self.assertEqual(billing.current(self.db,self.user(2))["remaining"],10)
            billing.record_final(self.db,self.user(2),2,secrets.token_hex(16),False)
            self.assertEqual(billing.current(self.db,self.user(2))["remaining"],9)
            with patch.object(billing,"now",return_value=end+1):
                self.assertEqual(billing.current(self.db,self.user(2))["remaining"],0)
                event["id"]="evt_sub_2"
                event["data"]["object"]["id"]="in_test_2"
                event["data"]["object"]["lines"]["data"][0]["period"]={"start":end,"end":end+30*86400}
                payments.apply_stripe_event(self.db,event)
                self.assertEqual(billing.current(self.db,self.user(2))["remaining"],10)

    def test_invoicing_entitlement_requires_verified_receipt(self):
        order=self.order("basis","invoice")
        period=billing.billing_month()[0]
        self.db.execute("INSERT INTO billing_invoice_details VALUES (?,?,?,?)",(order["id"],"Testvej 1","1234","Testby"))
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_UNICONTA_ITEM_MAP":'{"basis":"TEST-BASIS"}'}),patch.object(uniconta_integration,"ready",return_value=True):
            with self.assertRaises(ValueError):
                billing.resolve_order(self.db,{"action":"approve","id":order["id"]})
            uniconta_integration.queue(self.db,order["id"])
            uniconta_integration.queue(self.db,order["id"])
            self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_invoice_jobs").fetchone()["n"],1)
            self.assertEqual(billing.current(self.db,self.user(2))["mode"],"pending")
            start,end=uniconta_integration.monthly_bounds(period)
            payments.activate(self.db,order,"uniconta","test-invoice-1",start,end)
            self.assertEqual(billing.current(self.db,self.user(2))["remaining"],10)
            self.assertEqual(payments.order_by_id(self.db,order["id"])["payment_state"],"invoiced")

    def test_uniconta_distinct_item_for_every_plan(self):
        mapping={plan[0]:"TEST-"+str(i) for i,plan in enumerate(billing.DEFAULT_PLANS)}
        env={"CANTELL_UNICONTA_ITEM_MAP":json.dumps(mapping),"CANTELL_UNICONTA_ITEM_GROUP":"TEST-GROUP"}
        with patch.dict(os.environ,env):
            for plan_id,item in mapping.items():
                api=Mock()
                api.query.return_value=[{"Item":item,"Blocked":False,"ItemType":"Service","Group":"TEST-GROUP"}]
                with patch.object(uniconta_integration,"ensure_debtor",side_effect=ValueError("test stop")):
                    with self.assertRaisesRegex(ValueError,"test stop"):
                        uniconta_integration.invoice(api,{"plan_id":plan_id},{},{})
                api.query.assert_called_once_with("InvItemClient",Item=item)
                api.post.assert_not_called()
            api=Mock()
            with self.assertRaises(ValueError):
                uniconta_integration.invoice(api,{"plan_id":"unmapped"},{},{})
            api.query.assert_not_called()
            api.post.assert_not_called()
            api=Mock()
            api.query.return_value=[{"Item":mapping["basis"],"Blocked":False,"ItemType":"Service","Group":"WRONG"}]
            with self.assertRaises(ValueError):
                uniconta_integration.invoice(api,{"plan_id":"basis"},{},{})
            api.post.assert_not_called()
        for invalid in ("", "[]", '{"basis":123}', '{"basis":"A","erhverv":"A"}'):
            with patch.dict(os.environ,{"CANTELL_UNICONTA_ITEM_MAP":invalid}):
                with self.assertRaises(ValueError):
                    uniconta_integration.item_for_plan("basis")

    def test_material_document_identity(self):
        before=json.dumps({"sender":"A","recipient":"B","rows":[{"id":"1090-1","amount":"50"}],"issuerName":"X"})
        after=json.dumps({"issuerName":"Y","rows":[{"amount":"50","id":"1090-1"}],"recipient":"B","sender":"A"})
        self.assertEqual(server_render.fingerprint(before,"adr"),server_render.fingerprint(after,"adr"))
        self.assertNotEqual(server_render.fingerprint(before,"adr"),server_render.fingerprint(after.replace('"50"','"60"'),"adr"))
