"""Check delivery PNGs and their hash-bound visual review. Requires Pillow."""
import argparse
import hashlib
import json
from pathlib import Path
from PIL import Image, ImageChops


SHEETS = ("00-master.png", "01-turnaround.png", "02-face.png",
          "03-expressions.png", "04-outfit.png")


def inspect(path):
    with Image.open(path) as src:
        src.load()
        if src.format != "PNG" or src.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            raise ValueError("需要不透明的 PNG")
        im = src.convert("RGB")
    w, h = im.size
    ink = ImageChops.difference(im, Image.new("RGB", im.size, "white"))
    bbox = ink.getbbox()
    if not bbox:
        raise ValueError("空白图")
    margin = max(1, min(w, h) // 200)
    if min(bbox[0], bbox[1], w - bbox[2], h - bbox[3]) < margin:
        raise ValueError("外缘留白含非 #FFFFFF 像素，或主体贴边")
    layout = {"02-face.png": (3, 1), "03-expressions.png": (3, 2)}
    cols, rows = layout.get(path.name, (1, 1))
    if path.name in ("03-expressions.png", "04-outfit.png") and w * 2 != h * 3:
        raise ValueError("整页应为 3:2")
    for y in range(rows):
        for x in range(cols):
            cell = ink.crop((x*w//cols, y*h//rows, (x+1)*w//cols, (y+1)*h//rows))
            if not cell.getbbox():
                raise ValueError("视图或表情存在空格")
    return hashlib.sha256(path.read_bytes()).hexdigest(), f"{w}×{h}"


def audit(root, inventory, reviews):
    if not isinstance(inventory, list) or not inventory:
        raise ValueError("需从定稿列出穿搭单品")
    for item in inventory:
        if not isinstance(item, str) or not item.endswith(".png") or Path(item).name != item or "/" in item or "\\" in item:
            raise ValueError("单品清单须由独立 PNG 文件名组成")
    if len(set(inventory)) != len(inventory):
        raise ValueError("重复单品文件名")
    expected = [*SHEETS, *("items/" + item for item in inventory)]
    images = {p.relative_to(root).as_posix() for p in root.rglob("*")
              if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".tif", ".tiff", ".avif"}}
    issues = [f"清单外图片 {name}" for name in sorted(images - set(expected))]
    for name in expected:
        try:
            digest, size = inspect(root / name)
        except (ValueError, OSError) as error:
            issues.append(f"{name}：{error}")
            continue
        print(f"{name}  {size}  {digest}")
        review = reviews.get(name, {})
        if (not isinstance(review, dict) or review.get("sha256") != digest or review.get("passed") is not True
                or not all(isinstance(review.get(k), str) and review[k].strip()
                           for k in ("background", "text_and_extras", "completeness"))):
            issues.append(f"{name}：缺少当前图片的逐项视觉通过记录")
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    root = args.directory
    try:
        manifest = json.loads((root / "asset-review.json").read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("reviews", {}), dict):
            raise ValueError("验收记录格式有误")
        issues = audit(root, manifest.get("items"), manifest.get("reviews", {}))
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
    if issues:
        parser.exit(1, "\n".join(issues) + "\n")
    print("资产文件与逐图视觉验收记录一致")
