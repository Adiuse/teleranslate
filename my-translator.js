const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer-core'); // یا puppeteer اگر نسخه کامل را نصب کرده‌اید

// ────────────────────────────────
// دریافت آرگومان‌ها از خط فرمان
// ────────────────────────────────
// process.argv[0] is 'node'
// process.argv[1] is 'my_translator_modified.js'
const INPUT_JSON_PATH_ARG = process.argv[2];    // آرگومان اول: مسیر فایل JSON ورودی
const OUTPUT_JSON_PATH_ARG = process.argv[3];   // آرگومان دوم: مسیر فایل JSON خروجی
const GEMINI_URL_ARG = process.argv[4];         // آرگومان سوم: آدرس کامل صفحه Gemini

if (!INPUT_JSON_PATH_ARG || !OUTPUT_JSON_PATH_ARG || !GEMINI_URL_ARG) {
  console.error("خطا: پارامترهای ورودی (مسیر فایل ورودی، مسیر فایل خروجی، آدرس Gemini) به درستی ارسال نشده‌اند.");
  console.error("نحوه استفاده: node my_translator_modified.js <inputFile> <outputFile> <geminiUrl>");
  process.exit(1); // خروج با خطا
}

// مسیرهای ثابت برای موارد دیگر (مانند پروفایل کروم) می‌توانند باقی بمانند یا آنها هم پارامتری شوند
const BASE_DIR = __dirname; // همچنان برای USER_DATA_DIR مفید است اگر نسبی باشد
const CHROME_EXECUTABLE = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'; // یا از متغیر محیطی یا پارامتر دیگر بخوانید
const USER_DATA_DIR = path.join(BASE_DIR, 'puppeteer-login-profile'); // مسیر پروفایل برای لاگین ماندن

// ────────────────────────────────
// خواندن پیام از فایل ورودی (بر اساس آرگومان دریافتی)
// ────────────────────────────────
function readInputMessage() {
  const inputPath = INPUT_JSON_PATH_ARG; // استفاده از آرگومان دریافتی

  if (!fs.existsSync(inputPath)) {
    throw new Error(`❌ فایل پیام ورودی یافت نشد: ${inputPath}`);
  }

  const raw = fs.readFileSync(inputPath, 'utf-8');
  let data;
  try {
    data = JSON.parse(raw);
  } catch (e) {
    throw new Error(`❌ فایل JSON نامعتبر: ${inputPath} - ${e.message}`);
  }

  if (!data.message || typeof data.message !== 'string') {
    // فیلدهای دیگر مانند messageId, from, direction و ... توسط PyQt تضمین می‌شوند
    throw new Error("❌ فیلد 'message' در فایل ورودی معتبر نیست یا وجود ندارد.");
  }
  console.log(`خوانش موفق پیام از: ${inputPath}`);
  return data; // کل آبجکت خوانده شده را برمی‌گردانیم (شامل messageId, from, direction و ...)
}

// ────────────────────────────────
// نوشتن خروجی در فایل ترجمه (بر اساس آرگومان دریافتی)
// ────────────────────────────────
function writeOutput(originalMessageData, translatedText) {
  // ساختار خروجی telegram_out.json را مطابق با نیاز PyQt و افزونه ایجاد می‌کنیم
  const result = {
    messageId: originalMessageData.messageId, // شناسه پیام اصلی را حفظ می‌کنیم
    original: originalMessageData.message,    // متن پیام اصلی
    translated: translatedText,               // متن ترجمه شده
    from: originalMessageData.from,           // فرستنده اصلی
    direction: originalMessageData.direction === "outgoing_from_pyqt" ? "outgoing_to_telegram" : originalMessageData.direction, // جهت برای اقدام بعدی
    timestamp: originalMessageData.timestamp, // زمان اصلی پیام
    sourceLang: originalMessageData.sourceLang,
    targetLang: originalMessageData.targetLang,
    translationTimestamp: new Date().toISOString() // زمان انجام ترجمه
  };

  fs.writeFileSync(OUTPUT_JSON_PATH_ARG, JSON.stringify(result, null, 2), 'utf-8');
  console.log("✅ ترجمه در فایل ذخیره شد:", OUTPUT_JSON_PATH_ARG);
}

