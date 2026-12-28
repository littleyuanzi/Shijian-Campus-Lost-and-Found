from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import database


ITEMS = [
    {"key": "earbuds", "category": "耳机", "title": "深灰色无线耳机盒", "color": "深灰色", "distinctive": "盒盖右侧有一道细划痕", "description": "椭圆形充电盒，表面哑光，里面是一副白色入耳式耳机。", "shape": "case", "tone": (62, 70, 78)},
    {"key": "bottle", "category": "水杯", "title": "墨绿色不锈钢水杯", "color": "墨绿色", "distinctive": "杯盖带黑色提环", "description": "约500毫升的保温杯，圆柱形，杯身没有明显图案。", "shape": "bottle", "tone": (54, 101, 85)},
    {"key": "keys", "category": "钥匙", "title": "两把钥匙和黄色挂件", "color": "银色", "distinctive": "挂着黄色小鸭挂件", "description": "一串钥匙环上有两把银色钥匙，钥匙圈旁挂着黄色小鸭。", "shape": "keys", "tone": (212, 168, 73)},
    {"key": "wallet", "category": "钱包", "title": "棕色短款皮夹", "color": "棕色", "distinctive": "边角有浅色缝线", "description": "折叠式卡包，内有多层卡位，外侧没有品牌标志。", "shape": "wallet", "tone": (151, 100, 67)},
    {"key": "umbrella", "category": "雨伞", "title": "藏蓝色折叠雨伞", "color": "藏蓝色", "distinctive": "弯钩伞柄有一处磨白", "description": "深蓝色折叠伞，收起后较短，黑色弯钩手柄。", "shape": "umbrella", "tone": (62, 79, 123)},
    {"key": "book", "category": "书籍", "title": "白色封面的英语教材", "color": "白色", "distinctive": "封面右上角贴了蓝色标签", "description": "一本英语课程教材，白色封面，书脊较厚，封面有蓝色小标签。", "shape": "book", "tone": (230, 232, 226)},
    {"key": "charger", "category": "充电器", "title": "白色双口充电头", "color": "白色", "distinctive": "插脚附近有黑色小划痕", "description": "方形白色充電头，有两个接口，体积小，边缘圆润。", "shape": "charger", "tone": (226, 228, 226)},
    {"key": "scarf", "category": "围巾", "title": "米白色针织围巾", "color": "米白色", "distinctive": "末端有两排短流苏", "description": "浅色针织围巾，纹路明显，长度约一米五。", "shape": "scarf", "tone": (211, 203, 183)},
    {"key": "card", "category": "卡片", "title": "蓝色校园卡卡套", "color": "蓝色", "distinctive": "透明卡套上系着红绳", "description": "透明塑料卡套内有蓝色校园卡，顶部系着一根红色细绳。", "shape": "card", "tone": (72, 129, 188)},
    {"key": "mouse", "category": "电子设备", "title": "白色无线鼠标", "color": "白色", "distinctive": "滚轮是橙色", "description": "小型白色无线鼠标，左右键之间有橙色滚轮。", "shape": "mouse", "tone": (229, 230, 224)},
]


