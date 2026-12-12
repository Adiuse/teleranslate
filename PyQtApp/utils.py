# PyQtApp/utils.py

import datetime
import os
import re 
import emoji # کتابخانه ایموجی
from typing import Tuple, Dict, List # تایپ هینت‌ها برای وضوح بیشتر
import traceback # برای چاپ traceback در صورت بروز خطا در تست‌ها

# از PyQt6.QtWidgets import QTextBrowser # این ایمپورت دیگر در تابع لاگ استفاده نمی‌شود
# اگر در توابع دیگر utils.py استفاده می‌شود، باید باقی بماند.
# در تابع log_to_console_and_file جدید، آرگومان console_widget حذف شده.

def log_to_console_and_file(message: str,
                            level: str = "INFO",
                            log_filepath: str | None = None,
                            app_name_prefix: str | None = None): # پارامتر جدید اضافه شد
    """
    Logs a message to both the console and a specified log file.

    Args:
        message: The message string to log.
        level: The log level (e.g., "INFO", "ERROR").
        log_filepath: The full path to the log file. If None, only logs to console.
        app_name_prefix: (Optional) A prefix string, like the app name, to prepend 
                         to console logs for clarity. Example: "[AppName]"
    """
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] # اضافه کردن میلی‌ثانیه برای دقت بیشتر

    # فرمت لاگ برای کنسول
    console_prefix_str = f"{app_name_prefix} " if app_name_prefix else ""
    console_log_entry = f"[{timestamp}] [{level}] {console_prefix_str}{message}"
    print(console_log_entry)

    # فرمت لاگ برای فایل (معمولاً نیازی به app_name_prefix در خود پیام فایل نیست)
    if log_filepath:
        file_log_entry = f"[{timestamp}] [{level}] {message}" # بدون app_name_prefix در فایل
        try:
            # اطمینان از اینکه پوشه والد فایل لاگ وجود دارد
            log_dir = os.path.dirname(log_filepath)
            if log_dir and not os.path.exists(log_dir):
                try:
                    os.makedirs(log_dir, exist_ok=True)
                except OSError as e_mkdir:
                    # اگر نتوانستیم پوشه لاگ را بسازیم، در کنسول خطا چاپ می‌کنیم
                    print(f"UTILS_LOG_CRITICAL: Could not create log directory '{log_dir}': {e_mkdir}. Log to file will fail for this entry.")
            
            with open(log_filepath, 'a', encoding='utf-8') as f:
                f.write(file_log_entry + "\n")
        except PermissionError:
            # اگر خطای دسترسی وجود داشت، فقط در کنسول چاپ کن و یک هشدار بده
            print(f"UTILS_LOG_ERROR: Permission denied to write to log file: {log_filepath}. Message: '{message}'")
        except Exception as e:
            # سایر خطاهای احتمالی هنگام نوشتن در فایل لاگ
            print(f"UTILS_LOG_ERROR: Could not write to log file {log_filepath}: {e}. Message: '{message}'")
    
    # آرگومان console_widget از این تابع حذف شده است.
    # اگر نیاز به لاگ در ویجت UI دارید، باید از طریق سیگنال در main_app.py انجام شود،
    # همانطور که در نسخه به‌روز شده main_app.py پیاده‌سازی شد (self.log_message_to_widget_signal).


# --- توابع کمکی برای مدیریت ایموجی ---


# Revised is_emoji_only function for utils.py

def is_emoji_only(text: str) -> bool:
    """
    Checks if a string consists only of emojis and optional whitespace,
    using a more robust method that handles multi-character emojis.

    Args:
        text: The input string.

    Returns:
        True if the string contains only emojis and whitespace, False otherwise.
    """
    if not text:
        return False

    # Remove leading/trailing whitespace
    text_stripped = text.strip()

    if not text_stripped:
        # If the string was only whitespace, it's not emoji-only in the intended sense
        return False

    # Use emoji.emoji_list to find all recognized emojis and their positions
    # This function is designed to correctly handle multi-character emojis and sequences.
    try:
        emoji_matches = emoji.emoji_list(text_stripped)
    except Exception as e:
        # Log an error if emoji_list fails unexpectedly (shouldn't happen for valid emoji strings)
        # Assuming log_to_console_and_file is available in utils.py
        log_to_console_and_file(f"UTILS_EMOJI_ERROR: Could not process emoji list for '{repr(text_stripped)}': {e}", "ERROR")
        return False # If emoji processing fails, assume it's not emoji-only

    # If no emojis were found in the stripped text, it's not emoji-only
    if not emoji_matches:
        return False

    # Reconstruct a string using only the identified emoji characters in their original order
    # and check if this reconstructed string is identical to the stripped original text.
    # This verifies that there were no other non-emoji characters (aside from stripped whitespace)
    # in the original string.
    reconstructed_text = "".join([match['emoji'] for match in emoji_matches])

    return reconstructed_text == text_stripped

