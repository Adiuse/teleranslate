// gemini_translator.js

const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer-core');
const WebSocket = require('ws');


// --- Keep-Alive Constants ---
const KEEP_ALIVE_INTERVAL_MS = 15 * 60 * 1000; // 15 minutes
const KEEP_ALIVE_CHECK_FREQUENCY_MS = 5 * 60 * 1000; // Check every 5 minutes
const KEEP_ALIVE_TEXT = "ترجمه کن: سلام چطوری؟";


const LOG_PREFIX = "[TranslationServiceJS]";
const nodeLogFilePath = path.join(__dirname, 'gemini_translator_nodejs.log');

function writeToNodeLogFile(line) {
  try {
    const timestamp = new Date().toISOString();
    const messageToWrite = (typeof line === 'string' || line instanceof String) ? line : JSON.stringify(line);
    fs.appendFileSync(nodeLogFilePath, `${timestamp} ${messageToWrite}\n`, 'utf8');
  } catch (e) {
    const panicTimestamp = new Date().toISOString();
    console.error(`${panicTimestamp} PANIC: Failed to write to node log file:`, e);
    console.log(`${panicTimestamp} PANIC_LOG: ${line}`);
  }
}

function log(level, message, ...args) {
  const timestamp = new Date().toISOString();
  const an_args = args.map(arg => typeof arg === 'object' ? JSON.stringify(arg) : String(arg)).join(' ');
  const formattedMessageForConsole = `${timestamp} ${LOG_PREFIX} [${level}] ${message} ${an_args}`;
  const formattedMessageForFile =    `${LOG_PREFIX} [${level}] ${message} ${an_args}`;
  console.log(formattedMessageForConsole);
  writeToNodeLogFile(formattedMessageForFile);
}

// -----------------------------------------------------------------------------
// Configuration
// -----------------------------------------------------------------------------
let CHROME_EXECUTABLE_PATH = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
let USER_DATA_DIR = path.join(__dirname, 'puppeteer-gemini-profile');
let CHROME_PROFILE_DIRECTORY = 'Default';
const WEBSOCKET_PORT = 8080;

const globalNodeJsDefaultUrls = {
    OUTGOING_HIGH: 'https://gemini.google.com/gem/425992e7adf1',
    OUTGOING_LOW:  'https://gemini.google.com/gem/425992e7adf1',
    INCOMING_HIGH: 'https://gemini.google.com/gem/64ab8572f9c9',
    INCOMING_LOW:  'https://gemini.google.com/gem/64ab8572f9c9'
};
let currentPathConfigs = { ...globalNodeJsDefaultUrls };


// -----------------------------------------------------------------------------
// Global state
// -----------------------------------------------------------------------------
let browser = null;
let wss = null;
const managedPages = {}; // key: path_key, value: { page, geminiUrl, busy, lastInteraction, isWarmedUp }
let initialWarmUpAttempted = false;

// -----------------------------------------------------------------------------
// Helper Functions
// -----------------------------------------------------------------------------

async function takeDebugScreenshotAndHTML(page, path_key, stageName) {
  if (page && !page.isClosed()) {
    try {
      const safepath_key = String(path_key).replace(/[^a-zA-Z0-9_]/g, '_');
      const safeStageName = String(stageName).replace(/[^a-zA-Z0-9_]/g, '_');
      const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
      const screenshotPath = `debug_${safeStageName}_${safepath_key}_${timestamp}.png`;
      const htmlPath = `debug_${safeStageName}_${safepath_key}_${timestamp}.html`;
      await page.screenshot({ path: screenshotPath, fullPage: true });
      const pageContent = await page.content();
      fs.writeFileSync(htmlPath, pageContent, 'utf8');
      log('INFO', `[${path_key}] Debug info for stage '${stageName}' saved. HTML: ${htmlPath}, Screenshot: ${screenshotPath}`);
    } catch (debugError) {
      log('ERROR', `[${path_key}] Error saving debug info for stage '${stageName}':`, debugError.message);
    }
  } else {
    log('WARN', `[${path_key}] Page was null, closed or invalid. Cannot save debug info for stage '${stageName}'.`);
  }
}

