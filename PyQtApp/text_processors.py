# PyQtApp/text_processors.py

import re

def remove_persian_chars(text: str) -> str:
    """
    Removes Persian alphabet characters from a string using regex.
    Also removes Zero-Width Non-Joiner (ZWNJ) character.
    """
    if not isinstance(text, str):
        # Handle non-string input gracefully, maybe return empty string or original input
        return text # Or "" depending on desired behavior for non-strings

    # Define Unicode range for Persian alphabet characters (includes similar Arabic letters often used in Persian)
    # This regex range covers most letters. Specific characters might need addition if missed.
    # r'[ابتثجچحخدذرزژسشصضطظعغفقکگلمنوهیپژکگی]{1}' matches single characters.
    # We want to REMOVE characters *within* this range.
    # A better approach is to use regex to match and remove characters based on their Unicode properties or ranges.

    # A regex pattern to match characters that are NOT in the basic ASCII set
    # and are within common ranges for Arabic/Persian script.
    # This is a more general approach, might need tuning based on exact requirements.
    # A simpler approach is to define the set of characters to remove.

    # Define a set of characters to remove (Persian alphabet + some common Arabic chars in Persian text + ZWNJ)
    # This list is based on common usage, may not cover every single possible character.
    persian_and_arabic_letters = "ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهیالفبپتثجیمحخدرذزسشصضطظعغفقکگمنوهی۱۲۳۴۵۶۷۸۹۰"
    arabic_chars_often_in_persian = "آأؤإئابةتةجحخدذرزسشصضطظعغفقكلمنهوي" # Including variations

    # Combine and create a regex pattern to match any character in the combined set
    # Re.UNICODE flag makes \w, \d etc. work with Unicode, but we list specific chars.
    # Use re.escape to handle any special regex characters in the set, though none exist here.
    chars_to_remove_pattern = "[" + re.escape(persian_and_arabic_letters + arabic_chars_often_in_persian) + "]"

    # Remove characters matching the pattern
    cleaned_text = re.sub(chars_to_remove_pattern, '', text)

    # Remove Zero-Width Non-Joiner (ZWNJ) separately as it's a specific control character
    cleaned_text = cleaned_text.replace('\u200c', '') # Remove ZWNJ (نیم فاصله)

    # You might also want to remove other specific Unicode characters if they cause issues,
    # e.g., Right-to-Left marks (\u200F) if they are not needed after removing text.
    cleaned_text = cleaned_text.replace('\u200e', '').replace('\u200f', '') # LRM, RLM

    # Optional: Clean up multiple spaces left after removal
    # cleaned_text = re.sub(r'\s+', ' ', cleaned_text).strip()

    return cleaned_text

# Example Usage (for testing the function itself)
# if __name__ == "__main__":
#     test_text1 = "سلام حال شما چطور است؟ 😊 Good morning!"
#     test_text2 = "این یک پیام تستی با نیم‌فاصله است."
#     test_text3 = "فقط حروف فارسی ۱۲۳"
#     test_text4 = "Hello 123 😂"
#
#     print(f"Original: '{test_text1}'")
#     print(f"Cleaned:  '{remove_persian_chars(test_text1)}'")
#     print("-" * 20)
#     print(f"Original: '{test_text2}'")
#     print(f"Cleaned:  '{remove_persian_chars(test_text2)}'")
#     print("-" * 20)
#     print(f"Original: '{test_text3}'")
#     print(f"Cleaned:  '{remove_persian_chars(test_text3)}'")
#     print("-" * 20)
#     print(f"Original: '{test_text4}'")
#     print(f"Cleaned:  '{remove_persian_chars(test_text4)}'")