// background.js - Service Worker

let webSocket = null;
let webSocketRetryInterval = null;
let connectionAttemptInProgress = false; // Flag to prevent multiple concurrent attempts
const PYQT_WEBSOCKET_URL = "ws://localhost:12345";
const TARGET_GROUP_URL_STORAGE_KEY = 'targetGroupUrl_v3'; // شما از این متغیر استفاده می‌کنید، آن را حفظ می‌کنم
const RETRY_INTERVAL_MS = 5000;

// متغیر جدید برای ذخیره آخرین اطلاعات چت فعال
let lastActiveChatInfo = null;

console.log("BG: Service Worker started/restarted.");

// --- WebSocket Logic ---
function connectWebSocket() {
    if (connectionAttemptInProgress) {
        console.log("BG: WebSocket connection attempt already in progress. Skipping.");
        return;
    }
    if (webSocket && webSocket.readyState === WebSocket.OPEN) {
        console.log("BG: WebSocket already open.");
        broadcastWebSocketStatus("connected", PYQT_WEBSOCKET_URL);
        return;
    }

    console.log("BG: Attempting to connect to WebSocket server:", PYQT_WEBSOCKET_URL);
    connectionAttemptInProgress = true;
    broadcastWebSocketStatus("connecting", PYQT_WEBSOCKET_URL);

    try {
        webSocket = new WebSocket(PYQT_WEBSOCKET_URL);
    } catch (e) {
        console.error("BG: Error creating WebSocket object:", e);
        connectionAttemptInProgress = false;
        broadcastWebSocketStatus("error", PYQT_WEBSOCKET_URL); // اطلاع‌رسانی خطا
        scheduleRetry();
        return;
    }

    webSocket.onopen = (event) => {
        console.log("BG: WebSocket connection established with PyQt.");
        connectionAttemptInProgress = false;
        clearRetry(); // پاک کردن تلاش‌های قبلی برای اتصال مجدد
        broadcastWebSocketStatus("connected", PYQT_WEBSOCKET_URL);
        // درخواست اطلاعات چت فعال از اسکریپت محتوا پس از اتصال موفق
        notifyPyQtAboutActiveChat();
    };

    webSocket.onmessage = (event) => {
        console.log("BG: RAW message received:", event.data);
        console.debug("BG: Raw message received from PyQt:", event.data ? event.data.substring(0, 300) + (event.data.length > 300 ? "..." : "") : "[No Data]");
        try {
            const message = JSON.parse(event.data);
            console.log("BG: Parsed message from PyQt:", JSON.stringify(message, null, 2));

            const actionFromPyQt = message.action; // یا هر کلیدی که PyQt برای اکشن استفاده می‌کند
            const payloadFromPyQt = message.payload;

            if (!actionFromPyQt) {
                console.warn("BG: Received message from PyQt without 'action' field:", message);
                return;
            }

            console.log(`BG: Processing action '${actionFromPyQt}' from PyQt.`);

            if (actionFromPyQt === "send_translated_message_to_telegram") {
                console.log("BG: Forwarding 'sendTranslatedMessageInTelegram' to content script.");
                if (payloadFromPyQt && payloadFromPyQt.translated_text) {
                    sendToActiveTelegramContentScript({
                        action: "sendTranslatedMessageInTelegram",
                        payload: payloadFromPyQt
                    }, (response) => {
                        if (chrome.runtime.lastError) {
                            console.error(`BG: Error receiving response from content script for sendTranslatedMessageInTelegram: ${chrome.runtime.lastError.message}`);
                        } else {
                            console.log("BG: Response from content script for sendTranslatedMessageInTelegram:", response);
                        }
                    });
                } else {
                    console.warn("BG: Invalid payload for 'send_translated_message_to_telegram':", payloadFromPyQt);
                }
            } else if (actionFromPyQt === "request_switch_chat_from_pyqt") {
                console.log("BG: Forwarding 'request_switch_chat_from_pyqt' to content script.");
                if (payloadFromPyQt && payloadFromPyQt.target_url && payloadFromPyQt.request_id) {
                    sendToActiveTelegramContentScript(
                        {
                            action: "request_switch_chat_from_pyqt",
                            payload: payloadFromPyQt
                        },
                        (responseFromContentScript) => {
                            console.log("BG: Received response callback from content script for chat switch request.");
                            let statusPayload;
                            if (chrome.runtime.lastError) {
                                console.error("BG: Error receiving response from content script for chat switch:", chrome.runtime.lastError.message);
                                statusPayload = {
                                    success: false,
                                    original_request_id: payloadFromPyQt.request_id,
                                    message: `Error communicating with content script: ${chrome.runtime.lastError.message}`
                                };
                            } else if (responseFromContentScript && typeof responseFromContentScript === 'object') {
                                console.log("BG: Valid response received from content script for chat switch:", responseFromContentScript);
                                statusPayload = {
                                    success: responseFromContentScript.success || false,
                                    original_request_id: responseFromContentScript.original_request_id || payloadFromPyQt.request_id,
                                    message: responseFromContentScript.message || "No message from content script."
                                };
                            } else {
                                console.warn("BG: Invalid or no response from content script for chat switch (request_id:", payloadFromPyQt.request_id, "). Response:", responseFromContentScript);
                                statusPayload = {
                                    success: false,
                                    original_request_id: payloadFromPyQt.request_id,
                                    message: "Invalid or no response received from content script."
                                };
                            }
                            console.log("BG: Sending chat switch status back to PyQt:", statusPayload);
                            sendWebSocketMessageToPyQt({
                                type: "chat_switch_status_to_pyqt", // همانطور که در توضیحات پروژه آمده
                                payload: statusPayload
                            });
                        }
                    );
                } else {
                    console.error("BG: Invalid payload for 'request_switch_chat_from_pyqt' from PyQt:", payloadFromPyQt);
                    sendWebSocketMessageToPyQt({
                        type: "chat_switch_status_to_pyqt",
                        payload: {
                            success: false,
                            original_request_id: payloadFromPyQt ? payloadFromPyQt.request_id : 'unknown',
                            message: "Invalid payload received from PyQt for chat switch."
                        }
                    });
                }
            }
            // اگر PyQt اکشن دیگری مانند pyqt_current_target_url ارسال می‌کند، اینجا مدیریت کنید
            // else if (actionFromPyQt === "pyqt_current_target_url") { ... }
            else {
                console.warn("BG: Unknown action received from PyQt:", actionFromPyQt, "Full message:", message);
            }
        } catch (e) {
            console.error("BG: Error parsing WebSocket message from PyQt or processing it:", e, "Raw data:", event.data);
        }
    };

    webSocket.onclose = (event) => {
        console.warn(`BG: WebSocket connection closed. Code: ${event.code}, Reason: "${event.reason}", Clean: ${event.wasClean}`);
        webSocket = null;
        connectionAttemptInProgress = false;
        broadcastWebSocketStatus("disconnected", PYQT_WEBSOCKET_URL);
        scheduleRetry();
    };

    webSocket.onerror = (error) => {
        console.error("BG: WebSocket error occurred. Ensure PyQt server is running.", error);
        try {
            console.error("BG: WebSocket error details:", JSON.stringify(error, Object.getOwnPropertyNames(error)));
        } catch (e) { /* Might fail if error is complex */ }
        // onclose معمولاً بعد از onerror فراخوانی می‌شود و scheduleRetry را انجام می‌دهد.
        // اما برای اطمینان، می‌توان وضعیت خطا را نیز به پاپ‌آپ ارسال کرد.
        broadcastWebSocketStatus("error", PYQT_WEBSOCKET_URL);
        // connectionAttemptInProgress در onclose ریست می‌شود.
    };
}

