"""Render six looping reaction GIFs."""
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageChops, ImageOps, ImageStat

from renderer import turn

MOTIONS = [
    ("挥手", "手在肩旁、向左挥、经过中间、向右挥"),
    ("点头", "平视、略微低头、下巴低到最低、抬头过半"),
    ("眨眼", "睁眼、眼睑半合、双眼合拢、眼睑半开"),
    ("鼓掌", "手掌分开、靠近、碰在一起、稍微分开"),
    ("摇头", "正面、向左转、回到正面、向右转"),
    ("比心", "抬起双手、弯曲手指、双手合成心形、手指松开"),
]


def sticker_cells(sheet, cols, rows):
    with Image.open(sheet) as src:
        w, h = src.size
        if abs(w * rows / (h * cols) - 1) > .15:
            raise ValueError("表情画稿比例与分格不符。")
        cells = []
        for row in range(rows):
            for col in range(cols):
                crop = src.crop((col*w//cols, row*h//rows, (col+1)*w//cols, (row+1)*h//rows)).convert("RGB")
                cell = ImageOps.pad(crop, (512,512), method=Image.Resampling.LANCZOS, color="white")
                if max(ImageStat.Stat(cell).stddev) < 5:
                    raise ValueError("表情画稿包含空格。")
                cells.append(cell)
        return cells


def generate_stickers(cli, env, project, run, master, report):
    prompt = ("请用内置出图绘制无字聊天表情。严格沿用附件角色的脸、发型、服装和画风。"
              "做成等大方格的接触印样，格间靠纯白留白分开，无格线、无编号、无字、无水印。"
              "每格居中画一个完整头肩和所需手势，四边留白，固定视点和头身尺度。")
    prompt += (Path(__file__).parent/"modules/folioquillia-stickers/SKILL.md").read_text("utf8").split("# 角色表情包",1)[1]
    def render_job(job):
        index,(label,frames)=job
        key=f"motion-{index:02}"
        description=f"画正方形 2 行 2 列，按行依次画同一个{label}动作的四个连续关键帧：{frames}。"
        report(key+".gif",label=label)
        sheet = run/(key+"-sheet.png")
        for attempt in range(2):
            if not sheet.exists() or attempt:
                turn(cli,env,project,prompt+description,[master],sheet)
            try:
                cells = sticker_cells(sheet, 2, 2)
                if max(max(ImageStat.Stat(ImageChops.difference(cells[0],cell)).mean) for cell in cells[1:]) < 1:
                    raise ValueError("动作帧缺少可见变化。")
                break
            except ValueError:
                if attempt: raise
        name=key+".gif"
        cells[0].save(run/name,save_all=True,append_images=cells[1:],duration=[220,140,260,160],loop=0,disposal=2)
        with Image.open(run/name) as gif:
            if gif.n_frames<2 or gif.info.get("loop")!=0:
                raise ValueError("GIF 导出后未检测到循环动效。")
        report(name,run/name,label)
        return dict(file=name,label=label)
    with ThreadPoolExecutor(max_workers=2) as pool:
        entries=list(pool.map(render_job,enumerate(MOTIONS,1)))
    temporary=run/"stickers.tmp"
    with zipfile.ZipFile(temporary,"w") as archive:
        for entry in entries:
            file=run/entry["file"]
            archive.write(file,file.stem+"-"+entry["label"]+file.suffix)
    temporary.replace(run/"stickers.zip")
    return entries
