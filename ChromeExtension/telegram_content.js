// telegram_content.js (v0.7.2 - Added More Logging)
console.log("CS: Telegram Translator Content Script (v0.7.2) loaded.");

let currentTargetGroupUrl = null;
let processedMessageGUMIDs = new Set(); // برای پیام‌های ورودی استخراج شده
let activeChatInfo = null; // {id, title, url, type}
let messageObserver = null;
let mainChatAreaObserver = null;
let currentMessageListElement = null;

const MAX_INITIAL_MESSAGES_FROM_DOM = 50; // محدودیت برای اسکن اولیه
const TARGET_GROUP_URL_STORAGE_KEY_CS = 'targetGroupUrl_v3'; // Ensure this matches background.js


// تابع کمکی برای تبدیل blob URL به base64 data URL
async function blobUrlToBase64(blobUrl) {
    if (!blobUrl || !blobUrl.startsWith('blob:')) {
        return null;
    }
    console.debug("CS_BLOB: Attempting to convert blob URL:", blobUrl.substring(0, 100));
    try {
        const response = await fetch(blobUrl);
        const blob = await response.blob();
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onloadend = () => {
                console.debug("CS_BLOB: Blob URL converted successfully.");
                resolve(reader.result);
            };
            reader.onerror = (error) => {
                 console.error("CS_BLOB: FileReader error:", error);
                 reject(error);
            }
            reader.readAsDataURL(blob);
        });
    } catch (error) {
        console.error("CS_BLOB: Error fetching or converting blob URL:", error, blobUrl);
        return null;
    }
}

function generateGUMID(messageElement, chatId) {
    // Add basic logging if needed, but seems stable. Keep as is for now.
    const domMsgId = messageElement.closest('.bubble.message[data-mid]')?.dataset.mid;
    if (domMsgId) {
        return `${chatId}_${domMsgId}`;
    }
    const textContent = messageElement.querySelector('.message, .text-content, .MediaText, .translatable-message')?.innerText?.substring(0, 50) || '';
    const timeElement = messageElement.querySelector('.message-date .time');
    let timeStr = Date.now().toString().slice(-5);
    if (timeElement && timeElement.dataset.timestamp) timeStr = timeElement.dataset.timestamp;
    else if (timeElement && timeElement.innerText) timeStr = timeElement.innerText.replace(":", "").trim();

    let hash = 0;
    const idContent = textContent + timeStr + getSender(messageElement.closest('.bubble.message'));
    for (let i = 0; i < idContent.length; i++) { hash = ((hash << 5) - hash) + idContent.charCodeAt(i); hash |= 0; }
    return `${chatId}_hash_${Math.abs(hash).toString(16)}`;
}

function getSender(messageElementContainer) {
    // Add basic logging if needed
    const senderElement = messageElementContainer?.querySelector('.PersonTitle > span, .from_name > span, .user-name > span, .title > span');
    if (senderElement) return senderElement.innerText.trim();
    const fallbackSender = messageElementContainer?.querySelector('.PersonTitle, .from_name, .user-name, .title');
    const sender = fallbackSender ? fallbackSender.innerText.trim() : "Unknown";
    // console.debug("CS_SENDER: Sender found:", sender);
    return sender;
}

function getTimestamp(messageElementContainer) {
    // Add basic logging if needed
    const timeElement = messageElementContainer?.querySelector('.message-date .time[data-timestamp]');
    if (timeElement && timeElement.dataset.timestamp) {
        return new Date(parseInt(timeElement.dataset.timestamp) * 1000).toISOString();
    }
    // console.debug("CS_TIMESTAMP: Using current time as fallback.");
    return new Date().toISOString(); // Fallback
}

function detectLanguage(text) {
    if (!text) return "unknown";
    if (/[\u0600-\u06FF]/.test(text)) return "fa";
    if (/[a-zA-Z]/.test(text)) return "en";
    return "unknown";
}

/**
 * Retrieves information about the currently active chat.
 * Includes refined chat type detection logic as per user feedback.
 */