function scheduleRetry() {
    if (!webSocketRetryInterval) {
        console.log(`BG: Scheduling WebSocket connection retry in ${RETRY_INTERVAL_MS / 1000} seconds.`);
        webSocketRetryInterval = setInterval(() => {
            console.log("BG: Attempting scheduled WebSocket reconnection...");
            connectWebSocket();
        }, RETRY_INTERVAL_MS);
    } else {
        console.log("BG: WebSocket connection retry already scheduled.");
    }
}

function clearRetry() {
    if (webSocketRetryInterval) {
        console.log("BG: Clearing WebSocket retry interval.");
        clearInterval(webSocketRetryInterval);
        webSocketRetryInterval = null;
    }
}

function sendWebSocketMessageToPyQt(data) {
    console.debug("BG: Preparing to send message to PyQt. Type:", data?.type);
    if (webSocket && webSocket.readyState === WebSocket.OPEN) {
        try {
            const messageStr = JSON.stringify(data);
            webSocket.send(messageStr);
            let logDataPreview = { type: data.type, payload_keys: data.payload ? Object.keys(data.payload) : null };
            console.log("BG: Message sent to PyQt:", JSON.stringify(logDataPreview));
            return true;
        } catch (e) {
            console.error("BG: Error stringifying or sending message to PyQt:", e, "Data:", data);
            return false;
        }
    } else {
        console.warn("BG: WebSocket not open. Message to PyQt not sent. Type:", data?.type);
        return false;
    }
}

