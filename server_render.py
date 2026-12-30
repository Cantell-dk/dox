"""Private server renderer: trusted Dox templates with an offline browser.
The renderer never visits user-supplied URLs and never evaluates user HTML.
"""
import base64
import os
from pathlib import Path
import mimetypes
import threading
import json

ROOT=Path(__file__).resolve().parent
LIMIT=threading.BoundedSemaphore(2)
VIRTUAL="https://dox-render.invalid"
ASSETS={"road.css","iata.css","uploads.css","adr-display.js","iata.js","segregation.js","road.js","logo.png"}


def enabled():
    return os.getenv("CANTELL_SERVER_PDF")=="1"


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS billing_pdf_previews (
      token TEXT PRIMARY KEY, actor INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      document_id TEXT NOT NULL, context TEXT NOT NULL, snapshot TEXT NOT NULL,
      pdf BYTEA NOT NULL, created BIGINT NOT NULL)""")


def render(html,mode):
    if not LIMIT.acquire(timeout=4):
        raise RuntimeError("Dokumentserveren er optaget. Prøv igen.")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            options={"headless":True}
            if os.getenv("CANTELL_CHROMIUM_PATH"):
                options["executable_path"]=os.environ["CANTELL_CHROMIUM_PATH"]
            with pw.chromium.launch(**options) as browser:
                context=browser.new_context(viewport={"width":1000,"height":1200},device_scale_factor=1,
                                            service_workers="block",timezone_id="Europe/Copenhagen")
                def respond(route):
                    from urllib.parse import urlsplit
                    url=urlsplit(route.request.url)
                    if url.scheme!="https" or url.netloc!="dox-render.invalid" or route.request.method!="GET":
                        return route.abort()
                    if url.path=="/editor":
                        return route.fulfill(status=200,content_type="text/html; charset=utf-8",body=html)
                    name=url.path.removeprefix("/assets/")
                    if name in ASSETS:
                        asset=ROOT/"public"/name
                        if asset.is_file():
                            return route.fulfill(status=200,body=asset.read_bytes(),content_type=mimetypes.guess_type(asset)[0] or "application/octet-stream")
                    return route.abort()
                context.route("**/*",respond)
                page=context.new_page()
                page.set_default_timeout(12000)
                page.goto(VIRTUAL+"/editor?mode="+mode,wait_until="load")
                page.add_script_tag(content=(ROOT/"pdf-pagination.js").read_text())
                result=page.evaluate("""() => {
                  const errors=[];
                  validate(message=>errors.push(message));
                  if(errors.length)return {error:errors[0]};
                  const design = mode==="adr"?"road":mode;
                  const node = {road:makePdfNode,rid:makePdfNode,multimodal:makeMultimodalPdf,iata:makeIataPdf}[design]();
                  const source=document.createElement("div");
                  source.append(node);
                  const snapshot=JSON.stringify(draft);
                  const name=docName("pdf");
                  document.body.replaceChildren();
                  const template=source.querySelector(".pdf-paper:not(.pdf-continuation)");
                  const continuation=source.querySelector(".pdf-continuation")||template;
                  if(!template)throw new Error("Missing document");
                  paginatePages(source,template,continuation);
                  return {snapshot,name,pages:source.children.length};
                }""")
                if result.get("error"):
                    raise ValueError(result["error"])
                count=page.locator(".pdf-paper").count()
                if not 1<=count<=40:
                    raise ValueError("Dokumentet har for mange sider.")
                page.add_style_tag(content="""@page {size:793px 1120px;margin:0}
                   html,body {margin:0!important;padding:0!important;width:793px!important;background:white!important}
                   .pdf-paper {margin:0!important;break-after:page;page-break-after:always}
                   .pdf-paper:last-child {break-after:auto;page-break-after:auto}
                   * {-webkit-print-color-adjust:exact;print-color-adjust:exact}""")
                page.emulate_media(media="screen")
                page.evaluate("document.fonts.ready")
                pdf=page.pdf(prefer_css_page_size=True,print_background=True)
                if len(pdf)>9_000_000 or not pdf.startswith(b"%PDF-"):
                    raise ValueError("PDF-filen er for stor.")
                # Preview is rendered on the server with a visible, repeated
                # watermark and a clear footer notice. Multiply blending keeps
                # dark document text legible. The pristine PDF never leaves
                # the server here.
                page.evaluate("""() => {
                   for(const paper of document.querySelectorAll(".pdf-paper")){
                     const overlay=document.createElement("div");
                     overlay.style.cssText="position:absolute;inset:0;pointer-events:none;z-index:10000;overflow:hidden;mix-blend-mode:multiply";
                     for(const top of [14,39,64,89]){
                       const text=document.createElement("div");
                       text.textContent="FORHÅNDSVISNING · IKKE TIL TRANSPORT";
                       text.style.cssText="position:absolute;left:2%;width:96%;text-align:center;top:"+top+"%;transform:rotate(-25deg);font:bold 23px Arial;color:rgba(143,25,25,.24);white-space:nowrap";
                       overlay.append(text);
                     }
                     const notice=document.createElement("div");
                     notice.textContent="FORHÅNDSVISNING · IKKE TIL TRANSPORT";
                     notice.style.cssText="position:absolute;left:40px;right:40px;bottom:7px;text-align:center;font:bold 11px/14px Arial;color:#8f1919;white-space:nowrap";
                     overlay.append(notice);
                     paper.append(overlay);
                   }
                }""")
                previews=[base64.b64encode(page.locator(".pdf-paper").nth(i).screenshot(type="jpeg",quality=65)).decode()
                          for i in range(count)]
                if sum(map(len,previews))>8_000_000:
                    raise ValueError("Forhåndsvisningen er for stor.")
                return result["snapshot"],result["name"],pdf,previews
    except ValueError:
        raise
    except Exception:
        raise RuntimeError("Dokumentserveren kunne ikke generere PDF’en. Prøv igen.") from None
    finally:
        LIMIT.release()


def fingerprint(snapshot,mode):
    """Allow non-shipment administrative corrections without fresh credit.
    Every material shipment field (including goods and parties) stays bound."""
    details=json.loads(snapshot)
    for name in ("issuer","issuerName","issuerRole","issuerPlace","signature","logo",
                 "transportId","ridTransportId","iataTransportId"):
        details.pop(name,None)
    # Older snapshots lack the SGG field. An explicit "none" or empty
    # choice does not change the shipment text; neither does a sea-only
    # choice on a non-multimodal document.
    rows = details.get("rows")
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and (mode != "multimodal" or row.get("segregationGroup") in (None, "", "none")):
            row.pop("segregationGroup", None)
    return json.dumps([mode,details],sort_keys=True,ensure_ascii=False,separators=(",",":"))