async function performInitialClicks(page, path_key) {
    /**
     * Performs the initial click on the mode switcher button on the Gemini page.
     * The subsequent click on a specific menu option has been commented out as requested
     * to prevent the script from searching for a potentially dynamic element.
     * @param {import('puppeteer-core').Page} page The Puppeteer page object.
     * @param {string} path_key The identifier for the translation path.
     * @returns {Promise<boolean>} A promise that resolves to true if the initial button click is successful, false otherwise.
     */
    log('INFO', `[${path_key}] Attempting to perform initial clicks...`);
    const buttonSelector = '#app-root > main > div > bard-mode-switcher > div > button';
    // const optionSelector = '#mat-menu-panel-0 > div > button:nth-child(3)'; // This selector is now commented out.

    try {
        if (!page || page.isClosed()) {
            log('WARN', `[${path_key}] Page is null or closed before initial clicks.`);
            return false;
        }
        await takeDebugScreenshotAndHTML(page, path_key, `InitialClicks_Start_${path_key}`);
        log('INFO', `[${path_key}] Waiting for button selector: ${buttonSelector}`);
        const button = await page.waitForSelector(buttonSelector, { visible: true, timeout: 15000 });
        if (!button) {
            log('ERROR', `[${path_key}] Initial clicks failed: Button not found.`);
            return false;
        }
        log('INFO', `[${path_key}] ✅ Button selector found. Clicking...`);
        await button.click();
        
        // --- Start of Commented Out Section for Option Click ---
        /*
        log('INFO', `[${path_key}] Waiting for option selector: ${optionSelector}`);
        const option = await page.waitForSelector(optionSelector, { visible: true, timeout: 15000 });
         if (!option) {
            log('ERROR', `[${path_key}] Initial clicks failed: Option not found.`);
            return false;
        }
        log('INFO', `[${path_key}] ✅ Option selector found. Clicking...`);
        await option.click();
        */
        // --- End of Commented Out Section for Option Click ---

        log('INFO', `[${path_key}] ✅ Initial button click performed successfully. Skipping option click as requested.`);
        return true;
    } catch (error) {
        log('ERROR', `[${path_key}] ❌ Error during initial clicks: ${error.message}`);
        await takeDebugScreenshotAndHTML(page, path_key, `InitialClicks_Error_${path_key}`);
        return false;
    } finally {
         await takeDebugScreenshotAndHTML(page, path_key, `InitialClicks_End_${path_key}`);
    }
}

async function _warmUpPage(page, path_key, warmUpTextToUse) {
  log('INFO', `[${path_key}] Attempting to warm up the page with text: "${warmUpTextToUse}"...`);
  const inputSelector = 'div[contenteditable="true"][role="textbox"]';
  const responseBlockSelectorGeneral = 'div[id^="model-response-message-contentr_"]';
  let success = false;

  try {
    if (!page || page.isClosed()) {
      log('WARN', `[${path_key}] Page is null or closed before warm-up could start.`);
      return false;
    }
    await takeDebugScreenshotAndHTML(page, path_key, `WarmUp_Start_${path_key}`);
    const inputBox = await page.waitForSelector(inputSelector, {visible: true, timeout: 10000 });
    if (!inputBox) {
      log('ERROR', `[${path_key}] Warm-up failed: Input box not found.`);
      return false;
    }
    await page.evaluate(element => element.textContent = '', inputBox);
    await page.evaluate((element, text) => {
      element.focus();
      element.textContent = text;
      element.dispatchEvent(new Event('input', { bubbles: true, cancelable: true }));
    }, inputBox, warmUpTextToUse);
    let initialResponseCount = 0;
    try {
        initialResponseCount = (await page.$$(responseBlockSelectorGeneral)).length;
    } catch(e){log('WARN', `[${path_key}] Error counting initial blocks for warm-up: ${e.message}`)}
    await inputBox.press('Enter');
    log('INFO', `[${path_key}] Warm-up query ("${warmUpTextToUse}") sent. Waiting for response (max 20s)...`);
    await new Promise(resolve => setTimeout(resolve, 2000));
    await page.waitForFunction(
      (selector, initialCnt) => document.querySelectorAll(selector).length > initialCnt,
      { timeout: 20000 },
      responseBlockSelectorGeneral,
      initialResponseCount
    );
    await page.$$eval(responseBlockSelectorGeneral, nodes => nodes.map(el => el.innerText));
    log('INFO', `[${path_key}] ✅ Page warm-up successful for path_key: ${path_key}.`);
    success = true;
  } catch (error) {
    log('ERROR', `[${path_key}] ❌ Warm-up failed for path_key ${path_key}: ${error.message}`);
    await takeDebugScreenshotAndHTML(page, path_key, `WarmUp_Error_${path_key}`);
  }
  await takeDebugScreenshotAndHTML(page, path_key, `WarmUp_End_${path_key}`);
  return success;
}

