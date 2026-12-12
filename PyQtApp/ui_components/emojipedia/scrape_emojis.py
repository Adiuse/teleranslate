import os
import requests
import logging
import time
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from urllib.parse import urljoin

# تنظیمات اولیه لاگینگ
# لاگ‌ها در کنسول نمایش داده می‌شوند با فرمت زمان - سطح لاگ - پیام
# می توانید level=logging.DEBUG قرار دهید تا لاگ های ریزتر هم ببینید
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- متغیرهای ثابت سراسری (Global Constants) ---
# این بخش شامل تعاریفی است که خطای NameError قبلی را رفع می کند
# --- آدرس سایت هدف ---
BASE_URL = "https://emojikitchen.com/platform/telegram/telemoji-october-2022"

# --- سلکتور برای تگ img عکس اموجی در صفحه لیست ---
# این سلکتور بر اساس اطلاعاتی که شما از صفحه emojikitchen.com ارائه دادید، ساخته شده است.
# اگر تعداد اموجی های دانلود شده کم بود، اولین جایی که باید چک کنید همین سلکتور است.
# با استفاده از Developer Tools مرورگر، صحت آن را در صفحه سایت بررسی کنید.
EMOJI_IMAGE_LIST_SELECTOR = r"#main > div > div.d-grid.emoji.keep.grid-cols-10.gap-2 img"

# نام پوشه‌ای که عکس‌ها در آن ذخیره می‌شوند
DOWNLOAD_DIR = "emojikitchen_telemoji_oct2022"

# --- تنظیمات اسکرول ---
# این مقادیر را ممکن است بر اساس سرعت بارگذاری سایت نیاز باشد تنظیم کنید
SCROLL_PAUSE_TIME = 1.5 # زمان انتظار بر حسب ثانیه بین هر اسکرول (برای فرصت دادن به بارگذاری محتوای جدید)
SCROLL_MAX_ATTEMPTS = 500 # حداکثر تعداد دفعات اسکرول قبل از توقف اجباری (فقط یک حد بالا برای جلوگیری از حلقه بی نهایت)

# --- تنظیمات دانلود ---
IMAGE_DOWNLOAD_TIMEOUT = 30 # حداکثر زمان انتظار برای دانلود هر عکس (ثانیه)
# --- پایان تعریف متغیرهای ثابت ---