# تابع segment_text_and_emojis (بدون تغییر نسبت به فایل آپلود شده شما)
def segment_text_and_emojis(text: str) -> List[Dict[str, any]]:
    if not text: return []
    segments: List[Dict[str, any]] = []
    segment_idx_counter = 0 
    current_pos = 0 
    # emoji.emoji_list به جای emoji_lis (اصلاح تایپو اگر در فایل اصلی شما بوده)
    # emoji_data() در نسخه‌های جدیدتر کتابخانه emoji جایگزین emoji_list شده یا رفتار متفاوتی دارد
    # اینجا از emoji.emoji_list استفاده می‌کنیم، با فرض اینکه با نسخه کتابخانه شما سازگار است.
    # اگر از نسخه جدیدتر emoji استفاده می‌کنید، ممکن است نیاز به emoji.emoji_data(text) باشد.
    try:
        emoji_matches = emoji.emoji_list(text) # یا emoji.emoji_data(text) برای نسخه‌های جدیدتر
    except AttributeError: # Fallback اگر emoji_list وجود نداشت و emoji_data مناسب‌تر بود
        try:
            emoji_matches = list(emoji.analyze(text)) # emoji.analyze یک iterator برمی‌گرداند
            # تبدیل به فرمت مشابه emoji_list
            emoji_matches = [{'emoji':em.chars, 'match_start':em.location[0], 'match_end':em.location[1]} for em in emoji_matches if em.type == emoji.EmojiType.EMOJI]
        except Exception as e_emoji_analyze:
            print(f"UTILS_EMOJI_ERROR: Could not segment emojis using emoji.emoji_list or emoji.analyze: {e_emoji_analyze}")
            # در صورت بروز خطا، متن را به عنوان یک سگمنت بدون ایموجی برگردان
            return [{'value': text, 'is_emoji': False, 'original_index': 0}]


    for match in emoji_matches:
        emoji_char = match['emoji']
        start_index = match['match_start']
        end_index = match['match_end']
        if start_index > current_pos:
            text_segment = text[current_pos:start_index]
            segments.append({'value': text_segment, 'is_emoji': False, 'original_index': segment_idx_counter})
            segment_idx_counter += 1
        segments.append({'value': emoji_char, 'is_emoji': True, 'original_index': segment_idx_counter})
        segment_idx_counter += 1
        current_pos = end_index
    if current_pos < len(text):
        text_segment = text[current_pos:]
        segments.append({'value': text_segment, 'is_emoji': False, 'original_index': segment_idx_counter})
    return segments


# تابع process_text_for_translation_state2 (بدون تغییر نسبت به فایل آپلود شده شما)
def process_text_for_translation_state2(original_text: str) -> Tuple[str, str, str]:
    """
    متن را برای ترجمه طبق "حالت دوم" پردازش می‌کند.
    ایموجی‌های ابتدایی و انتهایی را جدا کرده و ایموجی‌های میانی را حذف می‌کند.
    """
    if not original_text:
        return "", "", ""

    text_chars = list(original_text)
    n = len(text_chars)

    # 1. استخراج ایموجی‌های ابتدایی
    leading_emojis_list = []
    first_core_char_index = 0
    while first_core_char_index < n and emoji.is_emoji(text_chars[first_core_char_index]):
        leading_emojis_list.append(text_chars[first_core_char_index])
        first_core_char_index += 1
    final_leading_emojis = "".join(leading_emojis_list)

    # 2. استخراج ایموجی‌های انتهایی (از انتهای رشته اصلی)
    trailing_emojis_list = []
    # last_core_char_index به آخرین کاراکتری اشاره می‌کند که جزو ایموجی‌های انتهایی نیست
    # یا اگر تماماً ایموجی است، به قبل از شروع متن اشاره خواهد کرد.
    last_core_char_index = n -1 # مقدار اولیه
    idx_from_end = n - 1
    while idx_from_end >= first_core_char_index and emoji.is_emoji(text_chars[idx_from_end]):
        trailing_emojis_list.insert(0, text_chars[idx_from_end]) # اضافه کردن به ابتدای لیست برای حفظ ترتیب
        last_core_char_index = idx_from_end - 1 
        idx_from_end -= 1
    final_trailing_emojis = "".join(trailing_emojis_list)
    
    # شروع واقعی بلاک ایموجی‌های انتهایی (برای برش متن هسته‌ای)
    actual_start_of_trailing_block = last_core_char_index + 1

    # 3. تعیین و پردازش متن میانی (core text)
    core_text_candidate = ""
    start_index_for_core = first_core_char_index
    # end_index_for_core_exclusive باید به ایندکس شروع ایموجی‌های انتهایی اشاره کند
    end_index_for_core_exclusive = actual_start_of_trailing_block

    if start_index_for_core < end_index_for_core_exclusive :
        core_text_candidate = "".join(text_chars[start_index_for_core : end_index_for_core_exclusive])
    
    # حذف تمام ایموجی‌ها از متن هسته‌ای کاندید شده
    # replace_emoji با '' جایگزین می‌کند
    final_core_text = emoji.replace_emoji(core_text_candidate, replace='')

    return final_leading_emojis, final_core_text, final_trailing_emojis


