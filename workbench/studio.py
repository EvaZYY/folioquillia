"""Folioquillia personal workbench. Run with Python 3 and Pillow installed."""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps
from renderer import check_six, checked_variant, generate_assets, generate_previews, turn
from stickers import generate_stickers

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FOLIO_PROJECTS", Path.home() / "FolioquilliaProjects")).resolve()
PORT = 8793
LOCAL = f"http://127.0.0.1:{PORT}"
ORIGINS = {LOCAL, "https://folioquillia-character-workbench.garden-genet-7363.chatgpt.site.openai"}
LOCK = threading.RLock()
WORKER = threading.BoundedSemaphore(2)
SHEETS = ["00-master.png","01-turnaround.png","02-face.png","03-expressions.png","04-outfit.png"]
DOCS = ["character.md","reuse.md","QA.md","asset-review.json"]

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save(project, state):
    state["updatedAt"]=time.time()
    path = project / "state.tmp"
    path.write_text(json.dumps(state,ensure_ascii=False),encoding="utf8")
    path.replace(project / "state.json")

def load_state(project):
    return read(project / "state.json")

def codex_account():
    cli = shutil.which("codex")
    if not cli:
        raise ValueError("请先安装 Codex CLI，并用 ChatGPT 账号登录。")
    env = {k:v for k,v in os.environ.items() if k not in {"OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL"}}
    status = subprocess.run([cli,"login","status"],capture_output=True,timeout=20,env=env)
    if b"logged in using chatgpt" not in (status.stdout+status.stderr).lower():
        raise ValueError("请先用 ChatGPT 账号登录 Codex，再重试。")
    verify_included_usage(cli, env)
    return cli,env