def scrape_emojis_from_list_page():
    logging.info(f"--- شروع فرآیند اسکرپینگ اموجی‌ها از Emojikitchen: {BASE_URL} ---")

    # ایجاد پوشه دانلود در صورت عدم وجود
    if not os.path.exists(DOWNLOAD_DIR):
        try:
            os.makedirs(DOWNLOAD_DIR)
            logging.info(f"پوشه دانلود '{DOWNLOAD_DIR}' ایجاد شد.")
        except OSError as e:
            logging.critical(f"خطا در ایجاد پوشه دانلود '{DOWNLOAD_DIR}': {e}")
            print_final_report(0, 0)
            return # اگر پوشه ایجاد نشد، ادامه نده

    downloaded_count = 0 # شمارنده عکس های با موفقیت دانلود شده
    unique_image_urls = set() # مجموعه ای برای ذخیره آدرس های src عکس های منحصر به فرد (برای جلوگیری از تکراری)
    total_image_elements_found = 0 # تعداد کل المان های img پیدا شده در صفحه پس از اتمام اسکرول


    # استفاده از try...except اصلی برای مدیریت خطاهای کلی در طول اجرای Playwright
    try:
        with sync_playwright() as p:
            logging.info("در حال اجرای مرورگر Playwright (Chromium)...")
            # headless=True یعنی مرورگر دیده نمی شود، برای دیدن فرآیند از headless=False استفاده کنید
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            logging.info("مرورگر اجرا شد و صفحه جدید باز شد.")

            # بارگذاری صفحه اصلی
            logging.info(f"در حال بارگذاری صفحه: {BASE_URL} ...")
            try:
                # استفاده از networkidle معمولا برای سایت های داینامیک بهتر است چون منتظر آرام شدن فعالیت شبکه می ماند
                page.goto(BASE_URL, wait_until="networkidle", timeout=90000)
                logging.info("صفحه با موفقیت بارگذاری اولیه شد.")
            except PlaywrightTimeoutError:
                logging.critical(f"خطا: زمان انتظار برای بارگذاری اولیه صفحه {BASE_URL} به پایان رسید.")
                raise # انتشار خطا به except اصلی
            except Exception as e:
                logging.critical(f"خطا در بارگذاری صفحه اصلی {BASE_URL}: {e}")
                raise # انتشار خطا به except اصلی

            # --- پیاده سازی اسکرول ساده بر اساس ارتفاع صفحه ---
            # این روش از مشکل wait_for_function دوری می کند
            logging.info("در حال شبیه سازی اسکرول برای بارگذاری تمام اموجی ها (بر اساس ارتفاع صفحه)...")
            last_height = page.evaluate("document.body.scrollHeight") # ارتفاع اولیه صفحه
            scroll_attempts = 0 # شمارنده تلاش های اسکرول

            while scroll_attempts < SCROLL_MAX_ATTEMPTS:
                scroll_attempts += 1
                # اجرای اسکریپت جاوا اسکریپت برای اسکرول به پایین صفحه (تا انتهای قابل دسترس فعلی)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                logging.debug(f"اسکرول به پایین انجام شد (تلاش {scroll_attempts}/{SCROLL_MAX_ATTEMPTS}).")

                # منتظر ماندن برای بارگذاری محتوای جدید بعد از اسکرول
                # از انتظار زمان ثابت کوتاه استفاده می کنیم تا محتوا فرصت لود شدن و اضافه شدن پیدا کند
                logging.debug(f"انتظار {SCROLL_PAUSE_TIME} ثانیه برای بارگذاری محتوا بعد از اسکرول...")
                time.sleep(SCROLL_PAUSE_TIME)

                # ارتفاع جدید صفحه را بگیرید
                new_height = page.evaluate("document.body.scrollHeight")
                logging.debug(f"ارتفاع جدید صفحه پس از اسکرول و انتظار: {new_height}. ارتفاع قبلی: {last_height}.")


                # اگر ارتفاع صفحه افزایش نیافته است، فرض می کنیم به انتهای صفحه رسیده‌ایم
                if new_height == last_height:
                    logging.info("ارتفاع صفحه پس از اسکرول و انتظار ثابت ماند. احتمالا به انتهای صفحه رسیدیم.")
                    break # خروج از حلقه اسکرول

                # اگر ارتفاع افزایش یافته، last_height را برای دور بعدی به روز می کنیم
                last_height = new_height

                # اگر به حداکثر تلاش اسکرول رسیدیم و حلقه هنوز ادامه دارد، یک اخطار نمایش می دهیم
                if scroll_attempts == SCROLL_MAX_ATTEMPTS:
                     logging.warning(f"به حداکثر تلاش اسکرول ({SCROLL_MAX_ATTEMPTS}) رسید، اما ارتفاع صفحه هنوز در حال تغییر بود. ممکن است تمام محتوا لود نشده باشد.")


            logging.info(f"حلقه اسکرول پس از {scroll_attempts} تلاش متوقف شد.")
            # --- پایان پیاده سازی اسکرول ---

            # --- استخراج نهایی آدرس عکس ها پس از بارگذاری کامل ---
            # حالا که صفحه اسکرول شده و بارگذاری کامل شده (یا متوقف شده)، تمام تگ های img را پیدا می کنیم
            logging.info(f"در حال پیدا کردن تمام تگ‌های img مطابق با سلکتور: {EMOJI_IMAGE_LIST_SELECTOR} ...")
            try:
                 # یک انتظار کوتاه برای اطمینان از رندر نهایی بعد از توقف اسکرول
                 # و اطمینان از اینکه حداقل یک المنت img قابل مشاهده با سلکتور هست
                 page.wait_for_selector(EMOJI_IMAGE_LIST_SELECTOR, state="visible", timeout=10000) # انتظار برای نمایش اولیه
                 image_elements = page.locator(EMOJI_IMAGE_LIST_SELECTOR).all()
                 total_image_elements_found = len(image_elements)
                 logging.info(f"تعداد نهایی {total_image_elements_found} المان img در صفحه پس از اسکرول پیدا شد.")
            except PlaywrightTimeoutError:
                 # اگر هیچ المانی پیدا نشد، این Timeout رخ می دهد
                 logging.critical(f"خطا: هیچ المان تصویری با سلکتور {EMOJI_IMAGE_LIST_SELECTOR} در صفحه پیدا نشد یا قابل مشاهده نبود پس از اسکرول نهایی.")
                 image_elements = [] # لیست خالی برای جلوگیری از حلقه دانلود
                 total_image_elements_found = 0
            except Exception as e:
                 # گرفتن سایر خطاهای غیرمنتظره هنگام پیدا کردن نهایی المنت ها
                 logging.critical(f"خطا هنگام پیدا کردن نهایی المان های تصویر: {e}")
                 image_elements = [] # لیست خالی
                 total_image_elements_found = 0


            # استخراج آدرس src و دانلود عکس ها
            if image_elements: # فقط اگر المانی برای پردازش پیدا شد
                logging.info("در حال استخراج آدرس عکس‌ها و دانلود...")
                # حلقه بر روی تمام المان های img پیدا شده پیمایش می کند
                for i, img_element in enumerate(image_elements):
                     try:
                        # گرفتن ویژگی src از المان img
                        img_src = img_element.get_attribute('src')
                        # اطمینان از اینکه آدرس src معتبر (با http شروع می شود) و تکراری نیست
                        # آدرس های data URL (که با data: شروع می شوند) معمولا عکس واقعی نیستند و صرف نظر می شوند
                        if img_src and img_src.startswith('http') and img_src not in unique_image_urls:
                            unique_image_urls.add(img_src)
                            # logging.debug(f"پیدا شد: {img_src}") # اگر لاگ دیباگ فعال نباشد، نمایش داده نمی شود

                            # دانلود عکس
                            try:
                                # استخراج نام فایل از انتهای آدرس src و حذف پارامترهای URL (مثل ?v=1)
                                # مثال: https://emojikitchen.com/.../emoji_name.webp?v=1 -> emoji_name.webp
                                filename = img_src.split('/')[-1].split('?')[0]
                                # ساخت مسیر کامل فایل برای ذخیره
                                filepath = os.path.join(DOWNLOAD_DIR, filename)

                                # اگر فایل از قبل با همین نام وجود دارد، دانلود مجدد نکنید
                                if os.path.exists(filepath):
                                    logging.debug(f"فایل از قبل وجود دارد، دانلود تکرار نمی‌شود: {filename}")
                                    # اگر می خواهید عکس های موجود قبلی هم در شمارنده دانلود موفق حساب شوند:
                                    # downloaded_count += 1
                                    continue # رفتن به عکس بعدی در حلقه

                                logging.info(f"[{len(unique_image_urls)}/{total_image_elements_found}] در حال دانلود: {filename} ...")

                                # دانلود محتوای عکس با requests
                                img_data = requests.get(img_src, stream=True, timeout=IMAGE_DOWNLOAD_TIMEOUT)
                                img_data.raise_for_status() # بررسی خطاهای HTTP (مثل 404)
                                with open(filepath, 'wb') as f:
                                    for chunk in img_data.iter_content(chunk_size=8192):
                                        f.write(chunk)
                                logging.info(f"دانلود موفق: {filename}")
                                downloaded_count += 1 # افزایش شمارنده موفقیت

                            except requests.exceptions.RequestException as e:
                                # خطا در فرآیند دانلود یا مشکل در آدرس عکس
                                logging.error(f"خطا در دانلود عکس از {img_src}: {e}")
                            except Exception as e:
                                 # سایر خطاهای غیرمنتظره در ذخیره فایل
                                 logging.error(f"خطا در ذخیره فایل {filepath}: {e}")

                        # اگر آدرس src معتبر و http بود اما تکراری بود، صرف نظر می شود
                        elif img_src and img_src.startswith('http') and img_src in unique_image_urls:
                             logging.debug(f"آدرس عکس تکراری، نادیده گرفته شد: {img_src}")
                        # else: لاگ کردن آدرس های غیر http یا فاقد src اگر خواستید اطلاعات بیشتری داشته باشید
                        #      if img_src:
                        #           logging.debug(f"آدرس src معتبر نیست یا Data URL است: {img_src[:50]}...")
                        #      else:
                        #           logging.warning("المان img فاقد آدرس src بود.")


                     except Exception as e:
                         # خطاهای غیرمنتظره در پردازش هر المان img در حلقه دانلود
                         logging.error(f"خطا هنگام پردازش المان تصویر در حلقه دانلود: {e}")


            logging.info("استخراج و دانلود عکس ها به پایان رسید.")


    except Exception as e:
        # این except هر خطای بحرانی را که در بلوک try اصلی Playwright رخ دهد می گیرد
        logging.critical(f"خطای کلی در حین اجرای اسکرپینگ: {e}")

    # نمایش گزارش نهایی در کنسول
    # تعداد آدرس های منحصر به فرد پیدا شده در unique_image_urls.
    print_final_report(len(unique_image_urls), downloaded_count)
    logging.info("--- فرآیند اسکرپینگ به پایان رسید ---")


