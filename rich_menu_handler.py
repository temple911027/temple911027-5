import os

import requests
from PIL import Image, ImageDraw, ImageFont


# LINE Rich Menu 的標準大尺寸：兩欄、三列。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_FILENAME = os.path.join(BASE_DIR, "rich_menu_generated.png")
IMAGE_WIDTH = 2500
IMAGE_HEIGHT = 1686
ICON_SIZE = 190
FONT_SIZE = 112

# 慧霖宮素雅風：米白底、暖金分隔線、深褐文字與圖示。
BG_GRADIENT_TOP = (255, 253, 245)
BG_GRADIENT_BOTTOM = (245, 222, 179)
TEXT_COLOR = (101, 67, 33)
LINE_COLOR = (210, 180, 140)
ICON_COLOR = (101, 67, 33)
BADGE_COLOR = (255, 250, 236)

# 按鈕文字必須與 main.py 中 menu_config 的標籤相同。
# 字碼來自專案內的 Font Awesome Solid 字型。
ICON_MAPPING = {
    "了愿打卡": "\uf058",       # circle-check
    "常見問題解答": "\uf059",       # circle-question
    "壇務佈告欄": "\uf0a1",     # bullhorn
    "故障申報": "\uf0ad",       # wrench
    "班程資訊報名": "\uf073",       # calendar-days
    "個人設定": "\uf4fe",       # user-gear
}

ICON_FONT_PATHS = [
    os.path.join(BASE_DIR, "static", "Font Awesome 7 Free-Solid-900.otf"),
    os.path.join(BASE_DIR, "static", "fonts", "Font Awesome 7 Free-Solid-900.otf"),
    os.path.join(BASE_DIR, "static", "fonts", "Font Awesome 6 Free-Solid-900.otf"),
]

TEXT_FONT_PATHS = [
    os.path.join(BASE_DIR, "static", "font.ttf"),
    os.path.join(BASE_DIR, "static", "fonts", "NotoSansTC-Bold.otf"),
    os.path.join(BASE_DIR, "static", "fonts", "msjhbd.ttc"),
]


def load_font(font_paths, size, font_description):
    for font_path in font_paths:
        if os.path.isfile(font_path):
            try:
                return ImageFont.truetype(font_path, size)
            except OSError as error:
                print(f"⚠️ 字型載入失敗 {font_path}: {error}")

    searched = ", ".join(font_paths)
    raise FileNotFoundError(f"找不到{font_description}字型。已搜尋：{searched}")


def create_gradient_image(width, height, top_color, bottom_color):
    image = Image.new("RGB", (width, height), top_color)
    draw = ImageDraw.Draw(image)

    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(
            round(top_color[channel] * (1 - ratio) + bottom_color[channel] * ratio)
            for channel in range(3)
        )
        draw.line((0, y, width, y), fill=color)

    return image


