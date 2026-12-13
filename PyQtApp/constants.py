# PyQtApp/constants.py

import sys
import os # برای تشخیص سیستم‌عامل جهت مسیرهای پیش‌فرض Chrome

# --- ثابت‌های پیش‌فرض و تنظیمات برنامه ---
APP_NAME = "TelegramLocalTranslator_PyQt"
APP_COMPANY = "MirzaMemarSolutions_PyQt" # برای QSettings
APP_VERSION = "0.7.2" # افزایش نسخه به دلیل تغییرات معماری

DEFAULT_DATA_DIR_NAME = "TelegramTranslator_SharedData_PyQt"
LOG_FILE_NAME = "pyqt_app_log_v2.txt" # نام فایل لاگ بدون تغییر
DB_FILENAME = "translations_v2.sqlite" # نام دیتابیس بدون تغییر

# --- ثابت‌های مربوط به سرویس ترجمه Node.js و WebSocket ---
DEFAULT_TRANSLATION_SERVICE_WEBSOCKET_URI = "ws://localhost:8080"
DEFAULT_NODE_EXECUTABLE_PATH = "node" # پیش‌فرض برای اجرای Node.js (باید در PATH باشد)
DEFAULT_TRANSLATION_SERVICE_NODE_SCRIPT_NAME = "gemini_translator.js" # نام اسکریپت سرویس Node.js شما