function getCurrentChatInfo() {
    console.debug("CS_CHATINFO: Attempting to get current chat info...");
    let type = "unknown"; // Initialize type
    let id = null; // Initialize id
    let title = "چت ناشناس";

    const currentUrl = window.location.href;
    const fragmentId = window.location.hash.substring(1); // e.g., -123456789, 123456789, @username
    console.debug(`CS_CHATINFO: URL=${currentUrl}, Fragment=${fragmentId}`);

    // --- Primary logic for chat type determination based on fragmentId and folder tabs ---
    if (fragmentId) {
        if (fragmentId.startsWith('-')) {
            type = "group";
            console.debug("CS_CHATINFO: Type detected as 'group' (negative fragment).");
        } else if (/^\d+$/.test(fragmentId)) { // Positive numbers
            type = "user";
            console.debug("CS_CHATINFO: Type detected as 'user' (positive numeric fragment).");
        } else if (fragmentId.startsWith('@')) { // Username
             console.debug("CS_CHATINFO: Fragment starts with '@'. Checking folder tabs...");
            const activeFolderTabEl = document.querySelector('#folders-tabs > div.menu-horizontal-div-item.rp.active > span > span');
            if (activeFolderTabEl && activeFolderTabEl.innerText) {
                const activeTabText = activeFolderTabEl.innerText.toLowerCase();
                 console.debug(`CS_CHATINFO: Active folder tab text: '${activeTabText}'`);
                if (activeTabText.includes("channels")) {
                    type = "channel";
                    console.debug("CS_CHATINFO: Type detected as 'channel' (@ fragment, 'channels' tab).");
                } else if (activeTabText.includes("personal")) {
                    type = "user";
                    console.debug("CS_CHATINFO: Type detected as 'user' (@ fragment, 'personal' tab).");
                } else {
                    type = "user"; // Default for @-mentions if folder tab doesn't clarify
                    console.debug("CS_CHATINFO: Type defaulted to 'user' (@ fragment, ambiguous/other tab).");
                }
            } else {
                type = "user"; // Default to "user" for @-mentions if folder tab info is not available.
                 console.debug("CS_CHATINFO: Type defaulted to 'user' (@ fragment, no active folder tab found).");
            }
        } else {
             console.debug("CS_CHATINFO: Fragment ID format not recognized for type detection:", fragmentId);
        }
    } else {
        console.debug("CS_CHATINFO: No fragment ID found in URL hash.");
    }
    // --- End of primary type determination ---

    // --- ID Extraction & Title ---
    console.debug("CS_CHATINFO: Attempting to extract title...");
    const chatHeaderTitleEl = document.querySelector('.chat-header-title > span, .peer-title > span, .chat-info-container .peer-title > span');
    if (chatHeaderTitleEl) {
        title = chatHeaderTitleEl.innerText.trim();
        console.debug(`CS_CHATINFO: Title found: '${title}'`);
    } else {
        console.warn("CS_CHATINFO: Chat title element not found.");
    }

    console.debug("CS_CHATINFO: Attempting to extract ID from URL patterns...");
    const matchK = currentUrl.match(/k\/#(@\w+|-?\d+)/);
    const matchA = currentUrl.match(/a\/#(-?\d+)/);
    const matchZ = currentUrl.match(/z\/#(-?\d+)/);

    if (matchK && matchK[1]) {
        id = matchK[1];
         console.debug(`CS_CHATINFO: ID found from /k/ pattern: '${id}'`);
    } else if (matchA && matchA[1]) {
        id = matchA[1];
         console.debug(`CS_CHATINFO: ID found from /a/ pattern: '${id}'`);
    } else if (matchZ && matchZ[1]) {
        id = matchZ[1];
         console.debug(`CS_CHATINFO: ID found from /z/ pattern: '${id}'`);
    } else {
         console.debug("CS_CHATINFO: ID not found in specific /k/, /a/, /z/ patterns.");
    }

    // Fallback ID assignment if not extracted from specific URL patterns
    if (!id) {
         console.debug("CS_CHATINFO: Using fragmentId or generated ID as fallback.");
        id = fragmentId || "chat_" + title.replace(/\s+/g, '_').substring(0, 15);
        console.debug(`CS_CHATINFO: Fallback ID assigned: '${id}'`);
    }

    // --- Final fallback for 'type' determination ---
    if (type === "unknown" && id) {
         console.debug(`CS_CHATINFO: Type is still 'unknown'. Performing fallback type detection based on ID '${id}'...`);
        const idStr = id.toString();
        if (idStr.startsWith('-')) {
            type = "group";
            console.debug("CS_CHATINFO: Fallback type detected as 'group' (negative ID).");
        } else if (/^\d+$/.test(idStr)) {
            type = "user";
             console.debug("CS_CHATINFO: Fallback type detected as 'user' (numeric ID).");
        } else if (idStr.startsWith('@')) {
            type = "user"; // Default for @ if still unknown.
             console.debug("CS_CHATINFO: Fallback type detected as 'user' (@ ID).");
        } else {
             console.warn(`CS_CHATINFO: Fallback type detection failed for ID: '${id}'`);
        }
    }

     const finalChatInfo = { id, title, url: currentUrl, type };
     console.debug("CS_CHATINFO: Final determined chat info:", JSON.stringify(finalChatInfo));
     return finalChatInfo;
}


function notifyBackgroundOfActiveChat(newChatInfo) {
    console.debug("CS: Entered notifyBackgroundOfActiveChat");
    if (!newChatInfo || !newChatInfo.id) {
        console.warn("CS: Cannot notify background, newChatInfo is invalid:", newChatInfo);
        return;
    }

    const hasChanged = !activeChatInfo ||
                       activeChatInfo.id !== newChatInfo.id ||
                       activeChatInfo.url !== newChatInfo.url ||
                       activeChatInfo.type !== newChatInfo.type;

    console.debug(`CS: Checking if chat info changed. Has changed: ${hasChanged}. Previous:`, activeChatInfo, "New:", newChatInfo);

    if (hasChanged) {
        console.log("CS: Active chat changed. New Info:", JSON.stringify(newChatInfo, null, 2));
        activeChatInfo = newChatInfo; // Update the global activeChatInfo

        console.log("CS: Sending 'active_chat_info_to_pyqt' message to background...");
        chrome.runtime.sendMessage({
            action: "active_chat_info_to_pyqt",
            payload: { chatInfo: activeChatInfo }
        }, (response) => {
            // Check lastError *first*
             if (chrome.runtime.lastError) {
                console.error("CS: Error sending active_chat_info to background:", chrome.runtime.lastError.message);
                // Handle error appropriately, maybe retry?
             } else if (response && response.success) {
                 console.log("CS: Background script acknowledged active_chat_info.");
                 // Only clear processed messages if background confirms receipt and chat has changed
                 processedMessageGUMIDs.clear();
                 console.log("CS: Processed message GUMIDs cleared.");
                 // Initial scan is useful here if the observer wasn't running or needs refresh
                 if (currentMessageListElement) {
                     console.log("CS: Triggering initial message scan after chat change confirmation.");
                     scanInitialMessages(currentMessageListElement);
                 }
             } else {
                 console.error("CS: Background script did not acknowledge active_chat_info successfully. Response:", response);
             }
        });

    } else {
        console.debug("CS: Chat info has not changed significantly. No update sent to background.");
    }
}


async function processSingleMessageElement(messageContentElement, isInitialScan = false) {
    console.debug("CS_MSG_PROC: Entered processSingleMessageElement. InitialScan:", isInitialScan);

    if (!currentTargetGroupUrl) {
         console.debug("CS_MSG_PROC: Skipping message processing - currentTargetGroupUrl not set.");
         // We might still want to process messages even if target URL isn't set,
         // depending on whether the app should work for *any* chat or only the target one.
         // For now, keeping the original logic. Revisit if needed.
         // return;
    }
    if (currentTargetGroupUrl && !isCurrentTabTargetGroup()) {
         console.debug("CS_MSG_PROC: Skipping message processing - not in target group/chat.");
         return;
    }

    if (!activeChatInfo || !activeChatInfo.id) {
        console.warn("CS_MSG_PROC: Skipping message processing - active chat info not available.");
        return;
    }

    const messageContainer = messageContentElement?.closest('.bubble.message');
    if (!messageContainer) {
         console.debug("CS_MSG_PROC: Skipping - could not find parent message container (.bubble.message). Element:", messageContentElement);
         return;
    }

    const gumid = generateGUMID(messageContainer, activeChatInfo.id);
     console.debug(`CS_MSG_PROC: Generated GUMID: ${gumid}`);

    if (processedMessageGUMIDs.has(gumid) && !isInitialScan) {
         console.debug(`CS_MSG_PROC: Skipping GUMID ${gumid} - already processed.`);
         return;
    }

    const isOutgoing = messageContainer.classList.contains('outgoing');
    if (isOutgoing) {
      if (!processedMessageGUMIDs.has(gumid)) {
          processedMessageGUMIDs.add(gumid);
          console.debug(`CS_MSG_PROC: Skipping outgoing message ${gumid} and adding to processed set.`);
      }
      return;
    }
     console.debug(`CS_MSG_PROC: Processing incoming message ${gumid}.`);

    let imageDataUrl = null;
    const imageElement = messageContainer.querySelector('.attachment.media-container img.media-photo, .message-photo img, .MediaInteractive img, .media-viewer-wrapper img, img.photo-media');

    if (imageElement && imageElement.src) {
         console.debug(`CS_MSG_PROC: Found image element with src: ${imageElement.src.substring(0,100)}`);
        if (imageElement.src.startsWith('blob:')) {
             console.debug(`CS_MSG_PROC: Image source is a blob URL. Converting...`);
             imageDataUrl = await blobUrlToBase64(imageElement.src);
             console.debug(`CS_MSG_PROC: Blob conversion result length: ${imageDataUrl ? imageDataUrl.length : 'null'}`);
        } else if (imageElement.src.startsWith('data:')) {
            imageDataUrl = imageElement.src;
            console.debug(`CS_MSG_PROC: Image source is a data URL. Length: ${imageDataUrl.length}`);
        } else {
             console.debug(`CS_MSG_PROC: Image source is a regular URL (not blob/data): ${imageElement.src.substring(0,100)}`);
             // Optionally handle regular image URLs if needed, e.g., send URL directly?
             // For now, we only handle blob/data URLs as per original logic.
        }
    } else {
         console.debug(`CS_MSG_PROC: No image element found or src is empty.`);
    }

    let textElement = messageContainer.querySelector('.translatable-message .text-content, .translatable-message, .message > .text-content, .MediaText > .text-content, .MediaText');
    if (!textElement) {
        // Fallback selector
        textElement = messageContainer.querySelector('.message, .text-content');
    }
    const text = textElement ? textElement.innerText.trim() : null;
    console.debug(`CS_MSG_PROC: Extracted text: "${text ? text.substring(0, 50)+'...' : 'null'}"`);

    if ((!text || text.length < 1) && !imageDataUrl) {
        if (!processedMessageGUMIDs.has(gumid)) processedMessageGUMIDs.add(gumid);
         console.debug(`CS_MSG_PROC: Skipping message ${gumid} - no text or image found. Added to processed set.`);
        return;
    }

    const messageData = {
        gumid: gumid,
        chat_id: activeChatInfo.id,
        chat_title: activeChatInfo.title,
        chat_type: activeChatInfo.type,
        sender: getSender(messageContainer),
        message_text: text,
        image_data_url: imageDataUrl,
        direction: "incoming",
        timestamp: getTimestamp(messageContainer),
        source_lang: detectLanguage(text),
        target_lang: "fa" // Assuming target is always fa for incoming? Should be configurable?
    };

    // Refined skip conditions - might need adjustment based on requirements
    if (!messageData.image_data_url && (!text || text.length < 2) && (messageData.source_lang === "unknown" || messageData.source_lang === messageData.target_lang)) {
        if (!processedMessageGUMIDs.has(gumid)) processedMessageGUMIDs.add(gumid);
        console.debug(`CS_MSG_PROC: Skipping message ${gumid} based on refined conditions (short text, no image, same/unknown lang). Added to processed set.`);
        return;
    }

    console.log(`CS_MSG_PROC: Extracted incoming message for PyQt (GUMID: ${messageData.gumid}, Type: ${messageData.chat_type}):`,
        `Text: ${messageData.message_text ? messageData.message_text.substring(0,30)+'...' : 'None'}`,
        `Image: ${messageData.image_data_url ? `Yes (len: ${messageData.image_data_url.length})` : 'No'}`
    );

    console.log("CS_MSG_PROC: Sending 'new_message_to_pyqt' to background...");
    chrome.runtime.sendMessage(
        { action: "new_message_to_pyqt", payload: { messageData: messageData } },
        (response) => {
             if (chrome.runtime.lastError) {
                console.error("CS_MSG_PROC: Error sending new_message to background:", chrome.runtime.lastError.message, "GUMID:", gumid);
                return; // Don't add to processed if sending failed
             }
            if (response && response.success) {
                console.log(`CS_MSG_PROC: Background acknowledged new_message for GUMID ${gumid}. Adding to processed set.`);
                processedMessageGUMIDs.add(gumid);
            } else {
                console.error("CS_MSG_PROC: Failed to send new message to background script. Response:", response, "GUMID:", gumid);
            }
        }
    );
}


function scanInitialMessages(targetNode) {
    console.debug("CS_SCAN: Starting initial message scan...");
    if (!isCurrentTabTargetGroup() && currentTargetGroupUrl) { // Allow scan even if target URL isn't set? Maybe not.
        console.debug("CS_SCAN: Skipping initial scan - not in target group.");
        // return;
    }
    if (!activeChatInfo) {
        console.warn("CS_SCAN: Skipping initial scan - active chat info not available.");
        return;
    }
    console.log(`CS_SCAN: Scanning initial messages for chat: ${activeChatInfo.title} (Type: ${activeChatInfo.type})`);
    // Refined selector to better target message content wrappers
    const existingMessageContents = Array.from(targetNode.querySelectorAll('.bubble-content-wrapper, .message-content-wrapper')); // Removed .message-reactions-wrapper
    const messagesToScan = existingMessageContents.slice(-MAX_INITIAL_MESSAGES_FROM_DOM);
    console.debug(`CS_SCAN: Found ${existingMessageContents.length} potential message contents, scanning last ${messagesToScan.length}.`);
    messagesToScan.forEach(el => {
        // messageContentElement is already the wrapper, pass it directly
        processSingleMessageElement(el, true);
    });
    console.log(`CS_SCAN: Finished scanning ${messagesToScan.length} initial messages.`);
}

function initMessageObserver(targetNode) {
     console.debug("CS_OBSERVER: Initializing message observer on target:", targetNode);
    if (messageObserver) {
         console.debug("CS_OBSERVER: Disconnecting previous message observer.");
         messageObserver.disconnect();
    }
    messageObserver = new MutationObserver(mutations => {
         console.debug(`CS_OBSERVER: Mutation observed (${mutations.length} mutations).`);
         if (!isCurrentTabTargetGroup() && currentTargetGroupUrl) {
            // console.debug("CS_OBSERVER: Skipping mutation processing - not in target group.");
            // return;
         }
         if (!activeChatInfo) {
             console.warn("CS_OBSERVER: Skipping mutation processing - active chat info not available.");
             return;
         }

        mutations.forEach(mutation => {
            if (mutation.addedNodes && mutation.addedNodes.length > 0) {
                 console.debug(`CS_OBSERVER: ${mutation.addedNodes.length} nodes added.`);
                mutation.addedNodes.forEach(node => {
                    if (node.nodeType === Node.ELEMENT_NODE) {
                        // Check if the added node itself is a message bubble
                        if (node.matches && node.matches('.bubble.message')) {
                             console.debug("CS_OBSERVER: Added node is a message bubble. Processing...");
                             // Find the content wrapper within the bubble
                             const contentWrapper = node.querySelector('.bubble-content-wrapper, .message-content-wrapper');
                             if (contentWrapper) {
                                 processSingleMessageElement(contentWrapper);
                             } else {
                                 console.warn("CS_OBSERVER: Could not find content wrapper in added message bubble:", node);
                             }
                        } else {
                            // Check if the added node contains message bubbles
                             // Use a more specific selector for content wrappers inside bubbles
                            const contentWrappers = node.querySelectorAll('.bubble.message .bubble-content-wrapper, .bubble.message .message-content-wrapper');
                            if (contentWrappers.length > 0) {
                                 console.debug(`CS_OBSERVER: Added node contains ${contentWrappers.length} message content wrappers. Processing...`);
                                 contentWrappers.forEach(wrapper => processSingleMessageElement(wrapper));
                            }
                        }
                    }
                });
            }
        });
    });
    messageObserver.observe(targetNode, { childList: true, subtree: true });
    console.log("CS_OBSERVER: Message observer started on:", targetNode);
    // Scan initial messages *after* observer is attached
    scanInitialMessages(targetNode);
}

function findAndObserveChatMessages() {
    console.debug("CS: Running findAndObserveChatMessages...");
    const newChatInfo = getCurrentChatInfo(); // Get latest info
    notifyBackgroundOfActiveChat(newChatInfo); // Notify if changed (this also updates global activeChatInfo)

    // Check target group condition *after* potentially updating activeChatInfo
    if (!isCurrentTabTargetGroup() && currentTargetGroupUrl) {
        console.debug("CS: Not in target group. Disconnecting message observer if active.");
        if (messageObserver) messageObserver.disconnect();
        currentMessageListElement = null;
        return;
    }
     if (!activeChatInfo) {
         console.warn("CS: Active chat info not available. Cannot observe messages.");
         if (messageObserver) messageObserver.disconnect();
         currentMessageListElement = null;
         return;
     }

    // Try to find the container for messages
    const chatMessagesContainerSelectors = [
        // '.chat-history .Transition_inner-wrapper', // Often too broad or dynamic
        // '.bubbles_list ul', // Might not exist or be specific enough
        'div.messages-container div.bubbles-inner', // Seems promising
        'div.MessageList > div.MessageList-bubbles', // Another common pattern
        // Add more specific selectors based on inspection if needed
        '.chat-history > .Transition > .Transition_inner > div', // More specific version of first one
        '#message-list .bubbles-inner' // Using ID if available
    ];
    let foundElement = null;
    for (const selector of chatMessagesContainerSelectors) {
         console.debug(`CS: Trying selector for message list: "${selector}"`);
        foundElement = document.querySelector(selector);
        if (foundElement) {
             console.debug(`CS: Found message list element with selector: "${selector}"`, foundElement);
             break;
        }
    }

    if (foundElement) {
        if (currentMessageListElement !== foundElement) {
             console.log("CS: New message list element found. Initializing observer.", foundElement);
            currentMessageListElement = foundElement;
            initMessageObserver(currentMessageListElement);
        } else {
             console.debug("CS: Message list element unchanged. Observer should be running.");
        }
    } else {
         console.warn("CS: Could not find a suitable chat messages container element to observe.");
        if (messageObserver) {
             console.debug("CS: Disconnecting existing message observer as container not found.");
             messageObserver.disconnect();
        }
        currentMessageListElement = null;
    }
}

async function loadInitialSettings() {
    console.debug("CS: Loading initial settings (target URL)...");
    try {
        const data = await chrome.storage.local.get(TARGET_GROUP_URL_STORAGE_KEY_CS);
         // Check lastError after the call
         if (chrome.runtime.lastError) {
            console.error("CS: Error loading initial settings from storage:", chrome.runtime.lastError.message);
            currentTargetGroupUrl = null; // Ensure it's reset on error
         } else {
            currentTargetGroupUrl = data ? data[TARGET_GROUP_URL_STORAGE_KEY_CS] : null; // Handle case where data might be undefined
            console.log("CS: Initial target URL loaded:", currentTargetGroupUrl);
         }
    } catch (e) {
        // This catch might not be reached if the error is in the async chrome API call itself
        console.error("CS: Exception during initial settings loading:", e);
        currentTargetGroupUrl = null;
    }
}

function isCurrentTabTargetGroup() {
    // Keep original logic, maybe add logging
    if (!currentTargetGroupUrl) {
         // console.debug("CS_ISTARGET: No target URL set.");
         // Decide if it should return true or false when no target is set.
         // If true, it processes all chats. If false, only the target chat.
         // Let's assume we want it to process *any* chat if no target is specifically set.
         return true; // MODIFIED: Process all chats if no target set
    }
    try {
        // Original logic comparing base URLs or using startsWith for fragments
        const currentBase = new URL(window.location.href).origin + new URL(window.location.href).pathname;
        const targetBase = new URL(currentTargetGroupUrl).origin + new URL(currentTargetGroupUrl).pathname;
        let match = false;
        if (currentTargetGroupUrl.includes("#")) {
            match = window.location.href.startsWith(currentTargetGroupUrl.split("#")[0]);
        } else {
           match = currentBase === targetBase;
        }
        // console.debug(`CS_ISTARGET: Comparing ${window.location.href} with ${currentTargetGroupUrl}. Match: ${match}`);
        return match;
    } catch (e) {
         console.warn("CS_ISTARGET: Error parsing URLs for comparison, falling back to startsWith check.", e);
        // Fallback for safety
        return window.location.href.startsWith(currentTargetGroupUrl.split('#')[0]);
    }
}


async function mainInitializationLogic() {
    console.log("CS: Running mainInitializationLogic...");
    await loadInitialSettings(); // Load URL first

    if (mainChatAreaObserver) {
        console.debug("CS_INIT: Disconnecting previous main chat area observer.");
        mainChatAreaObserver.disconnect();
    }

    mainChatAreaObserver = new MutationObserver(() => {
        // This observer now primarily focuses on detecting if the main chat view
        // appears or changes significantly, triggering a check for the message list.
        console.debug("CS_INIT: Main DOM mutation detected. Running findAndObserveChatMessages.");
        findAndObserveChatMessages();
    });

    // Observe the body, as major layout changes might happen there
    mainChatAreaObserver.observe(document.body, { childList: true, subtree: true });

    // Initial check after setting up the observer
    findAndObserveChatMessages();
    console.log("CS_INIT: Main DOM observer started for chat area detection.");
}

// --- Message Listener ---
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    console.log("CS: Message received from background/popup:", request);

    if (request.action === "sendTranslatedMessageInTelegram") {
         console.log("CS: Handling 'sendTranslatedMessageInTelegram'");
         if (!isCurrentTabTargetGroup() && currentTargetGroupUrl) { // Check if target URL is set before restricting
            console.warn("CS: Cannot send message - not in target chat.");
            sendResponse({ success: false, error: "Not in target chat." });
            return true; // Indicate async response needed or handled
         }
         if (!activeChatInfo) {
             console.warn("CS: Cannot send message - active chat info missing.");
             sendResponse({ success: false, error: "Active chat info missing." });
             return true;
         }
        // Relax the chat_id check slightly? Or keep it strict? Let's keep it strict for now.
        if (request.payload && request.payload.chat_id && activeChatInfo.id && String(request.payload.chat_id) !== String(activeChatInfo.id)) {
            console.warn(`CS: Received send command for a non-active chat. Ignoring. Payload chat_id: ${request.payload.chat_id}, Active chat_id: ${activeChatInfo.id}`);
            sendResponse({ success: false, error: "Message intended for a non-active chat." });
            return true;
        }

        const messageInputElement = document.querySelector('div.input-message-input[contenteditable="true"], div.composer_rich_textarea[contenteditable="true"]');
        const sendButton = document.querySelector('button.btn-icon-send[title*="Send"], button.Button.send[title*="Send"], button.btn-send');

        if (messageInputElement && sendButton) {
            const textToSend = request.payload.translated_text;
            console.log(`CS: Attempting to insert text and click send: "${textToSend}"`);

            // --- Enhanced Input Simulation ---
            messageInputElement.focus();
            // 1. Clear existing content (more robustly)
            messageInputElement.innerHTML = ''; // Clear directly
            // 2. Insert text using document.execCommand (fallback) or input events
            document.execCommand('insertText', false, textToSend);
            // 3. Dispatch input event to potentially trigger UI updates in Telegram
            messageInputElement.dispatchEvent(new Event('input', { bubbles: true, cancelable: true }));
            messageInputElement.dispatchEvent(new Event('change', { bubbles: true, cancelable: true })); // Maybe also change?

             console.log("CS: Text inserted, waiting to click send button...");

            // Increased delay slightly
            setTimeout(() => {
                 console.debug("CS: Checking send button status:", sendButton.disabled, sendButton.offsetParent);
                if (!sendButton.disabled && sendButton.offsetParent !== null) {
                    sendButton.click();
                    console.log("CS: Send button clicked.");
                    sendResponse({ success: true, message: "Message sent." });
                } else {
                     console.error("CS: Send button disabled or not visible after timeout.");
                    sendResponse({ success: false, error: "Send button disabled or not visible." });
                }
            }, 500); // Slightly longer delay
        } else {
             console.error("CS: Input element or send button not found.");
             if (!messageInputElement) console.error("CS: Input element missing.");
             if (!sendButton) console.error("CS: Send button missing.");
            sendResponse({ success: false, error: "Input or send button not found." });
        }
        return true; // Indicate async response

    } else if (request.action === "targetUrlChangedByPyQt") {
        console.log("CS: Handling 'targetUrlChangedByPyQt'. New URL:", request.newUrl);
        currentTargetGroupUrl = request.newUrl;
        // Reset and re-initialize logic
        if (mainChatAreaObserver) mainChatAreaObserver.disconnect();
        if (messageObserver) messageObserver.disconnect();
        currentMessageListElement = null;
        activeChatInfo = null; // Reset active chat info
        processedMessageGUMIDs.clear();
        console.log("CS: Observers disconnected, state reset. Re-initializing...");
        // Add delay before re-initializing
        setTimeout(mainInitializationLogic, 1000); // Increased delay
        sendResponse({success: true});
        // No return true needed if response is sync

    } else if (request.action === "requestActiveChatInfoForPyQt") {
         console.log("CS: Handling 'requestActiveChatInfoForPyQt'");
        const chatInfo = getCurrentChatInfo();
        // Check if we are in the target group OR if no target group is set
        const isInTargetOrNoTargetSet = (!currentTargetGroupUrl || isCurrentTabTargetGroup());

        if (chatInfo && chatInfo.id && isInTargetOrNoTargetSet) {
             console.log("CS: Sending active chat info to background:", chatInfo);
             sendResponse({success: true, chatInfo: chatInfo});
        } else {
             console.warn("CS: Not sending active chat info. Conditions not met. Info:", chatInfo, "Is Target:", isCurrentTabTargetGroup());
             sendResponse({success: false, error: "Not in target chat (if set) or chat info unavailable."});
        }
        // No return true needed if response is sync

    } else if (request.action === "request_switch_chat_from_pyqt") {
        console.log("CS: Handling 'request_switch_chat_from_pyqt':", request.payload);
        const { target_url, request_id } = request.payload || {};

        if (target_url && typeof target_url === 'string') {
            // Basic URL validation (can be improved)
            const isValidTelegramUrl = /^(https:\/\/web\.telegram\.org\/(k|a|z)\/)/.test(target_url);

            if (isValidTelegramUrl) {
                try {
                    console.log(`CS: Navigating window location to: ${target_url}`);
                    // Change location - this will trigger page reload or SPA navigation
                    window.location.href = target_url;

                    // Send response immediately, assuming navigation starts
                    console.log("CS: Sending success response for chat switch initiation.");
                    sendResponse({
                        success: true,
                        original_request_id: request_id,
                        message: "Chat switch initiated. Navigation started."
                    });
                } catch (error) {
                    console.error("CS: Exception during window.location.href assignment:", error);
                    sendResponse({
                        success: false,
                        original_request_id: request_id,
                        message: `Error initiating chat switch: ${error.message}`
                    });
                }
            } else {
                console.error("CS: Invalid target_url format for chat switch:", target_url);
                sendResponse({
                    success: false,
                    original_request_id: request_id,
                    message: "Invalid target URL format received. Must be a valid Telegram Web URL."
                });
            }
        } else {
            console.error("CS: Missing or invalid target_url in request_switch_chat_from_pyqt payload.");
            sendResponse({
                success: false,
                original_request_id: request_id || 'unknown', // Ensure request_id exists
                message: "Missing or invalid target_url in payload."
            });
        }
        // IMPORTANT: Indicate async response because navigation might take time
        // However, the response needs to be sent *before* navigation happens,
        // otherwise the context might be destroyed. So, don't return true here.
        // The response is sent synchronously above.

    } else {
        console.warn("CS: Unknown action received:", request.action);
    }

    // Default: Return false if sendResponse wasn't called or wasn't meant to be async
     return false; // Let the message channel close if sync response needed and not handled
});

// --- Initial Setup Delay ---
// Use a robust way to wait for the body and then initialize
let initializationTimeout = null;

function scheduleInitialization() {
     console.log("CS: Scheduling mainInitializationLogic...");
     clearTimeout(initializationTimeout); // Clear previous timeout if any
     initializationTimeout = setTimeout(() => {
         console.log("CS: Running scheduled mainInitializationLogic.");
         mainInitializationLogic();
     }, 2000); // Increased delay further
}

if (document.body) {
     console.log("CS: Document body already exists.");
     scheduleInitialization();
} else {
     console.log("CS: Document body not found yet. Adding DOMContentLoaded listener.");
    document.addEventListener("DOMContentLoaded", () => {
         console.log("CS: DOMContentLoaded event fired.");
         scheduleInitialization();
    });
}


// Observer for URL changes (using MutationObserver on body might be too broad)
// Let's rely on the mainInitializationLogic being re-triggered on navigation/significant DOM changes.
// A dedicated URL change listener might be more efficient if needed.

// Example of a potentially more focused navigation observer (optional replacement for body observer)
/*
let lastNavHref = location.href;
const navigationObserver = new MutationObserver(function(mutations) {
  if (location.href !== lastNavHref) {
    lastNavHref = location.href;
    console.log("CS: URL changed detected by dedicated observer:", lastNavHref);
    // Trigger re-initialization logic here
    scheduleInitialization();
  }
});
navigationObserver.observe(document, {subtree: true, childList: true}); // Observe whole document
*/

console.log("CS: Content script execution finished (initial load).");