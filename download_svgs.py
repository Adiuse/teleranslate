import os
import json
import requests

# بارگذاری فایل emoji.json
with open("emoji.json", "r", encoding="utf-8") as f:
    emojis = json.load(f)

# پوشه مقصد
output_dir = "twemoji_svg"
os.makedirs(output_dir, exist_ok=True)

base_url = "https://github.com/twitter/twemoji/raw/master/assets/svg"

# شمارش برای لاگ
success_count = 0
fail_count = 0

for e in emojis:
    unified = e["unified"].lower()  # مثل: 1f602
    svg_url = f"{base_url}/{unified}.svg"
    output_path = os.path.join(output_dir, f"{unified}.svg")

    if os.path.exists(output_path):
        continue  # قبلاً دانلود شده

    try:
        response = requests.get(svg_url)
        if response.status_code == 200:
            with open(output_path, "wb") as out_file:
                out_file.write(response.content)
            success_count += 1
        else:
            print(f"❌ Not found: {svg_url}")
            fail_count += 1
    except Exception as err:
        print(f"⚠️ Error downloading {svg_url}: {err}")
        fail_count += 1

print(f"\n✅ Done. Downloaded: {success_count}, Failed: {fail_count}")
