import emoji

text = "سلام 😀 خوبی؟"
token_generator = emoji.analyze(text)
first_token = next(token_generator)

print(f"Type of token: {type(first_token)}")
print(f"Token value: {first_token.value}") # این باید خود ایموجی یا متن باشد
# print(f"Token __str__: {str(first_token)}")
# print(f"Token __repr__: {repr(first_token)}")

# اگر token یک namedtuple باشد، می‌توانیم به فیلدهای آن با ایندکس هم دسترسی پیدا کنیم
try:
    print(f"Token field 0: {first_token[0]}")
    if len(first_token) > 1:
        print(f"Token field 1: {first_token[1]}")
except TypeError:
    print("Token does not support indexing like a tuple.")
except IndexError:
    print("Token does not have enough fields for indexing.")

# بررسی دقیق‌تر برای پیدا کردن موقعیت
# اگر token.value فقط خود کاراکتر ایموجی است، باید موقعیت آن را با str.find یا re.search پیدا کنیم
# که البته اگر ایموجی تکراری باشد، مشکل‌ساز است.
# emoji.analyze() باید راهی برای دادن موقعیت داشته باشد.

print("\n--- Trying emoji.emoji_list ---")
try:
    emoji_matches = emoji.emoji_list(text)
    if emoji_matches:
        print("Output of emoji.emoji_list(text):")
        for match_item in emoji_matches:
            print(match_item)
            # ساختار معمول: {'match_start': int, 'match_end': int, 'emoji': str}
            # یا {'location': int, 'emoji': str} در نسخه‌های قدیمی‌تر
    else:
        print("emoji.emoji_list(text) returned empty.")
except Exception as e:
    print(f"Error using emoji.emoji_list: {e}")