// تابع جدید برای ارسال وضعیت به پاپ‌آپ (جلوگیری از تکرار کد)
function broadcastWebSocketStatus(status, url) {
    try {
        chrome.runtime.sendMessage({
            action: "websocketStatusUpdateForPopup",
            status: status,
            url: url
        });
    } catch (e) {
        console.debug(`BG: Popup not open to send status: ${status}. Error: ${e.message}`);
    }
}

// تابع جدید برای ارسال اطلاعات چت فعال به پاپ‌آپ
function broadcastActiveChatInfo(chatInfo) {
    try {
        chrome.runtime.sendMessage({
            action: "activeChatUpdateForPopup",
            chatInfo: chatInfo
        });
    } catch (e) {
        console.debug(`BG: Popup not open to send activeChatUpdateForPopup. Error: ${e.message}`);
    }
}


// --- Communication with Content Script ---
async function sendToActiveTelegramContentScript(messagePayload, responseCallback) {
    console.log("BG: Preparing to send message to active Telegram content script. Action:", messagePayload?.action);
    // const storedData = await chrome.storage.local.get(TARGET_GROUP_URL_STORAGE_KEY);
    // const targetUrl = storedData[TARGET_GROUP_URL_STORAGE_KEY];
    // دیگر از targetUrl برای انتخاب تب استفاده نمی‌کنیم، بلکه به تب فعال تلگرام پیام می‌دهیم

    chrome.tabs.query({ url: ["*://web.telegram.org/k/*", "*://web.telegram.org/a/*", "*://web.telegram.org/z/*", "*://web.telegram.org/*"] }, (tabs) => {
        if (chrome.runtime.lastError) {
            console.error("BG: Error querying tabs:", chrome.runtime.lastError.message);
            if (responseCallback && typeof responseCallback === 'function') {
                responseCallback({ success: false, message: "Error querying tabs: " + chrome.runtime.lastError.message });
            }
            return;
        }

        if (!tabs || tabs.length === 0) {
            console.warn("BG: No matching Telegram tabs found.");
            if (responseCallback && typeof responseCallback === 'function') {
                responseCallback({ success: false, message: "No active Telegram tab found." });
            }
            return;
        }

        // پیدا کردن تب فعال در بین تب‌های تلگرام
        let activeTelegramTab = tabs.find(tab => tab.active && tab.id);

        if (!activeTelegramTab && tabs.length > 0 && tabs[0].id) {
            // اگر تب فعالی بین تب‌های تلگرام نبود، اولین تب تلگرام را انتخاب کن
            activeTelegramTab = tabs[0];
            console.debug("BG: No active Telegram tab found, using the first one:", activeTelegramTab.url);
        }


        if (!activeTelegramTab || !activeTelegramTab.id) {
            console.warn("BG: No suitable Telegram tab found to send message:", messagePayload.action);
            if (responseCallback && typeof responseCallback === 'function') {
                responseCallback({ success: false, message: "No suitable Telegram tab found." });
            }
            return;
        }

        console.log(`BG: Sending message (Action: ${messagePayload.action}) to Tab ID: ${activeTelegramTab.id}, URL: ${activeTelegramTab.url}`);

        chrome.tabs.sendMessage(activeTelegramTab.id, messagePayload, (response) => {
            const message = `Response callback executed for action ${messagePayload.action}.`;
            if (chrome.runtime.lastError) {
                console.error(`BG: ${message} Error: ${chrome.runtime.lastError.message}`);
                if (responseCallback && typeof responseCallback === 'function') {
                    responseCallback({ success: false, error: chrome.runtime.lastError.message, original_request_id: messagePayload.payload?.request_id });
                }
            } else {
                console.log(`BG: ${message} Response:`, response);
                if (responseCallback && typeof responseCallback === 'function') {
                    responseCallback(response);
                }
            }
        });
    });
}

