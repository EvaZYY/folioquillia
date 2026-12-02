"""Bridge native Codex turn and image events to a local character project."""
import base64
import io
import json
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parent
GUIDE = ("你是本地角色工作台的生成引擎。宿主已经读取文件、核验当前 ChatGPT 套餐并负责保存、校验结果。"
         "只使用当前套餐的文字或内置 image_generation；禁止执行命令、访问网络、调用其他服务或写文件。")


def white_export(source, path):
    pixels = source.convert("RGBA")
    base = Image.new("RGB", pixels.size, "white")
    base.paste(pixels, mask=pixels.getchannel("A"))
    red, green, blue = base.split()
    near_white = ImageChops.darker(ImageChops.darker(red, green), blue).point(lambda v: 255 if v >= 248 else 0)
    # Connect the outside via a temporary border, leaving enclosed highlights intact.
    exterior = ImageOps.expand(near_white, border=1, fill=255)
    ImageDraw.floodfill(exterior, (0, 0), 128)
    mask = exterior.crop((1, 1, base.width+1, base.height+1)).point(lambda v: 255 if v == 128 else 0)
    base.paste("white", (0, 0, base.width, base.height), mask)
    base.save(path, format="PNG")


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def fit_asset_sheet(path):
    """Extend the white page around the original drawing before visual review."""
    from math import ceil
    with Image.open(path) as source:
        page = source.convert("RGB")
    w, h = page.size
    bounds = ImageChops.difference(page, Image.new("RGB", page.size, "white")).getbbox()
    if bounds is None:
        return
    left, top, right, bottom = bounds
    margin = max(1, min(w, h) // 200)
    pad = 2 * margin + 2 if min(left, top, w-right, h-bottom) < margin else 0
    width, height = w + 2 * pad, h + 2 * pad
    if path.name in ("03-expressions.png", "04-outfit.png"):
        unit = max(ceil(width / 3), ceil(height / 2))
        width, height = 3 * unit, 2 * unit
    if (width, height) != page.size:
        sheet = Image.new("RGB", (width, height), "white")
        sheet.paste(page, ((width-w)//2, (height-h)//2))
        tmp = path.with_suffix(".tmp")
        sheet.save(tmp, format="PNG")
        tmp.replace(path)


def rotation_divider(sheet):
    """Split between the two silhouettes even when their widths differ."""
    from itertools import groupby
    ink = ImageChops.difference(sheet, Image.new("RGB", sheet.size, "white")).convert("L")
    columns, _ = ink.point(lambda v: 255 if v > 8 else 0).getprojection()
    gaps = []
    start = 0
    for occupied, run in groupby(columns):
        end = start + sum(1 for _ in run)
        middle = (start + end) // 2
        if not occupied and start and end < sheet.width and sheet.width//4 < middle < 3*sheet.width//4:
            gaps.append((end-start, -abs(middle-sheet.width//2), middle))
        start = end
    return max(gaps)[2] if gaps else sheet.width//2


def turn(cli, env, project, prompt, refs, output=None):
    args = [cli, "app-server", "--stdio"]
    with subprocess.Popen(args, cwd=project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, encoding="utf8") as proc:
        timeout = threading.Timer(900, proc.kill)
        timeout.start()
        def send(payload):
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
        def call(number, method, params):
            send(dict(id=number, method=method, params=params))
            for raw in proc.stdout:
                msg = json.loads(raw)
                if msg.get("id") == number and not msg.get("method"):
                    if "error" in msg:
                        raise ValueError(f"本机 Codex 无法执行 {method}。请检查 CLI 版本和登录。")
                    return msg["result"]
                if "id" in msg and "method" in msg:
                    send({"id":msg["id"],"error":{"code":-32601,"message":"Unavailable"}})
            raise ValueError("本机 Codex 连接已中断，请重试。")
        try:
            call(1, "initialize", {"clientInfo":{"name":"folioquillia","version":"2"},
                                   "capabilities":{"experimentalApi":True}})
            send({"method":"initialized"})
            thread = call(2, "thread/start", dict(cwd=str(project), ephemeral=True,
                          modelProvider="openai", sandbox="read-only", approvalPolicy="never",
                          developerInstructions=GUIDE))["thread"]["id"]
            inputs = [{"type":"localImage","path":str(p.resolve())} for p in refs]
            inputs.append({"type":"text","text":prompt})
            call(3, "turn/start", {"threadId":thread,"input":inputs})
            messages = []
            produced = False
            for raw in proc.stdout:
                msg = json.loads(raw)
                method = msg.get("method")
                params = msg.get("params") or {}
                if method and "id" in msg:
                    send({"id":msg["id"],"error":{"code":-32601,"message":"Unavailable"}})
                if params.get("threadId") != thread:
                    continue
                if method == "item/completed":
                    item = params["item"]
                    if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                        messages.append(item["text"])
                    elif item["type"] == "imageGeneration" and output and not item.get("failure"):
                        local = item.get("savedPath")
                        if item.get("result"):
                            source = io.BytesIO(base64.b64decode(item["result"].split(",")[-1], validate=True))
                        elif local:
                            cache = Path(env.get("CODEX_HOME",Path.home()/".codex"))/"generated_images"
                            source = Path(local).resolve()
                            if not source.is_relative_to(cache.resolve()):
                                raise ValueError("出图工具返回了无法核验的图像位置。")
                        else:
                            continue
                        with Image.open(source) as im:
                            im.load()
                            if min(im.size)<150:
                                raise ValueError("生成图像尺寸不足。")
                            temp = output.with_suffix(".tmp")
                            white_export(im,temp)
                            temp.replace(output)
                        produced = True
                if method == "turn/completed":
                    if params["turn"].get("status")!="completed":
                        raise ValueError("Codex 任务中断，请检查套餐额度或网络后重试。")
                    if output and not produced:
                        raise ValueError("Codex 未返回可保存的生成图像。"+(" ".join(messages)[-160:]))
                    return "\n".join(messages)
            raise ValueError("Codex 任务超时或中断，请重试。")
        finally:
            timeout.cancel()
            proc.kill()


def json_turn(cli,env,project,task,refs):
    text = turn(cli,env,project,task+" 只返回单个 JSON 对象。",refs)
    cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$","",text.strip(),flags=re.I)
    try:
        return json.loads(cleaned)
    except ValueError as exc:
        raise ValueError("Codex 返回的数据格式不完整，请重试。") from exc


def generate_previews(cli,env,project,run,report):
    import sys
    portrait = project/"portrait.png"
    plan_path = project/"preview-plan.json"
    if not plan_path.exists():
        guide = (ROOT/"modules/folioquillia-face/SKILL.md").read_text("utf8")
        face = json_turn(cli,env,project,guide+"\n分析附件照片，返回实际脸部卡，不需出图。",[portrait])
        card_path = project/"face.json"
        write_json(card_path,face)
        result = subprocess.run([sys.executable,"-X","utf8",str(ROOT/"skill/scripts/plan_previews.py"),str(card_path)],
                                capture_output=True,encoding="utf8",check=True)
        write_json(plan_path,json.loads(result.stdout))
    plans = json.loads(plan_path.read_text("utf8"))
    def render_one(pair):
        i, row = pair
        path = run/f"{i:02}.png"
        key=f"style-{i}"
        report(key,label=row["style"])
        if not path.is_file():
            turn(cli,env,project,"请立即调用内置图像生成工具，以附件人像制作一张真实效果图。宿主将自动保存结果。"+row["prompt"],[portrait],path)
        approved=checked_variant(cli,env,project,path,i-1,run)
        report(key,approved,row["style"])
        return approved.relative_to(project).as_posix()
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(render_one,enumerate(plans,1)))


def review_master(cli, env, project, image, choice):
    import hashlib
    from skill.scripts.check_assets import inspect
    digest=hashlib.sha256(image.read_bytes()).hexdigest()
    portrait=project/"portrait.png"
    source=hashlib.sha256(portrait.read_bytes()).hexdigest()
    plan_path=project/"preview-plan.json"
    design=json.loads(plan_path.read_text("utf8"))[choice] if plan_path.exists() else {}
    focus=json.dumps({k:design[k] for k in ("style","core_features","emphasis") if k in design},ensure_ascii=False)
    key=hashlib.sha256(("master-v1"+source+str(choice)+focus+digest).encode()).hexdigest()
    cache=project/"master-reviews"
    cache.mkdir(exist_ok=True)
    record=cache/(key+".json")
    if record.exists():
        cached=json.loads(record.read_text("utf8"))
        if cached.get("passed") is True:return cached
    try:
        inspect(image)
    except (ValueError,OSError) as e:
        result=dict(passed=False,reason=str(e))
    else:
        task=("第一张是选款用的单人全身定稿，第二张是本人参考照片。检查第一张。"
              "只检查这一张已经能否作为后续多视图的统一设计依据。逐项观察纯白净空背景、"
              "无文字水印杂物、头发与鞋完整入画且衣服可读、平视自然前向站姿、符合该画风的核心辨识点。"
              "像素或Q版按该媒介的轮廓和色块判断。单人定稿本身只需要一个视角。"
              "用途是短视频角色，允许合理的自然表情。忽略参考照片中的背景和服装。"
              "如有明确影响复用的缺陷，写出具体位置、现象和最小修正。设计依据："+focus+
              '。返回 {"passed":true或false,"background":"观察","text_and_extras":"观察",'
              '"completeness":"完整性和人物辨识点的观察","reason":"未通过的具体问题和修正，或通过"}。')
        result=json_turn(cli,env,project,task,[image,portrait])
        if not isinstance(result,dict) or not isinstance(result.get("passed"),bool) or not all(
            isinstance(result.get(k),str) and result[k].strip() for k in ("background","text_and_extras","completeness","reason")
        ):
            raise ValueError(f"第 {choice+1} 款的检查记录不完整，重试可继续核验。")
    result["sha256"]=digest
    write_json(record,result)
    return result


def checked_variant(cli,env,project,source,choice,run):
    result=review_master(cli,env,project,source,choice)
    if result["passed"]:return source
    # Keep original and edited versions immutable. Retries resume with the last repair.
    import hashlib
    prefix=hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    previous=source
    for attempt in (1,2):
        candidate=run/f"repair-{choice+1:02}-{prefix}-{attempt}.png"
        if not candidate.exists() or attempt==2:
            turn(cli,env,project,"用内置出图修正第一张完整角色定稿，只处理这项验收缺陷："+result["reason"]+
                 "。第二张只用于校脸。维持原身形、衣物、配色和画风。正面完整站姿，脚底无投影，纯白净空背景。",
                 [previous,project/"portrait.png"],candidate)
        result=review_master(cli,env,project,candidate,choice)
        if result["passed"]:return candidate
        previous=candidate
    raise ValueError(f"第 {choice+1} 款已返修两次，仍待确认："+result["reason"])


def check_six(cli,env,project,variants,run):
    def check(pair):
        choice,name=pair
        out=checked_variant(cli,env,project,project/name,choice,run)
        return out.relative_to(project).as_posix()
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(check,enumerate(variants)))


def generate_assets(cli, env, project, run, master, choice, report):
    import hashlib
    import math
    from html import escape
    from PIL import ImageOps
    from skill.scripts.check_assets import inspect as inspect_file
    spec = (ROOT/"skill/references/acceptance.md").read_text("utf8")
    catalog = project/"preview-plan.json"
    design = json.loads(catalog.read_text("utf8"))[choice] if catalog.exists() else {}
    selection = json.dumps({k:design[k] for k in ("style","core_features","emphasis") if k in design},ensure_ascii=False)
    details_path=run/"design.json"
    details=json.loads(details_path.read_text("utf8")) if details_path.exists() else json_turn(cli,env,project,
        '根据定稿及特征 '+selection+' 返回 {"face_box":[0到1归一化的左、上、右、下，紧包完整头发和脸直到衣领],"items":["实际独立单品描述"],"character":"角色设定 Markdown",'
        '"reuse":"复用提示词 Markdown，含定稿参照、口播近景和全身动作各一例"}。鞋成双。',[master])
    wardrobe = details.get("items")
    if (not isinstance(wardrobe,list) or not 1<=len(wardrobe)<=24 or
            any(not isinstance(i,str) or not i.strip() for i in wardrobe)):
        raise ValueError("无法从定稿确认完整穿搭清单。")
    write_json(details_path,details)
    report("00-master.png",label="角色定稿",total=5+len(wardrobe))
    for key in ("character","reuse"):
        if not isinstance(details.get(key),str) or not details[key].strip():
            raise ValueError("角色设定或复用提示词不完整。")
        (run/(key+".md")).write_text(details[key],encoding="utf8")
    items = run/"items"
    items.mkdir(exist_ok=True)
    from shutil import copyfile
    master_result=review_master(cli,env,project,master,choice)
    if not master_result["passed"]:
        raise ValueError("第 "+str(choice+1)+" 款定稿需要修正："+master_result["reason"])
    copyfile(master,run/"00-master.png")
    report("00-master.png",run/"00-master.png","角色定稿")
    review = {"00-master.png":master_result}
    saved_reviews=run/"checks.json"
    if saved_reviews.exists():review.update(json.loads(saved_reviews.read_text("utf8")))
    review_lock=threading.Lock()
    def verified(path):
        entry=review.get(path.relative_to(run).as_posix(),{})
        if entry.get("passed") is not True:
            return False
        try:
            digest, _ = inspect_file(path)
        except (ValueError, OSError):
            return False
        return digest == entry.get("sha256")
    def inspect(path, purpose):
        fit_asset_sheet(path)
        try:
            digest, _ = inspect_file(path)
        except (ValueError, OSError) as error:
            verdict = dict(passed=False, reason=str(error))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            verdict=json_turn(cli,env,project,"附件一是本次单张待验图，附件二是造型定稿。只判定本张图的任务："+purpose+
            "。核实留白完整、画面无字无杂物、服装结构与参考相符。可见脸保留相同发型轮廓与五官结构，"
            "按此图要求允许改变表情、视角、随姿势变化的褶皱；被遮挡或单品中不可见的部分不适用。"+
            '返回 {"passed":true或false,"reason":"不通过时仅说最要紧的具体位置和修复方法，50字以内",'
            '"background":"实图观察","text_and_extras":"实图观察","completeness":"完整性实图观察"}。',[path,master])
            if not isinstance(verdict,dict) or not all(isinstance(verdict.get(k),str) and verdict[k].strip() for k in ("background","text_and_extras","completeness")):
                verdict = dict(passed=False, reason="本张图的视觉检查记录不完整，请重新核验。")
        verdict["sha256"]=digest
        with review_lock:
            review[path.relative_to(run).as_posix()]=verdict
            write_json(saved_reviews,review)
        return verdict.get("passed") is True
    def draw(path,purpose,refs):
        key=path.relative_to(run).as_posix()
        report(key,label=purpose.split("，")[0])
        if verified(path) or (path.exists() and inspect(path,purpose)):
            report(key,path,purpose.split("，")[0])
            return
        criteria=next((line for line in spec.splitlines() if line.startswith("| "+purpose.split("，")[0]+" |")),"")
        prompt="立即使用内置出图，按定稿绘制："+purpose+"。纯白 #FFFFFF 不透明背景，完整、无字、无标注、无边框、无地面阴影。"+selection+"\n"+criteria
        for attempt in range(2):
            turn(cli,env,project,prompt,refs if attempt==0 else [*refs,path],path)
            if inspect(path,purpose):
                report(key,path,purpose.split("，")[0])
                return
            prompt+="\n请修正上一次的实图问题："+json.dumps(review[path.relative_to(run).as_posix()],ensure_ascii=False)
        raise ValueError(purpose+"未通过验收："+str(review[path.relative_to(run).as_posix()].get("reason","请检查画面完整性")))
    angles=run/"01-turnaround.png"
    drafts=project/"asset-drafts"/run.name
    drafts.mkdir(parents=True,exist_ok=True)
    rotations=drafts/"side-back.png"
    face_box=details.get("face_box")
    if (not isinstance(face_box,list) or len(face_box)!=4 or not all(isinstance(v,(int,float)) and 0<=v<=1 for v in face_box)
            or face_box[2]<=face_box[0] or face_box[3]<=face_box[1]):
        raise ValueError("无法在定稿中定位完整脸部特写，请重试。")
    def tight(im):
        ink=ImageChops.difference(im,Image.new("RGB",im.size,"white")).convert("L").point(lambda v:255 if v>8 else 0)
        box=ink.getbbox()
        if not box:raise ValueError("生成的视角为空。")
        return im.crop(box)
    with Image.open(master) as source:
        source=source.convert("RGB")
        face=source.crop(tuple(round(v*source.size[i%2]) for i,v in enumerate(face_box)))
        front=tight(source)
    task="只绘制并列两幅等大完整站姿。左半是严格90度侧面，右半是背面。同一角色原样转身。严格沿用发型材质、服装各层和鞋，纯白、无字无格线、无地面阴影。"
    report(angles.name,label="角色四视图")
    for attempt in range(2):
        if verified(angles) or (attempt==0 and angles.exists() and inspect(angles,"四视图，面部特写、正面、侧面和背面，同尺度同脚底线")):break
        turn(cli,env,project,task,[master],rotations)
        with Image.open(rotations) as sheet:
            sheet=sheet.convert("RGB")
            split=rotation_divider(sheet)
            side=tight(sheet.crop((0,0,split,sheet.height)))
            back=tight(sheet.crop((split,0,sheet.width,sheet.height)))
        # Reuse approved facial pixels; keep all full-body views on one baseline.
        bodies=[front,side,back]
        height=min(900,min(int(460*im.height/im.width) for im in bodies))
        board=Image.new("RGB",(2048,1024),"white")
        closeup=ImageOps.contain(face,(478,820))
        board.paste(closeup,((512-closeup.width)//2,(1024-closeup.height)//2))
        for col,im in enumerate(bodies,1):
            shown=im.resize((round(height*im.width/im.height),height),Image.Resampling.LANCZOS)
            board.paste(shown,(col*512+(512-shown.width)//2,944-height))
        board.save(angles)
        if inspect(angles,"四视图，依次为来自定稿的面部特写、定稿正面、严格侧面和背面；三个身体同尺度、同脚底线，头脚完整"):break
        task+=" 上一次待修项："+str(review[angles.name].get("reason","请修正侧、背视角。"))
    else:raise ValueError("四视图待修："+str(review[angles.name].get("reason","请检查角度。")))
    report(angles.name,angles,"角色四视图")
    names=[]
    canvas=Image.new("RGB",(1536,1024),"white")
    columns=math.ceil(math.sqrt(len(wardrobe)))
    rows=math.ceil(len(wardrobe)/columns)
    cell_w,cell_h=canvas.width//columns,canvas.height//rows
    jobs=[(run/"02-face.png","面部三视图，三个同尺寸头肩横排，正面、同向45度和90度，中性表情"),
          (run/"03-expressions.png","六种表情，3:2横幅，2行3列，依次平静、浅笑、惊讶、生气、难过、心动")]
    for i,garment in enumerate(wardrobe):
        name=f"item-{i+1:02}.png"
        names.append(name)
        jobs.append((items/name,"只画独立单品："+garment+"。只包含这一件物品；仅当清单项本身是鞋时画一双。裤脚下留白，上衣下摆留白。不要连带其他穿着物、人体、人台或衣架"))
    def build(job):
        path,purpose=job
        draw(path,purpose,[master,angles])
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(build,jobs))
    for i,name in enumerate(names):
        path=items/name
        with Image.open(path) as im:
            thumb=ImageOps.contain(im.convert("RGB"),(cell_w-24,cell_h-24))
        canvas.paste(thumb,(i%columns*cell_w+(cell_w-thumb.width)//2,i//columns*cell_h+(cell_h-thumb.height)//2))
    outfit=run/"04-outfit.png"
    report(outfit.name,label="穿搭拆解总览")
    canvas.save(outfit)
    if not inspect(outfit,"完整穿搭拆解，按清单逐件核对："+json.dumps(wardrobe,ensure_ascii=False)):
        raise ValueError("穿搭拆解总览："+str(review[outfit.name].get("reason","件数或部件不一致")))
    report(outfit.name,outfit,"穿搭拆解总览")
    write_json(run/"asset-review.json",{"items":names,"reviews":review})
    (run/"QA.md").write_text("\n\n".join(f"## {name}\n"+' '.join(record[k] for k in ("background","text_and_extras","completeness")) for name,record in review.items()),encoding="utf8")
    (run/"index.html").write_text('<!doctype html><meta charset="utf-8"><title>角色资产</title><h1>角色资产</h1>'+
        ''.join(f'<p><a href="{escape(n)}">{escape(label)}</a></p>' for n,label in
        [("00-master.png","定稿"),("01-turnaround.png","全身与面部四视图"),("02-face.png","面部三视图"),
        ("03-expressions.png","六种表情"),("04-outfit.png","穿搭拆解"),*zip(["items/"+n for n in names],wardrobe),
        ("character.md","角色设定"),("reuse.md","复用提示词"),("QA.md","验收记录")]),encoding="utf8")