async function warmUpInitialPages(providedPathConfigs) {
  if (initialWarmUpAttempted) {
    log('INFO', 'Initial pages warm-up already attempted. Skipping.');
    return;
  }
  log('INFO', '🚀 Starting initial warm-up for all defined pages...');
  initialWarmUpAttempted = true;

  if (providedPathConfigs) {
      for (const key in providedPathConfigs) {
          if (currentPathConfigs.hasOwnProperty(key) && typeof providedPathConfigs[key] === 'string') {
              currentPathConfigs[key] = providedPathConfigs[key];
              log('INFO', `Updated URL for ${key} to ${currentPathConfigs[key]} from Python config.`);
          }
      }
  }

  const pagesToWarmUpConfig = [
    { path_key: "OUTGOING_HIGH", url: currentPathConfigs.OUTGOING_HIGH },
    { path_key: "OUTGOING_LOW",  url: currentPathConfigs.OUTGOING_LOW },
    { path_key: "INCOMING_HIGH", url: currentPathConfigs.INCOMING_HIGH },
    { path_key: "INCOMING_LOW",  url: currentPathConfigs.INCOMING_LOW }
  ];
  const warmUpText = "ترجمه کن: سلام";

  for (const pageSetup of pagesToWarmUpConfig) {
    const { path_key, url } = pageSetup;
    log('INFO', `[${path_key}] Preparing to warm-up with URL: ${url}`);
    if (!url) {
        log('WARN', `[${path_key}] URL for warm-up not found. Skipping warm-up for this path.`);
        continue;
    }
    try {
      let page = managedPages[path_key] ? managedPages[path_key].page : null;
      let needsWarmUpTextSend = true;
      if (page && !page.isClosed()) {
          log('INFO', `[${path_key}] Page already exists. Checking if navigation is needed.`);
          if (managedPages[path_key].geminiUrl !== url) {
              log('INFO', `[${path_key}] URL for warm-up ('${url}') differs from existing page URL ('${managedPages[path_key].geminiUrl}'). Navigating...`);
              await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 });
              managedPages[path_key].geminiUrl = url;
              managedPages[path_key].isWarmedUp = false;
              needsWarmUpTextSend = true;
          } else if (managedPages[path_key].isWarmedUp) {
               log('INFO', `[${path_key}] Page already marked as warmed up. Skipping warm-up text send.`);
               needsWarmUpTextSend = false;
          } else {
               log('INFO', `[${path_key}] Existing page URL matches, but not marked warmed up. Will attempt warm-up text send.`);
               needsWarmUpTextSend = true;
          }
      } else {
          log('INFO', `[${path_key}] Page does not exist or is closed. Creating new page for warm-up.`);
          page = await getPage(path_key, url, true);
          needsWarmUpTextSend = true;
      }
      if (page && !page.isClosed()) {
        const clicksSuccessful = await performInitialClicks(page, path_key);
        if (clicksSuccessful && needsWarmUpTextSend) {
            log('INFO', `[${path_key}] Initial clicks successful. Proceeding with warm-up text send.`);
            const success = await _warmUpPage(page, path_key, warmUpText);
             if (managedPages[path_key]) {
               managedPages[path_key].isWarmedUp = success;
            }
        } else if (!clicksSuccessful) {
             log('ERROR', `[${path_key}] Initial clicks failed. Skipping warm-up text send for this page.`);
             if (managedPages[path_key]) managedPages[path_key].isWarmedUp = false;
        }
      } else {
        log('ERROR', `[${path_key}] Could not obtain a valid page for warm-up with URL ${url}.`);
         if (managedPages[path_key]) managedPages[path_key].isWarmedUp = false;
      }
    } catch (error) {
      log('ERROR', `[${path_key}] Error during initial warm-up for ${url}: ${error.message}`);
       if (managedPages[path_key]) managedPages[path_key].isWarmedUp = false;
    }
  }
  log('INFO', '🏁 Initial warm-up sequence for all pages finished.');
}

async function initializeBrowser(executablePath, userDataDir, profileDirectory) {
  if (browser && browser.isConnected()) {
    log('DEBUG', 'Browser already initialized and connected.');
    return browser;
  }
  if (browser && !browser.isConnected()){
    log('WARN', 'Browser was initialized but is now disconnected. Attempting to close and re-initialize.');
    try { await browser.close(); } catch (e) { log('ERROR', 'Error closing disconnected browser:', e.message); }
    browser = null;
  }

  const browserArgs = [
    // '--start-maximized' argument is removed.
    '--no-sandbox',
    '--disable-setuid-sandbox',
    '--disable-features=IsolateOrigins,site-per-process',
    '--disable-gpu',
    '--ignore-certificate-errors',
    '--disable-blink-features=AutomationControlled',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-site-isolation-trials',
    '--disable-features=site-per-process',
    '--allow-running-insecure-content',
    '--window-size=1920,1080',
    // START OF MODIFICATION - Force window to open at the top-left corner
    '--window-position=0,0'
    // END OF MODIFICATION
  ];
  if (profileDirectory) {
    browserArgs.push(`--profile-directory=${profileDirectory}`);
    log('INFO', `Using Chrome profile directory argument: --profile-directory=${profileDirectory}`);
  }

  try {
    log('INFO', `Initializing Puppeteer browser... Executable: ${executablePath}, UserDataDir: ${userDataDir}, ProfileDirectory: ${profileDirectory}`);
    browser = await puppeteer.launch({
      headless: false,
      executablePath: executablePath,
      userDataDir: userDataDir,
      defaultViewport: null,
      args: browserArgs
    });
    log('INFO', '✅ Browser initialized successfully.');
    browser.on('disconnected', async () => {
      log('ERROR', '🔴 Browser disconnected unexpectedly. Setting browser to null.');
      browser = null;
      for (const key in managedPages) { delete managedPages[key]; }
    });
    return browser;
  } catch (error) {
    log('ERROR', '❌ Failed to initialize browser:', error.message, error.stack || '');
    browser = null; throw error;
  }
}