function notifyContentScriptsOfUrlChange(newUrl) { // این تابع در صورتی که هنوز از TARGET_GROUP_URL_STORAGE_KEY استفاده می‌کنید، کاربرد دارد
    console.log("BG: Notifying content scripts of target URL change:", newUrl);
    chrome.tabs.query({ url: ["*://web.telegram.org/k/*", "*://web.telegram.org/a/*", "*://web.telegram.org/z/*", "*://web.telegram.org/*"] }, (tabs) => {
        if (chrome.runtime.lastError) {
            console.warn("BG: Error querying tabs for URL change notification:", chrome.runtime.lastError.message);
            return;
        }
        tabs.forEach(tab => {
            if (tab.id) {
                chrome.tabs.sendMessage(tab.id, {
                    action: "targetUrlChangedByPyQt", // یا هر اکشن مناسب دیگر
                    newUrl: newUrl
                }, response => {
                    if (chrome.runtime.lastError) {
                        // console.debug(`BG: Error notifying tab ${tab.id} of URL change: ${chrome.runtime.lastError.message}`);
                    }
                });
            }
        });
    });
}

async function notifyPyQtAboutActiveChat() {
    console.log("BG: Requesting active chat info from content script for PyQt...");
    sendToActiveTelegramContentScript({ action: "requestActiveChatInfoForPyQt" }, (response) => { // اکشنی که content_script برای آن طراحی شده
        if (chrome.runtime.lastError) {
            console.error(`BG: Error receiving response from content script for requestActiveChatInfoForPyQt: ${chrome.runtime.lastError.message}`);
            lastActiveChatInfo = null; // ریست کردن در صورت خطا
        } else if (response && response.success && response.chatInfo) {
            console.log("BG: Received active chat info from content script for PyQt:", response.chatInfo);
            lastActiveChatInfo = response.chatInfo; // ذخیره اطلاعات چت
            sendWebSocketMessageToPyQt({
                type: "active_chat_changed", // مطابق با قرارداد با PyQt
                payload: { chatInfo: response.chatInfo }
            });
        } else {
            console.warn("BG: Failed to get active chat info from content script for PyQt. Response:", response);
            lastActiveChatInfo = null; // ریست کردن اگر اطلاعات معتبر نباشد
        }
        // در هر صورت (موفقیت، شکست یا عدم اطلاعات)، وضعیت را به پاپ‌آپ هم اطلاع بده
        broadcastActiveChatInfo(lastActiveChatInfo);
    });
}


