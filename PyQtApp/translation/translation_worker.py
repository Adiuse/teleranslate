# PyQtApp/translation/translation_worker.py

import os
import sys
import json
import subprocess
import time
import datetime

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, QThread # QThread برای type hint

from .. import constants

class TranslationWorker(QObject):
    translation_started = pyqtSignal(str)
    translation_success = pyqtSignal(str, str, str) 
    translation_error = pyqtSignal(str, str)
    puppeteer_log = pyqtSignal(str)
    # finished = pyqtSignal() # سیگنال استاندارد QObject، اگر به طور خاص نیاز باشد

    def __init__(self,
                 puppeteer_script_path: str,
                 input_data_for_puppeteer: dict, # این همان چیزی است که به اسکریپت Puppeteer ارسال می‌شود
                 # output_json_target_path: str, # دیگر به عنوان پارامتر جداگانه لازم نیست، در run_translation ساخته می‌شود
                 gemini_url: str,
                 gumid: str,
                 base_data_dir: str,
                 parent: QObject | None = None): # اضافه کردن والد برای مدیریت بهتر توسط QThread
        super().__init__(parent) # ارسال والد به سازنده QObject
        self.puppeteer_script_path = puppeteer_script_path
        self.input_data_for_puppeteer = input_data_for_puppeteer # تغییر نام برای وضوح بیشتر
        # self.output_json_path = output_json_target_path # حذف شد
        self.gemini_url = gemini_url
        self.gumid = gumid
        self.base_data_dir = base_data_dir

        safe_gumid_filename = "".join(c if c.isalnum() else "_" for c in self.gumid)
        self.temp_input_file_for_puppeteer = os.path.join(
            self.base_data_dir,
            f"{constants.TEMP_PUPPETEER_INPUT_PREFIX}{safe_gumid_filename}_{int(time.time() * 1000)}.json" # دقت بیشتر در timestamp
        )
        self._is_stopping = False # فلگ برای درخواست توقف
        self._process = None # برای نگهداری رفرنس به subprocess

    @pyqtSlot()
    def stop_translation_process(self):
        """درخواست برای توقف فرآیند ترجمه."""
        self.puppeteer_log.emit(f"درخواست توقف برای ورکر GUMID {self.gumid} دریافت شد.")
        self._is_stopping = True
        if self._process and self._process.poll() is None: # اگر فرآیند هنوز در حال اجراست
            try:
                self.puppeteer_log.emit(f"تلاش برای terminate کردن فرآیند Puppeteer برای GUMID {self.gumid}.")
                self._process.terminate() # ارسال سیگنال terminate
                # ممکن است بخواهید منتظر بمانید یا kill کنید اگر terminate کار نکرد
                # self._process.wait(timeout=1) # مثال
            except Exception as e_term:
                self.puppeteer_log.emit(f"خطا در terminate کردن فرآیند Puppeteer برای GUMID {self.gumid}: {e_term}")


    @pyqtSlot()
    def run_translation(self):
        if self._is_stopping:
            self.puppeteer_log.emit(f"ترجمه برای GUMID {self.gumid} به دلیل درخواست توقف قبلی، شروع نشد.")
            self.translation_error.emit(self.gumid, "ترجمه توسط کاربر متوقف شد (قبل از شروع).")
            return

        self.translation_started.emit(self.gumid)
        
        try:
            with open(self.temp_input_file_for_puppeteer, 'w', encoding='utf-8') as f:
                json.dump(self.input_data_for_puppeteer, f, ensure_ascii=False, indent=2)
            self.puppeteer_log.emit(f"فایل ورودی Puppeteer برای GUMID {self.gumid} ایجاد شد: {os.path.basename(self.temp_input_file_for_puppeteer)}")
        except Exception as e_write:
            error_msg = f"خطا در ایجاد فایل ورودی Puppeteer ({os.path.basename(self.temp_input_file_for_puppeteer)}): {e_write}"
            self.puppeteer_log.emit(error_msg)
            self.translation_error.emit(self.gumid, error_msg)
            self._cleanup_temp_input_file()
            return

        if not os.path.exists(self.puppeteer_script_path):
            error_msg = f"اسکریپت Puppeteer یافت نشد: {self.puppeteer_script_path}"
            self.puppeteer_log.emit(error_msg)
            self.translation_error.emit(self.gumid, error_msg)
            self._cleanup_temp_input_file()
            return

        safe_gumid_out_filename = "".join(c if c.isalnum() else "_" for c in self.gumid)
        temp_output_file_for_this_task = os.path.join(
            self.base_data_dir,
            f"puppeteer_out_{safe_gumid_out_filename}_{int(time.time() * 1000)}.json"
        )

        try:
            self.puppeteer_log.emit(f"اجرای Puppeteer برای GUMID {self.gumid} | ورودی: {os.path.basename(self.temp_input_file_for_puppeteer)} | خروجی: {os.path.basename(temp_output_file_for_this_task)}")
            command = [
                "node", self.puppeteer_script_path,
                self.temp_input_file_for_puppeteer,
                temp_output_file_for_this_task,
                self.gemini_url
            ]

            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', creationflags=creation_flags)
            stdout, stderr = self._process.communicate() # منتظر پایان فرآیند

            if self._is_stopping: # بررسی مجدد پس از اتمام communicate (ممکن است در حین اجرا متوقف شده باشد)
                self.puppeteer_log.emit(f"فرآیند ترجمه برای GUMID {self.gumid} در حین اجرا متوقف شد یا پس از اتمام، درخواست توقف داشت.")
                self.translation_error.emit(self.gumid, "ترجمه توسط کاربر متوقف شد.")
                return # از پردازش نتیجه خودداری کن

            if stdout: self.puppeteer_log.emit(f"Puppeteer STDOUT [{self.gumid}]: {stdout.strip()}")
            if stderr: self.puppeteer_log.emit(f"Puppeteer STDERR [{self.gumid}]: {stderr.strip()}")

            if self._process.returncode == 0:
                if os.path.exists(temp_output_file_for_this_task):
                    try:
                        time.sleep(0.1) # کاهش زمان تاخیر
                        with open(temp_output_file_for_this_task, 'r', encoding='utf-8') as f_out:
                            puppeteer_result = json.load(f_out)
                        
                        # متن اصلی که به ورکر ارسال شده بود (بدون ایموجی‌های ابتدا/انتها)
                        # self.input_data_for_puppeteer['message'] حاوی این متن است.
                        original_text_processed = self.input_data_for_puppeteer.get("message", "[متن اصلی پردازش شده یافت نشد]")
                        translated_msg_from_result = puppeteer_result.get("translated")

                        if translated_msg_from_result is None:
                             self.translation_error.emit(self.gumid, "فیلد 'translated' در خروجی Puppeteer وجود ندارد یا null است.")
                        else:
                            # ارسال متن اصلی پردازش شده (بدون ایموجی) و متن ترجمه شده
                            self.translation_success.emit(
                                self.gumid, # اطمینان از استفاده از gumid ورودی ورکر
                                original_text_processed, 
                                translated_msg_from_result
                            )
                    except json.JSONDecodeError:
                        self.translation_error.emit(self.gumid, f"خطا در خواندن JSON از Puppeteer ({os.path.basename(temp_output_file_for_this_task)}).")
                    except Exception as e_read_out:
                        self.translation_error.emit(self.gumid, f"خطای خواندن خروجی Puppeteer: {e_read_out}")
                else:
                    self.translation_error.emit(self.gumid, f"فایل خروجی Puppeteer ({os.path.basename(temp_output_file_for_this_task)}) ایجاد نشد.")
            else:
                error_detail = stderr.strip() if stderr else "جزئیات خطا در دسترس نیست."
                self.translation_error.emit(self.gumid, f"خطا در Puppeteer (کد: {self._process.returncode}). جزئیات: {error_detail}")
        except FileNotFoundError:
            self.translation_error.emit(self.gumid, "دستور 'node' یافت نشد. Node.js نصب و در PATH باشد.")
        except Exception as e_proc:
            self.translation_error.emit(self.gumid, f"خطای پایتون در اجرای Puppeteer: {str(e_proc)}")
        finally:
            self._cleanup_temp_input_file()
            self._cleanup_temp_file(temp_output_file_for_this_task)
            self._process = None # پاک کردن رفرنس به فرآیند
            # self.finished.emit() # اگر از این سیگنال استفاده شود

    def _cleanup_temp_input_file(self):
        self._cleanup_temp_file(self.temp_input_file_for_puppeteer)

    def _cleanup_temp_file(self, filepath: str):
        if filepath and os.path.exists(filepath):
            try:
                os.remove(filepath)
                # self.puppeteer_log.emit(f"فایل موقت {os.path.basename(filepath)} حذف شد.") # لاگ کمتر برای کاهش نویز
            except OSError as e_del:
                self.puppeteer_log.emit(f"اخطار: حذف فایل موقت {os.path.basename(filepath)} ناموفق بود: {e_del}")