def verify_included_usage(cli, env):
    """Read the signed-in account's usage status before running a generation job."""
    with subprocess.Popen([cli, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf8") as server:
        deadline = threading.Timer(30, server.kill)
        deadline.start()
        def send(payload):
            server.stdin.write(json.dumps(payload) + "\n")
            server.stdin.flush()
        def call(number, method, params):
            send(dict(id=number, method=method, params=params))
            for line in server.stdout:
                message = json.loads(line)
                if message.get("id") == number and "method" not in message:
                    return message.get("result") or {}
            return {}
        try:
            call(1, "initialize", {"clientInfo": {"name": "folioquillia", "version": "1"}})
            send({"method": "initialized"})
            usage = call(2, "account/rateLimits/read", {})
        finally:
            deadline.cancel()
            server.kill()
    limits = usage.get("rateLimits") or {}
    credits = limits.get("credits") or {}
    window = limits.get("primary") or {}
    if (not limits.get("planType") or window.get("usedPercent", 100) >= 100
            or (limits.get("secondary") or {}).get("usedPercent", 0) >= 100
            or limits.get("rateLimitReachedType") or usage.get("ordinaryUsageAllowed") is not True
            or (limits.get("spendControlReached") or usage.get("spendControlReached")) or credits.get("hasCredits") is not False
            or credits.get("unlimited") is not False):
        raise ValueError("当前无法确认可用的套餐内额度。已暂停生成，可稍后重试。")

def png(path):
    if not path.is_file():
        raise ValueError(f"生成任务结束，但缺少 {path.name}。请重试。")
    with Image.open(path) as im:
        if im.format!="PNG" or min(im.size)<150: raise ValueError("出图文件不完整。")
        im.verify()

def work(project, state, action, choice, note, run):
    def report(key,path=None,label=None,total=None):
        with LOCK:
            progress=state["progress"]
            if total is not None:progress["total"]=total
            slot=progress["items"].setdefault(key,{"started":time.time()})
            if label:slot["label"]=label
            if path is not None:
                slot["file"]=path.relative_to(project).as_posix()
                slot["finished"]=time.time()
            save(project,state)
    try:
        cli,env=codex_account()
        if action in ("assets","stickers","review") and state.get("reviewedVariants")!=state["variants"]:
            old=state["variants"]
            reviewed=check_six(cli,env,project,old,run)
            state["variants"]=reviewed
            state["reviewedVariants"]=reviewed.copy()
            if reviewed[choice]!=old[choice]:
                state["action"]="revise"
                state["error"]="所选款已完成验收返修。请查看新版并确认后继续。"
                return
        ref = project/"portrait.png" if action=="preview" else project/state["variants"][choice]
        target=run.name
        if action == "preview":
            approved=generate_previews(cli, env, project, run,report)
        elif action == "revise":
            turn(cli, env, project, "调用内置出图，只按这条局部要求编辑第一张定稿，第二张仅校脸："+json.dumps(note,ensure_ascii=False),
                 [ref,project/"portrait.png"],run/"revised.png")
        elif action == "assets":
            generate_assets(cli,env,project,run,ref,choice,report)
        elif action == "stickers":
            entries=generate_stickers(cli,env,project,run,ref,report)
            state.setdefault("stickerPacks",{})[state["variants"][choice]]={"folder":target,"files":entries}
        if action=="assets":
            check=subprocess.run([sys.executable,"-X","utf8",str(ROOT/"skill/scripts/check_assets.py"),str(run)],capture_output=True,encoding="utf8")
            if check.returncode:
                reason = "；".join(check.stderr.strip().splitlines()[:3])
                raise ValueError("资产验收需要修正："+(reason or "缺少完整检查记录。"))
            files=SHEETS+DOCS+["index.html"]+["items/"+n for n in read(run/"asset-review.json")["items"]]
            with zipfile.ZipFile(run/"assets.zip","w",zipfile.ZIP_DEFLATED) as z:
                for n in files:
                    f=run/n
                    if not f.resolve().is_relative_to(run) or not f.is_file(): raise ValueError("交付文件不完整。")
                    z.write(f,n)
            state["delivery"]=target
            state["deliveryChoice"]=choice
            state.setdefault("assetFailures",{}).pop(state["variants"][choice],None)
        elif action=="preview":
            state["variants"]=approved
            state["reviewedVariants"]=state["variants"].copy()
        elif action=="revise":
            checked=checked_variant(cli,env,project,run/"revised.png",choice,run)
            previously_reviewed=state.get("reviewedVariants")==state["variants"]
            state["variants"][choice]=checked.relative_to(project).as_posix()
            if previously_reviewed:state["reviewedVariants"]=state["variants"].copy()
            state["delivery"]=None
        state["error"]=""
    except Exception as exc:
        state["error"]=str(exc)[:250]
        if action=="assets":
            state.setdefault("assetFailures",{})[state["variants"][choice]]=state["error"]
        if (run/"result.txt").is_file():
            state["detail"]=(run/"result.txt").read_text(encoding="utf8",errors="replace")[-1000:]
    finally:
        with LOCK:
            state["progress"]["finished"]=time.time()
            state["busy"]=False
            save(project,state)
        WORKER.release()

def delivery_parts(project, state):
    folder = state.get("delivery")
    if not folder:
        return {}
    manifest = project/folder/"asset-review.json"
    inventory = read(manifest).get("items", []) if manifest.is_file() else []
    design = project/folder/"design.json"
    labels = read(design).get("items", []) if design.is_file() else []
    parts = {"00-master.png": {"label": "定稿", "file": folder+"/00-master.png"}}
    for i, name in enumerate(inventory):
        if not isinstance(name,str) or Path(name).name != name or not name.endswith(".png"):
            continue
        key = "items/"+name
        label = labels[i] if i < len(labels) and isinstance(labels[i], str) else f"单品 {i+1}"
        parts[key] = {"label": label, "file": folder+"/"+key}
    return parts


def published(state):
    entries={}
    for i,name in enumerate(state["variants"],1):
        entries[name]=f"styles/{i:02}.png"
    delivery=state.get("delivery")
    if delivery:entries[delivery+"/assets.zip"]="assets/assets.zip"
    for i,variant in enumerate(state["variants"],1):
        pack=state.get("stickerPacks",{}).get(variant)
        if pack:entries[pack["folder"]+"/stickers.zip"]=f"stickers/style-{i:02}.zip"
    for slot in state.get("progress",{}).get("items",{}).values():
        name=slot.get("file")
        if name and (name.startswith((delivery or "!")+"/") or any(name.startswith(pack["folder"]+"/") for pack in state.get("stickerPacks",{}).values())):continue
        if name and name not in entries:
            entries[name]="generated/"+name
    return entries


class Handler(BaseHTTPRequestHandler):
    def reply(self,code,data,ctype="application/json"):
        raw=json.dumps(data,ensure_ascii=False).encode() if ctype=="application/json" else data
        self.send_response(code)
        origin=self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin",origin)
            self.send_header("Access-Control-Allow-Private-Network","true")
        self.send_header("Access-Control-Allow-Headers","content-type,x-folio")
        self.send_header("Access-Control-Allow-Methods","GET,POST,OPTIONS")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        if ctype=="application/zip":
            filename = Path(urlsplit(self.path).path).stem
            self.send_header("Content-Disposition", f'attachment; filename="folioquillia-{filename}.zip"')
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def valid(self):
        return self.headers.get("Host")==f"127.0.0.1:{PORT}" and self.headers.get("Origin",LOCAL) in ORIGINS
    def do_OPTIONS(self):
        self.reply(200 if self.valid() else 403,{})
    def do_GET(self):
        if not self.valid(): return self.reply(403,{})
        path=urlsplit(self.path).path
        try:
            if path=="/api/health": return self.reply(200,{"product":"folioquillia","version":1})
            if path=="/api/history":
                if self.headers.get("Origin",LOCAL)!=LOCAL:return self.reply(403,{"error":"请在本机工作台打开历史记录。"})
                rows=[]
                for entry in DATA.glob("*/state.json"):
                    if not re.fullmatch(r"[0-9a-f]{32}",entry.parent.name):continue
                    try:
                        h=load_state(entry.parent)
                        rows.append(dict(id=h["id"],updated=h.get("updatedAt",entry.stat().st_mtime),
                            busy=h["busy"],failed=bool(h.get("error")),count=len(h["variants"]),action=h.get("action"),
                            delivery=bool(h["delivery"]),stickers=bool(h.get("stickerPacks")),downloadable=bool(published(h))))
                    except (OSError,ValueError,KeyError):continue
                return self.reply(200,sorted(rows,key=lambda row:row["updated"],reverse=True))
            match=re.fullmatch(r"/api/p/([0-9a-f]{32})(?:/(.*))?",path)
            if match:
                project=DATA/match[1]
                state=load_state(project)
                name=match[2]
                if not name:
                    if state.get("delivery"):state["deliveryParts"]=delivery_parts(project,state)
                    return self.reply(200,state)
                if name=="bundle.zip":
                    entries=published(state)
                    if not entries:return self.reply(409,{"error":"尚无已完成的作品。"})
                    archive=io.BytesIO()
                    with zipfile.ZipFile(archive,"w") as z:
                        for src,arc in entries.items():z.write(project/src,arc)
                    return self.reply(200,archive.getvalue(),"application/zip")
                if name=="styles.zip":
                    variants=state["variants"]
                    if len(variants)!=6 or (state["busy"] and state.get("action")=="revise"):
                        return self.reply(409,{"error":"六款角色图准备好后即可下载。"})
                    styles=read(ROOT/"skill/references/short-video-styles.json")
                    archive=io.BytesIO()
                    with zipfile.ZipFile(archive,"w") as z:
                        for i, (variant, style) in enumerate(zip(variants, styles, strict=True),1):
                            z.write(project/variant,f"{i:02}-{style['name']}.png")
                    return self.reply(200,archive.getvalue(),"application/zip")
                allowed={"portrait.png",*state["variants"],*published(state)}
                for variant in state["variants"]:
                    pack=state.get("stickerPacks",{}).get(variant)
                    if pack:
                        allowed.update(pack["folder"]+"/"+entry["file"] for entry in pack["files"])
                        allowed.add(pack["folder"]+"/stickers.zip")
                if state["delivery"]:
                    allowed.update(state["delivery"]+"/"+n for n in SHEETS+["assets.zip"])
                    if name.startswith(state["delivery"]+"/items/"):
                        allowed.update(item["file"] for item in delivery_parts(project,state).values())
                if name not in allowed: return self.reply(404,{})
                file=project/name
            else:
                file=(ROOT/"dist"/(path.strip("/") or "index.html")).resolve()
                if not file.is_relative_to(ROOT/"dist"): return self.reply(404,{})
            import mimetypes
            ctype = "application/zip" if file.suffix.lower()==".zip" else mimetypes.guess_type(file.name)[0]
            self.reply(200,file.read_bytes(),ctype or "application/octet-stream")
        except (ValueError,OSError): self.reply(404,{})
    def do_POST(self):
        if not self.valid() or self.headers.get("X-Folio")!="1": return self.reply(403,{})
        try:
            size=int(self.headers.get("Content-Length",0))
            if size<=0 or size>16*1024*1024: return self.reply(413,{"error":"图片需小于 10 MB"})
            body=json.loads(self.rfile.read(size))
            if self.path=="/api/create":
                photo=base64.b64decode(body["photo"],validate=True)
                with Image.open(io.BytesIO(photo)) as im:
                    if im.width*im.height>32000000 or im.format not in ("PNG","JPEG","WEBP"): raise ValueError("请选择常规大小的 JPG、PNG 或 WebP。")
                    img=ImageOps.exif_transpose(im).convert("RGB");img.thumbnail((2048,2048))
                project=DATA/secrets.token_hex(16);project.mkdir(parents=True)
                img.save(project/"portrait.png")
                for name in ("skill","modules"): shutil.copytree(ROOT/name,project/name)
                state=dict(id=project.name,variants=[],delivery=None,busy=False,error="",choice=0,createdAt=time.time())
                save(project,state)
                return self.reply(201,state)
            match=re.fullmatch(r"/api/p/([0-9a-f]{32})/(preview|review|revise|assets|stickers|delete)",self.path)
            if not match: return self.reply(404,{})
            project=DATA/match[1]
            with LOCK:
                state=load_state(project); action=match[2]; choice=int(body.get("choice",0)); note=body.get("note","").strip()
                if state["busy"] or not 0<=choice<6: raise ValueError("任务执行中或选款无效。")
                if action=="delete":
                    if self.headers.get("Origin",LOCAL)!=LOCAL or body.get("confirmed") is not True:
                        return self.reply(403,{"error":"请在本机工作台确认删除。"})
                    if project.resolve()!=project or project.parent!=DATA or not re.fullmatch(r"[0-9a-f]{32}",project.name):
                        raise ValueError("历史项目目录无效。")
                    trash=DATA/(".deleted-"+secrets.token_hex(16))
                    project.rename(trash)
                    shutil.rmtree(trash)
                    return self.reply(200,{"deleted":True})
                if action!="preview" and len(state["variants"])!=6: raise ValueError("请先完成选款图。")
                if action=="preview" and state["variants"]: raise ValueError("该项目已有预览。")
                if action=="revise" and not 0<len(note)<=1000: raise ValueError("请输入 1 至 1000 字的调整要求。")
                if action=="assets" and state.get("delivery") and state.get("deliveryChoice",state["choice"])==choice and body.get("confirmed") is True:
                    return self.reply(200,state)
                if action=="assets" and body.get("confirmed") is not True: raise ValueError("请确认当前定稿。")
                if action=="stickers" and state["variants"][choice] in state.get("stickerPacks",{}):
                    return self.reply(200,state)
                if not WORKER.acquire(False): raise ValueError("已有任务运行中，请稍后再试。")
                try:
                    if action=="assets":
                        run=project/("assets-"+hashlib.sha256(state["variants"][choice].encode()).hexdigest()[:20])
                    elif action=="stickers":
                        version=hashlib.sha256(state["variants"][choice].encode()).hexdigest()[:20]
                        run=project/("stickers-"+version)
                    else:
                        run=project/("previews" if action=="preview" else "v"+secrets.token_hex(5))
                    run.mkdir(exist_ok=action in ("preview","stickers","assets"))
                    if state.get("delivery"):
                        state.setdefault("deliveryChoice",state["choice"])
                    if state.get("action")=="assets" and state.get("error"):
                        state.setdefault("assetFailures",{})[state["variants"][state["choice"]]]=state["error"]
                    state["progress"]=dict(action=action,choice=choice,started=time.time(),total={"preview":6,"stickers":6}.get(action),items={})
                    state.update(busy=True,action=action,choice=choice,error="",detail="")
                    save(project,state)
                    threading.Thread(target=work,args=(project,state.copy(),action,choice,note,run),daemon=True).start()
                except Exception:
                    WORKER.release();raise
            self.reply(202,state)
        except (OSError,ValueError,KeyError,TypeError) as e: self.reply(400,{"error":str(e)[:250]})

if __name__=="__main__":
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    DATA.mkdir(parents=True,exist_ok=True)
    for f in DATA.glob("*/state.json"):
        st=read(f)
        if st.get("busy"): st.update(busy=False,error="上次服务中断，可以重试。");save(f.parent,st)
    print(LOCAL,flush=True)
    if "--no-browser" not in sys.argv: webbrowser.open(LOCAL)
    server.serve_forever()


