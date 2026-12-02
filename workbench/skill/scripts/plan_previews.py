"""Build six repeatable prompt specifications from a locally observed face card."""
import argparse
import json
import random
import secrets
from pathlib import Path


REFERENCES = Path(__file__).resolve().parents[1] / "references"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def choose_outfits(pool, styles, rng, season, exclusions, occasion, previous, presentation):
    candidates = [
        item for item in pool
        if (not season or season in item["seasons"])
        and not any(term in item["recipe"] + item["name"] + item["direction"] for term in exclusions)
    ]
    if len({item["silhouette"] for item in candidates}) < len(styles):
        raise ValueError("符合季节和排除项的服装不足六种剪影，请按同一条件另行设计缺款。")
    # Order the slots randomly so the first rendering style has no permanent priority.
    order = list(styles)
    rng.shuffle(order)
    selected = {}
    used_shapes = set()
    used_directions = set()
    for style in order:
        available = [item for item in candidates if item["silhouette"] not in used_shapes
                     and item["direction"] not in used_directions]
        if not available:
            raise ValueError("当前条件下无法完成六种穿衣方向，请补充满足条件的候选。")
        def score(item):
            fit = 0.65 * (presentation in item["presentation"])
            return (item["id"] not in previous, occasion in item["occasions"],
                    rng.random() + fit + 0.80 * (style["id"] in item["styles"]))
        best = max(available, key=score)
        selected[style["id"]] = best
        used_shapes.add(best["silhouette"])
        used_directions.add(best["direction"])
    return selected


def plan(card, round_number, *, seed=None, season=None, exclusions=(), occasion=None, previous=()):
    if round_number < 1:
        raise ValueError("轮次必须从 1 开始")
    if not isinstance(card, dict) or not isinstance(card.get("hair"), str) or not card["hair"].strip():
        raise ValueError("请填写 hair，遮挡部分可写未知")
    if not isinstance(card.get("anchors"), list) or not card["anchors"]:
        raise ValueError("请填写可见的脸部特征 anchors")
    for key in ("anchors", "optional_marks", "user_edits", "unknown", "capture_only"):
        values = card.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError(f"{key} 必须是非空短句组成的列表")
    # Older cards keep working with the first two distinct observations.
    core = card.get("core_features", list(dict.fromkeys(card["anchors"]))[:2])
    if (not isinstance(core, list) or not 1 <= len(core) <= 2
            or any(c not in card["anchors"] for c in core) or len(set(core)) != len(core)):
        raise ValueError("core_features 需要是 anchors 中一至两条不同的可见特征")
    profile = card.get("wardrobe_profile", {})
    if not isinstance(profile, dict):
        raise ValueError("wardrobe_profile 应当是对象")
    lines = profile.get("face_lines", "均衡")
    presentation = profile.get("presentation", "不限")
    if lines not in ("柔和", "利落", "均衡") or presentation not in ("男装", "女装", "中性", "不限"):
        raise ValueError("请检查 face_lines 或 presentation 的取值")
    identity = "；".join([*(a for a in card["anchors"] if a not in core), card["hair"], *card.get("optional_marks", [])])
    edits = "；".join(card.get("user_edits", []))
    edit_instruction = f"用户指定的造型调整优先：{edits}。" if edits else ""
    styles = load(REFERENCES / "short-video-styles.json")
    wardrobe = load(REFERENCES / "wardrobe.json")
    seed = str(seed) if seed is not None else secrets.token_hex(12)
    rng = random.Random(f"{seed}:{round_number}")
    previous_bases = {outfit.split("@", 1)[0] for outfit in previous}
    selected = choose_outfits(wardrobe["outfits"], styles, rng, season, exclusions, occasion, previous_bases, presentation)
    families = {}
    for palette in wardrobe["palettes"]:
        families.setdefault(palette["family"], []).append(palette)
    if len(styles) != 6 or len(families) < 6:
        raise ValueError("需要六种画风和至少六个主色族")
    colors = [rng.choice(families[key]) for key in rng.sample(list(families), 6)]
    results = []
    for style, color in zip(styles, colors):
        outfit = selected[style["id"]]
        cuts = wardrobe["cuts_by_silhouette"][outfit["silhouette"]]
        upper = [i for i, text in enumerate(cuts["upper"]) if not any(t in text for t in exclusions)]
        lower = [i for i, text in enumerate(cuts["lower"]) if not any(t in text for t in exclusions)]
        # The upper blocks are original, curved, straight and diagonal, respectively.
        weights = {"柔和": (1, 5, 1, 2), "利落": (1, 1, 5, 2), "均衡": (1, 1, 1, 1)}[lines]
        u = rng.choices(upper, weights=[weights[i] for i in upper])[0]
        v = rng.choice(lower)
        outfit_id = f"{outfit['id']}@{u}.{v}"
        cut_details = "。".join(t for t in (cuts["upper"][u], cuts["lower"][v]) if t)
        clothing = outfit["recipe"].replace("{主色}", color["name"] + color["hex"])
        emphasis = style["core_treatment"].format(core="；".join(core))
        prompt = " ".join((
            f"附件照片只用于主体本人。保留{identity}。重新设计完整站姿和服装。",
            style["name"], style["proportion"], style["render"], style["identity"],
            emphasis, outfit["direction"], clothing, cut_details, "主色覆盖面积最大的衣片。",
            "2:3竖幅，平视正面，全身单人，双手自然放松、与身体略分开，头顶鞋底留白。纯白无字背景。",
            "衣物采用原创素面或简单几何分割；不带品牌标记、商业角色徽章、签名或参考图水印。",
            style["avoid"], edit_instruction,
        ))
        results.append(dict(id=style["id"], style=style["name"], direction=outfit["direction"],
                            core_features=core, emphasis=emphasis, fit_profile=dict(face_lines=lines, presentation=presentation),
                            outfit=outfit_id, base_outfit=outfit["id"], cut_details=cut_details,
                            silhouette=outfit["silhouette"], color=color["id"],
                            color_family=color["family"], name=outfit["name"], seed=seed, round=round_number,
                            hex=color["hex"], prompt=prompt, check=style["check"] + " 逐项对照：" + "；".join(core)))
    for field in ("id", "style", "direction", "outfit", "silhouette", "color", "color_family", "hex"):
        if len({row[field] for row in results}) != 6:
            raise ValueError(f"六款的 {field} 有重复")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("face", type=Path, help="face.json")
    parser.add_argument("--round", type=int, default=1, help="1 表示首组")
    parser.add_argument("--seed", help="复用保存的种子与轮次可重现配方")
    parser.add_argument("--season", choices=list("春夏秋冬"))
    parser.add_argument("--occasion", help="优先场合，如通勤、运动、户外或度假")
    parser.add_argument("--exclude", action="append", default=[], help="排除含此词的穿搭，可多次传入")
    parser.add_argument("--previous", type=Path, help="上一组输出的 JSON，优先避开已有搭配")
    args = parser.parse_args()
    try:
        prior = load(args.previous) if args.previous else []
        if not isinstance(prior, list) or any(not isinstance(r, dict) or not isinstance(r.get("outfit"), str) for r in prior):
            raise ValueError("上一组选款文件需要含有 outfit 字段的数组")
        rows = plan(load(args.face), args.round, seed=args.seed, season=args.season,
                    exclusions=args.exclude, occasion=args.occasion, previous=[r["outfit"] for r in prior])
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        parser.exit(2, f"{error}\n")