// --- Message Listener (from popup.js and content_script.js) ---
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    console.log("BG: Message received.", "Action:", request?.action, "From:", sender?.tab ? `Tab(${sender.tab.id}, URL: ${sender.tab.url})` : "Extension (popup or self)");
    try {
        console.debug("BG: Full message:", JSON.stringify(request, (key, value) => {
            if (typeof value === 'string' && value.length > 100) {
                return value.substring(0, 100) + "...(truncated)";
            }
            return value;
        }, 2));
    } catch (e) { console.warn("BG: Could not stringify request for debug log.", e) }

    const action = request?.action;
    const payload = request?.payload;

    switch (action) {
        // --- Messages from Popup ---
        case "getWebSocketStatusForPopup":
            console.log("BG: Handling 'getWebSocketStatusForPopup' for popup.");
            sendResponse({
                status: webSocket && webSocket.readyState === WebSocket.OPEN ? "connected" : (webSocket && webSocket.readyState === WebSocket.CONNECTING ? "connecting" : (connectionAttemptInProgress ? "connecting" : "disconnected")),
                url: PYQT_WEBSOCKET_URL
            });
            return false; // Sync response

        case "getActiveChatInfoForPopup": // درخواست جدید از پاپ‌آپ
            console.log("BG: Handling 'getActiveChatInfoForPopup' for popup.");
            sendResponse({ chatInfo: lastActiveChatInfo });
            // اگر می‌خواهید مطمئن شوید همیشه آخرین اطلاعات از content script گرفته می‌شود، می‌توانید اینجا notifyPyQtAboutActiveChat را صدا بزنید
            // و پاپ‌آپ منتظر broadcastActiveChatInfo بماند، اما این sendResponse را آسنکرون می‌کند.
            // برای سادگی، فعلا آخرین اطلاعات ذخیره شده را برمی‌گردانیم.
            return false; // Sync response

        // اگر هنوز از storeTargetGroupUrlFromPopup و getTargetGroupUrlForPopup استفاده می‌کنید، آنها را اینجا نگه دارید
        // case "storeTargetGroupUrlFromPopup": ... return true;
        // case "getTargetGroupUrlForPopup": ... return true;


        // --- Messages from Content Script (telegram_content.js) ---
        case "active_chat_info_to_pyqt": // این نام را برای وضوح حفظ می‌کنیم
            console.log("BG: Handling 'active_chat_info_to_pyqt' (active chat update) from content script.");
            if (payload && payload.chatInfo) {
                lastActiveChatInfo = payload.chatInfo; // به‌روزرسانی متغیر سراسری
                console.log("BG: Forwarding active chat info to PyQt:", payload.chatInfo);
                sendWebSocketMessageToPyQt({
                    type: "active_chat_changed", // مطابق با قرارداد با PyQt
                    payload: { chatInfo: payload.chatInfo }
                });
                broadcastActiveChatInfo(lastActiveChatInfo); // اطلاع‌رسانی به پاپ‌آپ
                sendResponse({ success: true, message: "Active chat info processed." });
            } else {
                console.warn("BG: Invalid payload for 'active_chat_info_to_pyqt'.");
                lastActiveChatInfo = null; // ریست کردن
                broadcastActiveChatInfo(null); // اطلاع‌رسانی به پاپ‌آپ
                sendResponse({ success: false, error: "No chatInfo in payload" });
            }
            return false; // Sync response

        case "new_message_to_pyqt": // این نام را برای وضوح حفظ می‌کنیم
            console.log("BG: Handling 'new_message_to_pyqt' (new message) from content script.");
            if (payload) { // payload باید حاوی messageData باشد
                console.log("BG: Forwarding new message data to PyQt.");
                sendWebSocketMessageToPyQt({
                    type: "new_telegram_message", // مطابق با قرارداد با PyQt
                    payload: payload // ارسال مستقیم messageData
                });
                sendResponse({ success: true, message: "New message processed." });
            } else {
                console.warn("BG: Invalid payload for 'new_message_to_pyqt'.");
                sendResponse({ success: false, error: "No messageData in payload" });
            }
            return false; // Sync response

        case "chat_switch_feedback_to_pyqt": // بازخورد از content_script پس از تغییر چت
            console.log("BG: Handling 'chat_switch_feedback_to_pyqt' from content script.");
            if (payload && payload.original_request_id) {
                 console.log("BG: Forwarding chat switch feedback to PyQt:", payload);
                 sendWebSocketMessageToPyQt({
                    type: "chat_switch_status_to_pyqt", // اکشنی که PyQt منتظر آن است
                    payload: payload // شامل success, original_request_id, message
                 });
                 sendResponse({ success: true, message: "Chat switch feedback processed."});
            } else {
                 console.warn("BG: Invalid payload for 'chat_switch_feedback_to_pyqt'. Missing original_request_id.");
                 sendResponse({ success: false, error: "Invalid payload for chat_switch_feedback_to_pyqt." });
            }
            return false; // Sync response

        default:
            console.warn("BG: Received unknown action in message listener:", action, "Payload:", payload);
            // sendResponse({ success: false, error: `Unknown action: ${action}` }); // پاسخ پیش‌فرض اختیاری
            return false; // Indicate no async response planned unless `return true` was used above
    }
    // اگر sendResponse به صورت همزمان (sync) فراخوانی شده باشد، نباید true برگردانیم.
    // اگر sendResponse به صورت آسنکرون (async) فراخوانی خواهد شد (با return true)، این بخش نادیده گرفته می‌شود.
});