async function getPage(path_key, geminiUrl, forceNewPage = false) {
  log('DEBUG', `[${path_key}] getPage called. URL: "${geminiUrl}", forceNewPage: ${forceNewPage}`);
  if (!browser || !browser.isConnected()) {
    log('WARN', `[${path_key}] Browser not initialized/disconnected in getPage. Initializing...`);
    try {
        await initializeBrowser(CHROME_EXECUTABLE_PATH, USER_DATA_DIR, CHROME_PROFILE_DIRECTORY);
        if (!browser || !browser.isConnected()) throw new Error("Browser re-initialization failed.");
    } catch (initError) {
        log('ERROR', `[${path_key}] Failed to initialize browser in getPage:`, initError); throw initError;
    }
  }

  if (!forceNewPage && managedPages[path_key] && managedPages[path_key].page && !managedPages[path_key].page.isClosed()) {
    const existingPageData = managedPages[path_key];
    log('INFO', `[${path_key}] Reusing existing page. Current URL: ${existingPageData.page.url()}`);
    if (existingPageData.geminiUrl !== geminiUrl) {
      log('INFO', `[${path_key}] URL changed for existing page. Old: "${existingPageData.geminiUrl}", New: "${geminiUrl}". Navigating...`);
      try {
        await existingPageData.page.goto(geminiUrl, { waitUntil: 'networkidle2', timeout: 60000 });
        existingPageData.geminiUrl = geminiUrl;
        existingPageData.isWarmedUp = false;
        log('INFO', `[${path_key}] ✅ Page navigated to new URL. Marked as not warmed up.`);
      } catch (navError) {
        log('ERROR', `[${path_key}] ❌ Failed to navigate to new URL "${geminiUrl}":`, navError.message);
        await closePage(path_key);
        return getPage(path_key, geminiUrl, true);
      }
    }
    try {
        log('DEBUG', `[${path_key}] Health check on existing page (waitForSelector body)...`);
        await existingPageData.page.waitForSelector('body', {timeout: 7000});
        log('DEBUG', `[${path_key}] ✅ Page for "${path_key}" seems healthy.`);
    } catch(healthError) {
        log('WARN', `[${path_key}] 🔴 Page unhealthy (Health check: ${healthError.message}). Forcing new page.`);
        await closePage(path_key);
        return getPage(path_key, geminiUrl, true);
    }
    return existingPageData.page;
  }

  if (forceNewPage && managedPages[path_key] && managedPages[path_key].page && !managedPages[path_key].page.isClosed()){
      log('INFO', `[${path_key}] forceNewPage. Closing existing page.`);
      await closePage(path_key);
  }

  log('INFO', `[${path_key}] 🚀 Creating new page. URL: "${geminiUrl}"`);
  let newPage;
  try {
    newPage = await browser.newPage();
    await newPage.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36');
    log('INFO', `[${path_key}] Navigating new page to: "${geminiUrl}"`);
    await newPage.goto(geminiUrl, { waitUntil: 'networkidle2', timeout: 60000 });
    log('INFO', `[${path_key}] ✅ New page created and navigated.`);
    managedPages[path_key] = {
      page: newPage, geminiUrl: geminiUrl, busy: false,
      lastInteraction: Date.now(), isWarmedUp: false
    };
    newPage.on('close', () => { log('WARN', `[${path_key}] Page closed. Removing from managed pages.`); delete managedPages[path_key]; });
    newPage.on('error', (err) => log('ERROR', `[${path_key}] Unhandled error in page context:`, err));
    newPage.on('pageerror', (pageErr) => log('ERROR', `[${path_key}] JS error on web page:`, pageErr));
    return newPage;
  } catch (error) {
    log('ERROR', `[${path_key}] ❌ Failed to create/navigate new page. URL: "${geminiUrl}":`, error.message);
    if (newPage && !newPage.isClosed()) await newPage.close().catch(e => log('ERROR', `[${path_key}] Error closing failed new page: ${e.message}`));
    delete managedPages[path_key]; throw error;
  }
}

