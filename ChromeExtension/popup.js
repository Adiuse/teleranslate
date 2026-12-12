// ChromeExtension/popup.js
document.addEventListener('DOMContentLoaded', function () {
    console.log("Popup DOMContentLoaded");
    const wsStatusDiv = document.getElementById('wsStatus');
    const activeChatDisplayDiv = document.getElementById('activeChatDisplay');

    function updateWsStatus(status, url) {
        if (wsStatusDiv) {
            let statusText = "نامشخص";
            let statusClass = "info";

            switch (status) {
                case 'connected':
                    statusText = "متصل";
                    statusClass = 'success';
                    break;
                case 'connecting':
                    statusText = "در حال اتصال...";
                    statusClass = 'info';
                    break;
                case 'disconnected':
                    statusText = "قطع";
                    statusClass = 'error';
                    break;
                case 'error':
                    statusText = "خطا در اتصال";
                    statusClass = 'error';
                    break;
                default:
                    if (typeof status === 'string' && status.startsWith("خطا")) {
                         statusText = status; // نمایش پیام خطای کامل از background
                         statusClass = 'error';
                    } else if (status) {
                        statusText = status; // برای پیام‌های دیگر
                    }
            }
            // استفاده از innerHTML برای رندر کردن تگ span یا هر HTML دیگر
            wsStatusDiv.innerHTML = `<strong class="${statusClass}">${statusText}</strong> (به ${url || 'N/A'})`;
            // برای اطمینان از حذف کلاس‌های دیگر و اعمال کلاس صحیح
            wsStatusDiv.className = ''; // Reset classes
            wsStatusDiv.classList.add(statusClass);
        }
    }

    function updateActiveChat(chatInfo) {
        if (activeChatDisplayDiv) {
            if (chatInfo && chatInfo.id && chatInfo.title) {
                activeChatDisplayDiv.innerHTML = `عنوان: <strong>${chatInfo.title}</strong> <br> نوع: ${chatInfo.type || 'ناشناخته'} (ID: ${chatInfo.id})`;
                activeChatDisplayDiv.className = 'success'; // یا یک کلاس مشخص‌تر
            } else {
                activeChatDisplayDiv.textContent = "هیچ چتی در تلگرام وب شناسایی نشده یا اطلاعات آن هنوز به افزونه نرسیده است.";
                activeChatDisplayDiv.className = 'info';
            }
        }
    }

    // --- ارتباط با background.js ---
    if (chrome.runtime && chrome.runtime.sendMessage) {
        // 1. درخواست وضعیت اولیه WebSocket
        chrome.runtime.sendMessage({ action: "getWebSocketStatusForPopup" }, (response) => {
            if (chrome.runtime.lastError) {
                console.error("Popup: Error getting initial WebSocket status:", chrome.runtime.lastError.message);
                updateWsStatus(`خطا: ${chrome.runtime.lastError.message}`);
                return;
            }
            if (response) {
                console.log("Popup: Initial WebSocket status received:", response);
                updateWsStatus(response.status, response.url);
            } else {
                updateWsStatus("پاسخی برای وضعیت WebSocket از background.js دریافت نشد.");
            }
        });

        // 2. درخواست اطلاعات اولیه چت فعال
        chrome.runtime.sendMessage({ action: "getActiveChatInfoForPopup" }, (response) => {
            if (chrome.runtime.lastError) {
                console.error("Popup: Error getting initial active chat info:", chrome.runtime.lastError.message);
                updateActiveChat(null);
                return;
            }
            if (response) { // response می‌تواند { chatInfo: null } باشد
                console.log("Popup: Initial active chat info received:", response);
                updateActiveChat(response.chatInfo);
            } else {
                 console.warn("Popup: No response for getActiveChatInfoForPopup.");
                updateActiveChat(null);
            }
        });

    } else {
        // اگر chrome.runtime در دسترس نباشد (مثلاً در تست‌های خارج از افزونه)
        updateWsStatus("خطا: API افزونه در دسترس نیست.");
        updateActiveChat(null);
        console.error("Popup: chrome.runtime.sendMessage is not available.");
    }

    // 3. شنونده برای به‌روزرسانی‌های بعدی از background.js
    if (chrome.runtime && chrome.runtime.onMessage) {
        chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
            console.log("Popup: Message received from background:", request);
            if (request.action === "websocketStatusUpdateForPopup") {
                updateWsStatus(request.status, request.url);
            } else if (request.action === "activeChatUpdateForPopup") {
                updateActiveChat(request.chatInfo);
            }
            // اگر پیام‌های دیگری برای پاپ‌آپ دارید، اینجا اضافه کنید

            // sendResponse را فقط در صورتی فراخوانی کنید که background منتظر پاسخ باشد.
            // در این سناریو، پاپ‌آپ فقط گیرنده است.
            return false; // نشان می‌دهد که پاسخی به صورت آسنکرون ارسال نخواهد شد.
        });
    }
});