// --- Lifecycle Events ---
chrome.runtime.onStartup.addListener(() => {
    console.log("BG: chrome.runtime.onStartup event detected.");
    connectWebSocket();
});

chrome.runtime.onInstalled.addListener(async (details) => {
    console.log(`BG: chrome.runtime.onInstalled event. Reason: ${details.reason}. Previous Version: ${details.previousVersion}. Current Version: ${chrome.runtime.getManifest().version}`);
    connectWebSocket();
    if (details.reason === "update") {
        // اگر از TARGET_GROUP_URL_STORAGE_KEY هنوز استفاده می‌کنید:
        // try {
        //     const result = await chrome.storage.local.get(TARGET_GROUP_URL_STORAGE_KEY);
        //     if (chrome.runtime.lastError) { throw new Error(chrome.runtime.lastError.message); }
        //     if (result && result[TARGET_GROUP_URL_STORAGE_KEY]) {
        //         console.log("BG: Notifying content scripts of existing target URL after update.");
        //         notifyContentScriptsOfUrlChange(result[TARGET_GROUP_URL_STORAGE_KEY]);
        //     }
        // } catch (e) {
        //     console.error("BG: Error checking/notifying target URL after update:", e);
        // }
    }
});

// Initial connection attempt when the service worker starts
// or if the service worker restarts.
connectWebSocket();

// نگه داشتن service worker فعال (در صورت نیاز شدید و برای Manifest V3)
// این تکنیک باید با احتیاط استفاده شود.
/*
let lifeline;

keepAlive();

chrome.runtime.onConnect.addListener(port => {
  if (port.name === 'keepAlive') {
    lifeline = port;
    setTimeout(keepAliveForced, 295e3); // 5 minutes minus 5 seconds
    port.onDisconnect.addListener(keepAliveForced);
  }
});

function keepAliveForced() {
  lifeline?.disconnect();
  lifeline = null;
  keepAlive();
}

async function keepAlive() {
  if (lifeline) return;
  for (const tab of await chrome.tabs.query({ url: '<all_urls>' })) {
    try {
      await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        function: () => chrome.runtime.connect({ name: 'keepAlive' }),
      });
      chrome.tabs.onUpdated.removeListener(retryOnTabUpdate);
      return;
    } catch (e) {}
  }
  chrome.tabs.onUpdated.addListener(retryOnTabUpdate);
}

async function retryOnTabUpdate(tabId, info, tab) {
  if (info.url && /^(file|http|https):/.test(info.url)) {
    keepAlive();
  }
}
*/
console.log("BG: End of background script initialization.");