async function closePage(path_key) {
    if (managedPages[path_key] && managedPages[path_key].page && !managedPages[path_key].page.isClosed()) {
        log('INFO', `[${path_key}] Attempting to close page for path_key "${path_key}".`);
        try {
            await managedPages[path_key].page.close();
            log('INFO', `[${path_key}] ✅ Page for path_key "${path_key}" closed.`);
        } catch (closeErr) {
            log('ERROR', `[${path_key}] Error closing page for path_key "${path_key}": ${closeErr.message}`);
        }
    } else {
        log('DEBUG', `[${path_key}] No active/open page to close or already removed for path_key "${path_key}".`);
    }
    delete managedPages[path_key];
}

async function performTranslation(page, textToTranslate, path_key) {
  log('INFO', `[${path_key}] 📝 STARTING Translation Process for actual text. Text: "${String(textToTranslate).substring(0, 50)}..."`);
  
  try {
    log('INFO', `[${path_key}] Reloading page to ensure a clean state...`);
    await page.reload({ waitUntil: 'networkidle2', timeout: 30000 });
    log('INFO', `[${path_key}] ✅ Page reloaded successfully.`);
  } catch (reloadError) {
    log('ERROR', `[${path_key}] ❌ Failed to reload page: ${reloadError.message}. Attempting to proceed anyway...`);
    await takeDebugScreenshotAndHTML(page, path_key, 'PerformTranslation_Reload_Error');
  }

  if (!managedPages[path_key]) {
    log('ERROR', `[${path_key}] CRITICAL: managedPages[path_key] is undefined.`);
    return { translatedText: '[خطا: داده‌های صفحه مدیریت شده یافت نشد]', status: "error" };
  }
   if (!page || page.isClosed()) {
    log('ERROR', `[${path_key}] Page is null or closed at the beginning of performTranslation.`);
    if(managedPages[path_key]) managedPages[path_key].busy = false;
    return { translatedText: '[خطا: صفحه قبل از شروع ترجمه بسته شده بود]', status: "error" };
  }
  managedPages[path_key].busy = true;
  managedPages[path_key].lastInteraction = Date.now();

  let operationStatus = "error";
  let translatedText = '[ترجمه بازیابی نشد]';
  const inputSelector = 'div[contenteditable="true"][role="textbox"]';
  const responseBlockSelectorGeneral = 'div[id^="model-response-message-contentr_"]';
  const commandPrefix = "ترجمه کن:";

  try {
    await takeDebugScreenshotAndHTML(page, path_key, 'PerformTranslation_01_Before_Input');
    const inputBox = await page.waitForSelector(inputSelector, { visible: true, timeout: 20000 });
    if (!inputBox) throw new Error(`Input box not found: ${inputSelector}`);
    log('INFO', `[${path_key}] ✅ Input selector found.`);
    await page.evaluate(element => element.textContent = '', inputBox);
    log('INFO', `[${path_key}] ✅ Input field cleared.`);
    await page.evaluate((element, text) => {
      element.focus();
      element.textContent = text;
      element.dispatchEvent(new Event('input', { bubbles: true, cancelable: true }));
    }, inputBox, textToTranslate);
    log('INFO', `[${path_key}] ✅ Message ("${String(textToTranslate).substring(0,30)}...") typed.`);
    let initialResponseCount = (await page.$$(responseBlockSelectorGeneral)).length;
    log('INFO', `[${path_key}] Initial response block count before sending: ${initialResponseCount}`);
    await inputBox.press('Enter');
    log('INFO', `[${path_key}] ✅ Message sent by pressing Enter.`);
    await new Promise(resolve => setTimeout(resolve, 1500));
    let newResponseBlockAppeared = false;
    log('INFO', `[${path_key}] Dynamically waiting for new response block (max 30s)...`);
    try {
      if (page.isClosed()) throw new Error("Page closed before waitForFunction (new response block)");
      await page.waitForFunction(
        (selector, initialCnt) => document.querySelectorAll(selector).length > initialCnt,
        { timeout: 30000 }, responseBlockSelectorGeneral, initialResponseCount
      );
      newResponseBlockAppeared = true;
      log('INFO', `[${path_key}] ✅ New response block detected.`);
    } catch (e) {
      log('WARN', `[${path_key}] Timeout/error waiting for new response block: ${e.message}.`);
    }
    await takeDebugScreenshotAndHTML(page, path_key, 'PerformTranslation_02_After_WaitForNewBlock');
    if (newResponseBlockAppeared) {
      log('INFO', `[${path_key}] Attempting to fetch and stabilize response...`);
      let stabilizedText = null;
      let previousTextInLastBlock = null;
      const MAX_STABILIZATION_ATTEMPTS = 12;
      const STABILIZATION_DELAY_MS = 1000;
      for (let attempt = 1; attempt <= MAX_STABILIZATION_ATTEMPTS; attempt++) {
        if (page.isClosed()) throw new Error("Page closed during stabilization loop.");
        const currentResponseElements = await page.$$(responseBlockSelectorGeneral);
        const currentTotalResponseCount = currentResponseElements.length;
        if (currentTotalResponseCount > initialResponseCount && currentResponseElements.length > 0) {
            const lastBlockElement = currentResponseElements[currentTotalResponseCount - 1];
            const currentLastResponseText = (await lastBlockElement.evaluate(el => el.innerText.trim())) || "";
            log('DEBUG', `[${path_key}] Stabilization attempt ${attempt}/${MAX_STABILIZATION_ATTEMPTS}: Text: "${String(currentLastResponseText).substring(0,70)}..." (Len: ${currentLastResponseText.length}), PrevText: "${String(previousTextInLastBlock || '').substring(0,70)}..."`);
            if (currentLastResponseText.length > 0) {
                if (previousTextInLastBlock !== null && currentLastResponseText === previousTextInLastBlock) {
                    stabilizedText = currentLastResponseText;
                    log('INFO', `[${path_key}] Response text stabilized after ${attempt} attempts.`);
                    break;
                }
                previousTextInLastBlock = currentLastResponseText;
            } else {
                 previousTextInLastBlock = "";
            }
            if (attempt === MAX_STABILIZATION_ATTEMPTS) {
                stabilizedText = currentLastResponseText;
                log('WARN', `[${path_key}] Response text did not stabilize after ${MAX_STABILIZATION_ATTEMPTS} attempts. Using last: "${String(stabilizedText).substring(0,70)}..."`);
                break;
            }
            await new Promise(resolve => setTimeout(resolve, STABILIZATION_DELAY_MS));
        } else {
            log('WARN', `[${path_key}] During stabilization, response count (${currentTotalResponseCount}) not meeting criteria (initial: ${initialResponseCount}). Aborting stabilization.`);
            stabilizedText = (currentTotalResponseCount > 0 && currentResponseElements.length > 0) ? await currentResponseElements[currentTotalResponseCount - 1].evaluate(el => el.innerText.trim()) : null;
            break;
        }
      }
      if (stabilizedText && stabilizedText.trim().length > 0) {
        const coreInputText = textToTranslate.startsWith(commandPrefix) ? textToTranslate.substring(commandPrefix.length).trim() : textToTranslate.trim();
        if (stabilizedText.trim().toLowerCase() !== textToTranslate.trim().toLowerCase() &&
            stabilizedText.trim().toLowerCase() !== commandPrefix.trim().toLowerCase() &&
            !(coreInputText && stabilizedText.trim().toLowerCase().startsWith(coreInputText.substring(0, Math.min(coreInputText.length, 15)).toLowerCase()))
           ) {
          translatedText = stabilizedText.trim();
          operationStatus = "success";
          log('INFO', `[${path_key}] ✅ Translation successfully retrieved and validated: "${String(translatedText).substring(0, 70)}..."`);
        } else {
          log('ERROR', `[${path_key}] ❌ Stabilized text ("${stabilizedText.substring(0,70)}") is too similar to input/prefix or empty.`);
          translatedText = '[ترجمه معتبری دریافت نشد - پاسخ شبیه ورودی بود]';
          operationStatus = "error";
        }
      } else {
        log('WARN', `[${path_key}] No valid text could be stabilized though a new block was expected. Stabilized: "${stabilizedText}"`);
        translatedText = '[خطا: پاسخ جدید شناسایی شد ولی متنی پایدار نشد]';
        operationStatus = "error";
      }
    } else {
      log('ERROR', `[${path_key}] ❌ No new response block appeared within 30s timeout.`);
      translatedText = '[پاسخ جدید در مدت زمان مشخص دریافت نشد]';
      operationStatus = "error";
    }
  } catch (error) {
    log('ERROR', `[${path_key}] ❌ Overall error in performTranslation:`, error.message, error.stack || '');
    translatedText = translatedText === '[ترجمه بازیابی نشد]' ? `[خطا در انجام ترجمه: ${error.message}]` : translatedText;
    operationStatus = "error";
    await takeDebugScreenshotAndHTML(page, path_key, 'PerformTranslation_04_Overall_Error');
  } finally {
    if (managedPages[path_key]) {
        managedPages[path_key].busy = false;
        log('INFO', `[${path_key}] Set busy flag to false for path_key "${path_key}".`);
    }
    log('INFO', `[${path_key}] 🏁 FINISHING Translation Process. Status: ${operationStatus}. Result: "${String(translatedText).substring(0,70)}..."`);
  }
  return { translatedText: translatedText, status: operationStatus };
}

