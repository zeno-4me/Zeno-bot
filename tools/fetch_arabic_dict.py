"""ينزّل المعجم العربي إلى data/ (يصلح كخطوة build في Render)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import arabic_dict

arabic_dict.download()
print("تم تنزيل المعجم.")
