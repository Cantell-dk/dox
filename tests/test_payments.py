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
from contextlib import contextmanager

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
            "currency":"dkk","amount_subtotal":order["price_ore"],"amount_total":payments.expected_gross(order),
            "total_details":{"amount_tax":payments.expected_gross(order)-order["price_ore"]},"mode":"payment","payment_status":"paid",
            "payment_intent":"pi_test_abc","customer_details":{"name":"Test","email":"test@example.com",
                "address":{"country":"DK","line1":"Testvej 1","postal_code":"1234","city":"Testby"}}}}}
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
        jobs=self.db.execute("SELECT * FROM billing_sales_order_jobs").fetchall()
        self.assertEqual(len(jobs),1)
        self.assertEqual((jobs[0]["source"],jobs[0]["receipt"],jobs[0]["state"]),("stripe","pi_test_abc","queued"))

    def test_stripe_subscription_renewal_requires_receipt(self):
        order=self.order("basis")
        start=int(time.time())-10
        end=start+30*86400
        self.db.execute("INSERT INTO billing_checkouts(order_id,created) VALUES (?,?)",(order["id"],start))
        event={"id":"evt_sub_1","livemode":False,"type":"invoice.paid","data":{"object":{
            "id":"in_test_1","subscription":"sub_test_1","subscription_details":{"metadata":{"dox_order":order["id"]}},
            "paid":True,"status":"paid","currency":"dkk","amount_paid":payments.expected_gross(order),
            "subtotal":order["price_ore"],"total":payments.expected_gross(order),
            "customer_name":"Test","customer_email":"test@example.com",
            "customer_address":{"country":"DK","line1":"Testvej 1","postal_code":"1234","city":"Testby"},
            "lines":{"data":[{"amount":order["price_ore"],"period":{"start":start,"end":end}}]}}}}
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
        self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_sales_order_jobs WHERE source='stripe'").fetchone()["n"],2)

    def test_invoice_access_activates_on_confirmed_sales_order(self):
        order=self.order("basis","invoice")
        period=billing.billing_month()[0]
        self.db.execute("INSERT INTO billing_invoice_details VALUES (?,?,?,?)",(order["id"],"Testvej 1","1234","Testby"))
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_UNICONTA_ITEM_MAP":'{"basis":"TEST-BASIS"}'}),patch.object(uniconta_integration,"ready",return_value=True):
            with self.assertRaises(ValueError):
                billing.resolve_order(self.db,{"action":"approve","id":order["id"]})
            uniconta_integration.queue(self.db,order["id"])
            uniconta_integration.queue(self.db,order["id"])
            self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_sales_order_jobs").fetchone()["n"],1)
            self.assertEqual(billing.current(self.db,self.user(2))["mode"],"pending")
            self.db.commit()
            @contextmanager
            def database():
                with self.db.connection:
                    yield self.db
            with patch.object(uniconta_integration,"API",return_value=Mock()),patch.object(uniconta_integration,"sales_order",return_value=("TEST-CUSTOMER","987")) as sale:
                self.assertTrue(uniconta_integration.process_one(database,order["id"]))
                self.assertFalse(uniconta_integration.process_one(database,order["id"]))
                sale.assert_called_once()
            self.assertEqual(billing.current(self.db,self.user(2))["remaining"],10)
            self.assertEqual(payments.order_by_id(self.db,order["id"])["payment_state"],"ordered")
            self.assertEqual(self.db.execute("SELECT sales_order_number FROM billing_sales_order_jobs").fetchone()["sales_order_number"],"987")

    def test_uniconta_distinct_item_for_every_plan(self):
        mapping={plan[0]:"TEST-"+str(i) for i,plan in enumerate(billing.DEFAULT_PLANS)}
        env={"CANTELL_UNICONTA_ITEM_MAP":json.dumps(mapping),"CANTELL_UNICONTA_ITEM_GROUP":"TEST-GROUP"}
        with patch.dict(os.environ,env):
            for plan_id,item in mapping.items():
                api=Mock()
                api.query.return_value=[{"Item":item,"Blocked":False,"ItemType":"Service","Group":"TEST-GROUP"}]
                with patch.object(uniconta_integration,"ensure_debtor",side_effect=ValueError("test stop")):
                    with self.assertRaisesRegex(ValueError,"test stop"):
                        uniconta_integration.sales_order(api,{"plan_id":plan_id},{},{})
                api.query.assert_called_once_with("InvItemClient",Item=item)
                api.post.assert_not_called()
            api=Mock()
            with self.assertRaises(ValueError):
                uniconta_integration.sales_order(api,{"plan_id":"unmapped"},{},{})
            api.query.assert_not_called()
            api.post.assert_not_called()
            api=Mock()
            api.query.return_value=[{"Item":mapping["basis"],"Blocked":False,"ItemType":"Service","Group":"WRONG"}]
            with self.assertRaises(ValueError):
                uniconta_integration.sales_order(api,{"plan_id":"basis"},{},{})
            api.post.assert_not_called()
        for invalid in ("", "[]", '{"basis":123}', '{"basis":"A","erhverv":"A"}'):
            with patch.dict(os.environ,{"CANTELL_UNICONTA_ITEM_MAP":invalid}):
                with self.assertRaises(ValueError):
                    uniconta_integration.item_for_plan("basis")

    def test_uniconta_sales_only_and_paid_marking(self):
        order=dict(self.order())
        job={"id":"a"*32,"source":"stripe","receipt":"pi_paid_123","period":"single"}
        api=Mock()
        ref="DOX-ST-"+job["id"]
        details={"name":"Test","email":"test@example.com","address":"Testvej 1","postcode":"1234","city":"Testby"}
        api.query.side_effect=[[{"Item":"TEST-SINGLE","Blocked":False,"ItemType":"Service","Group":"TEST"}],
                               [],[{"Remark":ref,"Account":"D1","OrderNumber":456}],
                               [{"Item":"TEST-SINGLE","Qty":1,"Price":49,"Discount":0,"DiscountPct":0,
                                 "Text":"BETALT VIA STRIPE pi_paid_123"}]]
        with patch.dict(os.environ,{"CANTELL_UNICONTA_ITEM_MAP":'{"single":"TEST-SINGLE"}',"CANTELL_UNICONTA_ITEM_GROUP":"TEST"}),patch.object(uniconta_integration,"ensure_debtor",return_value="D1"):
            self.assertEqual(uniconta_integration.sales_order(api,order,details,job),("D1","456"))
        path,body=api.post.call_args.args
        self.assertEqual(path,"Crud/InsertMasterAndDetails/DebtorOrderClient/DebtorOrderLineClient")
        self.assertEqual(api.post.call_count,1)
        self.assertIn("BETALT VIA STRIPE",body["Details"][0]["Text"])
        self.assertIn(job["receipt"],body["Details"][0]["Text"])
        # A future caller cannot accidentally reintroduce automatic posting.
        with patch.object(uniconta_integration,"http") as http:
            instance=object.__new__(uniconta_integration.API)
            with self.assertRaises(ValueError): instance.post("Invoice/GenerateDebtorInvoice",{})
            http.assert_not_called()

    def test_launch_grandfathers_every_prelaunch_account_once(self):
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_GRANDFATHER_ON_LAUNCH":"1"}):
            billing.init(self.db)
            self.assertEqual(billing.free_profile(self.db,2),"existing")
            self.db.execute("INSERT INTO users VALUES (7,'Efter lancering','later@example.com','user')")
            billing.init(self.db)
            self.assertIsNone(billing.free_profile(self.db,7))

    def test_customer_invoice_request_returns_active_access_without_admin(self):
        @contextmanager
        def database():
            with self.db.connection:
                yield self.db
        handler=object.__new__(server.Handler)
        handler.user=Mock(return_value=self.user(2))
        handler.server=Mock(origin="https://example.com")
        handler.json=Mock()
        request={"action":"request","planId":"basis","quantity":1,"paymentMethod":"invoice",
                 "requestId":secrets.token_hex(16),"acceptOrder":True,"company":"Test ApS",
                 "cvr":"12345678","invoiceEmail":"test@example.com","address":"Testvej 1",
                 "postcode":"1234","city":"Testby"}
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_UNICONTA_ITEM_MAP":'{"basis":"TEST-BASIS"}'}),patch.object(server,"database",database),patch.object(uniconta_integration,"ready",return_value=True),patch.object(uniconta_integration,"API",return_value=Mock()),patch.object(uniconta_integration,"sales_order",return_value=("TEST-CUSTOMER","987")) as sale:
            handler.post("/api/billing",request)
            code,body=handler.json.call_args.args
            self.assertEqual(code,200)
            self.assertEqual(body["account"]["remaining"],10)
            self.assertEqual(body["orders"][0]["payment_state"],"ordered")
            handler.post("/api/billing",request)
            sale.assert_called_once()
            self.assertEqual(handler.json.call_args.args[1]["account"]["remaining"],10)

    def test_card_checkout_persists_billing_info_and_uses_it_for_sales_order(self):
        @contextmanager
        def database():
            with self.db.connection:
                yield self.db
        handler=object.__new__(server.Handler)
        handler.user=Mock(return_value=self.user(2))
        handler.server=Mock(origin="https://example.com")
        handler.json=Mock()
        req={"action":"request","planId":"single","quantity":2,"paymentMethod":"card",
             "requestId":secrets.token_hex(16),"acceptOrder":True,"company":"Test ApS",
             "cvr":"12345678","invoiceEmail":"billing@example.com","address":"Fakturavej 2",
             "postcode":"1234","city":"Fakturaby","country":"DK","reference":"PO-1"}
        with patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_STRIPE_MODE":"test","CANTELL_STRIPE_TAX_RATE_ID":"txr_test"}),patch.object(server,"database",database),patch.object(uniconta_integration,"ready",return_value=True),patch.object(payments,"stripe_ready",return_value=True),patch.object(payments,"stripe_api",return_value={"id":"cs_test_123","url":"https://checkout.stripe.com/test"}) as stripe:
            for invalid in ({**req,"address":""},{**req,"company":""},{**req,"invoiceEmail":""},{**req,"country":"SE"},{**req,"postcode":"123"}):
                with self.assertRaises(ValueError):
                    handler.post("/api/billing",invalid)
            self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_orders").fetchone()["n"],0)
            handler.post("/api/billing",req)
            handler.post("/api/billing",req)
            with self.assertRaisesRegex(ValueError,"anden fakturaadresse"):
                handler.post("/api/billing",{**req,"address":"Anden vej"})
            with self.assertRaisesRegex(ValueError,"andre oplysninger"):
                handler.post("/api/billing",{**req,"quantity":3})
            saved=self.db.execute("SELECT * FROM billing_invoice_details WHERE order_id=?",(req["requestId"],)).fetchone()
            self.assertEqual((saved["address"],saved["postcode"],saved["city"]),("Fakturavej 2","1234","Fakturaby"))
            self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_orders").fetchone()["n"],1)
            self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM billing_sales_order_jobs").fetchone()["n"],0)
            handler.post("/api/billing",{"action":"checkout","id":req["requestId"]})
            self.assertEqual(stripe.call_args.args[1]["customer_email"],"billing@example.com")
            self.assertEqual(stripe.call_args.args[1]["billing_address_collection"],"required")
            order=payments.order_by_id(self.db,req["requestId"])
            event={"id":"evt_card_checkout_test","livemode":False,"type":"checkout.session.completed","data":{"object":{
                "id":"cs_test_123","metadata":{"dox_order":order["id"]},"client_reference_id":order["id"],
                "currency":"dkk","amount_subtotal":9800,"amount_total":12250,"total_details":{"amount_tax":2450},
                "mode":"payment","payment_status":"paid","payment_intent":"pi_test_checkout",
                "customer_details":{"name":"Cardholder","email":"holder@example.com","address":{"country":"DK","line1":"Kortvej 3","postal_code":"4321","city":"Kortby"}}}}}
            payments.apply_stripe_event(self.db,event)
            job=self.db.execute("SELECT * FROM billing_sales_order_jobs").fetchone()
            self.assertEqual((job["state"],job["name"],job["email"],job["address"],job["postcode"],job["city"]),
                             ("queued","Test ApS","billing@example.com","Fakturavej 2","1234","Fakturaby"))
            self.assertEqual(billing.current(self.db,self.user(2))["creditBalance"],2)

    def test_calendar_card_proration_and_direct_cancellation(self):
        from datetime import timezone
        start=int(datetime(2027,1,16,12,tzinfo=timezone.utc).timestamp())
        _,end=billing.calendar_bounds(start,True)
        db=self.db
        with patch.object(billing,"now",return_value=start),patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_STRIPE_MODE":"test","CANTELL_STRIPE_TAX_RATE_ID":"txr_test"}):
            order=self.order("basis")
            with patch.object(payments,"stripe_ready",return_value=True),patch.object(payments,"stripe_api",return_value={"id":"cs_test_cal","url":"https://checkout.stripe.com/test"}) as stripe:
                payments.checkout_start(db,self.user(2),order["id"],"https://example.com")
                fields=stripe.call_args.args[1]
                self.assertEqual(fields["subscription_data[billing_cycle_anchor]"],str(end))
                self.assertEqual(fields["subscription_data[proration_behavior]"],"create_prorations")
            amount=billing.prorated_ore(order["price_ore"],start,True)
            self.assertEqual(amount,9950)
            gross=payments.expected_gross(order,amount)
            event={"id":"evt_cal_first","livemode":False,"type":"invoice.paid","data":{"object":{
                "id":"in_cal_first","subscription":"sub_cal_1","customer":"cus_cal_1","subscription_details":{"metadata":{"dox_order":order["id"]}},
                "paid":True,"status":"paid","currency":"dkk","amount_paid":gross,"subtotal":amount,"total":gross,
                "customer_name":"Test","customer_email":"test@example.com","customer_address":{"country":"DK","line1":"Testvej 1","postal_code":"1234","city":"Testby"},
                "lines":{"data":[{"amount":amount,"quantity":1,"proration":True,"price":{"unit_amount":19900,"currency":"dkk","recurring":{"interval":"month"}},"period":{"start":start,"end":end}}]}}}}
            # Wrong amount fails before access, even if the event came from provider.
            wrong=json.loads(json.dumps(event));wrong["data"]["object"]["lines"]["data"][0]["amount"]+=100
            with self.assertRaises(ValueError): payments.apply_stripe_event(db,wrong)
            payments.apply_stripe_event(db,event)
            self.assertEqual(billing.current(db,self.user(2))["remaining"],10)
            self.assertEqual(db.execute("SELECT price_ore FROM billing_sales_order_amounts").fetchone()["price_ore"],amount)
            stripe_result={"id":"sub_cal_1","customer":"cus_cal_1","cancel_at_period_end":True,"current_period_end":end}
            with patch.object(payments,"stripe_api",return_value=stripe_result) as stripe:
                with self.assertRaises(ValueError): payments.cancel_subscription(db,self.user(6))
                self.assertEqual(payments.cancel_subscription(db,self.user(2)),{"cancelled":True})
                payments.cancel_subscription(db,self.user(2)) # idempotent
                stripe.assert_called_once_with("subscriptions/sub_cal_1",{"cancel_at_period_end":"true"},"dox-cancel-"+order["id"])
            state=billing.current(db,self.user(2));self.assertEqual(state["cancelDate"],"2027-01-31");self.assertEqual(state["remaining"],10);self.assertFalse(state["canCancel"])
            with patch.object(billing,"now",return_value=end+1):
                self.assertEqual(billing.current(db,self.user(2))["remaining"],0)
                self.assertEqual(billing.current(db,self.user(2))["mode"],"credits")

    def test_invoice_partial_month_team_and_cancellation(self):
        from zoneinfo import ZoneInfo
        stamp=int(datetime(2027,2,15,12,tzinfo=ZoneInfo("Europe/Copenhagen")).timestamp())
        end=billing.calendar_bounds(stamp)[1]
        db=self.db
        @contextmanager
        def database():
            with db.connection: yield db
        with patch.object(billing,"now",return_value=stamp),patch.dict(os.environ,{"CANTELL_COMMERCIAL_ENABLED":"1","CANTELL_UNICONTA_ITEM_MAP":'{"basis":"TEST-BASIS"}'}),patch.object(uniconta_integration,"ready",return_value=True):
            order=self.order("basis","invoice")
            db.execute("INSERT INTO billing_invoice_details VALUES (?,?,?,?)",(order["id"],"Testvej 1","1234","Testby"))
            uniconta_integration.queue(db,order["id"]);db.commit()
            with patch.object(uniconta_integration,"API",return_value=Mock()),patch.object(uniconta_integration,"sales_order",return_value=("TEST","456")) as sale:
                self.assertTrue(uniconta_integration.process_one(database,order["id"]))
                self.assertEqual(sale.call_args.args[1]["price_ore"],9950)
            personal=billing.current(db,self.user(2)); self.assertEqual(personal["remaining"],10)
            db.execute("INSERT INTO teams VALUES (2,'Shared')")
            billing.create_team_account(db,2)
            db.execute("INSERT INTO team_members VALUES (2,2),(6,2)")
            billing.joined_team(db,6)
            self.assertEqual(billing.current(db,self.user(6))["id"],personal["id"])
            billing.record_final(db,self.user(6),6,secrets.token_hex(16),False)
            self.assertEqual(billing.current(db,self.user(2))["remaining"],9)
            with self.assertRaises(ValueError): payments.cancel_subscription(db,self.user(6))
            payments.cancel_subscription(db,self.user(2))
            state=billing.current(db,self.user(6));self.assertEqual(state["cancelDate"],"2027-02-28");self.assertEqual(state["remaining"],9)
            # No next-month sales order, no further credit reset; preserved history.
            with patch.object(billing,"now",return_value=end+1):
                uniconta_integration.queue_renewals(db)
                self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM billing_sales_order_jobs").fetchone()["n"],1)
                self.assertEqual(billing.current(db,self.user(6))["remaining"],0)

    def test_material_document_identity(self):
        before=json.dumps({"sender":"A","recipient":"B","rows":[{"id":"1090-1","amount":"50"}],"issuerName":"X"})
        after=json.dumps({"issuerName":"Y","rows":[{"amount":"50","id":"1090-1"}],"recipient":"B","sender":"A"})
        self.assertEqual(server_render.fingerprint(before,"adr"),server_render.fingerprint(after,"adr"))
        self.assertNotEqual(server_render.fingerprint(before,"adr"),server_render.fingerprint(after.replace('"50"','"60"'),"adr"))
