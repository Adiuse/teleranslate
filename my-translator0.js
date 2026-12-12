const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer-core');

// ────────────────────────────────
// تنظیم مسیرها با استفاده از alias
// ────────────────────────────────
const BASE_DIR = __dirname;
const DATA_DIR = path.join(BASE_DIR, 'data');

const IN_PATH = path.join(DATA_DIR, 'telegram_in.json');
const SEND_PATH = path.join(DATA_DIR, 'telegram_send.json');
const OUT_PATH = path.join(DATA_DIR, 'telegram_out.json');

const CHROME_EXECUTABLE = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const USER_DATA_DIR = 'I:/projects/Gemi/puppeteer-login-profile';
const GEMINI_URL = 'https://gemini.google.com/gem/425992e7adf1/f159191cbfd5b0be';

// ────────────────────────────────
// خواندن پیام از فایل ورودی
// ────────────────────────────────
function readInputMessage() {
  const inputPath = fs.existsSync(SEND_PATH) ? SEND_PATH : IN_PATH;

  if (!fs.existsSync(inputPath)) {
    throw new Error(`❌ فایل پیام ورودی یافت نشد: ${inputPath}`);
  }

  const raw = fs.readFileSync(inputPath, 'utf-8');
  let data;
  try {
    data = JSON.parse(raw);
  } catch (e) {
    throw new Error(`❌ فایل JSON نامعتبر: ${inputPath}`);
  }

  if (!data.message || typeof data.message !== 'string') {
    throw new Error("❌ فیلد 'message' معتبر نیست.");
  }

  return { ...data, source: inputPath };
}

// ────────────────────────────────
// نوشتن خروجی در فایل ترجمه
// ────────────────────────────────
function writeOutput(result) {
  fs.writeFileSync(OUT_PATH, JSON.stringify(result, null, 2), 'utf-8');
  console.log("✅ ترجمه در فایل ذخیره شد:", OUT_PATH);
}

// ────────────────────────────────
// اجرای Puppeteer برای ترجمه با Gemini
// ────────────────────────────────
(async () => {
  const input = readInputMessage();

  const browser = await puppeteer.launch({
    headless: false,
    executablePath: CHROME_EXECUTABLE,
    userDataDir: USER_DATA_DIR,
    defaultViewport: null,
    args: ['--start-maximized']
  });

  const page = await browser.newPage();
  await page.goto(GEMINI_URL, { waitUntil: 'networkidle2' });

  const inputSelector = 'div[contenteditable="true"][data-placeholder]';
  await page.waitForSelector(inputSelector, { visible: true });

  const inputBox = await page.$(inputSelector);

  console.log("⌨️ تایپ پیام برای ترجمه...");
  await inputBox.focus();
  await page.keyboard.type(input.message);
  await page.keyboard.press('Enter');

  console.log("⌛ منتظر پاسخ Gemini...");
  await new Promise(resolve => setTimeout(resolve, 5000)); // صبر برای بارگذاری

  const responses = await page.$$eval('div[id^="model-response-message-contentr_"]', nodes =>
    nodes.map(el => el.innerText.trim()).filter(text => text.length > 0)
  );

  const translated = responses[responses.length - 1] || '[ترجمه یافت نشد]';

  console.log("📥 پاسخ دریافت شد:\n", translated);

  writeOutput({
    original: input.message,
    translated: translated,
    from: input.from || 'unknown',
    direction: input.direction || 'incoming'
  });

  await browser.close();
})();