# تعریف تابع گزارش نهایی
def print_final_report(total_urls_processed, successful_downloads_count):
    """تابعی برای نمایش گزارش نهایی در کنسول."""
    # استفاده از print عادی برای اطمینان از نمایش گزارش در پایان، مستقل از تنظیمات لاگینگ
    print("\n" + "="*40)
    print("          گزارش نهایی اسکرپینگ")
    print("="*40)
    # متن ها را کمی تغییر می دهیم تا با منطق دانلود از صفحه لیست همخوانی داشته باشد
    print(f"تعداد آدرس‌های عکس منحصر به فرد پیدا شده برای دانلود: {total_urls_processed}")
    print(f"تعداد عکس اموجی که با موفقیت دانلود و ذخیره شد: {successful_downloads_count}")
    # مواردی که دانلود نشدند یا خطا داشتند = کل مواردی که پیدا شدند منهای مواردی که با موفقیت دانلود شدند
    # اگر تعداد پیدا شده (total_urls_processed) صفر باشد، این محاسبه هم صفر خواهد بود.
    # اگر تعداد دانلود موفق (successful_downloads_count) بیشتر از تعداد پیدا شده باشد (که نباید رخ دهد)، نتیجه منفی می شود.
    # یک چک ساده برای جلوگیری از نتیجه منفی
    failed_or_skipped = total_urls_processed - successful_downloads_count
    if failed_or_skipped < 0:
        failed_or_skipped = 0
    print(f"تعداد مواردی که دانلود عکس با خطا مواجه شد یا از قبل وجود داشت/نادیده گرفته شد: {failed_or_skipped}")
    print("="*40 + "\n")


# اجرای تابع اصلی وقتی اسکریپت مستقیماً اجرا می شود
if __name__ == "__main__":
    scrape_emojis_from_list_page()