// -----------------------------------------------------------------------------
// WebSocket Server Logic
// -----------------------------------------------------------------------------
function startWebSocketServer() {
  wss = new WebSocket.Server({ port: WEBSOCKET_PORT });
  log('INFO', `🚀 WebSocket server started on ws://localhost:${WEBSOCKET_PORT}`);
  wss.on('connection', (ws, req) => {
    const clientIp = req.socket.remoteAddress;
    writeToNodeLogFile(`--- WS Connection from ${clientIp} ---`);
    log('INFO', `🔗 Client connected: ${clientIp}`);
    ws.on('message', async (messageBuffer) => {
      const messageString = messageBuffer.toString();
      writeToNodeLogFile(`RAW WS MSG RX (String from ${clientIp}): ${messageString.substring(0, 800)}`);
      log('DEBUG', `📩 Received message from client ${clientIp}: ${messageString.substring(0,200)}...`);
      let requestData;
      try {
        requestData = JSON.parse(messageString);
      } catch (e) {
        log('ERROR', `❌ Invalid JSON received from client ${clientIp}: ${messageString}`, e);
        ws.send(JSON.stringify({ error: 'Invalid JSON format', status: 'error' }));
        return;
      }
      const { command, gumid, text_to_translate, path_key, gemini_url, config, raw_original_text_with_all_emojis, paths_config_for_warmup } = requestData;
      
      if (command === "SHUTDOWN_SERVICE") {
        log('INFO', 'Received SHUTDOWN_SERVICE command from client. Initiating graceful shutdown...');
        await shutdown();
        return;
      }
      
      if (command === "INITIALIZE_AND_WARM_UP") {
        log('INFO', `Received INITIALIZE_AND_WARM_UP command. paths_config: ${JSON.stringify(paths_config_for_warmup)}`);
        if (config) {
            log('INFO', `Applying config from warm-up command: ChromePath=${config.chrome_executable_path || 'N/A'}, UserDataDir=${config.user_data_dir || 'N/A'}, ProfileDirectory=${config.chrome_profile_directory || 'N/A'}`);
            if (config.chrome_executable_path) CHROME_EXECUTABLE_PATH = config.chrome_executable_path;
            if (config.user_data_dir) USER_DATA_DIR = config.user_data_dir;
            if (config.chrome_profile_directory) CHROME_PROFILE_DIRECTORY = config.chrome_profile_directory;
        }
        await warmUpInitialPages(paths_config_for_warmup);
        ws.send(JSON.stringify({ gumid: gumid || "warmup_ack", status: "success", message: "Initial pages warm-up process initiated/completed." }));
        return;
      }
      
      log('INFO', `[${path_key || 'NO_PATH'}] Translation Req GUMID: ${gumid}. URL: "${gemini_url}". TextToTranslate: "${text_to_translate ? String(text_to_translate).substring(0,50) : 'N/A'}...". RawOriginal: "${raw_original_text_with_all_emojis ? String(raw_original_text_with_all_emojis).substring(0,50) : 'N/A'}"`);
      if (!gumid || typeof text_to_translate === 'undefined' || !path_key || !gemini_url) {
        log('ERROR', `[${path_key || 'UNKNOWN_PATH'}] ❌ Missing required fields. Req: ${JSON.stringify(requestData)}`);
        ws.send(JSON.stringify({ gumid: gumid || 'UNKNOWN_GUMID', path_key: path_key || 'UNKNOWN_PATH', error: 'Missing required fields', status: 'error' }));
        return;
      }
      if (config) {
          log('INFO', `[${path_key}] Applying config from client (regular request): ChromePath=${config.chrome_executable_path || 'N/A'}, UserDataDir=${config.user_data_dir || 'N/A'}, ProfileDirectory=${config.chrome_profile_directory || 'N/A'}`);
          if (config.chrome_executable_path) CHROME_EXECUTABLE_PATH = config.chrome_executable_path;
          if (config.user_data_dir) USER_DATA_DIR = config.user_data_dir;
          if (config.chrome_profile_directory) CHROME_PROFILE_DIRECTORY = config.chrome_profile_directory;
          if (config.gemini_urls_for_paths) {
              for (const key in config.gemini_urls_for_paths) {
                  if (currentPathConfigs.hasOwnProperty(key)) {
                      currentPathConfigs[key] = config.gemini_urls_for_paths[key];
                       log('INFO', `[ConfigUpdate] URL for ${key} updated to ${currentPathConfigs[key]}`);
                  }
              }
          }
      }
      if (managedPages[path_key] && managedPages[path_key].busy) {
        log('WARN', `[${path_key}] Instance is busy for GUMID ${gumid}. Sending busy status.`);
        ws.send(JSON.stringify({ gumid, path_key, error: `Service for path ${path_key} is busy. Retry.`, status: "busy" }));
        return;
      }
      try {
        const page = await getPage(path_key, gemini_url);
        const translationResult = await performTranslation(page, text_to_translate, path_key);
        const responsePayload = {
          gumid,
          path_key,
          original_text: (raw_original_text_with_all_emojis && String(raw_original_text_with_all_emojis).trim() !== "") ? raw_original_text_with_all_emojis : text_to_translate,
          translated_message: translationResult.translatedText,
          status: translationResult.status
        };
        if (responsePayload.status === "error" && !responsePayload.error && typeof translationResult.translatedText === 'string') {
            responsePayload.error = translationResult.translatedText;
        }
        log('DEBUG', `[${path_key}] Sending response to Python for GUMID ${gumid}: ${JSON.stringify(responsePayload).substring(0,150)}...`);
        ws.send(JSON.stringify(responsePayload));
        log('INFO', `[${path_key}] ✅ Response successfully sent to Python for GUMID ${gumid}.`);
      } catch (error) {
        log('ERROR', `[${path_key}] ❌ Overall failure in ws.on('message') for GUMID ${gumid}:`, error.message, error.stack);
        ws.send(JSON.stringify({
          gumid, path_key,
          original_text: (raw_original_text_with_all_emojis && String(raw_original_text_with_all_emojis).trim() !== "") ? raw_original_text_with_all_emojis : text_to_translate,
          error: error.message || 'Unknown error in ws.on(message)', status: "error",
          translated_message: `[خطای سیستمی Node.js: ${error.message}]`
        }));
      }
    });
    ws.on('close', () => { log('INFO', `👋 Client disconnected: ${clientIp}`); });
    ws.on('error', (error) => { log('ERROR', `💥 WebSocket error for client ${clientIp}:`, error); });
    log('INFO', 'Sending initial connection confirmation to client.');
    ws.send(JSON.stringify({ message: 'Successfully connected to Node.js Translation Service', status: 'connected' }));
  });
  wss.on('error', (error) => { log('ERROR', '💥 WebSocket server error:', error); });
}