def generate_rich_menu_image(menu_config):
    buttons = menu_config.get("buttons", [])
    if len(buttons) < 6:
        raise ValueError(f"Rich Menu 需要 6 個按鈕，目前收到 {len(buttons)} 個")

    image = create_gradient_image(
        IMAGE_WIDTH,
        IMAGE_HEIGHT,
        BG_GRADIENT_TOP,
        BG_GRADIENT_BOTTOM,
    )
    draw = ImageDraw.Draw(image)
    icon_font = load_font(ICON_FONT_PATHS, ICON_SIZE, "Font Awesome")
    text_font = load_font(TEXT_FONT_PATHS, FONT_SIZE, "繁體中文字")

    cell_width = IMAGE_WIDTH / 2
    cell_height = IMAGE_HEIGHT / 3

    # 六格分隔線。
    draw.line((IMAGE_WIDTH / 2, 0, IMAGE_WIDTH / 2, IMAGE_HEIGHT), fill=LINE_COLOR, width=6)
    draw.line((0, cell_height, IMAGE_WIDTH, cell_height), fill=LINE_COLOR, width=6)
    draw.line((0, cell_height * 2, IMAGE_WIDTH, cell_height * 2), fill=LINE_COLOR, width=6)

    for index, button in enumerate(buttons[:6]):
        label = str(button.get("label", "")).strip()
        column = index % 2
        row = index // 2
        center_x = cell_width * (column + 0.5)
        center_y = cell_height * (row + 0.5)

        icon_y = center_y - 78
        badge_radius = 150
        draw.ellipse(
            (
                center_x - badge_radius,
                icon_y - badge_radius,
                center_x + badge_radius,
                icon_y + badge_radius,
            ),
            fill=BADGE_COLOR,
            outline=LINE_COLOR,
            width=5,
        )

        icon_character = ICON_MAPPING.get(label)
        if icon_character:
            draw.text(
                (center_x, icon_y),
                icon_character,
                font=icon_font,
                fill=ICON_COLOR,
                anchor="mm",
            )
        else:
            print(f"⚠️ {label} 沒有設定圖示，將只繪製按鈕文字")

        draw.text(
            (center_x, center_y + 170),
            label,
            font=text_font,
            fill=TEXT_COLOR,
            anchor="mm",
            stroke_width=1,
            stroke_fill=TEXT_COLOR,
        )

    draw.rectangle(
        (0, 0, IMAGE_WIDTH - 1, IMAGE_HEIGHT - 1),
        outline=LINE_COLOR,
        width=14,
    )

    image.save(IMAGE_FILENAME, format="PNG", optimize=True)
    print(f"✅ Rich Menu 圖片已產生：{IMAGE_FILENAME}")
    return IMAGE_FILENAME


def create_and_set_rich_menu(token, menu_config):
    if not token:
        raise ValueError("缺少 LINE_CHANNEL_ACCESS_TOKEN")

    image_path = generate_rich_menu_image(menu_config)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    # 先讀取同名舊選單；新選單建立並套用成功後才刪除舊選單。
    list_response = requests.get(
        "https://api.line.me/v2/bot/richmenu/list",
        headers=headers,
        timeout=30,
    )
    list_response.raise_for_status()
    old_menus = list_response.json().get("richmenus", [])
    old_menu_ids = [
        item["richMenuId"]
        for item in old_menus
        if item.get("name") == menu_config["name"] and item.get("richMenuId")
    ]

    cell_width = IMAGE_WIDTH // 2
    cell_height = IMAGE_HEIGHT // 3
    areas = []
    for index, button in enumerate(menu_config["buttons"][:6]):
        column = index % 2
        row = index // 2
        areas.append(
            {
                "bounds": {
                    "x": column * cell_width,
                    "y": row * cell_height,
                    "width": cell_width,
                    "height": cell_height,
                },
                "action": button["action"],
            }
        )

    body = {
        "size": {"width": IMAGE_WIDTH, "height": IMAGE_HEIGHT},
        "selected": True,
        "name": menu_config["name"],
        "chatBarText": menu_config["chatBarText"],
        "areas": areas,
    }

    create_response = requests.post(
        "https://api.line.me/v2/bot/richmenu",
        headers=headers,
        json=body,
        timeout=30,
    )
    create_response.raise_for_status()
    rich_menu_id = create_response.json()["richMenuId"]

    with open(image_path, "rb") as image_file:
        upload_response = requests.post(
            f"https://api-data.line.me/v2/bot/richmenu/{rich_menu_id}/content",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "image/png",
            },
            data=image_file,
            timeout=60,
        )
    upload_response.raise_for_status()

    link_response = requests.post(
        f"https://api.line.me/v2/bot/user/all/richmenu/{rich_menu_id}",
        headers=headers,
        timeout=30,
    )
    link_response.raise_for_status()

    for old_menu_id in old_menu_ids:
        if old_menu_id == rich_menu_id:
            continue
        delete_response = requests.delete(
            f"https://api.line.me/v2/bot/richmenu/{old_menu_id}",
            headers=headers,
            timeout=30,
        )
        delete_response.raise_for_status()

    print(f"🎉 六格圖文選單已套用：{rich_menu_id}")
    return rich_menu_id