// ────────────────────────────────
// اجرای Puppeteer برای ترجمه با Gemini
// ────────────────────────────────
(async () => {
  let browser = null; // تعریف browser در اسکوپ بالاتر برای دسترسی در finally
  try {
    const inputData = readInputMessage(); // inputData حاوی کل آبجکت از فایل ورودی است

    console.log("🚀 آماده‌سازی مرورگر Puppeteer...");
    browser = await puppeteer.launch({
      headless: "new", // اجرای هدلس برای عدم نمایش پنجره مرورگر و عدم اشغال موس/کیبورد
      // headless: false, // برای دیباگ می‌توانید این را فعال کنید
      executablePath: CHROME_EXECUTABLE, // مطمئن شوید این مسیر صحیح است یا از متغیر محیطی استفاده کنید
      userDataDir: USER_DATA_DIR,       // برای حفظ وضعیت لاگین در Gemini (اختیاری اما مفید)
      defaultViewport: null,            // برای اینکه اندازه صفحه توسط args کنترل شود
      args: ['--start-maximized', '--no-sandbox', '--disable-setuid-sandbox'] // --no-sandbox در برخی محیط‌های لینوکس لازم است
    });

    const page = await browser.newPage();
    // جلوگیری از شناسایی به عنوان ربات (ممکن است برای Gemini لازم باشد)
    await page.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/90.0.4430.93 Safari/537.36');
    
    console.log(`🔄 در حال ناوبری به آدرس Gemini: ${GEMINI_URL_ARG}`);
    await page.goto(GEMINI_URL_ARG, { waitUntil: 'networkidle2', timeout: 60000 }); // افزایش timeout

    // سلکتورها ممکن است نیاز به آپدیت داشته باشند اگر Gemini تغییر کند
    const inputSelector = 'div[contenteditable="true"][role="textbox"]'; // سلکتور عمومی‌تر برای فیلد ورودی جمینی
    // یا سلکتور دقیق‌تری که در فایل شما بود: 'div[contenteditable="true"][data-placeholder]'
    
    console.log("🔍 جستجو برای فیلد ورودی متن در Gemini...");
    try {
        await page.waitForSelector(inputSelector, { visible: true, timeout: 30000 }); // افزایش timeout
    } catch (err) {
        console.error("❌ فیلد ورودی متن در Gemini یافت نشد. آیا آدرس URL یا سلکتور صحیح است؟");
        console.error("محتوای صفحه فعلی (برای دیباگ - ممکن است طولانی باشد):");
        // console.log(await page.content()); // برای دیباگ می‌توانید محتوای صفحه را لاگ کنید
        throw err; // خطا را دوباره پرتاب کن تا در catch اصلی گرفته شود
    }

    const inputBox = await page.$(inputSelector);
    if (!inputBox) {
      throw new Error("❌ عنصر فیلد ورودی متن در Gemini یافت نشد (پس از waitForSelector).");
    }

    console.log("⌨️ تایپ پیام برای ترجمه...");
    // روش امن‌تر برای وارد کردن متن در contenteditable
    await page.evaluate((element, textToType) => {
        element.focus();
        element.textContent = textToType; // تنظیم مستقیم متن
        // شبیه‌سازی رویداد input برای اینکه Gemini تغییر را تشخیص دهد (اگر لازم باشد)
        element.dispatchEvent(new Event('input', { bubbles: true }));
    }, inputBox, inputData.message);

    // await inputBox.focus(); // ممکن است evaluate خودش focus کند
    // await page.keyboard.type(inputData.message, { delay: 50 }); // تایپ با کمی تاخیر

    // کلیک روی دکمه ارسال (سلکتور دکمه ارسال ممکن است نیاز به یافتن داشته باشد)
    // مثال: const sendButtonSelector = 'button[aria-label*="Send"], button[aria-label*="ارسال"]';
    const sendButtonSelector = 'button[data-test-id="send-button"]'; // این سلکتور را باید در Gemini پیدا کنید
    
    try {
        await page.waitForSelector(sendButtonSelector, { visible: true, timeout: 10000 });
        await page.click(sendButtonSelector);
        console.log("📤 پیام به Gemini ارسال شد.");
    } catch (e) {
        console.warn("⚠️ دکمه ارسال با سلکتور مشخص شده یافت نشد، تلاش برای ارسال با Enter...");
        // اگر دکمه ارسال با سلکتور پیدا نشد، به عنوان fallback از Enter استفاده می‌کنیم
        await page.keyboard.press('Enter');
    }


    console.log("⌛ منتظر پاسخ Gemini...");
    // منتظر پاسخ جدید بمانید. این بخش نیاز به یک روش قابل اعتماد برای تشخیص پاسخ جدید دارد.
    // سلکتور پاسخ‌ها در فایل شما: 'div[id^="model-response-message-contentr_"]'
    // این سلکتور ممکن است شکننده باشد. بهتر است یک کلاس یا attribute پایدارتر پیدا کنید.
    // همچنین، باید مطمئن شویم که پاسخ *جدید* را می‌خوانیم، نه پاسخ‌های قبلی در تاریخچه چت.
    // یک راه ممکن: قبل از ارسال، تعداد پاسخ‌های موجود را بشمارید، سپس منتظر شوید تا تعداد یکی بیشتر شود.
    // یا به دنبال یک نشانگر "در حال تایپ" از طرف Gemini بگردید و سپس منتظر پاسخ نهایی شوید.

    // برای سادگی، از یک تاخیر ثابت استفاده می‌کنیم، اما این روش قابل اعتماد نیست.
    // await new Promise(resolve => setTimeout(resolve, 8000)); // افزایش زمان انتظار

    // روش بهتر: منتظر یک شناساگر خاص در پاسخ جدید یا تغییر در یک بخش خاص از DOM
    // مثال: منتظر آخرین پیام مدل، با فرض اینکه شناسه آن قابل پیش‌بینی یا دارای یک کلاس خاص است.
    // این سلکتور باید با دقت از ساختار DOM جمینی استخراج شود.
    const responseSelector = '.model-response-text .markdown'; // این یک سلکتور فرضی و عمومی است، باید دقیق‌تر شود
                                                            // فایل شما از 'div[id^="model-response-message-contentr_"]' استفاده کرده بود
    const lastResponseSelector = 'div[id^="model-response-message-contentr_"]:last-child'; // تلاش برای گرفتن آخرین پاسخ

    let translatedText = '[ترجمه بازیابی نشد]';
    try {
        await page.waitForSelector(lastResponseSelector, { timeout: 45000 }); // منتظر آخرین پاسخ برای مدت طولانی‌تر
        
        // یک تاخیر کوچک دیگر برای اطمینان از رندر کامل متن
        await new Promise(resolve => setTimeout(resolve, 2000)); 

        const responses = await page.$$eval(lastResponseSelector, nodes => // استفاده از lastResponseSelector
            nodes.map(el => el.innerText.trim()).filter(text => text.length > 0)
        );
        if (responses.length > 0) {
            translatedText = responses[responses.length - 1]; // آخرین پاسخ معتبر
        }
    } catch (e) {
        console.error("❌ خطایی در انتظار یا خواندن پاسخ Gemini رخ داد:", e.message);
        // تلاش برای گرفتن هر متنی که در بخش پاسخ‌ها وجود دارد به عنوان fallback
        try {
            const fallbackResponses = await page.$$eval('div[id^="model-response-message-contentr_"]', nodes =>
                nodes.map(el => el.innerText.trim()).filter(text => text.length > 0)
            );
            if (fallbackResponses.length > 0) {
                translatedText = "[خطا در دریافت پاسخ دقیق] " + fallbackResponses[fallbackResponses.length - 1];
            }
        } catch (finalError) {
            console.error("❌ تلاش نهایی برای خواندن پاسخ نیز ناموفق بود.");
        }
    }
    
    console.log("📥 پاسخ دریافت شده از Gemini:\n", translatedText);
    writeOutput(inputData, translatedText); // inputData شامل messageId، from و direction اصلی است

  } catch (error) {
    console.error("❌ یک خطای کلی در اسکریپت Puppeteer رخ داد:", error);
    // در صورت خطا، یک فایل خروجی با پیام خطا ایجاد کنید تا PyQt مطلع شود
    // این بخش اختیاری است، PyQt از طریق return code هم مطلع می‌شود
    const errorResult = {
        messageId: (typeof inputData !== 'undefined' && inputData) ? inputData.messageId : "unknown_error_id",
        original: (typeof inputData !== 'undefined' && inputData) ? inputData.message : "unknown_original",
        translated: `[خطا در ترجمه با Puppeteer: ${error.message}]`,
        from: (typeof inputData !== 'undefined' && inputData) ? inputData.from : "system",
        direction: (typeof inputData !== 'undefined' && inputData) ? inputData.direction : "error",
        timestamp: (typeof inputData !== 'undefined' && inputData) ? inputData.timestamp : new Date().toISOString(),
        translationTimestamp: new Date().toISOString()
    };
    try {
      fs.writeFileSync(OUTPUT_JSON_PATH_ARG, JSON.stringify(errorResult, null, 2), 'utf-8');
    } catch (writeError) {
      console.error("❌ خطایی نیز در نوشتن فایل خطای خروجی رخ داد:", writeError);
    }
    process.exitCode = 1; // تنظیم کد خروج برای نشان دادن خطا به PyQt
  } finally {
    if (browser) {
      try {
        await browser.close();
        console.log("✅ مرورگر Puppeteer بسته شد.");
      } catch (closeError) {
        console.error("⚠️ خطایی در بستن مرورگر Puppeteer رخ داد:", closeError);
      }
    }
  }
})();