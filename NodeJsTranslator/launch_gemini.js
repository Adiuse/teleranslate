const puppeteer = require('puppeteer-core');
const path = require('path');

(async () => {
  const chromePath = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
  const userDataDir = 'C:\\Users\\AMIRI\\AppData\\Local\\Google\\Chrome\\User Data';

  const browser = await puppeteer.launch({
    headless: 'new', // حالت headless طبیعی‌تر
    executablePath: chromePath,
    userDataDir: userDataDir,
    args: [
      '--start-maximized',
      '--profile-directory=Profile 8', // ← نکته‌ی کلیدی برای انتخاب پروفایل خاص
      '--disable-blink-features=AutomationControlled'
    ]
  });

  const page = await browser.newPage();

  // پاک کردن ردپاهای ربات بودن
  await page.evaluateOnNewDocument(() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => false });
    window.navigator.chrome = { runtime: {} };
    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
  });

  await page.goto('https://gemini.google.com', { waitUntil: 'networkidle2' });

  console.log("✅ صفحه جمینی در پس‌زمینه بارگذاری شد.");
  // مرورگر را نبند تا بتواند کار ترجمه انجام دهد
})();