// -----------------------------------------------------------------------------
// Graceful Shutdown & Main Execution
// -----------------------------------------------------------------------------
/**
 * Gracefully shuts down the service by closing all browser pages,
 * then the browser itself, and finally the WebSocket server before exiting.
 */
async function shutdown() {
  log('INFO', '🔌 [SHUTDOWN_LOG] Shutdown function started.');
  if (browser && browser.isConnected()) {
    log('INFO', '[SHUTDOWN_LOG] Browser is connected. Proceeding to close...');
    try {
      const pages = await browser.pages();
      log('INFO', `[SHUTDOWN_LOG] Found ${pages.length} pages to close.`);
      await Promise.all(pages.map(p => p.close()));
      log('INFO', '[SHUTDOWN_LOG] ✅ All pages closed.');
      await browser.close();
      log('INFO', '[SHUTDOWN_LOG] ✅ Browser instance closed successfully.');
      browser = null;
    } catch (error) {
      log('ERROR', '[SHUTDOWN_LOG] ❌ Error during graceful browser shutdown:', error);
      browser = null;
    }
  } else {
    log('INFO', '[SHUTDOWN_LOG] Browser was not running or already disconnected.');
  }

  if (wss) {
      log('INFO', '[SHUTDOWN_LOG] Closing WebSocket server...');
      await new Promise((resolve) => {
          wss.close(() => {
              log('INFO', '[SHUTDOWN_LOG] ✅ WebSocket server closed.');
              resolve();
          });
      }).catch(err => log('ERROR', '[SHUTDOWN_LOG] Error closing WebSocket server:', err));
      wss = null;
  }
  
  log('INFO', '[SHUTDOWN_LOG] Shutdown actions complete. Exiting process now.');
  process.exit(0);
}

process.on('SIGINT', async () => {
  log('INFO', '🔌 [SHUTDOWN_LOG] Received SIGINT signal (likely from Ctrl+C). Starting shutdown sequence...');
  await shutdown();
});

(async () => {
  writeToNodeLogFile(`--- Node.js Script Starting (gemini_translator.js) ---`);

  if (process.argv[2]) CHROME_EXECUTABLE_PATH = process.argv[2];
  if (process.argv[3]) USER_DATA_DIR = process.argv[3];
  if (process.argv[4]) CHROME_PROFILE_DIRECTORY = process.argv[4];

  log('INFO', `Initial config: ChromePath="${CHROME_EXECUTABLE_PATH}", UserDataDir="${USER_DATA_DIR}", ProfileDirectory="${CHROME_PROFILE_DIRECTORY}"`);

  try {
    await initializeBrowser(CHROME_EXECUTABLE_PATH, USER_DATA_DIR, CHROME_PROFILE_DIRECTORY);
    startWebSocketServer();
  } catch (error) {
    log('CRITICAL', '❌ Failed to start translation service:', error);
    process.exit(1);
  }
})();