# --- ثابت‌های مربوط به مرورگر Chrome برای Puppeteer ---
# تعیین مسیر پیش‌فرض Chrome بر اساس سیستم‌عامل
if sys.platform == "win32":
    DEFAULT_CHROME_EXECUTABLE_PATH = os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "Google\\Chrome\\Application\\chrome.exe")
    ALT_CHROME_EXECUTABLE_PATH_WIN = os.path.join(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"), "Google\\Chrome\\Application\\chrome.exe")
    # در ConfigManager چک می‌شود که کدام یک وجود دارد
elif sys.platform == "darwin": # macOS
    DEFAULT_CHROME_EXECUTABLE_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
else: # Linux و سایر سیستم‌عامل‌ها
    DEFAULT_CHROME_EXECUTABLE_PATH = "/usr/bin/google-chrome-stable" # یا google-chrome, chromium-browser

DEFAULT_CHROME_USER_DATA_DIR_NAME = "puppeteer-gemini-profile" # نام پوشه برای پروفایل Chrome
                                                            # مسیر کامل آن توسط ConfigManager ساخته می‌شود

DEFAULT_MAX_CONCURRENT_WS_REQUESTS_TO_NODE = 1 # حداکثر درخواست‌های همزمان از پایتون به سرویس Node.js

# --- Local CPU translation model (Tencent Hy-MT3) ---
LOCAL_MODEL_REPO_ID = "tencent/Hy-MT3-1.8B-GGUF"
LOCAL_MODEL_FILENAME = "Hy-MT3-1.8B-Q4_K_M.gguf"
LOCAL_MODEL_REVISION = "0296962"
LOCAL_MODEL_DOWNLOAD_URL = (
    f"https://huggingface.co/{LOCAL_MODEL_REPO_ID}/resolve/{LOCAL_MODEL_REVISION}/"
    f"{LOCAL_MODEL_FILENAME}?download=true"
)
LOCAL_MODEL_CONTEXT_SIZE = 8192
LOCAL_MODEL_MAX_OUTPUT_TOKENS = 4096
LOCAL_MODEL_DEFAULT_THREADS = 0  # صفر یعنی انتخاب تطبیقی بر اساس CPU
LOCAL_MODEL_EXPECTED_SIZE = 1348432160
LOCAL_MODEL_SHA256 = "bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942"

# Pinned llama-cpp-python / llama.cpp commits required by Hy-MT3 hunyuan-dense.
LOCAL_LLAMA_CPP_PYTHON_COMMIT = "c4efd1b38fdf97a6c6c132ae5fa8c80f6bfbd400"
LOCAL_LLAMA_CPP_COMMIT = "56354d960f6da37d0de1d52f3cc5254b24298423"
LOCAL_LLAMA_CPP_MINIMUM_COMMIT = "5a09582d80600fb5b0a8966e870061bddc8a3732"
LOCAL_LLAMA_CPP_MARKER_FILENAME = ".teleranslate_llama_cpp_backend_commit"

# Telegram automatic proxy discovery defaults (editable in Settings).
DEFAULT_TELEGRAM_PROXY_SOURCES = [
    {
        "name": "monosans/proxy-list",
        "protocol": "socks5",
        "url": "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
        "enabled": True,
    },
    {
        "name": "ProxyScraper/ProxyScraper",
        "protocol": "socks5",
        "url": "https://raw.githubusercontent.com/ProxyScraper/ProxyScraper/main/socks5.txt",
        "enabled": True,
    },
]
TELEGRAM_PROXY_WORKERS = 16
TELEGRAM_PROXY_HEALTH_INTERVAL_MS = 60_000
TELEGRAM_PROXY_FAILURE_THRESHOLD = 3

# --- ثابت‌های پیش‌فرض برای URLهای هر مسیر ترجمه (بدون تغییر) ---
# این URLها توسط TranslationHandler به سرویس Node.js ارسال می‌شوند.
DEFAULT_TRANS_URL_INCOMING_HIGH = "https://gemini.google.com/app/incoming_high_priority" # مثال: URL خاص
DEFAULT_TRANS_URL_INCOMING_LOW  = "https://gemini.google.com/app/incoming_low_priority"  # مثال: URL خاص
DEFAULT_TRANS_URL_OUTGOING_HIGH = "https://gemini.google.com/app/outgoing_high_priority" # مثال: URL خاص
DEFAULT_TRANS_URL_OUTGOING_LOW  = "https://gemini.google.com/app/outgoing_low_priority"  # مثال: URL خاص

# --- ثابت‌های مربوط به پردازش متن ترجمه (بدون تغییر) ---
TRANSLATOR_INCOMING_PREFIX = "Çevir: "
TRANSLATOR_OUTGOING_PREFIX = "ترجمه کن: "
OUTGOING_MESSAGE_HIGH_PRIORITY_MAX_LINES = 3


# --- ثابت‌های قدیمی که دیگر به عنوان "مسیر اسکریپت مجزا" استفاده نمی‌شوند ---
# DEFAULT_TRANS_SCRIPT_INCOMING_HIGH = "translator_incoming_high.js" # حذف شد یا تغییر کاربرد داد
# اینها حالا بیشتر نقش "path_key" دارند که به سرویس Node.js ارسال می‌شوند
# و خود سرویس Node.js بر اساس path_key و URL دریافتی عمل می‌کند.
# اگر می‌خواهید همچنان در ConfigManager به عنوان کلید برای URLها استفاده شوند، نامشان می‌تواند بماند
# اما دیگر به فایل اسکریپت اشاره ندارند.
# برای وضوح، فعلاً آنها را کامنت می‌کنیم. ConfigManager مستقیماً از کلیدهای رشته‌ای استفاده خواهد کرد.


# --- سایر ثابت‌های برنامه (بدون تغییر یا با تغییرات جزئی) ---
MAX_MESSAGES_TO_LOAD_PER_CHAT = 100
MAX_DIALOGS_TO_LOAD = 100
# MAX_CONCURRENT_TRANSLATIONS دیگر مستقیماً به تعداد نخ‌های پایتون اشاره ندارد،
# بلکه به DEFAULT_MAX_CONCURRENT_WS_REQUESTS_TO_NODE مربوط می‌شود.
# می‌توان MAX_CONCURRENT_TRANSLATIONS را حذف کرد یا به عنوان معادل آن در نظر گرفت.
MAX_CONCURRENT_TRANSLATIONS = DEFAULT_MAX_CONCURRENT_WS_REQUESTS_TO_NODE # برای سازگاری

NUM_RECENT_MESSAGES_FOR_BULK_TRANSLATE = 50
MESSAGES_TO_LOAD_ON_SCROLL = 50
TEMP_PUPPETEER_INPUT_PREFIX = "puppeteer_in_" # این دیگر استفاده نخواهد شد چون ارتباط با فایل JSON نیست

CHAT_TYPE_USER = "user"
CHAT_TYPE_GROUP = "group"
CHAT_TYPE_CHANNEL = "channel"
CHAT_TYPE_BOT = "bot"
CHAT_TYPE_UNKNOWN = "unknown"
CHAT_TYPE_PRIVATE = "private"
CHAT_TYPE_SUPERGROUP = "supergroup"

MEDIA_TYPE_PHOTO = "photo"
MEDIA_TYPE_VIDEO = "video"
MEDIA_TYPE_AUDIO = "audio"
MEDIA_TYPE_STICKER = "sticker"
MEDIA_TYPE_FILE = "file"
MEDIA_TYPE_ANIMATION = "animation"
MEDIA_TYPE_DOCUMENT = "document"
MEDIA_TYPE_WEBPAGE = "webpage"
MEDIA_TYPE_UNKNOWN = "unknown_media"

CHAT_LIST_TABLE_NAME = "chat_list"

# سطوح لاگ (بدون تغییر)
LOG_LEVEL_INFO = "INFO"
LOG_LEVEL_ERROR = "ERROR"
LOG_LEVEL_WARN = "WARN"
LOG_LEVEL_DEBUG = "DEBUG"
LOG_LEVEL_CRITICAL = "CRITICAL"
LOG_LEVEL_CONFIG = "CONFIG"
LOG_LEVEL_CONFIG_DETAIL = "CONFIG_DETAIL"
LOG_LEVEL_DB_INIT = "DB_INIT"
LOG_LEVEL_DB_ERROR = "DB_ERROR"
LOG_LEVEL_DB_UPSERT = "DB_UPSERT"
LOG_LEVEL_DB_QUERY = "DB_QUERY"
LOG_LEVEL_DB_ACTION = "DB_ACTION"
LOG_LEVEL_TELEGRAM_EVENT = "TG_EVENT"
LOG_LEVEL_TELEGRAM_ACTION = "TG_ACTION"
LOG_LEVEL_TRANSLATION_HANDLER = "TRANS_HDL" # معنی‌دار باقی می‌ماند
LOG_LEVEL_QUEUE = "QUEUE" # معنی‌دار باقی می‌ماند (برای صف داخلی پایتون قبل از ارسال به WS)
LOG_LEVEL_QUEUE_DEBUG = "QUEUE_DEBUG"
LOG_LEVEL_PUPPETEER = "PUPPETEER" # لاگ‌های دریافتی از سرویس Node.js
LOG_LEVEL_TRANSLATION_WORKER = "TRANS_WRK" # این دیگر استفاده نمی‌شود
LOG_LEVEL_WEBSOCKET = "WEBSOCKET" # سطح لاگ جدید برای ارتباطات WebSocket
LOG_LEVEL_SUCCESS = "SUCCESS"
LOG_LEVEL_PYQT_LOGIC = "PYQT_LOGIC"
LOG_LEVEL_ACTION = "ACTION"
LOG_LEVEL_THREAD_DEBUG = "THREAD_DEBUG" # ممکن است برای نخ‌های مدیریت WS استفاده شود
LOG_LEVEL_THREAD_LIFECYCLE = "THREAD_LIFECYCLE"
LOG_LEVEL_APP_LIFECYCLE = "APP_LIFECYCLE"
LOG_LEVEL_CRITICAL_ERROR_MAIN = "CRITICAL_ERROR_MAIN"
LOG_LEVEL_UI = "UI_EVENT"
LOG_LEVEL_DEBUG_UI = "DEBUG_UI"

SETTING_TRANSLATE_OUTGOING_ENABLED = "translate_outgoing_enabled" # بدون تغییر