def _asset(item: dict, variation: int, path: Path) -> None:
    base = (231, 236, 232) if variation == 0 else (236, 233, 225)
    image = Image.new("RGB", (720, 500), base)
    draw = ImageDraw.Draw(image)
    draw.ellipse((80, 44, 640, 530), fill=(239, 242, 236) if variation == 0 else (243, 240, 232))
    center_x, center_y = 360 + (14 if variation else -8), 265 + (8 if variation else -4)
    color = item["tone"]
    darker = tuple(max(0, channel - 28) for channel in color)
    lighter = tuple(min(255, channel + 22) for channel in color)
    shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse((center_x - 168, center_y + 122, center_x + 168, center_y + 166), fill=(36, 50, 43, 45))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    image = Image.alpha_composite(image.convert("RGBA"), shadow)
    draw = ImageDraw.Draw(image)
    shape = item["shape"]

    if shape == "case":
        draw.rounded_rectangle((center_x - 132, center_y - 65, center_x + 132, center_y + 82), radius=52, fill=color, outline=darker, width=8)
        draw.line((center_x - 116, center_y - 14, center_x + 116, center_y - 14), fill=lighter, width=5)
        draw.ellipse((center_x - 8, center_y + 28, center_x + 8, center_y + 44), fill=(186, 206, 198))
        draw.line((center_x + 76, center_y - 44, center_x + 91, center_y - 29), fill=(156, 161, 164), width=4)
    elif shape == "bottle":
        draw.rounded_rectangle((center_x - 90, center_y - 120, center_x + 90, center_y + 142), radius=48, fill=color, outline=darker, width=7)
        draw.rounded_rectangle((center_x - 50, center_y - 164, center_x + 50, center_y - 105), radius=15, fill=darker)
        draw.rounded_rectangle((center_x + 43, center_y - 170, center_x + 94, center_y - 110), radius=23, outline=(42, 48, 49), width=9)
        draw.arc((center_x - 66, center_y - 50, center_x + 66, center_y + 65), 195, 340, fill=lighter, width=6)
    elif shape == "keys":
        for offset in (-54, 45):
            draw.ellipse((center_x + offset - 42, center_y - 75, center_x + offset + 42, center_y + 9), outline=(145, 150, 151), width=13)
            draw.line((center_x + offset, center_y + 7, center_x + offset + 22, center_y + 95), fill=(150, 154, 153), width=13)
            draw.line((center_x + offset + 18, center_y + 63, center_x + offset + 47, center_y + 63), fill=(150, 154, 153), width=9)
        draw.ellipse((center_x - 34, center_y + 74, center_x + 62, center_y + 170), fill=(231, 185, 67), outline=(175, 133, 41), width=5)
        draw.ellipse((center_x - 10, center_y + 95, center_x + 5, center_y + 110), fill=(45, 51, 43))
        draw.ellipse((center_x + 19, center_y + 95, center_x + 34, center_y + 110), fill=(45, 51, 43))
    elif shape == "wallet":
        draw.rounded_rectangle((center_x - 140, center_y - 88, center_x + 140, center_y + 93), radius=24, fill=color, outline=darker, width=8)
        draw.rounded_rectangle((center_x - 130, center_y - 20, center_x + 142, center_y + 78), radius=20, fill=darker)
        draw.rounded_rectangle((center_x + 69, center_y - 5, center_x + 162, center_y + 52), radius=14, fill=color, outline=lighter, width=4)
        for point in range(center_x - 110, center_x + 118, 24):
            draw.ellipse((point, center_y - 74, point + 4, center_y - 70), fill=(218, 189, 157))
    elif shape == "umbrella":
        draw.pieslice((center_x - 158, center_y - 115, center_x + 158, center_y + 90), 180, 360, fill=color, outline=darker, width=7)
        draw.line((center_x, center_y - 105, center_x, center_y + 134), fill=(45, 48, 49), width=9)
        draw.arc((center_x - 4, center_y + 105, center_x + 74, center_y + 181), 0, 180, fill=(45, 48, 49), width=10)
        for x in (center_x - 104, center_x, center_x + 104):
            draw.line((x, center_y - 72, x, center_y + 1), fill=lighter, width=4)
    elif shape == "book":
        draw.rounded_rectangle((center_x - 133, center_y - 130, center_x + 133, center_y + 126), radius=8, fill=color, outline=(185, 188, 179), width=6)
        draw.polygon([(center_x - 109, center_y - 106), (center_x - 5, center_y - 121), (center_x - 5, center_y + 105), (center_x - 109, center_y + 90)], fill=(244, 245, 239))
        draw.line((center_x + 77, center_y - 120, center_x + 121, center_y - 120), fill=(77, 137, 190), width=16)
        draw.line((center_x - 103, center_y + 101, center_x + 122, center_y + 101), fill=(178, 181, 176), width=5)
    elif shape == "charger":
        draw.rounded_rectangle((center_x - 101, center_y - 105, center_x + 101, center_y + 116), radius=34, fill=color, outline=(185, 189, 186), width=7)
        draw.rounded_rectangle((center_x - 48, center_y - 158, center_x - 25, center_y - 82), radius=8, fill=(167, 171, 168))
        draw.rounded_rectangle((center_x + 25, center_y - 158, center_x + 48, center_y - 82), radius=8, fill=(167, 171, 168))
        draw.rounded_rectangle((center_x - 68, center_y - 12, center_x - 25, center_y + 14), radius=5, fill=(80, 86, 82))
        draw.rounded_rectangle((center_x + 25, center_y - 12, center_x + 68, center_y + 14), radius=5, fill=(80, 86, 82))
        draw.line((center_x + 60, center_y + 69, center_x + 75, center_y + 58), fill=(98, 96, 90), width=3)
    elif shape == "scarf":
        draw.rounded_rectangle((center_x - 62, center_y - 146, center_x + 68, center_y + 120), radius=42, fill=color, outline=(178, 170, 149), width=6)
        draw.polygon([(center_x - 60, center_y + 70), (center_x - 111, center_y + 167), (center_x - 7, center_y + 167), (center_x + 20, center_y + 103)], fill=color)
        draw.polygon([(center_x + 17, center_y + 95), (center_x + 110, center_y + 169), (center_x + 45, center_y + 151), (center_x - 38, center_y + 111)], fill=color)
        for x in range(center_x - 95, center_x + 104, 28):
            draw.line((x, center_y + 156, x - 8, center_y + 186), fill=(181, 173, 152), width=3)
    elif shape == "card":
        draw.rounded_rectangle((center_x - 114, center_y - 148, center_x + 114, center_y + 148), radius=24, fill=(246, 247, 242), outline=(173, 184, 190), width=9)
        draw.rounded_rectangle((center_x - 91, center_y - 110, center_x + 91, center_y + 98), radius=13, fill=color, outline=darker, width=5)
        draw.ellipse((center_x - 12, center_y - 88, center_x + 13, center_y - 63), fill=(225, 231, 235))
        draw.arc((center_x - 42, center_y - 58, center_x + 43, center_y + 32), 185, 355, fill=(225, 231, 235), width=7)
        draw.line((center_x + 90, center_y - 115, center_x + 139, center_y - 177), fill=(174, 62, 59), width=8)
    else:
        draw.ellipse((center_x - 115, center_y - 99, center_x + 115, center_y + 106), fill=color, outline=(185, 190, 183), width=7)
        draw.line((center_x, center_y - 78, center_x, center_y + 44), fill=(183, 184, 178), width=7)
        draw.rounded_rectangle((center_x - 16, center_y - 24, center_x + 16, center_y + 8), radius=7, fill=(220, 135, 75))

    image = image.convert("RGB")
    if variation:
        overlay = Image.new("RGB", image.size, (245, 238, 222))
        image = Image.blend(image, overlay, 0.045)
    image.save(path, quality=90)


