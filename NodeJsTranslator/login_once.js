const puppeteer = require('puppeteer-core');

(async () => {
  const browser = await puppeteer.launch({
    headless: false,
    executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    userDataDir: 'I:\\projects\\Gemi\\puppeteer-login-profile',
    defaultViewport: null,
    args: ['--start-maximized']
  });

  const page = await browser.newPage();
  await page.goto('https://gemini.google.com', { waitUntil: 'networkidle2' });

  console.log("🔐 لطفاً وارد حساب Google خودت شو. بعد از لاگین، مرورگر رو دستی ببند.");
})();