# تابع _test_state2_emoji_processing (بدون تغییر نسبت به فایل آپلود شده شما)
def _test_state2_emoji_processing():
    test_cases = [
        ("سلام 😀 خوبی؟ 👍", ("", "سلام  خوبی؟ ", "👍")), 
        ("😀سلام خوبی؟👍", ("😀", "سلام خوبی؟", "👍")),
        ("😀👍", ("😀👍", "", "")), 
        ("فقط متن", ("", "فقط متن", "")),            
        ("", ("", "", "")),                     
        ("😀", ("😀", "", "")), 
        ("👍", ("👍", "", "")), 
        ("😊 Hello 😉 World 🚀🌟", ("😊", " Hello  World ", "🚀🌟")), 
        ("  😊 leading space emoji", ("", "   leading space emoji", "")), 
        ("trailing space emoji 👍  ", ("", "trailing space emoji ", "👍")),
        ("🚀 Middle 🚀 Text 🚀", ("🚀", " Middle  Text ", "🚀")), 
        ("text with only spaces   ", ("", "text with only spaces   ", "")), 
        ("   ", ("", "   ", "")), 
        ("😀 text 👍 text2 🚀", ("😀", " text  text2 ", "🚀")), 
        ("  😀 text 👍 text2 🚀  ", ("", "   text  text2   ", "")), 
        ("single space   ", ("", "single space   ", "") ), 
        ("emoji space emoji 😀 🤔", ("", "emoji space emoji  ", "🤔")),
        (" space emoji space  😀  ", ("", " space emoji space   ", "😀")),
        ("abc😀def👍xyz🚀qwe", ("", "abcdefxyzqwe", "")), 
        ("😀😀abc🤔🤔xyz", ("😀😀", "abcxyz", "")), 
        ("abc😀😀def👍👍xyz🚀🚀", ("", "abcdefxyz", "🚀🚀")),
    ]
    
    print("\n--- شروع تست تابع process_text_for_translation_state2 ---")
    all_passed = True
    for i, (text, expected) in enumerate(test_cases):
        print(f"\n--- تست شماره {i+1} ---")
        print(f"Original: '{text}'")
        try:
            leading, core, trailing = process_text_for_translation_state2(text)
            result = (leading, core, trailing)
            print(f"  Leading:  '{leading}'")
            print(f"  Core:     '{core}'")
            print(f"  Trailing: '{trailing}'")
            if result == expected: print(f"  نتیجه تست: PASSED")
            else: all_passed = False; print(f"  نتیجه تست: FAILED\n    Expected: {expected}\n    Got:      {result}")
        except Exception as e: all_passed = False; print(f"  نتیجه تست: ERRORED - {e}"); traceback.print_exc()
    print("\n--- پایان تست تابع process_text_for_translation_state2 ---")
    if all_passed: print(">>> تمام تست‌های پردازش ایموجی (state2) با موفقیت انجام شدند. <<<")
    else: print(">>> برخی از تست‌های پردازش ایموجی (state2) با خطا یا عدم موفقیت مواجه شدند. <<<")

if __name__ == '__main__':
    _test_state2_emoji_processing()