def ensure_demo_records() -> None:
    if database.list_records():
        return
    demo_dir = database.DATA_DIR / "demo"
    demo_dir.mkdir(exist_ok=True)
    today = date.today()
    locations = ["图书馆一层", "教学楼A座", "体育馆入口", "食堂二层", "实验楼大厅"]
    campuses = ["北校区", "南校区"]
    for index, item in enumerate(ITEMS):
        lost_image = demo_dir / f"{item['key']}_lost.jpg"
        found_image = demo_dir / f"{item['key']}_found.jpg"
        _asset(item, 0, lost_image)
        _asset(item, 1, found_image)
        event_date = today - timedelta(days=(index % 7) + 1)
        location = locations[index % len(locations)]
        campus = campuses[index % len(campuses)]
        shared = {
            "category": item["category"],
            "title": item["title"],
            "color": item["color"],
            "distinctive": item["distinctive"],
            "campus": campus,
            "location": location,
            "record_origin": "demo",
            "status": "open",
        }
        database.create_record({
            **shared,
            "direction": "lost",
            "description": item["description"],
            "happened_at": (event_date - timedelta(days=1)).isoformat(),
            "contact": "示例失主",
            "image_path": str(lost_image.relative_to(database.ROOT)),
        })
        database.create_record({
            **shared,
            "direction": "found",
            "description": item["description"].replace("一副", "一对").replace("约500毫升", "大约半升").replace("一本", "1本"),
            "happened_at": event_date.isoformat(),
            "contact": "示例拾获者",
            "image_path": str(found_image.relative_to(database.ROOT)),
        })

