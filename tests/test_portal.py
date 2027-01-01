"""Tests against the real HTTP entry points and the bundled ADR tables."""
from http.cookiejar import CookieJar
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

import server


class PortalTest(unittest.TestCase):
    def test_public_list_review(self):
        import gzip
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data["imdg2025-card-data.json"]
        sources = {r["id"]:r for r in server.catalog_rows()}
        # ADR 2027, Table A, volume I (ASTRA PDF pp. 501, 540, 542, 581, 591).
        expected = {"2779-3":("12",14,"SGAH L4BH"), "3123-2":("6",6,"274"),
                    "3129-3":("9a",10,""), "3132-3":("9b",11,"MP14"),
                    "3352-3":("16",18,"V12"), "3400-1":("12",14,"SGAN L4BN"),
                    "3400-2":("12",14,"SGAN L4BN")}
        for source in ("adr2027.json","adr2027-en.json"):
            rows = data[source]["records"]
            for key, (column, pos, value) in expected.items():
                entry = sources[key]
                self.assertEqual(entry["c"].get(column,""),value)
                self.assertEqual([row[pos] for row in rows
                                  if row[0]==entry["un"] and row[4]==entry["c"]["4"]],[value])
            for i, row in enumerate(rows):
                ref = cards["mapping"][i]
                if not ref or source!="adr2027.json":
                    continue
                self.assertEqual(row[30],cards["entries"][str(ref)]["propertiesDa"],row[0])
                self.assertNotRegex(row[30],r"lystige dampe|delikatesser|°CC cc|Når du er involveret")
                if row[0] in ("1194","1204","1500","3064"):
                    self.assertIn("nitrøse dampe",row[30])
                if row[0]=="1289":
                    self.assertIn("SGG18",row[28])
                    self.assertIn("SG35",row[29])

    def test_public_road_and_sea(self):
        import gzip
        req = Request(self.origin+"/api/public/adr-imdg/2027-42-24.json.gz",
                      headers={"Origin":"https://www.cantell.dk"})
        with self.browser().open(req, timeout=12) as res:
            self.assertEqual(res.headers["Access-Control-Allow-Origin"],"https://www.cantell.dk")
            self.assertNotIn("Set-Cookie",res.headers)
            self.assertEqual(res.headers["Cache-Control"],"no-store")
            data = json.loads(gzip.decompress(res.read()))
        self.assertEqual(set(data),{"adr2027.json","adr2027-en.json","imdg2025-card-data.json","imdg-special-provisions.json"})
        cards = data["imdg2025-card-data.json"]
        da, en = (data[key]["records"] for key in ("adr2027.json","adr2027-en.json"))
        self.assertEqual(len(da),len(en))
        self.assertEqual(len(da),len(server.catalog_rows()))
        self.assertEqual(len(da),len(cards["mapping"]))
        for j,(d,e,ref) in enumerate(zip(da,en,cards["mapping"])):
            self.assertEqual(len(d),31)
            self.assertEqual(d[0], e[0])
            self.assertEqual(d[24],e[24])
            if ref is None:
                self.assertEqual(d[0],cards["notListed"][str(j)]["un"])
            else:
                self.assertEqual(d[0],cards["entries"][str(ref)]["un"])
        for un in ("1391","3482"):
            self.assertIn("TP42",next(x for x in da if x[0]==un)[13].split())
        rows = list(reversed(server.catalog_rows()))
        rows[-1] = dict(rows[-1],da="Synthetic",c={**rows[-1]["c"],"6":"123"})
        mock = server.public_list.build(rows,[["F-X, S-X",0,"0004-1"]],{"1 SG123":"0004"},{})
        first = mock["adr2027.json"]["records"][0]
        self.assertEqual([first[i] for i in (0,1,6,24,29)],["0004","Synthetic","123","F-X, S-X","SG123"])
        with self.assertRaises(ValueError):
            server.public_list.build(rows[1:],[],{},{})

    def test_public_air_lookup(self):
        record = {"name":"Fixture","number":"UN 1234","hazard":"3","group":"I",
                  "id":"internal","note":"private","specialProvisions":"A1",
                  "options":[["lq","Y999",None,""],["cao","999",2,"kg"]]}
        cat = {"edition":"68","entries":[record,{**record,"retiredReference":True},
               {**record,"number":"UN 0001"},{**record,"allForbidden":True}]}
        result = server.public_air_lookup(cat,"UN 1234")
        self.assertEqual(len(result["records"]),2)
        self.assertEqual(result["records"][0]["options"],[["cao","999",2,"kg",""]])
        self.assertEqual(result["records"][1]["options"],[])
        self.assertNotIn("internal",json.dumps(result))
        self.assertNotIn("private",json.dumps(result))
        for origin in ("https://www.cantell.dk","https://cantell.dk","https://cantell.dk.example"):
            req = Request(self.origin+"/api/public/iata/1088",headers={"Origin":origin})
            with self.browser().open(req,timeout=4) as res:
                self.assertEqual(res.headers.get("Access-Control-Allow-Origin"),
                                 None if origin.endswith(".example") else origin)
                self.assertNotIn("Set-Cookie",res.headers)
                self.assertEqual(res.headers["Cache-Control"],"no-store")
                self.assertEqual(json.load(res)["number"],"UN 1088")
        self.assertNotEqual(self.fetch(self.browser(),"/api/public/iata/10888")[0],200)

    def test_liquid_reference_data(self):
        rows = {r["id"]:r for r in server.catalog_rows()}
        data = server.liquid_data()
        self.assertEqual(server.ADR_DRAFT_SLOT, "2027")
        for key, entry in data.items():
            row, index = key.split(":")
            self.assertEqual(rows[row]["names"][int(index)][1],entry["name"])
            if "kgL" in entry:
                self.assertGreater(entry["kgL"],0)
            if "max" in entry:
                self.assertGreater(entry["max"],entry["cc"])
        self.assertNotIn("1170-1:1",data)
        self.assertNotIn("1993-1:0",data)
        self.assertNotIn("1203-1:0",data)
        self.assertEqual(data["1090-1:0"]["cc"],-20)

    @unittest.skipUnless(os.environ.get("CANTELL_TEST_IATA68"), "Dual-edition fixture is opt-in")
    def test_iata_active_edition_http_entry_point(self):
        import re
        browser = self.browser()
        self.assertEqual(self.login_admin(browser)[0], 200)
        status, content, _ = self.fetch(browser, "/editor?mode=iata")
        self.assertEqual(status, 200)
        boot = json.loads(re.search(rb'<script type="application/json" id="bootstrap">(.*?)</script>', content, re.S)[1])
        self.assertNotIn("iataCatalogs",boot)
        status, lookup, _ = self.fetch(browser, "/api/catalog?view=lookup")
        self.assertEqual(status, 200)
        self.assertEqual(str(json.loads(lookup)["iata"]["edition"]),str(boot["iata"]["edition"]))
        self.assertIn(b'id="iata-edition-status"',content)
        self.assertIn(b'id="iata-edition-value"',content)
        self.assertNotIn(b'<select id="iataEdition"',content)
        if os.environ.get("CANTELL_TEST_IATA68_ACTIVE"):
            self.assertEqual(str(boot["iata"]["edition"]),"68")
            self.assertEqual(boot["iata"]["entries"][0]["options"][0][2],4)
            self.assertFalse(boot["iata"]["verifiedAgainstDgr"])

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS") and os.environ.get("CANTELL_TEST_IATA68_ACTIVE"), "Active 68 browser test is opt-in")
    def test_iata_active_edition_clears_legacy_pi_and_has_no_picker(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            account = {"email":"active-air-test@example.com","password":secrets.token_urlsafe(24)}
            for endpoint in ("register","login"):
                self.assertTrue(page.request.post("/api/"+endpoint,headers={"Origin":self.origin},
                    data={**account,"name":"IATA version test"}).ok)
            page.goto("/dokument?version=iata")
            ed=page.frame_locator("#editor")
            ed.locator("#issuer-details summary").click()
            ed.locator("#issuerName").fill("Test")
            ed.locator("#sender").fill("Testafsender")
            ed.locator("#recipient").fill("Testmodtager")
            ed.locator("#iata-details summary").click()
            expect(ed.locator("#iataEdition")).to_have_value("68")
            expect(ed.locator("#iata-edition-value")).to_contain_text("68. udgave")
            expect(ed.locator("select#iataEdition")).to_have_count(0)
            card=ed.locator(".goods-card").first
            card.locator(".search").fill("1088")
            card.locator(".suggestions button").first.click()
            pi=card.locator(".iata-pi")
            expect(pi).to_contain_text("4 L")
            pi.select_option("pax")
            card.evaluate("""() => {
                boot.iata.catalogRevision='test-revision';
                boot.iata.entries[0].reselectPacking=true;
                paintMode();
            }""")
            expect(pi).to_have_value("")
            pi.select_option("pax")
            card.evaluate("() => paintMode()")
            expect(pi).to_have_value("pax")
            expect(ed.locator("#iata-edition-status")).not_to_contain_text("Cantell-arbejdsdata")
            pi.select_option("pax")
            card.evaluate("() => { draft.iataEdition='67'; draft.rows[0].air.option='pax'; paintMode(); }")
            expect(ed.locator("#iataEdition")).to_have_value("68")
            expect(pi).to_have_value("")
            pi.select_option("pax")
            card.locator('[data-field=count]').fill("1")
            card.locator('[data-field=pack]').fill("Papkasse")
            card.locator('[data-air=quantity]').fill("5")
            page.locator('[data-editor-action=pdf]').click()
            expect(ed.locator("#editor-message")).to_contain_text("4 L")
            card.locator('[data-air=quantity]').fill("4")
            self.assertIn("4 L", card.evaluate("() => makeIataPdf().textContent"))
            self.assertEqual(errors, [])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_password_eye_toggle(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            engines = os.environ.get("CANTELL_LOGIN_ENGINES","chromium").split(",")
            for engine in engines:
                options = {"executable_path":os.environ["CANTELL_CHROMIUM_PATH"]} if engine == "chromium" and os.environ.get("CANTELL_CHROMIUM_PATH") else {}
                browser = getattr(pw, engine).launch(**options)
                for width in (320,375,430,1366):
                    with self.subTest(engine=engine,width=width):
                        page = browser.new_page(base_url=self.origin, viewport={"width":width,"height":812},has_touch=width<500,is_mobile=width<500)
                        page.goto("/")
                        password = page.locator("#login-password")
                        toggle = page.get_by_role("button", name="Vis adgangskode")
                        expect(password).to_have_attribute("type","password")
                        password.fill("demo-test-password")
                        # Simulate a password manager inserting an extra in-flow
                        # sibling and overlaying its own affordance on the input.
                        page.locator(".password-wrap").evaluate("""wrap => {
                            const inserted = document.createElement('span');
                            inserted.style.cssText = 'display:block;width:28px;height:28px';
                            wrap.insertBefore(inserted,wrap.querySelector('#show-password'));
                            const accessory=document.createElement('span');
                            accessory.id='test-manager-icon';
                            accessory.style.cssText='position:absolute;right:10px;top:50%;transform:translateY(-50%);width:20px;height:20px';
                            wrap.querySelector('.password-input-area').append(accessory);
                        }""")
                        email_box = page.locator('input[name="email"]').bounding_box()
                        field_box = page.locator(".password-wrap").bounding_box()
                        input_box = password.bounding_box()
                        icon_box = toggle.bounding_box()
                        manager_box = page.locator("#test-manager-icon").bounding_box()
                        # Not merely inside the wrapper: enforce one row, right
                        # alignment, the same height as email, and no overlap.
                        self.assertAlmostEqual(field_box["height"],email_box["height"],delta=2)
                        self.assertAlmostEqual(input_box["y"]+input_box["height"]/2,icon_box["y"]+icon_box["height"]/2,delta=2)
                        self.assertAlmostEqual(icon_box["x"]+icon_box["width"],field_box["x"]+field_box["width"],delta=2)
                        self.assertLessEqual(manager_box["x"]+manager_box["width"],icon_box["x"])
                        self.assertLessEqual(field_box["x"]+field_box["width"],width+1)
                        toggle.click()
                        expect(password).to_have_attribute("type","text")
                        expect(password).to_have_value("demo-test-password")
                        expect(toggle).to_have_attribute("aria-pressed","true")
                        toggle.press("Enter")
                        expect(password).to_have_attribute("type","password")
                        expect(toggle).to_have_attribute("aria-pressed","false")
                        page.close()
                browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_admin_create_password_modes(self):
        from playwright.sync_api import sync_playwright, expect
        import re
        with sync_playwright() as pw:
            for engine in os.environ.get("CANTELL_LOGIN_ENGINES","chromium").split(","):
                opts={"executable_path":os.environ["CANTELL_CHROMIUM_PATH"]} if engine=="chromium" and os.environ.get("CANTELL_CHROMIUM_PATH") else {}
                browser=getattr(pw,engine).launch(**opts)
                for width in (320,1366):
                    with self.subTest(engine=engine,width=width):
                        page=browser.new_page(base_url=self.origin,viewport={"width":width,"height":812},has_touch=width<500,is_mobile=width<500)
                        headers={"Origin":self.origin}
                        self.assertTrue(page.request.post("/api/login",headers=headers,data={"email":"admin@example.com","password":self.admin_password}).ok)
                        page.goto("/administration")
                        form=page.locator("#create-user")
                        manual=form.locator("#manual-password input")
                        generated=form.locator("#generated-password")
                        expect(manual).to_be_visible()
                        expect(generated).to_be_hidden()
                        form.get_by_role("radio",name="Automatisk kode (6 cifre)").check()
                        expect(manual).to_be_disabled()
                        expect(generated).to_be_visible()
                        expect(generated).to_have_value(re.compile(r"^[0-9]{6}$"))
                        self.assertTrue(form.evaluate("f => [...f.querySelectorAll('input,button')].filter(e=>e.getClientRects().length).every(e=>{const b=e.getBoundingClientRect();return b.left>=0 && b.right<=innerWidth+1})"))
                        form.get_by_role("button",name="Ny kode").click()
                        code=generated.input_value()
                        self.assertRegex(code,r"^[0-9]{6}$")
                        email=f"generated-{engine}-{width}@example.com"
                        form.locator('input[name=name]').fill("Automatisk test")
                        form.locator('input[name=email]').fill(email)
                        form.get_by_role("button",name="Opret bruger").click()
                        dialog=page.get_by_role("dialog")
                        expect(dialog).to_be_visible()
                        expect(dialog.locator("#created-password")).to_have_value(code)
                        dialog.get_by_role("button",name="Færdig").click()
                        expect(dialog).to_be_hidden()
                        expect(page.get_by_role("row").filter(has_text=email)).to_be_visible()
                        expect(manual).to_be_visible()
                        expect(generated).to_be_hidden()
                        email2=f"manual-{engine}-{width}@example.com"
                        custom="selvvalgt-test-kode"
                        form.locator('input[name=name]').fill("Selvvalgt test")
                        form.locator('input[name=email]').fill(email2)
                        manual.fill(custom)
                        form.get_by_role("button",name="Opret bruger").click()
                        expect(page.get_by_role("row").filter(has_text=email2)).to_be_visible()
                        login=pw.request.new_context(base_url=self.origin,extra_http_headers=headers)
                        for addr,pwd in ((email,code),(email2,custom)):
                            self.assertTrue(login.post("/api/login",data={"email":addr,"password":pwd}).ok)
                        login.dispose()
                        page.close()
                browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_checkout_responsive_and_accounting_details(self):
        from playwright.sync_api import sync_playwright, expect
        plans=[{"id":"basis","name":"Basis","kind":"subscription","allowance":10,"price_ore":19900,"firstInvoiceOre":9950,"firstCardOre":9910,"firstPeriodEnd":"2027-01-31"},
               {"id":"single","name":"Enkeltkøb","kind":"credit","allowance":1,"price_ore":4900}]
        model={"account":{"scope":"user","name":"Test","mode":"pending","canManage":True,"exempt":False,"totalUsed":0,"creditBalance":0},
               "plans":plans,"orders":[],"cardConnected":True,"invoiceConnected":True}
        with sync_playwright() as pw:
            for engine in os.environ.get("CANTELL_LOGIN_ENGINES","chromium").split(","):
                opts={"executable_path":os.environ["CANTELL_CHROMIUM_PATH"]} if engine=="chromium" and os.environ.get("CANTELL_CHROMIUM_PATH") else {}
                browser=getattr(pw,engine).launch(**opts)
                for width in (320,375,430,768,1366):
                    with self.subTest(engine=engine,width=width):
                        page=browser.new_page(base_url=self.origin,viewport={"width":width,"height":812},has_touch=width<500,is_mobile=width<500)
                        requests=[]
                        page.route("**/api/session",lambda route:route.fulfill(json={"user":{"role":"user","email":"buyer@example.com","name":"Test Test"}}))
                        def fake_billing(route):
                            if route.request.method=="GET":return route.fulfill(json=model)
                            data=route.request.post_data_json; requests.append(data)
                            if data["action"]=="checkout":return route.fulfill(json={"checkoutUrl":self.origin+"/fake-payment"})
                            return route.fulfill(json={**model,"orders":[{"id":data["requestId"],"status":"approved","payment_method":data["paymentMethod"],"kind":"subscription","plan_name":"Basis","quantity":1,"allowance":10,"price_ore":19900,"created":1735000000}]})
                        page.route("**/api/billing",fake_billing)
                        page.route("**/fake-payment",lambda route:route.fulfill(body="Test betalingsside",status=200))
                        page.goto("/abonnement")
                        summary=page.locator(".billing-summary")
                        expect(summary.get_by_role("heading",name="0 kreditter")).to_be_visible()
                        expect(summary).to_contain_text("Vælg et abonnement eller køb kreditter som enkeltkøb.")
                        expect(summary).not_to_contain_text("Afventer aktivering")
                        expect(page.locator("#billing-body")).not_to_contain_text("anmodning")
                        expect(page.get_by_role("button",name="Køb kreditter")).to_be_visible()
                        expect(page.get_by_role("button",name="Vælg abonnement")).to_be_visible()
                        self.assertTrue(summary.evaluate("d => d.scrollWidth<=d.clientWidth+1"))
                        page.locator('[data-billing-plan="basis"]').click()
                        dialog=page.locator("#modal")
                        expect(dialog).to_be_visible()
                        def fits():
                            return dialog.evaluate("""d => {const r=d.getBoundingClientRect();return d.scrollWidth<=d.clientWidth+1 && r.left>=0 && r.right<=innerWidth+1 && [...d.querySelectorAll('input:not([type=hidden]),button')].filter(e=>e.getClientRects().length).every(e=>{let b=e.getBoundingClientRect();return b.left>=r.left-1&&b.right<=r.right+1})}""")
                        self.assertTrue(fits())
                        expect(dialog.locator('#checkout-total')).to_contain_text("123,88")
                        logos=dialog.locator(".checkout-card-brands")
                        expect(logos).to_be_visible()
                        for brand in ("Visa","Mastercard","American Express","Visa/Dankort via Visa"):
                            expect(logos.get_by_role("img",name=brand,exact=True)).to_be_visible()
                        page.wait_for_function("() => [...document.querySelectorAll('.checkout-card-brands img')].every(i=>i.complete && i.naturalWidth>0)")
                        self.assertTrue(logos.evaluate("d => d.scrollWidth<=d.clientWidth+1"))
                        expect(page.locator("#billing-body")).to_contain_text("ubegrænset antal medlemmer")
                        expect(dialog).not_to_contain_text("Stripe")
                        expect(dialog).not_to_contain_text("Uniconta")
                        expect(dialog.locator('input[name=address]')).to_be_visible()
                        expect(dialog.locator('input[name=invoiceEmail]')).to_have_value("buyer@example.com")
                        dialog.locator('input[value=invoice]').check()
                        expect(logos).to_be_hidden()
                        expect(dialog.locator('input[name=cvr]')).to_have_attribute("required","")
                        expect(dialog.get_by_role("button",name="Bestil med faktura")).to_be_visible()
                        expect(dialog.locator("#checkout-total")).to_contain_text("124,38")
                        self.assertTrue(fits())
                        dialog.locator('input[value=card]').check()
                        expect(dialog.locator('input[name=cvr]')).not_to_have_attribute("required","")
                        self.assertTrue(fits())
                        # Complete both flows in the mock, with real browser
                        # validation and Dox's own request serialization.
                        if width in (375,1366):
                            if width==1366:dialog.locator('input[value=invoice]').check()
                            for key,value in {"company":"Test ApS","cvr":"12345678","address":"Fakturavej 2","postcode":"1234","city":"Fakturaby","reference":"PO-1"}.items():
                                dialog.locator(f'input[name={key}]').fill(value)
                            dialog.locator('input[name=acceptOrder]').check()
                            dialog.locator('button[type=submit]').click()
                            if width==375:page.wait_for_url("**/fake-payment")
                            else:expect(dialog).not_to_be_visible()
                            self.assertEqual(requests[0]["paymentMethod"],"card" if width==375 else "invoice")
                            self.assertTrue(requests[0]["acceptOrder"])
                            self.assertEqual((requests[0]["address"],requests[0]["postcode"],requests[0]["city"],requests[0]["country"]),("Fakturavej 2","1234","Fakturaby","DK"))
                            self.assertEqual(len(requests),2 if width==375 else 1)
                        else:
                            dialog.get_by_role("button",name="Luk vindue").click()
                            page.locator('[data-billing-plan="single"]').click()
                            dialog.locator('input[name=quantity]').fill("3")
                            expect(dialog.locator('#checkout-total')).to_contain_text("183,75")
                            self.assertTrue(fits())
                        if width in (320,1366):
                            page.unroute("**/api/billing")
                            active={**model,"account":{**model["account"],"mode":"monthly","planName":"Basis","planId":"basis","paymentMethod":"card","remaining":10,"allowance":10,"monthlyUsed":0,"renewal":"2027-02-01","cancelOn":"2027-01-31","canCancel":True}}
                            def fake_cancel(route):
                                if route.request.method=="GET":return route.fulfill(json=active)
                                self.assertEqual(route.request.post_data_json,{"action":"cancelSubscription"})
                                active["account"].update(cancelDate="2027-01-31",canCancel=False)
                                return route.fulfill(json=active)
                            page.route("**/api/billing",fake_cancel)
                            page.goto("/abonnement")
                            page.get_by_role("button",name="Opsig abonnement").click()
                            expect(dialog).to_contain_text("31. januar 2027")
                            self.assertTrue(fits())
                            dialog.get_by_role("button",name="Bekræft opsigelse").click()
                            expect(page.locator("#billing-body")).to_contain_text("Abonnementet er opsagt til og med 31. januar 2027")
                        page.close()
                browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_liquid_conversion_and_imdg_flashpoint(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            page.set_default_timeout(5000)
            account = {"email":"liquid-test@example.com","password":secrets.token_urlsafe(24)}
            for endpoint in ("register","login"):
                self.assertTrue(page.request.post("/api/"+endpoint,headers={"Origin":self.origin},
                    data={**account,"name":"Væsketest"}).ok)
            page.goto("/dokument")
            ed = page.frame_locator("#editor")
            card = ed.locator(".goods-card").first
            def pick(un):
                search = card.locator(".search")
                search.click()
                search.fill(un)
                card.locator(".suggestions button").first.click()
            def field(key):
                return card.locator(f"[data-field={key}]")
            def result():
                return card.evaluate("() => pointsResult().sum")
            pick("1090")
            field("count").fill("2")
            field("pack").fill("Tromler")
            field("unit").select_option("kg")
            field("amount").fill("300")
            density_panel = card.locator(".liquid-info")
            expect(density_panel).to_be_visible()
            expect(field("density")).not_to_be_visible()
            expect(density_panel.locator("summary")).to_contain_text("0,79 kg/L")
            expect(density_panel.locator("summary")).to_contain_text("Kontrollér mod sikkerhedsdatabladet")
            expect(field("density")).to_have_value("0.79")
            self.assertFalse(card.evaluate("() => pointsResult().eligible"))
            self.assertIn("333",card.evaluate("() => pointsResult().error"))
            field("amount").fill("79")
            self.assertEqual(result(),300)
            self.assertIn("100 L",card.evaluate("() => makePdfNode().textContent"))
            field("unit").select_option("L:per")
            expect(field("amount")).to_have_value("50")
            field("unit").select_option("kg")
            expect(field("amount")).to_have_value("79")
            density_panel.locator("summary").click()
            expect(field("density")).to_be_visible()
            field("density").fill("0,8")
            self.assertEqual(result(),296.25)
            density_panel.locator("summary").click()
            expect(field("density")).not_to_be_visible()
            expect(density_panel.locator("summary")).to_contain_text("0,8 kg/L")
            self.assertEqual(result(),296.25)
            density_panel.locator("summary").click()
            field("density").fill("800")
            density_panel.locator("summary").click()
            expect(density_panel.locator("summary")).to_contain_text("Kontrollér densiteten i kg/L.")
            self.assertIsNone(result())
            card.evaluate("""() => showInvalidFields({message: "Godslinje 1 · Kontrollér densiteten", selector: "[data-field=density]"}, true)""")
            expect(field("density")).to_be_visible()
            expect(field("density")).to_be_focused()
            field("density").fill("")
            self.assertIsNone(result())
            density_panel.locator("summary").click()
            expect(field("density")).not_to_be_visible()
            expect(density_panel.locator("summary")).to_have_text("Angiv densitet")
            self.assertIsNone(result())
            pick("1203")
            expect(field("density")).to_have_value("")
            self.assertIsNone(result())
            field("amount").fill("80")
            density_panel.locator("summary").click()
            field("density").fill("0.8")
            self.assertEqual(result(),300)
            pick("1090")
            field("amount").fill("79")
            card.locator("[data-add-package]").click()
            card.locator("[data-package=count]").fill("3")
            card.locator("[data-package=pack]").fill("Dunke")
            card.locator("[data-package=unit]").select_option("kg:per")
            card.locator("[data-package=amount]").fill("7.9")
            self.assertEqual(result(),390)
            field("waste").check()
            self.assertIsNone(result())
            field("waste").uncheck()
            page.locator('#document-mode label:has(input[value="multimodal"])').click()
            flash = field("flashpoint")
            expect(flash).to_have_value("-20")
            expect(card.locator("[data-sea=litres]").first).to_have_value("100")
            self.assertIn("-20 °C c.c.",card.evaluate("() => makeMultimodalPdf().textContent"))
            card.locator("details:has(.flashpoint) summary").click()
            flash.fill("-18,5")
            self.assertIn("-18.5 °C c.c.",card.evaluate("() => makeMultimodalPdf().textContent"))
            self.assertEqual(card.evaluate("() => flashValue(sanitizeDraft(JSON.parse(JSON.stringify(draft))).rows[0])"),"-18.5")
            pick("1230")
            expect(flash).to_have_value("12")
            pick("1088")
            expect(flash).to_have_value("<-18")
            self.assertIn("<-18 °C c.c.",card.evaluate("() => makeMultimodalPdf().textContent"))
            pick("1203")
            expect(flash).to_have_value("")
            page.locator("[data-editor-action=pdf]").click()
            expect(ed.locator("#editor-message")).to_contain_text("flammepunkt")
            flash.fill("0")
            self.assertIn("0 °C c.c.",card.evaluate("() => makeMultimodalPdf().textContent"))
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_mixed_packages(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            page.set_default_timeout(5000)
            account = {"email":"mixed-test@example.com","password":secrets.token_urlsafe(24)}
            for endpoint in ("register","login"):
                self.assertTrue(page.request.post("/api/"+endpoint,headers={"Origin":self.origin},
                    data={**account,"name":"Sammenpakning"}).ok)
            page.goto("/dokument")
            ed = page.frame_locator("#editor")
            cards = ed.locator(".goods-card")
            first, second = cards.first, cards.nth(1)
            ed.locator("#issuer-details summary").click()
            ed.locator("#issuerName").fill("Test")
            ed.locator("#sender").fill("Testafsender")
            ed.locator("#recipient").fill("Testmodtager")
            page.locator('[data-editor-action=add]').click()
            def mode(name):
                page.locator(f'#document-mode label:has(input[value="{name}"])').click()
                expect(ed.locator("body.is-iata")).to_have_count(int(name == "iata"))
            mode("iata")
            ed.locator("#iata-details summary").click()
            expect(ed.locator("#iataEdition")).to_have_value("67")
            for card, un in [(first,"1088"),(second,"1950")]:
                card.locator(".search").fill(un)
                choices = card.locator(".suggestions button")
                if un == "1950":
                    choices = choices.filter(has_text="2.1")
                choices.first.click()
                card.locator(".iata-pi").select_option("pax")
            first.locator("[data-field=count]").fill("2")
            first.locator("[data-field=pack]").fill("Papkasse")
            link = second.locator("[data-field=together]")
            link.check()
            expect(second.locator("[data-field=count]")).to_be_disabled()
            first.locator("[data-air=quantity]").fill("1")
            amount = second.locator("[data-air=quantity]")
            amount.fill("7.5")
            status = first.locator(".mixed-status")
            expect(status).to_contain_text("Q = 0.3")
            amount.fill("8")
            expect(status).to_contain_text("Q = 0.4")
            amount.fill("60")
            expect(status).to_contain_text("Q = 1.0")
            amount.fill("60.01")
            page.locator("[data-editor-action=pdf]").click()
            expect(ed.locator("#editor-message")).to_contain_text("Q = 1.1")
            amount.fill("8")
            pdf = first.evaluate("() => makeIataPdf().textContent")
            self.assertEqual(pdf.count("All packed in one"),1)
            self.assertEqual(pdf.count("Q = 0.4"),1)
            self.assertIn("8 kg",pdf)
            first.locator(".iata-assignment").select_option(index=1)
            expect(second.locator(".iata-assignment")).to_be_disabled()
            self.assertEqual(first.evaluate("() => iataGroups().groups[0].lines.length"),2)
            self.assertIn("Overpack Used", first.evaluate("() => makeIataPdf().textContent"))
            page.locator("[data-editor-action=pdf]").click()
            expect(page.locator("dialog[open] #save-preview")).to_be_visible(timeout=15000)
            page.keyboard.press("Escape")
            self.assertEqual(first.evaluate("""() => {
                const [a] = documentLines();
                const repeat = quantity => iataMixedStatus([a,{...a,air:{...a.air,quantity}}]);
                return [repeat("4").q,Boolean(repeat("4.1").error)];
            }"""),["",True])
            for card in (first,second):
                card.locator(".iata-pi").select_option("lq")
            gross = first.locator("[data-field=mixedGross]")
            gross.fill("31")
            expect(status).to_contain_text("30 kg")
            gross.fill("12")
            expect(status).to_contain_text("Q = 1.0")
            self.assertIn("12 kg G",first.evaluate("() => makeIataPdf().textContent"))
            mode("multimodal")
            expect(second.locator("[data-sea=gross]")).to_be_hidden()
            first.locator("[data-sea=net]").fill("2")
            second.locator("[data-sea=net]").fill("16")
            gross.fill("8")
            expect(status).to_contain_text("mindre")
            gross.fill("12")
            self.assertEqual(first.evaluate("""() => [...makeMultimodalPdf().firstElementChild.querySelectorAll('tbody tr')]
                .map(row=>row.cells[2]?.textContent)"""),["24",""])
            page.locator("[data-editor-action=pdf]").click()
            expect(page.locator("dialog[open] #save-preview")).to_be_visible(timeout=15000)
            page.keyboard.press("Escape")
            link.uncheck()
            expect(second.locator("[data-sea=gross]")).to_be_visible()
            browser.close()

    def test_addressless_document_numbers(self):
        admin = self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        document = {
            "id": secrets.token_hex(16), "name": None, "mode": "adr",
            "snapshot": json.dumps({"sender": " \n ", "recipient": ""}),
            "pdf": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode(),
        }

        def save(data, expected_name):
            status, body, _ = self.fetch(admin, "/api/documents", data)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["name"], expected_name)

        save(document, "Dokument #1.pdf")
        named = {**document, "snapshot": json.dumps({"sender": "Afsender", "recipient": ""})}
        self.assertEqual(self.fetch(admin, "/api/documents", named)[0], 400)
        save({**named, "name": "Afsender.pdf"}, "Afsender.pdf")
        save(document, "Dokument #1.pdf")
        second = {**document, "id": secrets.token_hex(16), "mode": "iata"}
        save(second, "Dokument #2.pdf")

        self.assertEqual(self.fetch(admin, "/api/documents/delete", {"id": second["id"]})[0], 200)
        third = {**document, "id": secrets.token_hex(16), "mode": "multimodal"}
        save(third, "Dokument #3.pdf")
        history = json.loads(self.fetch(admin, "/api/documents")[1])["documents"]
        names = {entry["id"]: entry["name"] for entry in history}
        self.assertEqual(names[document["id"]], "Dokument #1.pdf")
        self.assertEqual(names[third["id"]], "Dokument #3.pdf")
        for entry in (document, third):
            self.assertEqual(self.fetch(admin, "/api/documents/delete", {"id": entry["id"]})[0], 200)

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.addClassCleanup(setattr, server, "DATA", server.DATA)
        server.DATA = Path(temp.name)
        database_url = os.environ.get("CANTELL_TEST_DATABASE_URL", "")
        env = patch.dict(os.environ, {"CANTELL_DATABASE_URL": database_url})
        env.start()
        cls.enterClassContext(patch.dict(os.environ, {"CANTELL_POLICE_PRODUCTS": json.dumps([
            {"name": "Eksempel til Politi-profil", "classification": "1203-1", "packaging": "Papkasse(r)"}
        ])}))
        if os.environ.get("CANTELL_BROWSER_TESTS") and not os.environ.get("CANTELL_IATA_CATALOG"):
            # Match the normalized DGR 67 format used on the server without a licensed file.
            catalog = server.configured_iata_catalog()
            for number, name, pi in (
                ("3480", "Lithium ion batteries", "See 965"),
                ("3090", "Lithium metal batteries", "See 968"),
                ("3481", "Lithium ion batteries packed with equipment", "966"),
                ("3481", "Lithium ion batteries contained in equipment", "967"),
            ):
                option = ["cao", pi, None, "", ""] if pi.startswith("See") else ["cao", pi, 35, "kg"]
                catalog["entries"].append({"number": "UN " + number, "id": "test-" + pi[-3:], "name": name,
                                           "qualifier": name + ", (including other types)", "hazard": "9",
                                           "group": "", "options": [option]})
            catalog["entries"].append({"number": "UN 2915", "id": "test-2915", "name": "Radioactive material, Type A package",
                                       "hazard": "7", "group": "", "options": [["pax", "See Part 2;7 and Part 4;9", None, ""]]})
            catalog["entries"].append({"number": "UN 0014", "id": "test-0014", "name": "Cartridges for tools, blank",
                                       "hazard": "1.4S", "group": "", "options": [["pax", "130", 25, "kg"]]})
            catalog["entries"].append({"number":"UN 1498", "name":"Sodium nitrate", "id":"test-1498",
                                       "hazard":"5.1", "group":"III", "options":[["pax","559",25,"kg"]]})
            path = server.DATA / "test-air.json"
            path.write_text(json.dumps(catalog), encoding="utf-8")
            cls.enterClassContext(patch.dict(os.environ, {"CANTELL_IATA_CATALOG": str(path)}))
        if os.environ.get("CANTELL_TEST_IATA68"):
            # Entirely synthetic fixture: deliberately altered limit for regression,
            # not a statement of the real 2027 regulatory value.
            path68 = server.DATA / "test-air-68.json"
            path68.write_text(json.dumps({"edition":"68","catalogStatus":"Synthetic derived data","verifiedAgainstDgr":False,
                "entries":[{"id":"1088-acetal","number":"UN 1088","name":"Acetal","hazard":"3","group":"II",
                            "options":[["pax","353",4,"L"]]}]}),encoding="utf-8")
            if os.environ.get("CANTELL_TEST_IATA68_ACTIVE"):
                cls.enterClassContext(patch.dict(os.environ,{"CANTELL_IATA_CATALOG":str(path68),"CANTELL_IATA_CATALOG_68":""}))
            else:
                cls.enterClassContext(patch.dict(os.environ,{"CANTELL_IATA_CATALOG_68":str(path68)}))
        cls.addClassCleanup(env.stop)
        server.init_db()
        cls.admin_password = secrets.token_urlsafe(24)
        with server.database() as db:
            db.execute("INSERT INTO users (email,name,password,role) VALUES (?,?,?,'admin')",
                       ("admin@example.com", "Testadministrator",
                        server.encode_password(cls.admin_password)))
        # Let the operating system choose a free port.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cls.origin = f"http://127.0.0.1:{port}"
        cls.port = port
        cls.start_portal()

    @classmethod
    def start_portal(cls):
        process = subprocess.Popen(
            [sys.executable, str(server.ROOT / "server.py"), "--port", str(cls.port),
             "--origin", cls.origin],
            env={**os.environ, "CANTELL_DATA_DIR": str(server.DATA)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(cls.stop, process)
        cls.process = process
        for _ in range(40):
            if process.poll() is not None:
                raise RuntimeError("Portalen stoppede under opstart.")
            try:
                status, _, _ = cls.fetch(cls.browser(), "/api/session")
                if status == 200:
                    break
            except URLError:
                time.sleep(.1)
        else:
            raise RuntimeError("Portalen svarede ikke.")

    @staticmethod
    def stop(process):
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    @staticmethod
    def browser():
        return build_opener(HTTPCookieProcessor(CookieJar()))

    @classmethod
    def fetch(cls, browser, path, data=None, origin=None):
        body = json.dumps(data).encode() if data is not None else None
        headers = {} if body is None else {
            "Content-Type": "application/json", "Origin": origin or cls.origin,
        }
        try:
            with browser.open(Request(cls.origin + path, data=body, headers=headers), timeout=3) as reply:
                return reply.status, reply.read(), reply.headers
        except HTTPError as reply:
            return reply.code, reply.read(), reply.headers

    def login_admin(self, browser):
        return self.fetch(browser, "/api/login",
                          {"email": "admin@example.com", "password": self.admin_password})

    def test_billing_access_and_idempotent_usage(self):
        admin, member = self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        account = {"email":"billing-member@example.com","name":"Billing medlem","password":secrets.token_urlsafe(24)}
        self.assertEqual(self.fetch(member,"/api/register",account)[0],201)
        self.assertEqual(self.fetch(member,"/api/login",account)[0],200)
        def get(browser,path):
            status, body, _ = self.fetch(browser,path)
            self.assertEqual(status,200,body)
            return json.loads(body)
        def post(browser,path,data,status=200):
            result, body, _ = self.fetch(browser,path,data)
            self.assertEqual(result,status,body)
            return json.loads(body)
        user = get(member,"/api/session")["user"]
        target = {"scope":"user","subject":user["id"]}
        status = lambda: get(member,"/api/billing/status")
        self.assertEqual(status()["mode"],"pilot")
        self.assertEqual(self.fetch(member,"/api/admin/billing")[0],403)
        self.assertEqual(self.fetch(member,"/api/admin/billing",{"action":"grant",**target})[0],403)
        self.assertEqual(self.fetch(self.browser(),"/api/billing")[0],401)
        self.assertEqual(self.fetch(member,"/abonnement")[0],200)
        self.assertEqual(self.fetch(member,"/assets/billing.js")[0],200)
        def doc():
            return {"id":secrets.token_hex(16),"name":"Test.pdf","mode":"adr",
                    "snapshot":json.dumps({"sender":"Test"}),"pdf":base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode()}
        old = doc()
        post(member,"/api/documents",old)
        self.assertEqual(status()["totalUsed"],1)
        post(admin,"/api/admin/billing",{"action":"savePlan","name":"Testpakke","kind":"subscription","allowance":1,"price_ore":1000,"enabled":False})
        plan = next(p for p in get(admin,"/api/admin/billing")["plans"] if p["name"]=="Testpakke")
        self.assertNotIn(plan["id"],[p["id"] for p in get(member,"/api/billing")["plans"]])
        post(admin,"/api/admin/billing",{"action":"configure",**target,"mode":"monthly","planId":plan["id"]})
        self.assertEqual(status()["remaining"],1)
        post(member,"/api/documents",{**old,"snapshot":'{"sender":"Revideret"}'})
        self.assertEqual(status()["remaining"],1)
        post(member,"/api/documents/generations",{"id":secrets.token_hex(16)})
        self.assertEqual(status()["remaining"],1)
        new, blocked = doc(), doc()
        for d in (new,new):
            post(member,"/api/documents",d)
        self.assertEqual(status()["remaining"],0)
        post(member,"/api/documents",blocked,402)
        self.assertEqual(self.fetch(member,f"/api/documents/{blocked['id']}/pdf")[0],404)
        self.assertEqual(self.fetch(member,f"/api/documents/{old['id']}/pdf")[0],200)
        post(member,"/api/documents/delete",{"id":new["id"]})
        self.assertEqual(status()["remaining"],0)
        post(member,"/api/documents",new)
        self.assertEqual(status()["monthlyUsed"],1)
        post(admin,"/api/admin/billing",{"action":"grant",**target,"quantity":1,"note":"Test"})
        post(member,"/api/documents",blocked)
        self.assertEqual(status()["creditBalance"],0)
        order = {"action":"request","planId":"single","quantity":2,"requestId":secrets.token_hex(16),"paymentMethod":"invoice"}
        post(member,"/api/billing",order,400)
        order.update(company="Test ApS",invoiceEmail="invoice@example.com",cvr="12345678")
        for _ in range(2): post(member,"/api/billing",order)
        orders=get(member,"/api/billing")["orders"]
        self.assertEqual(len(orders),1)
        self.assertEqual(orders[0]["status"],"pending")
        self.assertEqual(status()["creditBalance"],0)
        approval={"action":"approve","id":order["requestId"]}
        post(admin,"/api/admin/billing",approval)
        post(admin,"/api/admin/billing",approval,400)
        self.assertEqual(status()["creditBalance"],2)
        self.assertEqual(get(member,"/api/billing")["orders"][0]["payment_state"],"unconfirmed")
        self.assertEqual(status()["mode"],"monthly")

    def test_billing_team_scope_and_renewal(self):
        import billing
        from datetime import datetime, timezone
        from concurrent.futures import ThreadPoolExecutor
        self.assertEqual(billing.billing_month(datetime(2026,12,31,23,0,tzinfo=timezone.utc).timestamp()),("2027-01","2027-02-01"))
        admin, owner, other = self.browser(), self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0],200)
        for browser,name in [(owner,"billing-team-owner"),(other,"billing-team-member")]:
            credentials={"email":name+"@example.com","name":name,"password":secrets.token_urlsafe(20)}
            self.assertEqual(self.fetch(browser,"/api/register",credentials)[0],201)
            self.assertEqual(self.fetch(browser,"/api/login",credentials)[0],200)
        def get(browser,path):
            status,body,_=self.fetch(browser,path)
            self.assertEqual(status,200,body)
            return json.loads(body)
        def post(browser,path,data,status=200):
            code,body,_=self.fetch(browser,path,data)
            self.assertEqual(code,status,body)
        uid=get(owner,"/api/session")["user"]["id"]
        post(owner,"/api/team",{"action":"create","name":"Billing team"})
        key=get(owner,"/api/team")["team"]["key"]
        post(other,"/api/team",{"action":"join","key":key})
        post(admin,"/api/admin/billing",{"action":"savePlan","name":"Teamkvote","kind":"subscription","allowance":1,"price_ore":1234,"enabled":False})
        plan=next(p for p in get(admin,"/api/admin/billing")["plans"] if p["name"]=="Teamkvote")
        post(admin,"/api/admin/billing",{"action":"configure","scope":"team","subject":uid,"mode":"monthly","planId":plan["id"]})
        state=get(owner,"/api/billing/status")
        self.assertEqual(state["remaining"],1)
        self.assertFalse(get(other,"/api/billing/status")["canManage"])
        post(other,"/api/billing",{"action":"request","planId":"single","quantity":1,"paymentMethod":"card","requestId":secrets.token_hex(16)},400)
        def save(browser):
            data={"id":secrets.token_hex(16),"name":"Team.pdf","mode":"adr","snapshot":"{}","pdf":base64.b64encode(b"%PDF-1.4\n%%EOF").decode()}
            return self.fetch(browser,"/api/documents",data)[0]
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(save,[owner,other])),[200,402])
        self.assertEqual(get(other,"/api/billing/status")["remaining"],0)
        post(owner,"/api/team",{"action":"leave"})
        successor=get(other,"/api/billing/status")
        self.assertEqual(successor["id"],state["id"])
        self.assertEqual(successor["remaining"],0)
        self.assertEqual(get(owner,"/api/billing/status")["mode"],"pending")
        self.assertEqual(save(owner),402)
        # Calendar renewal preserves extra credits, but resets included quota.
        with server.database() as db:
            db.lock_for_write()
            db.execute("UPDATE billing_usage SET period='2000-01' WHERE account_id=?",(state["id"],))
        self.assertEqual(get(other,"/api/billing/status")["remaining"],1)

    def test_pilot_profile_requires_admin(self):
        admin,member=self.browser(),self.browser()
        self.assertEqual(self.login_admin(admin)[0],200)
        credentials={"email":"pilot-test@example.com","name":"Pilot","password":secrets.token_urlsafe(24)}
        self.assertEqual(self.fetch(member,"/api/register",credentials)[0],201)
        self.assertEqual(self.fetch(member,"/api/login",credentials)[0],200)
        uid=json.loads(self.fetch(member,"/api/session")[1])["user"]["id"]
        payload={"action":"pilot","id":uid,"pilot":True}
        self.assertEqual(self.fetch(member,"/api/users",payload)[0],403)
        self.assertEqual(self.fetch(admin,"/api/users",payload)[0],200)
        self.assertEqual(json.loads(self.fetch(member,"/api/billing/status")[1])["freeProfile"],"pilot")
        self.assertEqual(self.fetch(admin,"/api/users",{**payload,"pilot":False})[0],200)
        self.assertFalse(json.loads(self.fetch(member,"/api/billing/status")[1])["exempt"])

    def check_preview_images(self, preview, name):
        self.assertNotIn("pdf", preview)
        self.assertTrue(preview["pages"])
        artifact_dir = os.environ.get("CANTELL_PREVIEW_ARTIFACTS")
        for index, value in enumerate(preview["pages"], 1):
            image = base64.b64decode(value, validate=True)
            self.assertTrue(image.startswith(b"\xff\xd8"))
            if artifact_dir:
                target = Path(artifact_dir)
                target.mkdir(parents=True, exist_ok=True)
                (target / f"{name}-{index}.jpg").write_bytes(image)

    @unittest.skipUnless(os.environ.get("CANTELL_SERVER_PDF")=="1" and os.environ.get("CANTELL_BROWSER_TESTS"),"Server PDF test is opt-in")
    def test_server_pdf_protected_download(self):
        from playwright.sync_api import sync_playwright,expect
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            page=browser.new_page(base_url=self.origin)
            creds={"email":"server-pdf@example.com","name":"PDF Test","password":secrets.token_urlsafe(24)}
            for path in ("register","login"):
                self.assertTrue(page.request.post("/api/"+path,headers={"Origin":self.origin},data=creds).ok)
            self.assertEqual(page.request.get("/pdf-render").status,410)
            page.goto("/dokument")
            frame=page.frame_locator("#editor")
            frame.locator("#sender").fill("Testafsender")
            frame.locator("#recipient").fill("Testmodtager")
            card=frame.locator(".goods-card").first
            card.locator(".search").fill("1203")
            card.locator(".suggestions button").first.click()
            for field,value in (("count","1"),("pack","Dunk"),("amount","2")):
                card.locator(f"[data-field={field}]").fill(value)
            with page.expect_response(lambda r:r.url.endswith("/api/documents/preview"),timeout=60000) as response:
                page.locator("[data-editor-action=pdf]").click()
            self.assertTrue(response.value.ok,response.value.text())
            preview=response.value.json()
            self.check_preview_images(preview, "ADR")
            self.assertEqual(page.request.get("/api/documents/"+preview["id"]+"/pdf").status,404)
            self.assertEqual(page.request.post("/api/documents",headers={"Origin":self.origin},data={"id":preview["id"],"pdf":"fake"}).status,400)
            expect(page.locator(".pdf-preview-pages img").first).to_be_visible(timeout=10000)
            self.assertEqual(page.request.post("/api/documents",headers={"Origin":self.origin},data={"previewToken":"0"*64}).status,400)
            with page.expect_response(lambda r:r.url.endswith("/api/documents") and r.request.method=="POST",timeout=60000) as saved:
                page.get_by_role("button",name="Download og gem").click()
            self.assertTrue(saved.value.ok,saved.value.text())
            data=saved.value.json()
            self.assertEqual(data["id"],preview["id"])
            self.assertTrue(page.request.get("/api/documents/"+preview["id"]+"/pdf").body().startswith(b"%PDF-"))
            self.assertEqual(data["billing"]["totalUsed"],1)
            retry=page.request.post("/api/documents",headers={"Origin":self.origin},data={"previewToken":preview["token"]})
            self.assertTrue(retry.ok,retry.text())
            self.assertEqual(retry.json()["billing"]["totalUsed"],1)
            other=browser.new_page(base_url=self.origin)
            creds2={"email":"server-pdf-other@example.com","name":"Anden","password":secrets.token_urlsafe(24)}
            for path in ("register","login"):
                self.assertTrue(other.request.post("/api/"+path,headers={"Origin":self.origin},data=creds2).ok)
            self.assertEqual(other.request.post("/api/documents",headers={"Origin":self.origin},data={"previewToken":preview["token"]}).status,400)
            browser.close()


    @unittest.skipUnless(os.environ.get("CANTELL_SERVER_PDF")=="1" and os.environ.get("CANTELL_BROWSER_TESTS"),"Server PDF test is opt-in")
    def test_server_pdf_protected_download_multimodal_points(self):
        from playwright.sync_api import sync_playwright, expect
        import shutil
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(base_url=self.origin, viewport={"width":1280,"height":900})
            creds = {"email":"multimodal-points@example.com","name":"Points Test","password":secrets.token_urlsafe(24)}
            for endpoint in ("register","login"):
                self.assertTrue(page.request.post("/api/"+endpoint,headers={"Origin":self.origin},data=creds).ok)
            page.goto("/dokument?version=multimodal")
            editor = page.frame_locator("#editor")
            card = editor.locator(".goods-card").first
            editor.locator("#sender").fill("Test shipper, Denmark")
            editor.locator("#recipient").fill("Test consignee, Sweden")
            card.locator(".search").click()
            card.locator(".search").fill("1760")
            card.locator(".suggestions button").filter(has_text="· 8 · II").first.click()
            self.assertEqual(editor.locator("body").evaluate("() => draft.rows[0].id"),"1760-2")
            card.locator("[data-field=techEn]").fill("Test acid mixture")
            card.locator("[data-field=segregationGroup]").select_option("SGG1")
            card.locator("[data-field=count]").fill("1")
            card.locator("[data-field=pack]").fill("1H1 Plasttromle")
            card.locator("[data-sea=net]").fill("20")
            card.locator("[data-sea=gross]").fill("22")
            # Kg alone cannot be used for a liquid's ADR small-load calculation.
            self.assertEqual(editor.locator("body").evaluate("() => pointsEnglish()"),"")
            expect(card.locator(".density-hints")).to_contain_text("ADR-frimængde: Angiv nettovolumen eller densitet.")
            # Reproduce a saved, explicitly cleared volume before entering density.
            card.locator("[data-sea=litres]").fill("10")
            card.locator("[data-sea=litres]").fill("")
            self.assertEqual(editor.locator("body").evaluate("() => draft.rows[0].seaValues.litres"),"")
            card.locator(".liquid-info summary").click()
            card.locator("[data-field=density]").fill("1,15")
            expect(card.locator(".density-hints")).not_to_contain_text("ADR-frimængde")
            self.assertAlmostEqual(float(card.locator("[data-sea=litres]").input_value()),20/1.15,places=10)
            expected = "ADR transport category 2: 17.4 L · 52.2 points"
            # Verify automatic volume after clearing an override, in field 14
            # as well as field 9, with unrounded eligibility calculation.
            for blank in (False,True):
                if blank:
                    card.locator("[data-sea=litres]").fill("")
                    card.locator("[data-field=density]").focus()
                    self.assertAlmostEqual(float(card.locator("[data-sea=litres]").input_value()),20/1.15,places=10)
                value = editor.locator("body").evaluate("() => pointsResult().sum")
                self.assertAlmostEqual(value,20/1.15*3,places=10)
                handling = editor.locator("body").evaluate("() => makeMultimodalPdf().querySelector('.imdg-handling').innerText")
                self.assertIn(expected,handling)
                self.assertNotIn("Total:",handling)
                quantity = editor.locator("body").evaluate("() => makeMultimodalPdf().querySelector('.imdg-goods tbody tr td:nth-child(4)').innerText")
                self.assertIn("20 kg",quantity)
                self.assertIn("(17.4 L)",quantity)
            # Enter a precise volume explicitly; it must not be overwritten by
            # density or rounded in the main goods table.
            card.locator("[data-sea=litres]").fill("18.125")
            card.locator("[data-field=density]").fill("1,2")
            expect(card.locator("[data-sea=litres]")).to_have_value("18.125")
            self.assertIn("(18.125 L)",editor.locator("body").evaluate("() => makeMultimodalPdf().querySelector('.imdg-goods tbody tr td:nth-child(4)').innerText"))
            card.locator("[data-sea=litres]").fill("")
            card.locator("[data-field=density]").fill("1,15")
            # Density-first and multiple packagings: derive litres separately
            # for the second packing line, not merely the first one.
            card.locator("[data-add-package]").click()
            extra = card.locator(".extra-packages .package-line").first
            extra.locator("[data-package=count]").fill("2")
            extra.locator("[data-package=pack]").fill("1H1 Plasttromler")
            extra.locator("[data-sea=basis]").select_option("per")
            extra.locator("[data-sea=net]").fill("11.5")
            self.assertAlmostEqual(float(extra.locator("[data-sea=litres]").input_value()),10,places=10)
            self.assertAlmostEqual(editor.locator("body").evaluate("() => pointsResult().sum"),(20/1.15+20)*3,places=10)
            self.assertIn("(20 L)",editor.locator("body").evaluate("() => makeMultimodalPdf().querySelector('.imdg-goods tbody tr:nth-child(2) td:nth-child(4)').innerText"))
            extra.locator("[data-remove-package]").click()
            # Verify the real server renderer and stored temporary preview.
            with page.expect_response(lambda r:r.url.endswith("/api/documents/preview"),timeout=60000) as response:
                page.locator("[data-editor-action=pdf]").click()
            self.assertTrue(response.value.ok,response.value.text())
            preview = response.value.json()
            self.check_preview_images(preview, "multimodal")
            with server.database() as db:
                row = db.execute("SELECT pdf FROM billing_pdf_previews WHERE token=?",(preview["token"],)).fetchone()
                self.assertIsNotNone(row)
                pdf = bytes(row["pdf"])
                self.assertTrue(pdf.startswith(b"%PDF-"))
                self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM documents WHERE id=?",(preview["id"],)).fetchone()["n"],0)
            if shutil.which("pdftotext"):
                printed = subprocess.run(["pdftotext","-","-"],input=pdf,capture_output=True,check=True).stdout.decode()
                printed = " ".join(printed.split())
                self.assertIn(expected,printed)
                self.assertNotIn("Total: 52.2 points",printed)
                self.assertIn("IMDG Code segregation group SGG1",printed)
                self.assertIn("(17.4 L)",printed)
                self.assertNotIn("FORHÅNDSVISNING",printed)
            page.locator("#modal header button").first.click()
            page.locator('#document-mode label:has(input[value="adr"])').click()
            road = editor.locator("body").evaluate("() => makePdfNode().textContent")
            self.assertIn("17,4 L",road)
            self.assertIn("52,2 point",road)
            self.assertNotIn("I alt",road)
            page.locator('#document-mode label:has(input[value="multimodal"])').click()
            card.locator("[data-sea=litres]").fill("333")
            self.assertEqual(editor.locator("body").evaluate("() => pointsEnglish()"),"ADR transport category 2: 333 L · 999 points")
            card.locator("[data-sea=litres]").fill("333.0001")
            self.assertEqual(editor.locator("body").evaluate("() => pointsEnglish()"),"")
            self.assertIn("333",editor.locator("body").evaluate("() => pointsResult().error"))
            # A total is useful only for two or more distinct transport
            # categories, not for multiple lines in the same category.
            cases = editor.locator("body").evaluate("""() => {
                const original = draft.rows, originalMode = mode;
                try {
                    const row = (id,amount) => {
                        const item = {...defaultRow(),id,count:"1",pack:"Dunke",unit:"L",amount};
                        item.air.unit = "L";
                        item.air.quantity = amount;
                        return item;
                    };
                    const results = {};
                    for (const transport of ["adr","multimodal","iata"]) {
                        mode = transport;
                        const render = () => mode === "adr"
                            ? makePdfNode().querySelector(".pdf-notes").textContent
                            : mode === "multimodal"
                                ? makeMultimodalPdf().querySelector(".imdg-handling").innerText
                                : pointsEnglish();
                        draft.rows = [row("1088-1","10"),row("1088-1","20")];
                        const same = render();
                        draft.rows = [row("1088-1","10"),row("3082-1","20")];
                        const mixed = render();
                        results[transport] = {same,mixed,sum:pointsResult().sum};
                    }
                    return results;
                } finally {
                    draft.rows = original;
                    mode = originalMode;
                }
            }""")
            for transport,case in cases.items():
                with self.subTest(transport=transport):
                    self.assertEqual(case["sum"],50)
                    if transport == "adr":
                        self.assertIn("ADR-transportkategori 2",case["same"])
                        self.assertIn("30 L · 90 point",case["same"])
                        self.assertNotIn("I alt",case["same"])
                        self.assertIn("10 L · 30 point",case["mixed"])
                        self.assertIn("20 L · 20 point",case["mixed"])
                        self.assertIn("I alt / Total · 50 point",case["mixed"])
                    else:
                        self.assertIn("ADR transport category 2: 30 L · 90 points",case["same"])
                        self.assertNotIn("Total:",case["same"])
                        self.assertIn("ADR transport category 2: 10 L · 30 points",case["mixed"])
                        self.assertIn("ADR transport category 3: 20 L · 20 points",case["mixed"])
                        self.assertIn("Total: 50 points",case["mixed"])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_SERVER_PDF")=="1" and os.environ.get("CANTELL_BROWSER_TESTS"),"Server PDF test is opt-in")
    def test_server_pdf_protected_download_reference_alignment(self):
        """Reference values use the issuer/name column on every road and rail page."""
        from playwright.sync_api import sync_playwright
        import shutil
        from xml.etree import ElementTree
        self.assertIsNotNone(shutil.which("pdftotext"), "Install poppler-utils for PDF geometry tests")

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(base_url=self.origin)
            creds = {"email":"reference-layout@example.com","name":"Reference Layout Test","password":secrets.token_urlsafe(24)}
            for endpoint in ("register","login"):
                self.assertTrue(page.request.post("/api/"+endpoint,headers={"Origin":self.origin},data=creds).ok)
            page.goto("/dokument")
            editor = page.frame_locator("#editor")
            editor.locator("#sender").wait_for()
            snapshot = editor.locator("body").evaluate("""() => {
                const sample = initialDoc();
                Object.assign(sample,{
                    sender:"TEST SHIPPER - NOT FOR TRANSPORT\\nTest address\\nDenmark",
                    recipient:"TEST CONSIGNEE\\nTest address\\nSweden",
                    issuer:"TEST-ISSUER",
                    issuerName:"TEST-SIGNATORY",
                    date:"2026-12-30",
                    reference:"TEST-REFERENCE",
                    additional:"LAYOUT TEST - NOT FOR TRANSPORT",
                    rows:Array.from({length:20},(_,index) => ({
                        ...defaultRow(),id:["1088-1","1090-1"][index % 2],
                        name:0,count:"1",pack:"3H1 Plastdunk(e)",
                        amount:"1.25",unit:"L",perPackage:false
                    }))
                });
                return JSON.stringify(sample);
            }""")
            for mode,recipient in (("adr","TEST CONSIGNEE\\nTest address\\nSweden"),
                                    ("adr","TEST CONSIGNEE\\nTest address\\nDenmark"),
                                    ("rid","TEST CONSIGNEE\\nTest address\\nSweden")):
                with self.subTest(mode=mode,recipient=recipient):
                    sample = json.loads(snapshot)
                    sample["recipient"] = recipient.replace("\\n","\n")
                    # Check actual printed documents, not only the HTML.
                    response = page.request.post("/api/documents/preview",headers={"Origin":self.origin},
                        data={"mode":mode,"snapshot":json.dumps(sample)},timeout=120000)
                    self.assertTrue(response.ok,response.text())
                    preview = response.json()
                    self.check_preview_images(preview, "reference-"+mode+("-domestic" if "Denmark" in recipient else "-international"))
                    self.assertGreater(len(preview["pages"]),1)
                    with server.database() as db:
                        row = db.execute("SELECT pdf FROM billing_pdf_previews WHERE token=?",(preview["token"],)).fetchone()
                        self.assertIsNotNone(row)
                        pdf = bytes(row["pdf"])
                        self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM documents WHERE id=?",(preview["id"],)).fetchone()["n"],0)
                    if shutil.which("pdftotext"):
                        # Text bounding boxes are in PDF points. Test each page
                        # including the final one; 0.1 pt allows rounding only.
                        bbox = subprocess.run(["pdftotext","-bbox","-","-"],input=pdf,capture_output=True,check=True).stdout
                        pages = ElementTree.fromstring(bbox).findall(".//{*}page")
                        self.assertEqual(len(pages),len(preview["pages"]))
                        for i,pdf_page in enumerate(pages,1):
                            values = {w.text:float(w.attrib["xMin"]) for w in pdf_page.findall(".//{*}word")
                                if w.text in ("TEST-ISSUER","TEST-SIGNATORY","TEST-REFERENCE")}
                            self.assertEqual(len(values),3,values)
                            self.assertAlmostEqual(values["TEST-ISSUER"],values["TEST-REFERENCE"],delta=0.1)
                            self.assertAlmostEqual(values["TEST-SIGNATORY"],values["TEST-REFERENCE"],delta=0.1)
                            print(f"REFERENCE {mode} page {i}: {values}",flush=True)
            browser.close()

    def test_invalid_credentials_return_unauthorized_on_repeated_attempts(self):
        browser = self.browser()
        credentials = {"email": "invalid-login@example.com", "password": "invalid-password"}
        for _ in range(2):
            status, body, _ = self.fetch(browser, "/api/login", credentials)
            self.assertEqual(status, 401)
            self.assertEqual(json.loads(body), {"error": "Ugyldig e-mail eller adgangskode."})

    def test_automatic_cantell_membership(self):
        with server.database() as db:
            db.lock_for_write()
            try:
                def account(email,role):
                    return db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,?) RETURNING id",
                                      (email,email,"unused",role)).fetchone()["id"]
                founder = account("mh@cantell.dk","admin")
                admin = account("moved@example.com","admin")
                member = account("ordinary@example.com","user")
                server.manage_team(db,admin,{"action":"create","name":"Cantell"})
                server.sync_cantell_administrators(db)
                team = server.team_details(db,founder)["team"]
                server.manage_team(db,member,{"action":"join","key":team["key"]})
                self.assertEqual(server.team_access(db,member,admin),"write")
                self.assertFalse(server.team_access(db,admin,member))
                for override in ("read","none"):
                    server.manage_team(db,member,{"action":"grant","member":admin,"access":override})
                    server.sync_cantell_administrators(db)
                    self.assertEqual(server.team_access(db,member,admin),None if override=="none" else override)
                self.assertEqual(server.team_access(db,founder,admin),"write")
                server.Handler.manage_user(db,{"id":founder},{"id":admin,"action":"role","role":"user"})
                self.assertFalse(server.team_access(db,founder,admin))
            finally:
                db.connection.rollback()

    def test_delete_user_transfers_shared_data_and_preserves_team(self):
        with server.database() as db:
            db.lock_for_write()
            try:
                def account(name):
                    return db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,'admin') RETURNING id",
                                      (name+"@example.com",name,"unused")).fetchone()["id"]
                owner,member,other = [account(name) for name in ("delete-owner","successor","outside")]
                server.manage_team(db,owner,{"action":"create","name":"Overdragelse"})
                key = server.team_details(db,owner)["team"]["key"]
                server.manage_team(db,member,{"action":"join","key":key})
                server.manage_team(db,owner,{"action":"grant","member":member,"access":"read"})
                for name in ("shared","hidden"):
                    doc_id = secrets.token_hex(16)
                    db.execute("INSERT INTO documents VALUES(?,?,?,'adr',0,'{}',?)",(owner,doc_id,name,b"%PDF"))
                    if name=="hidden":
                        db.execute("INSERT INTO team_hidden_documents VALUES(?,?)",(owner,doc_id))
                for user in (owner,member):
                    db.execute("INSERT INTO user_products VALUES(?,?,'Test','test','1203-1','','{}')",
                               (secrets.token_hex(16),user))
                db.execute("INSERT INTO drafts VALUES(?,'test','{}')",(owner,))
                db.execute("INSERT INTO sessions VALUES('delete-session',?,2000000000)",(owner,))
                plan = server.deletion_plan(db,owner)
                self.assertEqual((plan["transferDocuments"],plan["deleteDocuments"],plan["transferProducts"]),(1,1,1))
                data = {"action":"delete","id":owner,"recipient":member,"email":"delete-owner@example.com","plan":plan}
                for actor,info in [(owner,data),(other,{**data,"recipient":other}),(other,{**data,"plan":{}})]:
                    with self.assertRaises(ValueError):
                        server.Handler.manage_user(db,{"id":actor},info)
                server.Handler.manage_user(db,{"id":other},data)
                self.assertIsNone(db.execute("SELECT id FROM users WHERE id=?",(owner,)).fetchone())
                docs = db.execute("SELECT name,id,snapshot FROM documents WHERE user_id=?",(member,)).fetchall()
                self.assertEqual([d["name"] for d in docs],["shared"])
                self.assertEqual(json.loads(docs[0]["snapshot"])["transportId"],docs[0]["id"])
                self.assertEqual(len(db.execute("SELECT id FROM user_products WHERE user_id=?",(member,)).fetchall()),2)
                self.assertEqual(server.team_details(db,member)["team"]["key"],key)
                self.assertIsNone(db.execute("SELECT 1 FROM sessions WHERE user_id=?",(owner,)).fetchone())
            finally:
                db.connection.rollback()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_admin_delete_confirmation(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            headers = {"Origin":self.origin}
            account = {"email":"delete-ui@example.com","password":secrets.token_urlsafe(24)}
            self.assertTrue(page.request.post("/api/register",headers=headers,data={**account,"name":"Slettetest"}).ok)
            self.assertTrue(page.request.post("/api/login",headers=headers,data=account).ok)
            self.assertEqual(page.request.get("/api/admin/users/1/deletion").status,403)
            self.assertEqual(page.request.post("/api/users",headers=headers,data={"action":"delete","id":1}).status,403)
            self.assertTrue(page.request.post("/api/login",headers=headers,data={
                "email":"admin@example.com","password":self.admin_password}).ok)
            page.goto("/administration")
            row = page.get_by_role("row").filter(has_text=account["email"])
            row.get_by_role("button",name="Slet bruger").click()
            expect(page.get_by_role("dialog")).to_contain_text(account["email"])
            page.keyboard.press("Escape")
            expect(row).to_be_visible()
            row.get_by_role("button",name="Slet bruger").click()
            page.get_by_role("button",name="Slet bruger permanent").click()
            expect(row).to_have_count(0)
            browser.close()

    def test_team_access_is_directional(self):
        with server.database() as db:
            ids = []
            for name in ("grant-owner","grant-recipient","grant-outsider"):
                user = db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,'user') RETURNING id",
                                  (name+"@example.com",name,"unused")).fetchone()
                ids.append(user["id"])
            owner,member,other = ids
            server.manage_team(db,owner,{"action":"create","name":"Adgangstest"})
            key = server.team_details(db,owner)["team"]["key"]
            server.manage_team(db,member,{"action":"join","key":key})
            self.assertEqual(server.team_details(db,member)["team"]["key"],key)
            self.assertFalse(server.team_details(db,member)["team"]["isOwner"])
            self.assertTrue(server.team_details(db,owner)["team"]["isOwner"])
            self.assertIsNone(server.team_details(db,other)["team"])
            for outsider in (owner,member):
                with self.assertRaises(ValueError):
                    server.manage_team(db,outsider,{"action":"grant","member":other,"access":"write"})
            server.manage_team(db,owner,{"action":"grant","member":member,"access":"write"})
            self.assertEqual(server.team_access(db,owner,member),"write")
            self.assertFalse(server.team_access(db,member,owner))
            server.manage_team(db,owner,{"action":"grant","member":member,"access":"none"})
            self.assertFalse(server.team_access(db,owner,member))

    def test_leaving_team_revokes_sharing_and_preserves_membership_choice(self):
        with server.database() as db:
            owner = db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,'admin') RETURNING id",
                               ("leave-owner@example.com","Owner","unused")).fetchone()["id"]
            member = db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,'admin') RETURNING id",
                                ("leave-member@example.com","Member","unused")).fetchone()["id"]
            server.manage_team(db,owner,{"action":"create","name":"Exit test"})
            db.execute("INSERT INTO official_cantell_team VALUES(1,?)", (owner,))
            server.sync_cantell_administrators(db)
            key = server.team_details(db,owner)["team"]["key"]
            server.manage_team(db,owner,{"action":"grant","member":member,"access":"read"})
            server.manage_team(db,member,{"action":"leave"})
            server.sync_cantell_administrators(db)
            self.assertIsNone(server.team_details(db,member)["team"])
            self.assertIsNone(server.team_access(db,owner,member))
            self.assertIsNone(server.team_access(db,member,owner))
            with self.assertRaisesRegex(ValueError,"Teamnøglen er ugyldig"):
                server.manage_team(db,member,{"action":"join","key":key})
            key = server.team_details(db,owner)["team"]["key"]
            server.manage_team(db,member,{"action":"join","key":key})
            self.assertEqual(server.team_access(db,owner,member),"write")
            server.manage_team(db,owner,{"action":"leave"})
            server.sync_cantell_administrators(db)
            self.assertIsNone(server.team_details(db,owner)["team"])
            successor_team = server.team_details(db,member)["team"]
            self.assertEqual(successor_team["name"],"Exit test")
            self.assertNotEqual(successor_team["key"],key)
            server.manage_team(db,member,{"action":"leave"})
            self.assertIsNone(server.team_details(db,member)["team"])
            self.assertIsNone(db.execute("SELECT 1 FROM teams WHERE owner_id=?", (member,)).fetchone())

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_team_sharing(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            def account(name):
                page = browser.new_context(base_url=self.origin).new_page()
                password = secrets.token_urlsafe(24)
                credentials = {"email":name+"@example.com","password":password}
                for action, data in [("register",{**credentials,"name":name}),("login",credentials)]:
                    self.assertTrue(post(page,"/api/"+action,data).ok)
                return page

            def post(page,url,data):
                return page.request.post(url,headers={"Origin":self.origin},data=data)

            owner, member, outsider = [account(name) for name in ("Teamowner","Teammember","Outsider")]
            owner_id = owner.request.get("/api/session").json()["user"]["id"]
            member_id = member.request.get("/api/session").json()["user"]["id"]
            product = {"action":"create","name":"Teamprodukt","classification":"1203-1","packaging":"Papkasse(r)"}
            self.assertTrue(post(member,"/api/products",product).ok)
            owner.goto("/mit-team")
            owner.get_by_label("Teamnavn").fill("Testteam")
            owner.get_by_role("button",name="Opret team").click()
            expect(owner.get_by_role("heading",name="Testteam")).to_be_visible()
            key = owner.get_by_label("Teamnøgle").input_value()
            member.goto("/mit-team")
            member.get_by_label("Teamnøgle").fill(key)
            member.get_by_role("button",name="Tilslut team").click()
            expect(member.get_by_text("Teamowner",exact=True)).to_be_visible()
            expect(member.get_by_label("Teamnøgle")).to_have_value(key)
            self.assertEqual(member.request.get("/api/team").json()["team"]["key"],key)
            self.assertIsNone(outsider.request.get("/api/team").json()["team"])
            owner.reload()
            saved = owner.request.get("/api/products").json()["products"][0]
            updated = {**saved,"action":"update","name":"Ændret produkt"}
            self.assertTrue(post(owner,"/api/products",updated).ok)
            self.assertEqual(member.request.get("/api/products").json()["products"][0]["name"],updated["name"])
            self.assertFalse(outsider.request.get("/api/products").json()["products"])
            self.assertFalse(post(outsider,"/api/products",updated).ok)

            doc_id = secrets.token_hex(16)
            doc = {"id":doc_id,"name":"Team.pdf","mode":"adr","snapshot":json.dumps({"reference":"A","transportId":doc_id}),
                   "pdf":base64.b64encode(b"%PDF-1.4 test").decode()}
            revision = post(owner,"/api/documents",doc).json()["revision"]
            url = f"/api/team/{owner_id}/documents"
            edit = {**doc,"owner":owner_id,"historyId":doc_id,"revision":revision,"snapshot":'{"reference":"B"}'}
            self.assertEqual(member.request.get(url).status,403)
            permission = owner.get_by_label("Adgang til mine dokumenter for Teammember")
            def grant(value):
                with owner.expect_response(lambda r:r.url.endswith("/api/team") and r.request.method=="POST") as response:
                    permission.select_option(value)
                self.assertTrue(response.value.ok)

            home = member.context.new_page()
            home.goto("/")
            expect(home.locator("#documents tbody tr")).to_have_count(0)
            grant("read")
            home.reload()
            shared_row = home.locator("#documents tbody tr").filter(has=home.get_by_role("cell",name="A",exact=True))
            expect(shared_row.get_by_role("button",name="Se PDF")).to_be_visible()
            expect(shared_row.get_by_role("link",name="Genåbn og ret")).to_have_count(0)
            expect(shared_row.get_by_role("button",name="Slet")).to_have_count(0)
            with home.expect_response(lambda r:r.url.endswith(f"/api/team/{owner_id}/documents/{doc_id}/pdf")) as pdf:
                shared_row.get_by_role("button",name="Se PDF").click()
            self.assertTrue(pdf.value.ok)
            home.keyboard.press("Escape")
            copy_request = {"id":doc_id,"sourceOwner":owner_id}
            self.assertEqual(post(outsider,"/api/documents/copy",copy_request).status,403)
            with home.expect_response(lambda r:r.url.endswith("/api/documents/copy")) as copied:
                shared_row.get_by_role("button",name="Opret tilsvarende").click()
            self.assertTrue(copied.value.ok)
            home.wait_for_url("**/dokument?copy=*")
            copy_id = home.evaluate("new URLSearchParams(location.search).get('copy')")
            self.assertNotEqual(copy_id,doc_id)
            expect(home.frame_locator("#editor").locator("#reference")).to_have_value("A")
            self.assertTrue(post(member,"/api/documents",{**doc,"id":copy_id,"copyId":copy_id,
                "snapshot":json.dumps({"reference":"Kopi","transportId":copy_id})}).ok)
            self.assertEqual(owner.request.get("/api/documents").json()["documents"][0]["reference"],"A")
            home.goto("/")
            member.reload()
            member.get_by_role("button",name="Vis dokumenter").click()
            expect(member.get_by_role("button",name="Se PDF")).to_be_visible()
            expect(member.get_by_role("link",name="Genåbn")).to_have_count(0)
            self.assertTrue(member.request.get(url+"/"+doc_id+"/pdf").ok)
            self.assertEqual(post(member,"/api/documents",edit).status,403)
            self.assertEqual(member.request.get(f"/editor?history={doc_id}&owner={owner_id}").status,403)
            grant("write")
            dashboard = owner.context.new_page()
            dashboard.goto("/")
            dashboard.get_by_role("button",name="Skjul for teamet").click()
            expect(dashboard.get_by_role("button",name="Vis for teamet")).to_be_visible()
            self.assertFalse(member.request.get(url).json()["documents"])
            self.assertNotIn(doc_id,[d["id"] for d in member.request.get("/api/documents?scope=team").json()["documents"]])
            self.assertEqual(member.request.get(url+"/"+doc_id+"/pdf").status,403)
            self.assertEqual(member.request.get(f"/editor?history={doc_id}&owner={owner_id}").status,403)
            for path,payload in [("documents",edit),("draft",edit),("documents/copy",copy_request)]:
                self.assertEqual(post(member,"/api/"+path,payload).status,403)
            dashboard.get_by_role("button",name="Vis for teamet").click()
            expect(dashboard.get_by_role("button",name="Skjul for teamet")).to_be_visible()
            hidden_id = secrets.token_hex(16)
            self.assertTrue(post(owner,"/api/documents",{**doc,"id":hidden_id,"hideFromTeam":True}).ok)
            self.assertEqual(member.request.get(url+"/"+hidden_id+"/pdf").status,403)
            self.assertTrue(post(owner,"/api/documents/delete",{"id":hidden_id}).ok)
            home.reload()
            expect(shared_row.get_by_role("link",name="Genåbn og ret")).to_have_attribute("href",f"/dokument?history={doc_id}&owner={owner_id}")
            member.reload()
            member.get_by_role("button",name="Vis dokumenter").click()
            member.get_by_role("link",name="Genåbn").click()
            expect(member.frame_locator("#editor").locator("#reference")).to_have_value("A")
            frame = member.frame_locator("#editor")
            card = frame.locator(".goods-card").first
            frame.locator("#issuer-details summary").click()
            frame.locator("#reference").fill("B")
            frame.locator("#issuerName").fill("Test")
            card.locator(".search").fill("1203")
            card.locator(".suggestions button").first.click()
            card.locator("[data-field=count]").fill("1")
            card.locator("[data-field=pack]").fill("Dunk")
            card.locator("[data-field=amount]").fill("2")
            member.locator("[data-editor-action=pdf]").click()
            with member.expect_response(lambda r:r.url.endswith("/api/documents") and r.request.method=="POST") as response:
                member.get_by_text("Download og gem",exact=True).click(timeout=15000)
            self.assertTrue(response.value.ok,response.value.text())
            self.assertEqual(post(member,"/api/documents",edit).status,409)
            self.assertEqual(owner.request.get("/api/documents").json()["documents"][0]["reference"],"B")
            self.assertEqual([d["id"] for d in member.request.get("/api/documents").json()["documents"]],[copy_id])
            self.assertEqual(outsider.request.get(url).status,403)
            self.assertFalse(post(outsider,"/api/team",{"action":"grant","access":"write","member":member_id}).ok)
            grant("none")
            home.reload()
            expect(home.locator("#documents tbody tr")).to_have_count(1)
            self.assertEqual(post(member,"/api/documents/copy",copy_request).status,403)
            expect(shared_row).to_have_count(0)
            self.assertEqual(member.request.get(url+"/"+doc_id+"/pdf").status,403)
            self.assertEqual(post(member,"/api/documents",edit).status,403)
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_save_and_copy_from_overview(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            credentials = {"email":"history-copy@example.com","password":secrets.token_urlsafe(24)}
            for path,data in [("register",{**credentials,"name":"Test"}),("login",credentials)]:
                self.assertTrue(page.request.post("/api/"+path,headers={"Origin":self.origin},data=data).ok)
            page.goto("/dokument")
            frame = page.frame_locator("#editor")
            frame.locator("#sender").fill("Testafsender")
            frame.locator("#issuer-details summary").click()
            frame.locator("#issuerName").fill("Test")
            frame.locator("#reference").fill("Original")
            card = frame.locator(".goods-card").first
            card.locator(".search").fill("1203")
            card.locator(".suggestions button").first.click()
            for field,value in [("count","1"),("pack","Dunk"),("amount","2")]:
                card.locator(f"[data-field={field}]").fill(value)
            preview = page.locator("[data-editor-action=pdf]")
            preview.click()
            save = page.get_by_role("button",name="Download og gem")
            page.route("**/api/documents",lambda route:route.fulfill(status=503,content_type="application/json",
                       body='{"error":"Prøv igen."}'))
            save.click()
            expect(page.locator("#preview-save-status")).to_contain_text("Prøv igen")
            page.unroute("**/api/documents")
            def download():
                expect(page.get_by_text("Åbn PDF i ny fane",exact=True)).to_have_count(0)
                with page.context.expect_event("request",predicate=lambda r:r.url.endswith("/pdf") and r.is_navigation_request()) as opened, page.expect_popup() as popup:
                    save.click()
                response = page.request.get(opened.value.url)
                self.assertTrue(response.body().startswith(b"%PDF-"))
                popup.value.close()
                expect(page.locator("#preview-save-status")).to_contain_text("Gemt")
                page.keyboard.press("Escape")
                page.get_by_role("link",name="Oversigt",exact=True).click()

            download()
            original = page.locator("#documents tbody tr").filter(has_text="Original")
            original.get_by_role("button",name="Opret tilsvarende").click()
            expect(card.locator("[data-field=amount]")).to_have_value("2")
            frame.locator("#issuer-details summary").click()
            frame.locator("#reference").fill("Kopi")
            preview.click()
            download()
            expect(page.locator("#documents tbody tr")).to_have_count(2)
            expect(original).to_be_visible()
            copy = page.locator("#documents tbody tr").filter(has_text="Kopi")
            copy.get_by_role("link",name="Genåbn og ret").click()
            frame.locator("#issuer-details summary").click()
            frame.locator("#reference").fill("Rettet")
            preview.click()
            download()
            expect(page.locator("#documents tbody tr")).to_have_count(2)
            expect(original).to_be_visible()
            page.locator("#documents tbody tr").filter(has_text="Rettet").get_by_role("button",name="Se PDF").click()
            expect(page.get_by_role("link",name="Download kopi")).to_be_visible()
            browser.close()

    def test_statistics_historical_inputs(self):
        import tracking
        catalog={"a":{"un":"1234","cl":"3","c":{"15":"2 (D)"}},
                 "b":{"un":"0001","cl":"1","c":{"15":"1 (B)"}}}
        flights={"f":{"number":"UN 2222","hazard":"2.2","options":[]}}
        def lines(mode,rows,report=None):
            return list(tracking.report_lines({"rows":rows,"shipmentReport":report},catalog,mode,flights))
        for mode in ("adr","rid"):
            result=lines(mode,[dict(id="a",amount="9",unit="L",count="4",density="0.8"),
                               dict(id="b",amount="12",unit="kg",nem="2",count="3",nemPerPackage=True),
                               dict(id="a",amount="3",unit="L",net="4",count="2",perPackage=True)])
            self.assertEqual([(l["amount"],l["unit"]) for l in result],[(9,"L"),(12,"kg"),(4,"kg")])
            self.assertEqual(result[1]["nem"],6)
            self.assertFalse(any(l["missing"] for l in result))
        result=lines("iata",[dict(count="3",air=dict(entry="f",number="UN 2222",unit="kg",quantity="0,5")),
                             dict(count="3",air=dict(entry="f",unit="kg"),seaValues={"net":"7"}),
                             dict(count="2",air=dict(entry="f",unit="kg G",quantity="9",net="6")),
                             dict(count="2",air=dict(entry="f",unit="L",quantity="2")),{}])
        self.assertEqual([l["amount"] for l in result],[1.5,7,12,4])
        self.assertFalse(any(l["missing"] for l in result))
        result=lines("multimodal",[dict(id="a",count="2",perPackage=True,seaValues={"net":"4","litres":"6"},
                     packages=[dict(count="2",roadUnit="L",amount="5",perPackage=True)])])
        self.assertEqual([(l["amount"],l["unit"]) for l in result],[(8,"kg"),(10,"L")])
        result=lines("adr",[dict(id="a",unit="L",amount="10",density="0.8")],
                     dict(lines=[dict(un="1234",cl="3",kg=8,litres=10)]))
        self.assertEqual((result[0]["amount"],result[0]["unit"]),(10,"L"))
        self.assertEqual(lines("adr",[dict(id="a")])[0]["missing"],["nettovægt eller volumen"])
        self.assertFalse(lines("adr",[dict(id="a",empty=True)])[0]["missing"])
        self.assertIn("fareklasse",lines("iata",[dict(air=dict(number="UN 1111",unit="kg",quantity="1"),count="1")])[0]["missing"])

    def test_tracking_versions_team_scope_and_issued_totals(self):
        import io
        import zipfile
        import tracking
        owner, member, outsider = [self.browser() for _ in range(3)]
        def call(client, path, data=None, expected=200):
            code, body, _ = self.fetch(client, "/api/"+path, data)
            self.assertEqual(code, expected, body[:100])
            return body

        ids = []
        for client in (owner,member,outsider):
            name = secrets.token_hex(8)
            credentials = dict(email=name+"@example.com",password=secrets.token_urlsafe(16))
            call(client,"register",dict(credentials,name=name),201)
            call(client,"login",credentials)
            ids.append(json.loads(call(client,"session"))["user"]["id"])
        call(owner,"team",dict(action="create",name="Bilag"))
        key=json.loads(call(owner,"team"))["team"]["key"]
        call(member,"team",dict(action="join",key=key))
        call(owner,"team",dict(action="grant",member=ids[1],access="read"))
        call(owner,"products",dict(action="create",name="Test",classification="1203-1",sku="AX",density="0,8"))
        product=json.loads(call(member,"products"))["products"][0]
        self.assertEqual(product["density"],"0.8")
        pid=product["id"]
        pdf=base64.b64encode(b"%PDF-1.4\n%%EOF").decode()
        upload=dict(product=pid,title="Test.pdf",revision="2020-01-02",kind="SDS",lang="da",pdf=pdf)
        call(outsider,"product-files",upload,400)
        call(owner,"product-files",dict(upload,pdf="QQ=="),400)
        call(owner,"product-files",upload)
        first=json.loads(call(member,"products"))["files"][0]["id"]
        call(outsider,"tracking/pdf?id="+first,expected=400)
        call(member,"product-files",dict(upload,previous=first,revision="2021-01-01"))
        call(member,"product-files",dict(upload,previous=first),400)
        call(owner,"product-files",dict(upload,lang="en"))
        self.assertEqual(len(json.loads(call(member,"tracking/files?product="+pid))["files"]),3)
        self.assertEqual(len(json.loads(call(owner,"products"))["files"]),2)
        did=secrets.token_hex(16)
        line=dict(un="1203",cl="3",kg=8,litres=10,product="Test",tc="2")
        snap=dict(rows=[dict(productId=pid)]*2,reference="=1+1",shipmentReport=dict(lines=[line,line],exempt=True))
        doc=dict(id=did,name="test.pdf",mode="adr",snapshot=json.dumps(snap),pdf=pdf)
        call(owner,"documents",doc)
        def docs(client):
            return json.loads(call(client,"tracking/stats"))["docs"]
        self.assertEqual(docs(outsider),[])
        self.assertEqual(len(docs(member)),1)
        self.assertTrue(json.loads(call(owner,"documents"))["documents"][0]["hasSds"])
        self.assertEqual([l["amount"] for l in docs(owner)[0]["lines"]],[8,8])
        args=dict(id=did,excluded=True)
        call(member,"documents/statistics",args,400)
        call(owner,"documents/statistics",dict(args,excluded="false"),400)
        call(owner,"documents",doc)
        self.assertEqual(len(docs(owner)),1)
        url=f"tracking/zip?id={did}&user={ids[0]}"
        call(outsider,url,expected=400)
        with zipfile.ZipFile(io.BytesIO(call(member,url))) as z:
            self.assertEqual(len(z.namelist()),3)
            self.assertIn("SDS-1-DA-2021-01-01.pdf",z.namelist())
        try:
            from openpyxl import load_workbook
        except ImportError:
            pass  # The minimal stdlib job runs without the Excel dependency.
        else:
            excel="tracking/excel?from=2000-01-01&to=2099-12-31"
            book=load_workbook(io.BytesIO(call(member,excel)))
            self.assertEqual(book.active["F2"].value,1)
            self.assertEqual(book.active["G2"].value,16)
            self.assertEqual(book["Godslinjer"]["B2"].data_type,"s")
            self.assertEqual(load_workbook(io.BytesIO(call(member,excel+"&cl=9"))).active.max_row,1)
            self.assertEqual(book["Godslinjer"]["A1"].value,"Udstedt")
            call(owner,"documents/statistics",args)
            self.assertEqual(load_workbook(io.BytesIO(call(member,excel))).active.max_row,1)
        call(owner,"documents/statistics",args)
        self.assertFalse(docs(member))
        self.assertTrue(json.loads(call(owner,"documents"))["documents"][0]["stats_excluded"])
        call(owner,"documents/visibility",dict(id=did,hidden=True))
        self.assertFalse(docs(member))
        call(member,url,expected=400)
        call(owner,"documents",dict(doc,snapshot=json.dumps(dict(snap,reference="changed"))))
        self.assertFalse(docs(owner))
        call(owner,"documents/statistics",dict(args,excluded=False))
        self.assertEqual([d["reference"] for d in docs(owner)],["changed"])
        call(owner,"products",dict(action="delete",id=pid))
        self.assertFalse(json.loads(call(owner,"documents"))["documents"][0]["hasSds"])
        call(owner,url,expected=400)
        call(owner,"documents/delete",dict(id=did))
        self.assertFalse(docs(owner))
        call(owner,"documents/statistics",args,400)
        call(owner,"tracking/pdf?id="+first,expected=400)

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_tracking_browser(self):
        import io
        import zipfile
        from openpyxl import load_workbook
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            p=browser.new_page(base_url=self.origin,viewport={"width":1280,"height":900})
            p.set_default_timeout(15000)
            def post(path,**data):
                r=p.request.post("/api/"+path,data=data,headers={"Origin":self.origin})
                assert r.ok,r.text()
                return r.json()
            post("login",email="admin@example.com",password=self.admin_password)
            post("products",action="create",classification="1203-1",name="Test",sku="XXX",density="0,8",flashpoint="-4")
            pid=p.request.get("/api/products").json()["products"][0]["id"]
            p.goto("/produkter")
            p.locator("[data-files]").click()
            p.locator("#new-file").click()
            p.fill("[name=revision]","2025-01-01")
            pdf=p.pdf()
            p.set_input_files("[name=file]",{"name":"test.pdf","mimeType":"application/pdf","buffer":pdf})
            p.click("dialog [type=submit]")
            p.locator("[data-replace]").wait_for()
            p.goto("/dokument?pickProduct="+pid)
            frame=p.frame_locator("#editor")
            frame.locator(".product-sheets").first.wait_for()
            editor=p.locator("#editor").element_handle().content_frame()
            snap=editor.evaluate("""()=>{Object.assign(draft.rows[0],{count:"4",amount:"2",unit:"kg",perPackage:true});return JSON.parse(shipmentSnapshot())}""")
            assert float(snap["shipmentReport"]["lines"][0]["litres"])==10
            frame.locator(".product-sheets").first.click()
            p.locator('dialog a').first.wait_for()
            did="a"*32
            post("documents",id=did,mode="adr",name="test.pdf",snapshot=json.dumps(snap),pdf=base64.b64encode(pdf).decode())
            p.goto("/statistik")
            self.assertEqual(p.locator("[name=state]").count(),0)
            p.locator(".graphs").wait_for()
            with p.expect_download() as download:
                p.click("#export")
            book=load_workbook(io.BytesIO(download.value.path().read_bytes()))
            assert book.active["G2"].value==8
            for width in [1280,390]:
                p.set_viewport_size({"width":width,"height":850})
                self.assertLessEqual(p.evaluate("document.body.scrollWidth"),width)
            p.goto("/")
            with p.expect_download() as download:
                p.locator('a[href*="tracking/zip"]').first.click()
            self.assertEqual(len(zipfile.ZipFile(download.value.path()).namelist()),2)
            self.assertIn("følg udviklingen over tid",p.locator(".cards").inner_text())
            p.get_by_role("button",name="Udelad fra statistik").click()
            p.get_by_role("button",name="Medtag i statistik").wait_for()
            self.assertFalse(p.request.get("/api/tracking/stats").json()["docs"])
            p.get_by_role("button",name="Medtag i statistik").click()
            p.get_by_role("button",name="Udelad fra statistik").wait_for()
            self.assertEqual(len(p.request.get("/api/tracking/stats").json()["docs"]),1)
            post("products",action="delete",id=pid)
            p.reload()
            p.locator("[data-statistics]").wait_for()
            self.assertEqual(p.locator('a[href*="tracking/zip"]').count(),0)
            p.goto("/statistik")
            p.locator(".graphs").wait_for()
            self.assertEqual(p.locator("#metrics .review").count(),0)
            self.assertIn("Mængde (kg / L)",p.locator("#metrics").inner_text())
            lines=[dict(un="1203",cl="3",tc="2",product="Test",kg=2.26,litres=5),
                   dict(un="1203",cl="3",tc="2",product="Test",litres=3.26),
                   dict(un="1203",cl="3",tc="2",product="Andet",kg=3.96)]
            post("documents",id="c"*32,mode="adr",name="Graph.pdf",
                 snapshot=json.dumps({"shipmentReport":{"lines":lines}}),pdf=base64.b64encode(pdf).decode())
            p.reload()
            un=p.locator('[data-graph="un"]')
            products=p.locator('[data-graph="product"]')
            self.assertEqual(un.locator("b").inner_text(),"17")
            def check_amount_charts(amount,count):
                for key in ("month","mode","tc"):
                    chart=p.locator(f'[data-graph="{key}"]')
                    self.assertIn("kg / L",chart.locator("h3").inner_text())
                    self.assertEqual(chart.locator("b").inner_text(),amount)
                    self.assertEqual(chart.locator("small").inner_text(),count)
            check_amount_charts("17","2 dokumenter")
            self.assertEqual(un.locator("small").inner_text(),"2 dokumenter")
            self.assertEqual(products.locator("b").all_text_contents(),["14","4"])
            self.assertEqual(products.locator("small").all_text_contents(),["2 dokumenter","1 dokument"])
            self.assertLessEqual(p.evaluate("document.body.scrollWidth"),390)
            p.select_option('#period [name="product"]',"Andet")
            check_amount_charts("4","1 dokument")
            self.assertEqual(un.locator("b").inner_text(),"4")
            self.assertEqual(un.locator("small").inner_text(),"1 dokument")
            post("documents",id="b"*32,mode="adr",name="Missing.pdf",
                 snapshot=json.dumps({"rows":[{"id":"1203-1"}]}),pdf=base64.b64encode(pdf).decode())
            p.reload()
            warning=p.locator("#metrics .review")
            self.assertIn("nettovægt eller volumen",warning.inner_text())
            self.assertIn("Missing.pdf",warning.inner_text())

    def test_private_product_list(self):
        admin, anonymous = self.browser(), self.browser()
        self.assertEqual(self.fetch(anonymous, "/api/products")[0], 401)
        self.assertEqual(self.login_admin(admin)[0], 200)
        product = {"action": "create", "name": "Eksempelvæske", "classification": "1203-1",
                   "packaging": "Papkasse(r)", "net": "2,5", "gross": "3", "environmental": True}
        self.assertEqual(self.fetch(admin, "/api/products", {**product, "classification": "missing"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", {**product, "packaging": "missing"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", product)[0], 200)
        self.assertEqual(self.fetch(admin, "/api/products", {**product, "name": "EKSEMPELVÆSKE"})[0], 400)
        saved = json.loads(self.fetch(admin, "/api/products")[1])["products"][0]
        self.assertEqual(saved["classification"], "1203-1")
        self.assertEqual(saved["packaging"], "Papkasse(r)")
        self.assertEqual((saved["net"], saved["gross"], saved["environmental"]), ("2.5", "3", True))
        self.assertEqual(self.fetch(admin, "/api/products", {**saved, "action": "update", "gross": "2"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", {**saved, "action": "update", "nem": "1"})[0], 400)
        fireworks = {**saved, "action": "update", "classification": "0336-1", "nemFactor": "0.25",
                     "firework": "DK/DEMO1234"}
        self.assertEqual(self.fetch(admin, "/api/products", {**fireworks, "nem": "1"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", {**fireworks, "nemFactor": "2"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", fireworks)[0], 200)
        updated = json.loads(self.fetch(admin, "/api/products")[1])["products"][0]
        self.assertEqual((updated["nemFactor"], updated["firework"]), ("0.25", "DK/DEMO1234"))
        fixed = {**fireworks, "nemFactor": "", "nem": "0.75"}
        self.assertEqual(self.fetch(admin, "/api/products", fixed)[0], 200)
        updated = json.loads(self.fetch(admin, "/api/products")[1])["products"][0]
        self.assertEqual((updated["nem"], updated["nemFactor"]), ("0.75", ""))
        self.assertIn("Eksempelvæske".encode(), self.fetch(admin, "/editor")[1])
        self.assertEqual(self.fetch(admin, "/api/products", {**saved, "action": "update", "name": "Nyt navn"})[0], 200)
        self.assertIn(b"Nyt navn", self.fetch(admin, "/editor")[1])
        self.assertEqual(self.fetch(admin, "/api/products", {"action": "delete", "id": saved["id"]})[0], 200)
        self.assertEqual(json.loads(self.fetch(admin, "/api/products")[1])["products"], [])

    def test_danish_draft_names(self):
        admin = self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        rows = {row["id"]: row for row in json.loads(self.fetch(admin, "/api/catalog")[1])}
        self.assertEqual(len(rows), 2944)
        self.assertEqual(rows["3358-1"]["names"][1][0], "VARMEAGGREGATER")
        self.assertIn("partikler som kan indåndes", rows["2862-2"]["da"])
        self.assertTrue(rows["3560-1"]["names"][0][0].startswith("TETRAMETHYLAMMONIUM"))
        self.assertIn(b"VARMEAGGREGATER", self.fetch(admin, "/editor")[1])

    def test_public_registration_creates_only_standard_users(self):
        client = self.browser()
        account = {"name": "Ny bruger", "email": "new-signup@example.com",
                   "password": secrets.token_urlsafe(24)}
        self.assertEqual(self.fetch(client, "/opret")[0], 200)
        for extra in ({"role": "admin"}, {"police": True}):
            self.assertEqual(self.fetch(client, "/api/register", {**account, **extra})[0], 400)
        self.assertEqual(self.fetch(client, "/api/register", account)[0], 201)
        self.assertEqual(self.fetch(client, "/api/register", account)[0], 409)
        self.assertEqual(self.fetch(client, "/api/login", account)[0], 200)
        user = json.loads(self.fetch(client, "/api/session")[1])["user"]
        self.assertEqual(user["role"], "user")
        self.assertFalse(user["police"])
        self.assertEqual(self.fetch(client, "/api/users")[0], 403)

    def test_verified_registration_profiles(self):
        handler = object.__new__(server.Handler)
        handler.server = Mock(origin=self.origin)
        handler.client_address = ("127.0.0.2", 1234)
        handler.json = Mock()
        password = secrets.token_urlsafe(24)
        with patch.object(server, "send_registration_link") as mail:
            for profile, email, role, police in (
                ("politi", "betjent@politi.dk", "user", True),
                ("admin", "medarbejder@cantell.dk", "admin", False),
                ("standard", "normal@cantell.dk", "user", False),
            ):
                signup = {"name": "Testbruger", "email": email, "password": password}
                handler.register(signup)
                self.assertEqual(handler.json.call_args.args[0], 400)
                handler.request_registration_link({"profile": profile, "email": email.upper()})
                self.assertEqual(handler.json.call_args.args[0], 200)
                sent_to, sent_profile, url = mail.call_args.args
                self.assertEqual((sent_to, sent_profile), (email, profile))
                self.assertTrue(url.startswith(self.origin + "/opret/bekraeft#"))
                token = url.split("#")[1]
                with server.database() as db:
                    self.assertIsNone(db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone())
                    row = db.execute("SELECT token FROM registration_links WHERE email=?", (email,)).fetchone()
                    self.assertEqual(row["token"], server.token_hash(token))
                handler.request_registration_link({"profile": profile, "email": email})
                self.assertEqual(handler.json.call_args.args[0], 429)
                finish = {"name": "Testbruger", "password": password, "token": token}
                handler.register(finish)
                self.assertEqual(handler.json.call_args.args[0], 201)
                client = self.browser()
                self.assertEqual(self.fetch(client, "/api/login", signup)[0], 200)
                user = json.loads(self.fetch(client, "/api/session")[1])["user"]
                self.assertEqual((user["role"], bool(user["police"])), (role, police))
                handler.register(finish)
                self.assertEqual(handler.json.call_args.args[0], 400)
            for email in ("test@cantell.dk.example.com", "test@sub.cantell.dk", "test@politi.dk"):
                with self.assertRaises(ValueError):
                    handler.request_registration_link({"profile": "admin", "email": email})
            handler.request_registration_link({"profile": "admin", "email": "expired@cantell.dk"})
            token = mail.call_args.args[2].split("#")[1]
            with patch.object(server.time, "time", return_value=time.time()+1801):
                handler.register({"name": "Test", "password": password, "token": token})
                self.assertEqual(handler.json.call_args.args[0], 400)
            mail.side_effect = OSError("Mail unavailable")
            handler.request_registration_link({"profile": "admin", "email": "retry@cantell.dk"})
            self.assertEqual(handler.json.call_args.args[0], 503)
            with server.database() as db:
                self.assertIsNone(db.execute("SELECT token FROM registration_links WHERE email=?",
                                             ("retry@cantell.dk",)).fetchone())

    def test_existing_user_role(self):
        admin, user = self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        credentials = {"email": "role@example.com", "password": secrets.token_urlsafe(24)}
        self.assertEqual(self.fetch(admin, "/api/users", {**credentials, "action": "create",
                              "name": "Rolletest", "role": "user", "police": True})[0], 200)
        self.assertEqual(self.fetch(user, "/api/login", credentials)[0], 200)
        account = json.loads(self.fetch(user, "/api/session")[1])["user"]
        change = {"action": "role", "id": account["id"], "role": "admin"}
        self.assertEqual(self.fetch(user, "/api/users", change)[0], 403)
        self.assertEqual(self.fetch(admin, "/api/users", {**change, "role": "invalid"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/users", change)[0], 200)
        self.assertEqual(self.fetch(user, "/api/users")[0], 200)
        change["role"] = "user"
        self.assertEqual(self.fetch(user, "/api/users", change)[0], 400)
        self.assertEqual(self.fetch(admin, "/api/users", change)[0], 200)
        self.assertEqual(self.fetch(user, "/api/users")[0], 403)
        self.assertTrue(json.loads(self.fetch(user, "/api/session")[1])["user"]["police"])

    def test_police_presets_and_private_product_isolation(self):
        admin, user, standard = self.browser(), self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        marker = "Eksempel til Politi-profil"
        ordinary = {"action": "create", "role": "user", "name": "Standardbruger", "password": secrets.token_urlsafe(24)}
        police = {**ordinary, "name": "Profilbruger", "email": "profil@example.com", "police": True}
        standard_data = {**ordinary, "email": "standardprofile@example.com"}
        for data, browser in ((police, user), (standard_data, standard)):
            self.assertEqual(self.fetch(admin, "/api/users", data)[0], 200)
            self.assertEqual(self.fetch(browser, "/api/login",
                                        {key: data[key] for key in ("email", "password")})[0], 200)
        users = json.loads(self.fetch(admin, "/api/users")[1])["users"]
        target = next(item for item in users if item["email"] == police["email"])
        self.assertTrue(target["police"])
        self.assertEqual(self.fetch(user, "/api/users",
                                   {"action": "police", "id": target["id"], "police": False})[0], 403)

        product = {"action": "create", "name": "Privat eksempel", "classification": "1648-1", "packaging": ""}
        self.assertEqual(self.fetch(user, "/api/products", product)[0], 200)
        products = json.loads(self.fetch(user, "/api/products")[1])["products"]
        self.assertEqual([item["name"] for item in products], [marker, product["name"]])
        for other in (admin, standard):
            self.assertNotIn(product["name"].encode(), self.fetch(other, "/editor")[1])
            self.assertNotIn(product["name"].encode(), self.fetch(other, "/api/products")[1])
            for action in ("update", "delete"):
                self.assertEqual(self.fetch(other, "/api/products", {**product, "action": action,
                                           "id": products[1]["id"]})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/products", product)[0], 200)
        admin_product = json.loads(self.fetch(admin, "/api/products")[1])["products"][0]
        self.assertNotEqual(admin_product["id"], products[1]["id"])
        self.assertEqual(self.fetch(admin, "/api/products", {"action": "delete", "id": admin_product["id"]})[0], 200)
        self.assertIn(marker.encode(), self.fetch(user, "/editor")[1])
        self.assertNotIn(marker.encode(), self.fetch(standard, "/editor")[1])
        self.assertNotIn(marker.encode(), self.fetch(standard, "/api/products")[1])
        self.assertEqual(self.fetch(user, "/api/products", {"action": "delete", "id": products[0]["id"]})[0], 400)

        self.assertEqual(self.fetch(admin, "/api/users",
                                   {"action": "police", "id": target["id"], "police": False})[0], 200)
        self.assertNotIn(marker.encode(), self.fetch(user, "/api/products")[1])
        self.assertEqual(self.fetch(admin, "/api/users",
                                   {"action": "police", "id": target["id"], "police": True})[0], 200)
        self.assertIn(marker.encode(), self.fetch(user, "/api/products")[1])
        self.assertEqual(self.fetch(user, "/api/products",
                                   {"action": "delete", "id": products[1]["id"]})[0], 200)

    def test_account_roles_and_draft_isolation(self):
        admin, user = self.browser(), self.browser()
        self.assertEqual(self.fetch(user, "/editor?version=2027")[0], 401)
        self.assertEqual(self.fetch(user, "/api/login", {}, origin="https://example.net")[0], 403)

        status, _, headers = self.login_admin(admin)
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        password = secrets.token_urlsafe(24)
        account = {"action": "create", "role": "user", "name": "Testbruger",
                   "email": "user@example.com", "password": password}
        self.assertEqual(self.fetch(admin, "/api/users", account)[0], 200)
        self.assertEqual(self.fetch(admin, "/api/users", account)[0], 400)
        self.assertEqual(self.fetch(user, "/api/login",
                                   {"email": account["email"], "password": password})[0], 200)
        self.assertEqual(self.fetch(user, "/api/users")[0], 403)

        marker = secrets.token_hex(16)
        self.assertEqual(self.fetch(admin, "/api/draft", {
            "slot": "2027", "changes": [["roadDocument", marker]],
        })[0], 200)
        self.stop(self.process)
        type(self).start_portal()
        self.assertIn(marker.encode(), self.fetch(admin, "/editor?version=2027")[1])
        fresh_admin = self.browser()
        self.assertEqual(self.login_admin(fresh_admin)[0], 200)
        self.assertNotIn(marker.encode(), self.fetch(user, "/editor?version=2027")[1])

        document_id = secrets.token_hex(16)
        sample_pdf = b"%PDF-1.4\n%%EOF\n"
        history_entry = {"id": document_id, "name": "Transportdokument.pdf", "mode": "multimodal",
                         "pdf": base64.b64encode(sample_pdf).decode(), "snapshot": json.dumps({"sender": marker})}
        self.assertEqual(self.fetch(admin, "/api/documents", history_entry)[0], 200)
        self.assertEqual(self.fetch(admin, "/api/documents", history_entry)[0], 200)
        self.stop(self.process)
        type(self).start_portal()
        history = json.loads(self.fetch(admin, "/api/documents")[1])
        self.assertEqual([doc["id"] for doc in history["documents"]], [document_id])
        status, body, headers = self.fetch(admin, f"/api/documents/{document_id}/pdf")
        self.assertEqual((status, body), (200, sample_pdf))
        self.assertIn("frame-ancestors 'self'", headers["Content-Security-Policy"])
        self.assertEqual(json.loads(self.fetch(user, "/api/documents")[1])["documents"], [])
        self.assertEqual(self.fetch(user, f"/api/documents/{document_id}/pdf")[0], 404)
        self.assertEqual(self.fetch(user, f"/editor?history={document_id}")[0], 404)
        self.assertIn(marker.encode(), self.fetch(admin, f"/editor?history={document_id}")[1])
        self.assertEqual(self.fetch(admin, "/api/draft", {"slot": "adr", "historyId": document_id,
                         "changes": [["roadDocument", "{}"]]} )[0], 200)
        self.assertNotIn(marker.encode(), self.fetch(admin, f"/editor?history={document_id}")[1])
        self.assertIn(marker.encode(), self.fetch(admin, "/editor")[1])

        updated_entry = {**history_entry, "name": "Opdateret.pdf", "mode": "adr",
                         "snapshot": json.dumps({"sender": "Ny afsender", "recipient": "Modtager", "issuerName": "Udsteder", "reference": "A85"})}
        self.assertEqual(self.fetch(admin, "/api/documents", updated_entry)[0], 200)
        saved = json.loads(self.fetch(admin, "/api/documents")[1])["documents"]
        self.assertEqual([(doc["id"], doc["name"], doc["mode"]) for doc in saved],
                         [(document_id, "Opdateret.pdf", "adr")])
        self.assertEqual((saved[0]["sender"], saved[0]["recipient"], saved[0]["issuer"]),
                         ("Ny afsender", "Modtager", "Udsteder"))
        self.assertEqual(saved[0]["reference"], "A85")
        self.assertIn(b"Ny afsender", self.fetch(admin, f"/editor?history={document_id}")[1])
        self.assertEqual(self.fetch(user, "/api/documents/delete", {"id": document_id})[0], 200)
        self.assertEqual(self.fetch(admin, f"/api/documents/{document_id}/pdf")[0], 200)
        self.assertEqual(self.fetch(admin, "/api/documents/delete", {"id": document_id})[0], 200)
        self.assertEqual(self.fetch(admin, f"/api/documents/{document_id}/pdf")[0], 404)
        self.assertEqual(self.fetch(admin, f"/editor?history={document_id}")[0], 404)
        self.assertEqual(json.loads(self.fetch(admin, "/api/documents")[1])["documents"], [])

        users = json.loads(self.fetch(admin, "/api/users")[1])["users"]
        target = next(row["id"] for row in users if row["email"] == account["email"])
        self.assertEqual(self.fetch(admin, "/api/users", {
            "action": "active", "id": target, "active": False,
        })[0], 200)
        self.assertEqual(self.fetch(user, "/api/catalog?version=2027")[0], 401)

    def test_admin_document_usage_and_pdf_access(self):
        admin, owner, anonymous = self.browser(), self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        credentials = {"email": "document-usage@example.com", "password": "test-password"}
        self.assertEqual(self.fetch(admin, "/api/users", {**credentials, "action": "create",
                         "name": "Dokumentbruger", "role": "user"})[0], 200)
        self.assertEqual(self.fetch(owner, "/api/login", credentials)[0], 200)
        owner_id = json.loads(self.fetch(owner, "/api/session")[1])["user"]["id"]
        endpoint = f"/api/admin/users/{owner_id}/documents"
        document_id, preview_id, saved_generation, replacement_generation = (
            secrets.token_hex(16) for _ in range(4)
        )
        pdf = b"%PDF-1.4\n%%EOF\n"
        document = {"id": document_id, "name": "Transportdokument.pdf", "mode": "adr",
                    "snapshot": json.dumps({"sender": "Afsender"}), "pdf": base64.b64encode(pdf).decode()}

        self.assertEqual(self.fetch(owner, "/api/documents", document)[0], 200)
        usage = json.loads(self.fetch(admin, endpoint)[1])["usage"]
        self.assertEqual((usage["generated"], usage["saved"]), (0, 1))
        generation_endpoint = "/api/documents/generations"
        for generation_id in (preview_id, saved_generation, preview_id):
            self.assertEqual(self.fetch(owner, generation_endpoint, {"id": generation_id})[0], 200)
        self.assertEqual(self.fetch(owner, generation_endpoint, {"id": "invalid"})[0], 400)
        for generation_id in (saved_generation, replacement_generation, replacement_generation):
            self.assertEqual(self.fetch(owner, "/api/documents", {**document, "generationId": generation_id})[0], 200)

        result = json.loads(self.fetch(admin, endpoint)[1])
        self.assertEqual(result["usage"], {"name": "Dokumentbruger", "email": credentials["email"],
                                          "generated": 3, "saved": 1})
        self.assertEqual([doc["id"] for doc in result["documents"]], [document_id])
        pdf_endpoint = f"{endpoint}/{document_id}/pdf"
        status, body, headers = self.fetch(admin, pdf_endpoint)
        self.assertEqual((status, body, headers["Cache-Control"]), (200, pdf, "no-store"))
        for path in (endpoint, pdf_endpoint):
            self.assertEqual(self.fetch(anonymous, path)[0], 401)
            self.assertEqual(self.fetch(owner, path)[0], 403)
        self.assertEqual(self.fetch(admin, f"/api/documents/{document_id}/pdf")[0], 404)
        self.assertEqual(self.fetch(admin, pdf_endpoint, {})[0], 404)
        self.assertEqual(self.fetch(owner, "/api/documents/delete", {"id": document_id})[0], 200)
        self.assertEqual(self.fetch(admin, pdf_endpoint)[0], 404)
        result = json.loads(self.fetch(admin, endpoint)[1])
        self.assertEqual((result["usage"]["generated"], result["usage"]["saved"], result["documents"]), (3, 0, []))

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_iata_editor_reuses_packaging_across_modes(self):
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as playwright:
            executable = os.environ.get("CANTELL_CHROMIUM_PATH")
            browser = playwright.chromium.launch(executable_path=executable)
            page = browser.new_page(base_url=self.origin)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            response = page.request.post("/api/login", headers={"Origin": self.origin}, data={
                "email": "admin@example.com", "password": self.admin_password,
            })
            self.assertTrue(response.ok)
            page.goto("/dokument")
            editor = page.frame_locator("#editor")
            page.evaluate("""() => {
                window.renders = [];
                addEventListener("message", event => {
                    if (event.data?.type === "cantell:render") renders.push(event.data);
                });
            }""")

            def mode(name):
                page.locator(f'#document-mode label:has(input[value="{name}"])').click()
                expect(editor.locator("body.is-iata")).to_have_count(int(name == "iata"))

            editor.locator("#sender").fill("Testafsender")
            editor.locator("#recipient").fill("Testmodtager")
            editor.locator("#issuer-details summary").click()
            editor.locator("#date").fill("2026-03-07")
            editor.locator("#issuerName").fill("Testunderskriver")
            editor.locator(".search").fill("1088")
            editor.locator(".suggestions button").first.click()
            editor.locator('[data-field="count"]').fill("2")
            editor.locator('[data-field="pack"]').fill("Dunke")
            editor.locator('[data-field="unit"]').select_option("L")
            editor.locator('[data-field="amount"]').fill("8")
            editor.locator("[data-add-package]").click()
            editor.locator('[data-package="count"]').fill("3")
            editor.locator('[data-package="pack"]').fill("Tromler")
            editor.locator('[data-package="unit"]').select_option("L:per")
            editor.locator('[data-package="amount"]').fill("2")

            mode("iata")
            editor.locator("#iata-details summary").click()
            expect(editor.locator("#iataEdition")).to_have_value("67")
            pi = editor.locator(".iata-pi")
            expect(pi.locator("option")).to_have_text([
                "Vælg pakkeinstruktion",
                "Y341 · Begrænset mængde · 1 L pr. kolli",
                "353 · Passenger and Cargo Aircraft · 5 L pr. kolli",
                "364 · Cargo Aircraft Only · 60 L pr. kolli",
            ])
            expect(editor.locator(".selection")).to_have_text("UN 1088 ACETAL · 3 · II")
            expect(editor.locator(".iata-technical")).to_be_hidden()
            expect(editor.locator('[data-field="count"]')).to_have_value("2")
            expect(editor.locator('[data-field="pack"]')).to_have_value("Dunke")
            expect(editor.locator('[data-air="quantity"]')).to_have_value("4")
            expect(editor.locator('[data-package="amount"]')).to_have_value("2")
            editor.locator('[data-air="quantity"]').fill("3")
            editor.locator('[data-package="amount"]').fill("1")
            pi.select_option("lq")
            editor.locator('[data-package="option"]').select_option("pax")
            preview = page.locator('[data-editor-action="pdf"]')
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("højst 1 L")
            pi.select_option("cao")
            expect(editor.locator("#iataAircraft")).to_have_value("cao")
            editor.locator('[data-field="pack"]').fill("4G Papkasser")
            editor.locator('[data-package="pack"]').fill("1A2 Ståltromler")

            editor.locator("#iataCarriageClause").check()
            for name in ("iata", "multimodal", "adr"):
                mode(name)
                expect(editor.locator('[data-field="pack"]')).to_have_value("4G Papkasser")
                expect(editor.locator('[data-package="pack"]')).to_have_value("1A2 Ståltromler")
                preview.click()
                page.wait_for_function(
                    'design => renders.some(render => render.design === design)',
                    arg={"adr": "road"}.get(name, name)
                )
                result = page.evaluate("renders.at(-1)")
                self.assertIn({"adr":"07-03-2026","multimodal":"07-MAR-2026","iata":"2026-03-07"}[name],result["html"])
                self.assertIn("1088", result["html"])
                self.assertIn("II", result["html"])
                self.assertNotIn("ADR 1.1.3.6", result["html"])
                self.assertIn("ADR transport category 2", result["html"])
                if name in ("iata","multimodal"):
                    self.assertIn("ADR transport category 2: 9 L · 27 points", result["html"])
                    self.assertNotIn("Total: 27 points", result["html"])
                    self.assertEqual("Carriage in accordance with ADR 1.1.4.2.1" in result["html"],name == "iata")
                if name == "iata":
                    self.assertIn("364", result["html"])
                    self.assertIn("Acetal", result["html"])
                    self.assertIn('data-iata-pack="Fibreboard box"', result["html"])
                    self.assertIn('data-iata-pack="Steel drum"', result["html"])
                    self.assertNotIn("4G Fibreboard", result["html"])
                    self.assertNotIn("1A2 Steel", result["html"])
                else:
                    self.assertIn("4G Fibreboard boxes", result["html"])
                    self.assertIn("1A2 Steel drums", result["html"])
                    expect(editor.locator('[data-field="amount"]')).to_have_value("6")
                    expect(editor.locator('[data-package="amount"]')).to_have_value("1")
                expect(page.locator("dialog[open] #save-preview")).to_be_visible(timeout=20000)
                page.keyboard.press("Escape")
            for transport in ("multimodal","iata"):
                mode(transport)
                checks = editor.locator("body").evaluate("""() => {
                    const original = draft.rows;
                    try {
                        const row = {...defaultRow(),id:"3082-1",count:"2",pack:"Dunke",unit:"L",perPackage:true};
                        row.air.unit = "L";
                        draft.rows = [row];
                        return ["500","500.01",""].map(value => {
                            row.amount = value;
                            row.air.quantity = value;
                            return pointsEnglish();
                        });
                    } finally {
                        draft.rows = original;
                    }
                }""")
                self.assertEqual(checks[0],"ADR transport category 3: 1,000 L · 1,000 points")
                self.assertEqual(checks[1:],["",""])
            mode("multimodal")
            editor.locator(".search").fill("3082")
            editor.locator(".suggestions button").first.click()
            danish = editor.locator("[data-field=techDa]")
            english = editor.locator("[data-field=techEn]")
            expect(danish).to_be_hidden()
            expect(english).to_be_visible()
            english.fill("Test substance")
            def missing_terms():
                return editor.locator("body").evaluate("""() => {
                    const missing = [];
                    validate((message,selector) => { if (selector.includes("tech")) missing.push(selector); });
                    return missing;
                }""")
            self.assertEqual(missing_terms(),[])
            self.assertIn("(Test substance)",editor.locator("body").evaluate("() => makeMultimodalPdf().textContent"))
            mode("adr")
            expect(danish).to_be_visible()
            self.assertEqual(set(missing_terms()),{"[data-field=techDa]"})
            editor.locator("#sender").fill("Afsender, DANMARK")
            editor.locator("#recipient").fill("Modtager, Denmark")
            danish.fill("Dansk stofnavn")
            expect(english).to_be_hidden()
            self.assertEqual(missing_terms(),[])
            domestic = editor.locator("body").evaluate("() => makePdfNode().textContent")
            self.assertIn("07-03-2026",domestic)
            self.assertIn("Dansk stofnavn",domestic)
            self.assertNotIn("Test substance",domestic)
            editor.locator("#recipient").fill("Modtager, Danmarksvej")
            expect(english).to_be_visible()
            self.assertIn("Test substance",editor.locator("body").evaluate("() => makePdfNode().textContent"))
            editor.locator("#recipient").fill("Denmark")
            mode("rid")
            expect(danish).to_be_hidden()
            expect(english).to_be_visible()
            rail = editor.locator("body").evaluate("""() => {
                const row = byId.get("1203-1");
                const model = {...defaultRow(), id:row.id, bulk:true};
                const tank = goodsText(row,model,"en");
                model.bulk = false;
                return [makePdfNode().textContent,tank,goodsText(row,model,"en")];
            }""")
            self.assertIn("Description of dangerous goods",rail[0])
            self.assertIn("Test substance",rail[0])
            self.assertNotIn("Godsidentifikation",rail[0])
            self.assertNotIn("Dansk stofnavn",rail[0])
            self.assertTrue(rail[1].startswith("33, UN 1203 "))
            self.assertTrue(rail[2].startswith("UN 1203 "))
            self.assertNotIn("(D/E)",rail[1])
            mode("multimodal")
            expect(english).to_be_visible()
            sea = editor.locator("body").evaluate("() => makeMultimodalPdf().textContent")
            self.assertIn("07-MAR-2026",sea)
            self.assertIn("Test substance",sea)
            self.assertEqual(errors, [])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_radioactive_declaration_per_package(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            account = {"email": "rad-test@example.com", "password": secrets.token_urlsafe(24)}
            for endpoint, body in [("register", {**account, "name": "Test"}), ("login", account)]:
                self.assertTrue(page.request.post("/api/" + endpoint, headers={"Origin": self.origin}, data=body).ok)
            page.add_init_script('addEventListener("message",e=>{if(e.data?.type==="cantell:render")window.render=e.data.html})')
            page.goto("/dokument?version=iata")
            editor = page.frame_locator("#editor")
            editor.locator("#issuer-details summary").click()
            editor.locator("#issuerName").fill("Test")
            editor.locator(".search").fill("2915")
            editor.locator(".suggestions button").first.click()
            expect(editor.locator(".iata-pi")).to_contain_text("10.3")
            editor.locator('[data-field=count]').fill("1")
            editor.locator('[data-field=pack]').fill("Type A package")
            editor.locator("[data-add-package]").click()
            editor.locator('[data-package=count]').fill("2")
            editor.locator('[data-package=pack]').fill("Type A package")
            editor.locator(".iata-row-details summary").click()
            for field,category,activity in [("air","II-YELLOW","50 MBq"),("package","I-WHITE","2 MBq")]:
                editor.locator(f'[data-{field}=category]').select_option(category)
                editor.locator(f'[data-{field}=radContent]').fill("Tc-99m, liquid solution")
                editor.locator(f'[data-{field}=radActivity]').fill(activity)
            preview = page.locator('[data-editor-action=pdf]')
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("transportindeks")
            editor.locator('[data-air=ti]').fill("0.3")
            editor.locator('[data-air=dimensions]').fill("20 × 20 × 25 cm")
            preview.click()
            expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
            html = page.evaluate("window.render")
            for value in ["II-YELLOW", "TI 0.3", "20 × 20 × 25 cm", "I-WHITE", "Tc-99m", "50 MBq", "2 MBq"]:
                self.assertIn(value, html)
            self.assertIn('<td class="lines">Tc-99m, liquid solution<br>1', html)
            self.assertNotIn("See Part", html)
            page.reload()
            expect(editor.locator('[data-package=category]')).to_have_value("I-WHITE")
            def switch_mode(name):
                page.locator(f'#document-mode label:has(input[value="{name}"])').click()

            panels = editor.locator(".rad-package")
            switch_mode("adr")
            expect(panels).to_have_count(2)
            primary, second = panels.first, panels.last
            expect(primary.locator("[data-rad-amount]")).to_have_value("50")
            expect(second.locator("[data-rad=ti]")).to_be_hidden()
            primary.locator("[data-rad-nuclide]").fill("Tc-99m")
            primary.locator("[data-rad-form]").fill("pertechnetate solution")
            primary.locator("[data-rad-amount]").fill("60")
            primary.locator("[data-rad-unit]").select_option("MBq")
            primary.locator("[data-rad=radCert]").fill("TEST/123")
            primary.locator("[data-rad=ti]").fill("")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("transportindeks")
            primary.locator("[data-rad=ti]").fill("0.4")
            for name in ["adr","multimodal"]:
                switch_mode(name)
                preview.click()
                expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
                html = page.evaluate("window.render")
                for value in ["Tc-99m, pertechnetate solution", "60 MBq per package", "II-YELLOW", "TI 0.4",
                              "TEST/123", "2 MBq per package", "I-WHITE"]:
                    self.assertIn(value, html)
                self.assertNotIn("25 cm", html)
                page.locator("#modal header button").first.click()
            switch_mode("iata")
            expect(editor.locator("[data-air=radActivity]")).to_have_value("60 MBq")
            expect(editor.locator("[data-air=radContent]")).to_have_value("Tc-99m, pertechnetate solution")
            switch_mode("adr")
            editor.locator(".search").click()
            editor.locator(".search").fill("2910")
            editor.locator(".suggestions button").first.click()
            expect(primary.locator("[data-rad=category]")).to_be_hidden()
            expect(primary.locator("[data-rad=radCert]")).to_have_value("")
            expect(primary.locator("[data-rad=radCert]")).to_be_visible()
            preview.click()
            expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
            self.assertNotIn("II-YELLOW", page.evaluate("window.render"))
            browser.close()

    def test_segregation_group_fingerprint(self):
        from server_render import fingerprint
        previous = {"rows": [{"id": "1760-1"}]}
        def with_group(value):
            return json.dumps({"rows": [{"id": "1760-1", "segregationGroup": value}]})
        self.assertEqual(fingerprint(json.dumps(previous), "multimodal"), fingerprint(with_group("none"), "multimodal"))
        self.assertEqual(fingerprint(json.dumps(previous), "multimodal"), fingerprint(with_group(""), "multimodal"))
        self.assertNotEqual(fingerprint(with_group("SGG1"), "multimodal"), fingerprint(with_group("SGG18"), "multimodal"))
        self.assertEqual(fingerprint(with_group("SGG1"), "adr"), fingerprint(with_group("SGG18"), "adr"))

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_multimodal_segregation_groups(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin, viewport={"width": 390, "height": 850})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            account = {"email": "sgg-check@example.com", "password": secrets.token_urlsafe(24)}
            for endpoint, body in [("register", {**account, "name": "SGG Test"}), ("login", account)]:
                self.assertTrue(page.request.post("/api/" + endpoint, headers={"Origin": self.origin}, data=body).ok)
            page.goto("/dokument?version=multimodal")
            editor = page.frame_locator("#editor")
            cards = editor.locator(".goods-card")
            first = cards.first
            def pick(card,un):
                card.locator(".search").click()
                card.locator(".search").fill(un)
                card.locator(".suggestions button").first.click()
            def group(card):
                return card.locator("[data-field=segregationGroup]")
            def errors_for_groups():
                return editor.locator("body").evaluate("""() => {
                    const errors = [];
                    validate((message,selector) => {if (selector.includes("segregationGroup")) errors.push(message)});
                    return errors;
                }""")
            def pdf_rows():
                return editor.locator("body").evaluate("""() => {
                    const pdf = makeMultimodalPdf();
                    return [...pdf.querySelectorAll(".imdg-goods tbody tr")].map(tr => tr.innerText);
                }""")
            expect(group(first)).to_be_hidden()
            pick(first,"1760")
            expect(group(first)).to_be_visible()
            expect(group(first)).to_have_value("")
            expect(group(first).locator("option")).to_have_count(20)
            self.assertTrue(first.locator(".sgg-control").evaluate(
                "e => e.scrollWidth <= e.clientWidth + 1"))
            # The floating editor actions are intentionally hidden on mobile.
            page.set_viewport_size({"width": 1280, "height": 850})
            first.locator("[data-field=techEn]").fill("Test acid mixture")
            self.assertEqual(len(errors_for_groups()),1)
            page.locator("[data-editor-action=pdf]").click()
            expect(group(first)).to_have_attribute("aria-invalid","true")
            group(first).select_option("SGG1")
            self.assertEqual(errors_for_groups(),[])
            self.assertIn("IMDG Code segregation group SGG1",pdf_rows()[0])
            first.locator(".sgg-more summary").click()
            first.locator("[data-sgg-extra]").first.select_option("SGG7")
            self.assertIn("IMDG Code segregation group SGG7",pdf_rows()[0])
            first.locator("[data-sgg-extra]").first.select_option("")
            self.assertNotIn("SGG7",pdf_rows()[0])
            page.locator("[data-editor-action=add]").click()
            second = cards.last
            pick(second,"1760")
            second.locator("[data-field=techEn]").fill("Test alkali mixture")
            group(second).select_option("SGG18")
            texts = pdf_rows()
            self.assertIn("IMDG Code segregation group SGG1",texts[0])
            self.assertNotIn("SGG18",texts[0])
            self.assertIn("IMDG Code segregation group SGG18",texts[1])
            self.assertNotRegex(texts[1],r"\bSGG1\b")
            group(second).select_option("none")
            self.assertNotIn("IMDG Code segregation group",pdf_rows()[1])
            self.assertEqual(errors_for_groups(),[])
            group(second).select_option("SGG18")
            # A preassigned N.O.S. group is not a new declaration. Group
            # membership still participates in the existing segregation check.
            pick(first,"3264")
            expect(group(first)).to_be_hidden()
            self.assertNotIn("IMDG Code segregation group",pdf_rows()[0])
            expect(editor.locator("#segregation")).to_contain_text("SGG18")
            pick(first,"2742")
            expect(group(first)).to_be_hidden()
            pick(first,"1789")
            expect(group(first)).to_be_hidden()
            pick(first,"1993")
            expect(group(first)).to_be_visible()
            group(first).select_option("none")
            page.locator('#document-mode label:has(input[value="adr"])').click()
            expect(group(first)).to_be_hidden()
            expect(group(second)).to_be_hidden()
            self.assertNotIn("IMDG Code segregation group",editor.locator("body").evaluate("() => makePdfNode().textContent"))
            page.locator('#document-mode label:has(input[value="rid"])').click()
            expect(group(second)).to_be_hidden()
            page.locator('#document-mode label:has(input[value="iata"])').click()
            expect(group(second)).to_be_hidden()
            page.locator('#document-mode label:has(input[value="multimodal"])').click()
            expect(group(second)).to_have_value("SGG18")
            second.locator("[data-field=techEn]").fill("Changed technical name")
            expect(group(second)).to_have_value("")
            group(second).select_option("SGG18")
            # Verify sanitized snapshots used for saved drafts and the server renderer.
            self.assertEqual(editor.locator("body").evaluate("""() => {
                const restored = sanitizeDraft(JSON.parse(JSON.stringify(draft)));
                return restored.rows.map(row => row.segregationGroup);
            }"""), ["none","SGG18"])
            self.assertEqual(editor.locator("body").evaluate("""() => sanitizeDraft({
                rows:[{...draft.rows[1],segregationGroup:"SGG99"}]
            }).rows[0].segregationGroup"""), "")
            pick(second,"1760")
            expect(group(second)).to_have_value("")
            self.assertEqual(errors,[])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_segregation_and_modal_lookup(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin, viewport={"width":390,"height":850})
            account = {"email": "modal-check@example.com", "password": secrets.token_urlsafe(24)}
            for endpoint, body in [("register", {**account, "name": "Test"}), ("login", account)]:
                self.assertTrue(page.request.post("/api/" + endpoint, headers={"Origin": self.origin}, data=body).ok)
            page.goto("/stoffer")
            page.locator("#search").fill("0007")
            page.locator("#results button").first.click()
            modal = page.locator("#modal")
            expect(modal.locator(".lookup-panel h3").first).to_contain_text("ADR")
            expect(modal.locator(".lookup-panel").filter(has_text="IMDG · Søtransport")).to_contain_text("F-B, S-X")
            self.assertLessEqual(modal.evaluate("e=>e.scrollWidth"), modal.evaluate("e=>e.clientWidth"))
            page.set_viewport_size({"width":1280,"height":850})
            modal.get_by_role("link",name="Brug i ADR-dokument").click()
            editor = page.frame_locator("#editor")
            box = editor.locator("#segregation")
            expect(box).to_be_hidden()
            page.locator("[data-editor-action=add]").click()
            cards = editor.locator(".goods-card")
            def pick(card,un):
                card.locator(".search").click()
                card.locator(".search").fill(un)
                card.locator(".suggestions button").first.click()

            expect(box).to_be_hidden()
            pick(cards.first,"1203")
            pick(cards.last,"1203")
            expect(box).to_be_hidden()
            pick(cards.first,"0007")
            expect(box).to_contain_text("7.5.2.1")
            page.locator("[data-editor-action=pdf]").click()
            expect(box).to_have_attribute("aria-invalid","true")
            page.locator('#document-mode label:has(input[value="multimodal"])').click()
            pick(cards.first,"1789")
            pick(cards.last,"1824")
            expect(box).to_contain_text("SG36")
            expect(box).to_contain_text("SGG18")
            page.locator('#document-mode label:has(input[value="iata"])').click()
            expect(box).not_to_contain_text("SG36")
            pick(cards.first,"1088")
            pick(cards.last,"1498")
            expect(box).to_contain_text("adskillelse ved lastning")
            link = cards.last.locator("[data-field=together]")
            link.check()
            expect(box).to_contain_text("må ikke sammenpakkes")
            link.uncheck()
            first = cards.first.locator(".iata-assignment")
            second = cards.last.locator(".iata-assignment")
            self.assertEqual(second.locator("option").all_text_contents(), ["Ikke i overpack","Overpack #1"])
            first.select_option(index=1)
            self.assertEqual(second.locator("option").all_text_contents(), ["Ikke i overpack","Overpack #1","Overpack #2"])
            second.select_option(index=2)
            remaining_id = second.input_value()
            first.select_option(index=0)
            self.assertEqual(second.input_value(),remaining_id)
            self.assertEqual(second.locator("option:checked").inner_text(),"Overpack #1")
            first.select_option(index=1)
            expect(box).to_contain_text("må ikke være i samme overpack")
            page.locator("[data-editor-action=pdf]").click()
            expect(editor.locator("#editor-message")).to_contain_text("samme overpack")
            cards.last.locator("[data-remove]").click()
            expect(box).to_be_hidden()
            self.assertEqual(first.locator("option").all_text_contents(), ["Ikke i overpack","Overpack"])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_product_nem_factor(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            headers = {"Origin":self.origin}
            account = {"email":"nem-factor@example.com","password":secrets.token_urlsafe(24)}
            for path,data in [("register",{**account,"name":"Test"}),("login",account)]:
                self.assertTrue(page.request.post("/api/"+path,headers=headers,data=data).ok)
            self.assertTrue(page.request.post("/api/products",headers=headers,data={
                "action":"create","name":"Faktorprodukt","classification":"0014-1","nameIndex":2,
                "nemFactor":"0.25","net":"10","packaging":"Papkasse(r)"
            }).ok)
            page.goto("/dokument")
            card = page.frame_locator("#editor").locator(".goods-card").first
            card.locator(".goods-source").select_option("products")
            card.locator(".search").fill("Faktorprodukt")
            card.locator(".suggestions button").first.click()
            card.locator("[data-field=count]").fill("2")
            amount = card.locator("[data-field=amount]")
            nem = card.locator("[data-field=nem]")
            expect(nem).to_have_value("5")
            amount.fill("40")
            expect(card.locator("[data-field=net]")).to_have_value("40")
            expect(nem).to_have_value("10")
            card.locator("[data-field=unit]").select_option("kg:per")
            expect(nem).to_have_value("5")
            nem.fill("4")
            amount.fill("24")
            expect(nem).to_have_value("4")
            nem.fill("")
            expect(nem).to_have_value("6")
            card.locator("[data-add-package]").click()
            card.locator("[data-package=count]").fill("3")
            card.locator("[data-package=amount]").fill("8")
            expect(card.locator("[data-package=nem]")).to_have_value("2")
            for mode in ("rid","multimodal","iata"):
                page.locator(f'#document-mode label:has(input[value="{mode}"])').click()
                expect(nem).to_have_value("6")
                expect(card.locator("[data-package=nem]")).to_have_value("2")
            card.locator("[data-air=quantity]").fill("12")
            expect(nem).to_have_value("3")
            self.assertEqual(card.evaluate("() => documentLines().map(line => line.nem)"),["6","6"])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_preview_empty_rows_product_defaults_and_air_nem(self):
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            account = {"email": "preview@example.com", "password": secrets.token_urlsafe(24)}
            for endpoint, body in [("register", {**account, "name": "Test"}), ("login", account)]:
                self.assertTrue(page.request.post("/api/" + endpoint, headers={"Origin": self.origin}, data=body).ok)
            page.add_init_script('addEventListener("message",e=>{if(e.data?.type==="cantell:render")window.render=e.data.html})')
            page.goto("/dokument?version=iata")
            editor = page.frame_locator("#editor")
            card = editor.locator(".goods-card").first
            expect(card.locator(".goods-source")).to_be_hidden()
            editor.locator("#issuer-details summary").click()
            editor.locator("#issuerName").fill("Test")
            card.locator(".search").fill("0014")
            card.locator(".suggestions button").filter(has_text="værktøj").first.click()
            card.locator(".iata-pi").select_option("pax")
            card.locator("[data-field=count]").fill("3")
            card.locator("[data-field=pack]").fill("Papkasse")
            card.locator("[data-air=quantity]").fill("2")
            card.locator("[data-add-package]").click()
            page.locator("[data-editor-action=add]").click()
            preview = page.locator("[data-editor-action=pdf]")
            preview.click()
            nem = card.locator("[data-field=nem]")
            expect(nem).to_have_attribute("aria-invalid","true")
            nem.fill("0.4")
            close = page.locator("#modal header button").first
            for mode in ["iata", "adr", "multimodal"]:
                page.locator(f'#document-mode label:has(input[value="{mode}"])').click()
                preview.click()
                expect(close).to_be_visible(timeout=15000)
                self.assertIn("0.4 kg NEM" if mode == "iata" else "1.2 kg NEM" if mode == "adr" else "1.2 kg NEQ",
                              page.evaluate("window.render"))
                close.click()
            card.locator("[data-package=count]").fill("1")
            preview.click()
            expect(card.locator("[data-package=pack]")).to_have_attribute("aria-invalid", "true")
            page.goto("/produkter")
            page.locator("#product-add").click()
            form = page.locator("#modal form")
            form.locator("[name=name]").fill("Testprodukt")
            form.locator("#classification-search").fill("2915")
            form.locator("[role=option]").first.click()
            form.locator("[name=radNuclide]").fill("Tc-99m")
            form.locator("[name=radForm]").fill("solution")
            form.locator("[name=radActivity]").fill("20 MBq")
            form.locator("[name=category]").select_option("I-WHITE")
            form.locator("[name=packaging]").select_option("Papkasse(r)")
            form.locator("[data-inner-add]").click()
            form.locator("[data-key=count]").fill("2")
            form.locator("[data-key=type]").select_option("Glasflaske(r)")
            form.locator("[data-key=amount]").fill("10")
            form.locator("[type=submit]").click()
            expect(form).to_have_count(0)
            product = page.request.get("/api/products").json()["products"][0]
            self.assertEqual(product["radiation"]["radActivity"], "20 MBq")
            self.assertEqual(product["innerPackages"][0]["count"], "2")
            page.goto("/dokument?version=multimodal")
            card.locator(".goods-source").select_option("products")
            card.locator(".search").fill("Testprodukt")
            card.locator(".suggestions button").first.click()
            expect(card.locator("[data-rad-amount]").first).to_have_value("20")
            expect(card.locator(".inner-summary").first).to_contain_text("10 mL")
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_iata_danish_selection_and_lithium_sections(self):
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            account = {"email": "battery@example.com", "password": secrets.token_urlsafe(24)}
            self.assertTrue(page.request.post("/api/register", headers={"Origin": self.origin},
                                              data={**account, "name": "IATA-test"}).ok)
            self.assertTrue(page.request.post("/api/login", headers={"Origin": self.origin}, data=account).ok)
            page.add_init_script("""
                window.renders = [];
                addEventListener("message", e => {
                    if (e.data?.type === "cantell:render") renders.push(e.data);
                });
            """)
            page.goto("/dokument?version=iata")
            editor = page.frame_locator("#editor")
            editor.locator("#issuer-details summary").click()
            editor.locator("#issuerName").fill("Test")
            editor.locator("#iata-details summary").click()
            expect(editor.locator("#iataEdition")).to_have_value("67")
            search = editor.locator(".search")
            matches = editor.locator(".suggestions button")
            pi = editor.locator(".iata-pi")
            preview = page.locator('[data-editor-action="pdf"]')

            def select_un(number, name, size=1):
                search.click()
                search.fill(number)
                expect(matches).to_have_count(size)
                self.assertTrue(all("batteries" not in label.lower() for label in matches.all_text_contents()))
                matches.filter(has_text=name).click()
                self.assertIn(name, search.input_value())
                expect(editor.locator(".iata-entry")).to_be_hidden()

            for name, instruction in (("PAKKET MED UDSTYR", "966"), ("INDEHOLDT I UDSTYR", "967")):
                select_un("3481", name, 2)
                expect(pi).to_contain_text(instruction)
                pi.select_option("cao")
                page.locator('#document-mode label:has(input[value="adr"])').click()
                expect(search).to_have_value("UN 3481 LITHIUMIONBATTERIER " + name)
                page.locator('#document-mode label:has(input[value="iata"])').click()
                expect(pi).to_have_value("cao")

            select_un("3090", "LITHIUMMETALBATTERIER")
            expect(pi.locator('[value="cao-ia"]')).to_have_text("968 IA · Cargo Aircraft Only · 35 kg pr. kolli")
            expect(pi).to_contain_text("968 IB")
            select_un("3480", "LITHIUMIONBATTERIER")
            expect(pi.locator('[value="cao-ia"]')).to_have_text("965 IA · Cargo Aircraft Only · 35 kg pr. kolli")
            expect(pi).not_to_contain_text("See")
            expect(pi).to_have_value("")
            expect(editor.locator(".selection")).to_contain_text("UN 3480 LITHIUM ION BATTERIES")
            editor.locator('[data-field="count"]').fill("7")
            editor.locator('[data-field="pack"]').fill("4G Papkasser")
            editor.locator('[data-air="quantity"]').fill("11")
            editor.locator("#iataAircraft").select_option("pax")
            pi.select_option("cao-ib")
            expect(editor.locator("#iataAircraft")).to_have_value("cao")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("10 kg")
            pi.select_option("cao-ia")
            editor.locator("[data-add-package]").click()
            expect(editor.locator('[data-package="option"] option')).to_have_text(pi.locator("option").all_text_contents())
            editor.locator('[data-package="count"]').fill("1")
            editor.locator('[data-package="pack"]').fill("4H2 Plastkasse")
            editor.locator('[data-package="amount"]').fill("2")
            editor.locator('[data-package="option"]').select_option("cao-ib")
            preview.click()
            expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
            html = page.evaluate("renders.at(-1).html")
            self.assertIn("Lithium ion batteries", html)
            self.assertIn(">965</td>", html)
            self.assertIn(">965 IB</td>", html)
            self.assertIn('7<span class="iata-packaging"> Fibreboard boxes</span>', html)
            self.assertIn('1<span class="iata-packaging"> Plastic box</span>', html)
            self.assertNotIn("4G Fibreboard", html)
            self.assertNotIn("4H2 Plastic", html)
            self.assertNotIn("See 965", html)
            page.locator("#modal header button").first.click()
            page.reload()
            expect(pi).to_have_value("cao-ia")
            expect(editor.locator('[data-field="pack"]')).to_have_value("4G Papkasser")
            expect(editor.locator('[data-package="option"]')).to_have_value("cao-ib")
            # A pre-migration draft with just the English ID and "See 965" did
            # not record a section. Restore the ADR name without guessing it.
            legacy = editor.locator("body").evaluate("() => JSON.parse(JSON.stringify(draft))")
            row = legacy["rows"][0]
            row["id"] = ""
            row["air"].update({"option": "cao", "classification": "", "label": "UN 3480 Lithium ion batteries"})
            row["packages"][0]["option"] = "cao"
            self.assertTrue(page.request.post("/api/draft", headers={"Origin": self.origin}, data={
                "slot": "adr", "changes": [["roadDocument", json.dumps(legacy)]],
            }).ok)
            page.reload()
            expect(pi).to_have_value("")
            expect(editor.locator('[data-package="option"]')).to_have_value("")
            self.assertIn("LITHIUMIONBATTERIER", search.input_value())
            page.goto("/dokument?version=iata&pick=3481-1")
            expect(matches).to_have_count(2)
            matches.filter(has_text="PAKKET MED UDSTYR").click()
            expect(pi.last).to_contain_text("966")
            self.assertEqual(errors, [])
            browser.close()

    def test_iata_editor_and_document_history(self):
        admin = self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        status, html, _ = self.fetch(admin, "/editor?version=iata")
        self.assertEqual(status, 200)
        self.assertTrue(b'<details class="section multimodal-details" id="iata-details" data-iata hidden>' in html)
        self.assertTrue(b'<summary>IATA-specifikke oplysninger</summary>' in html)
        self.assertTrue(b'"nameDa":"AEROSOLER, brandfarlige"' in html)
        self.assertIn(b"1088-acetal", html)
        self.assertIn(b'"Y341",1,"L"', html)
        self.assertEqual(self.fetch(admin, "/assets/iata.js")[0], 200)
        self.assertEqual(self.fetch(admin, "/assets/iata.css")[0], 200)
        self.assertIn(b'"/assets/iata.css"', self.fetch(admin, "/pdf-render")[1])

        document_id, overpack_id = secrets.token_hex(16), secrets.token_hex(16)
        snapshot = {"iataTransportId": document_id, "iataEdition": "67",
                    "iataOverpacks": [{"id": overpack_id, "mark": "FLIGHT-A1"}],
                    "rows": [{"air": {"number": "UN 1088", "entry": "1088-acetal",
                                      "option": "pax", "overpack": overpack_id}}]}
        pdf = b"%PDF-1.4\n%%EOF\n"
        self.assertEqual(self.fetch(admin, "/api/documents", {
            "id": document_id, "name": "Acetal - IATA.pdf", "mode": "iata",
            "pdf": base64.b64encode(pdf).decode(), "snapshot": json.dumps(snapshot),
        })[0], 200)
        history = json.loads(self.fetch(admin, "/api/documents")[1])["documents"]
        self.assertEqual(next(doc["mode"] for doc in history if doc["id"] == document_id), "iata")
        self.assertEqual(self.fetch(admin, f"/api/documents/{document_id}/pdf")[1], pdf)
        self.assertIn(b"FLIGHT-A1", self.fetch(admin, f"/editor?history={document_id}&version=iata")[1])
        self.assertEqual(self.fetch(admin, "/api/documents/delete", {"id": document_id})[0], 200)

    def test_six_character_passwords_across_account_flows(self):
        admin, user = self.browser(), self.browser()
        self.assertEqual(self.login_admin(admin)[0], 200)
        email = "short-password@example.com"
        account = {"action": "create", "role": "user", "name": "Kort adgangskode", "email": email}
        self.assertEqual(self.fetch(admin, "/api/users", {**account, "password": "abcde"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/users", {**account, "password": "abcdef"})[0], 200)
        self.assertEqual(self.fetch(user, "/api/login", {"email": email, "password": "abcdef"})[0], 200)
        self.assertEqual(self.fetch(user, "/api/password", {"previous": "abcdef", "password": "12345"})[0], 400)
        self.assertEqual(self.fetch(user, "/api/password", {"previous": "abcdef", "password": "123456"})[0], 200)
        self.assertEqual(self.fetch(self.browser(), "/api/login", {"email": email, "password": "123456"})[0], 200)
        users = json.loads(self.fetch(admin, "/api/users")[1])["users"]
        target_id = next(row["id"] for row in users if row["email"] == email)
        reset = {"action": "reset", "id": target_id}
        self.assertEqual(self.fetch(admin, "/api/users", {**reset, "password": "zzzzz"})[0], 400)
        self.assertEqual(self.fetch(admin, "/api/users", {**reset, "password": "zzzzzz"})[0], 200)
        self.assertEqual(self.fetch(self.browser(), "/api/login", {"email": email, "password": "zzzzzz"})[0], 200)

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_reference_goods_across_transport_modes(self):
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            account = {"email": "reference-goods@example.com", "password": secrets.token_urlsafe(24)}
            self.assertTrue(page.request.post("/api/register", headers={"Origin": self.origin},
                                              data={**account, "name": "Stofopslag"}).ok)
            self.assertTrue(page.request.post("/api/login", headers={"Origin": self.origin}, data=account).ok)
            page.goto("/stoffer")
            page.locator("#search").fill("hø")
            first = page.locator("#results tr").first
            expect(first).to_contain_text("UN 1327")
            first.get_by_role("button").click()
            expect(page.locator("#modal")).to_contain_text("A198")
            page.get_by_role("link", name="Brug i multimodalt dokument").click()
            editor = page.frame_locator("#editor")
            search = editor.locator(".search")
            search.fill("hø")
            editor.get_by_role("button", name="UN 1327 HØ", exact=False).first.click()
            expect(editor.locator(".transport-rule")).to_contain_text("SP 954")
            condition = editor.locator('[data-field="hayCondition"]')
            preview = page.locator('[data-editor-action="pdf"]')
            condition.select_option("refused")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("afvises")
            condition.select_option("exempt")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("attest")
            condition.select_option("regulated")
            editor.locator('[data-field="count"]').fill("1")
            editor.locator('[data-field="pack"]').fill("Balle")
            editor.locator('[data-sea="net"]').fill("25")
            page.evaluate("""() => {
                window.renders = [];
                addEventListener("message", e => {
                    if (e.data?.type === "cantell:render") renders.push(e.data);
                });
            }""")
            preview.click()
            page.wait_for_function("() => renders.some(r => r.design === 'multimodal')")
            self.assertIn("UN 1327 HAY, 4.1", page.evaluate("renders.at(-1).html"))
            self.assertIn("F-A, S-I", page.evaluate("renders.at(-1).html"))
            page.locator("#modal header button").click()
            page.locator('#document-mode label:has(input[value="adr"])').click()
            expect(editor.locator(".transport-rule")).to_contain_text("Ikke omfattet af ADR")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("Ikke omfattet af ADR")
            search.fill("UN1327")
            expect(editor.locator(".reference-result")).to_contain_text("Ikke omfattet af ADR")
            expect(editor.locator(".suggestions button")).to_have_count(0)
            page.locator('#document-mode label:has(input[value="iata"])').click()
            editor.locator("#iata-details summary").click()
            expect(editor.locator("#iataEdition")).to_have_value("67")
            search.fill("hø")
            editor.locator(".suggestions button").filter(has_text="1327").first.click()
            expect(editor.locator(".iata-catalog-note")).to_contain_text("A198")
            expect(editor.locator(".iata-pi")).to_be_disabled()
            page.locator('#document-mode label:has(input[value="multimodal"])').click()
            expect(search).to_have_value("UN 1327 HØ")
            page.reload()
            expect(search).to_have_value("UN 1327 HØ")
            search.fill("tøris")
            editor.locator(".suggestions button").filter(has_text="1845").click()
            expect(editor.locator(".selection")).to_contain_text("1845")
            search.fill("UN 2186")
            expect(editor.locator(".reference-result")).to_contain_text("Søtransport er forbudt")
            self.assertEqual(errors, [])
            browser.close()

    @unittest.skipUnless(os.environ.get("CANTELL_BROWSER_TESTS"), "Browser test is opt-in")
    def test_multimodal_inner_packages_per_box(self):
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ.get("CANTELL_CHROMIUM_PATH"))
            page = browser.new_page(base_url=self.origin)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            account = {"email": "inner-boxes@example.com", "password": secrets.token_urlsafe(24)}
            self.assertTrue(page.request.post("/api/register", headers={"Origin": self.origin},
                                              data={**account, "name": "Emballagetest"}).ok)
            self.assertTrue(page.request.post("/api/login", headers={"Origin": self.origin}, data=account).ok)
            page.add_init_script("""
                window.renders = [];
                addEventListener("message", e => {
                    if (e.data?.type === "cantell:render") renders.push(e.data);
                });
            """)
            page.goto("/dokument?version=multimodal")
            editor = page.frame_locator("#editor")
            editor.locator(".search").fill("1088")
            editor.locator(".suggestions button").first.click()
            main = editor.locator(".primary-package")
            extra = editor.locator(".extra-packages .package-line")
            preview = page.locator('[data-editor-action="pdf"]')

            def mode(name):
                page.locator(f'#document-mode label:has(input[value="{name}"])').click()

            def add_content(row, count, kind, amount):
                row.locator("[data-inner-toggle]").click()
                row.locator('[data-inner="count"]').fill(count)
                row.locator('[data-inner="type"]').select_option(label=kind)
                row.locator('[data-inner="amount"]').fill(amount)

            main.locator('[data-field="count"]').fill("2")
            pack = main.locator('[data-field="pack"]')
            pack.fill("Plastkasser")
            expect(editor.locator("[data-inner-toggle]")).to_have_count(0)
            pack.fill("papkasse")
            main.locator('[data-sea="net"]').fill("7")
            add_content(main, "12", "Spraydåser", "300")
            main.locator("[data-add-inner]").click()
            second = main.locator(".inner-line").last
            expect(main.locator(".inner-line").first.locator(".inner-heading").first).to_have_css("clip-path", "none")
            for label in ("Antal", "Emballagetype", "Mængde pr. stk.", "Enhed"):
                role = "combobox" if label in ("Emballagetype", "Enhed") else "spinbutton"
                expect(second.get_by_role(role, name=label, exact=True)).to_have_count(1)
                expect(second.get_by_text(label, exact=True)).to_have_css("clip-path", "inset(50%)")
            for field, hint in (("count", "fx 12"), ("amount", "fx 300")):
                control = second.locator(f'[data-inner="{field}"]')
                expect(control).to_have_value("")
                expect(control).to_have_attribute("placeholder", hint)
                self.assertEqual(control.evaluate("e => getComputedStyle(e, '::placeholder').fontWeight"), "400")
            second.locator('[data-inner="count"]').fill("1.5")
            preview.click()
            expect(editor.locator("#editor-message")).to_contain_text("indvendig emballage")
            second.locator('[data-inner="count"]').fill("1")
            second.locator('[data-inner="type"]').select_option(label="Glasflasker")
            second.locator('[data-inner="amount"]').fill("0.5")
            second.locator('[data-inner="unit"]').select_option("L")
            main.locator("[data-inner-toggle]").click()
            expect(main.locator(".inner-summary")).to_contain_text("12 × spraydåser à 300 mL + 1 × glasflaske à 0,5 L")
            main.locator("[data-inner-toggle]").click()
            second.locator("[data-remove-inner]").click()

            editor.locator("[data-add-package]").click()
            extra.locator('[data-package="count"]').fill("1")
            extra.locator('[data-package="pack"]').fill("4G Papkasse")
            extra.locator('[data-sea="net"]').fill("4")
            add_content(extra, "24", "Glasflasker", "200")
            for width in (390, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                first_button = main.locator("[data-inner-toggle]").bounding_box()
                next_button = extra.locator("[data-inner-toggle]").bounding_box()
                self.assertAlmostEqual(first_button["x"], next_button["x"], delta=1)
                self.assertLess(next_button["x"] + next_button["width"],
                                extra.locator("[data-remove-package]").bounding_box()["x"])
            expect(editor.locator(".package-table details")).to_have_count(0)
            expect(editor.locator(".multimodal-line [data-field=marks]")).to_have_count(1)
            for name in ("adr", "iata"):
                mode(name)
                expect(editor.locator("[data-inner-toggle]")).to_have_count(0)
            mode("multimodal")
            expect(editor.locator("[data-inner-toggle]")).to_have_count(2)
            expect(main.locator('[data-sea="net"]')).to_have_value("7")
            preview.click()
            expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
            html = page.evaluate("renders.at(-1).html")
            self.assertIn("2 × Fibreboard boxes<br>(Per box: 12 spray cans of 300 mL)", html)
            self.assertIn("1 × 4G Fibreboard box<br>(Per box: 24 glass bottles of 200 mL)", html)
            self.assertNotIn("0.5 L", html)
            page.locator("#modal header button").first.click()
            page.reload()
            expect(main.locator(".inner-summary")).to_contain_text("12 × spraydåser à 300 mL")
            expect(extra.locator(".inner-summary")).to_contain_text("24 × glasflasker à 200 mL")
            pack.fill("Trækasser")
            expect(main.locator("[data-inner-toggle]")).to_have_count(0)
            expect(main.locator(".inner-summary")).to_have_count(0)
            extra.locator("[data-remove-package]").click()
            expect(editor.locator("[data-inner-toggle]")).to_have_count(0)
            preview.click()
            expect(page.locator("#modal header button").first).to_be_visible(timeout=15000)
            page.locator("#modal header button").first.click()
            self.assertNotIn("Per box", page.evaluate("renders.at(-1).html"))
            expect(page.locator("#save-status")).to_contain_text("Kladde gemt")
            legacy = {"rows": [{"pack": "Papkasse", "packages": [
                {"pack": "Plastdunk", "marks": "ABC-12", "volume": "0.8"}
            ]}]}
            self.assertTrue(page.request.post("/api/draft", headers={"Origin": self.origin}, data={
                "slot": "adr", "changes": [["roadDocument", json.dumps(legacy)]],
            }).ok)
            page.reload()
            expect(extra.locator(".legacy-package")).to_contain_text("ABC-12")
            expect(extra.locator(".legacy-package")).to_contain_text("0.8 m³")
            expect(extra.locator("[data-package=marks],[data-package=volume]")).to_have_count(0)
            extra.locator(".legacy-package button").click()
            expect(extra.locator(".legacy-package")).to_have_count(0)
            self.assertEqual(errors, [])
            browser.close()

    def test_adr_catalog(self):
        browser = self.browser()
        self.assertEqual(self.login_admin(browser)[0], 200)
        status, body, _ = self.fetch(browser, "/api/catalog")
        self.assertEqual(status, 200)
        rows = json.loads(body)
        self.assertEqual(len(rows), 2944)
        self.assertEqual(len({row["id"] for row in rows}), 2944)
        for endpoint in ("/api/catalog", "/editor"):
            self.assertEqual(self.fetch(browser, endpoint + "?version=2025")[0], 400)
        lookup = json.loads(self.fetch(browser, "/api/catalog?view=lookup")[1])
        references = {row["un"] for row in rows if not row["names"]}
        self.assertEqual(len(references), 28)
        self.assertEqual(set(lookup["imdg"]), references | {"2941"})
        self.assertTrue(all(entry.get("names") or entry.get("note") for entry in lookup["imdg"].values()))
        numbers = {row["un"] for row in rows}
        self.assertTrue({"3561", "3562", "3563", "3564"}.issubset(numbers))
        self.assertNotIn("2941", numbers)
