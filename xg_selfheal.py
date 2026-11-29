# -*- coding: utf-8 -*-
"""XG ROB RUN — الإصلاح الذاتي لمكتبات الصوت (يشتغل قبل استيراد discord).

لماذا هذا الملف موجود؟ (المشكلة الأصلية)
    `import discord` يحمّل مكتبة davey فوراً بالذاكرة إذا كانت مثبتة
    (discord/gateway.py سطر 48: try: import davey). فإذا كانت النسخة المثبتة
    davey 0.2.0 — غير المتوافقة مع discord.py 2.6-2.7.1 (مشكلة DAVE #10557:
    البوت يطلع "يتحكي" بالروم بس الصوت ينرسل بمفاتيح تشفير قديمة محد يقدر
    يفكها — صمت تام لكل الأشخاص) — وإصلحنا القديم كان يصحح النسخة على القرص
    فقط *بعد* ما استوردنا discord، فالنسخة الخاطئة تظل بالذاكرة ما دام
    العملية حية. وبما أن البوت شغال 24/7 بلا خروج (keepalive يعيد التشغيل
    فقط عند الخروج) — الصمت يستمر للأبد رغم أن pip يقول إنه أصلح كل شيء.

الحل هنا:
    1) يفحص نسخ discord.py و davey و PyNaCl و yt-dlp و imageio-ffmpeg قبل
       أي استيراد (من importlib.metadata — بلا تحميل المكتبات نفسها).
    2) إذا لقى نسخة خاطئة/ناقصة: يثبت النسخة الصحيحة عبر pip من نفس
       مفسر بايثون اللي شغال فيه البوت (sys.executable) — فما يصير خلط
       بين نسخ بايثون مختلفة على نفس الجهاز.
    3) إذا انصلحت: يعيد تشغيل العملية بنفسها (os.execv) — فالذاكرة والقرص
       يصيرون متطابقين. مع keepalive يعني البوت يرجع وحده بالنسخ السليمة
       خلال ثواني، وحتى لو شغلته يدوياً بلا keepalive ينشغل من جديد فوراً.
    4) يكتب كل شي بملف xg_selfheal.log بجانب البوت — تشوف بعينك شنو
       انصلح وشنو فشل حتى لو نافذة الكونسول مخفية (تشغيل VBS).

ملاحظة مهمة: هذا الملف لا يستورد discord ولا yt-dlp ولا أي باكج ثقيل —
حتى يقدر يصلح المكتبات قبل ما تنحمّل بالذاكرة.
"""
import importlib.metadata as md
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SELFHEAL_LOG = os.path.join(ROOT, "xg_selfheal.log")

# الإصدارات الصحيحة الموثقة (discord.py issues #10557 / #10549)
PIN_DISCORD = "discord.py>=2.7,<3.0"
PIN_DAVEY = "davey>=0.1.6,<0.2.0"
PIN_PYONACL = "PyNaCl>=1.5"
PIN_YTDLP = "yt-dlp"
PIN_IMAGEIO_FFMPEG = "imageio-ffmpeg"

# بايثون 3.15 وما فوق على ويندوز 64bit: مكتبة davey 0.1.x ما عندها wheel جاهز
# (آخر wheel ويندوز 64bit ليها هو cp314؛ cp315 موجود بس win32 أي 32bit) —
# فيحاول pip يبنيها من المصدر بـ Rust ويفشل (could not compile 'serde').
# هون نميّز هالحالة: نطلب wheel جاهز بس (فشل بثواني بدل دقائق بناء فاشل)
# ونرشد المستخدم لبايثون 3.13 اللي عليها wheel جاهز مضمون.
PY315_WIN = (sys.version_info >= (3, 15) and os.name == "nt"
             and sys.maxsize > 2 ** 32)

# أقل مدة بين محاولتي إصلاح — حتى ما يصير إصلاح/إعادة تشغيل بلا نهاية
# إذا pip ما يقدر يثبت شي (نت مقطوع مثلاً) ويطيح البوت بحلقة إصلاح.
_MIN_RETRY_SECONDS = 900.0
_RETRY_FILE = os.path.join(ROOT, "xg_selfheal_state.txt")


def _ver(pkg: str) -> str:
    try:
        return (md.version(pkg) or "").strip()
    except Exception:
        return ""


def _ver_tuple(v: str) -> tuple:
    """'2.7.1' → (2, 7, 1) — آمن ضد أي صيغة غريبة."""
    try:
        parts = []
        for piece in str(v).split(".")[:3]:
            digits = "".join(ch for ch in piece if ch.isdigit())
            parts.append(int(digits) if digits else 0)
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts)
    except Exception:
        return (0, 0, 0)


def log(msg: str):
    """يطبع ويسجل بالملف — يشتغل حتى قبل أي مكتبة تانية."""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [XG SelfHeal] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(SELFHEAL_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def needs_fix():
    """يرجع قائمة (spec, reason) لكل مشكلة بالنسخ — فاضية إذا كلشي سليم.

    الفحص من importlib.metadata (القرص) — يشتغل قبل استيراد discord،
    وبالذات قبل ما ينحمّل davey بالذاكرة.
    """
    fixes = []

    d = _ver("discord.py")
    if not d:
        fixes.append((PIN_DISCORD, "discord.py مو مثبتة — البوت ما يشتغل بدونها"))
    elif _ver_tuple(d) < (2, 7, 0):
        fixes.append((PIN_DISCORD,
                      f"discord.py {d} قديمة — النسخ 2.7 وأحدث فيها إصلاحات الصوت الرسمية "
                      f"(voice gateway 8)، القديمة تجيب صمت تام"))

    dv = _ver("davey")
    if not dv:
        fixes.append((PIN_DAVEY,
                      "davey مو مثبتة — بدونها البوت ما يقدر يدخل الروم الصوتي أصلاً "
                      "(RuntimeError: davey library needed)"))
    elif _ver_tuple(dv) >= (0, 2, 0):
        fixes.append((PIN_DAVEY,
                      f"davey {dv} غير متوافقة مع discord.py 2.6-2.7.1 — مشكلة DAVE المشهورة: "
                      "البوت يطلع يتحكي بالروم بس الصوت ينرسل بتشفير قديم محد يفكه — "
                      "صمت تام لكل الأشخاص (issue #10557)"))

    if not _ver("PyNaCl"):
        fixes.append((PIN_PYONACL, "PyNaCl مو مثبتة — التشفير الصوتي ما يشتغل بدونها"))

    if not _ver("yt-dlp"):
        fixes.append((PIN_YTDLP, "yt-dlp مو مثبتة — يوتيوب/ساوندكلاود ما يشتغلون بدونها"))

    if not _ver("imageio-ffmpeg"):
        fixes.append((PIN_IMAGEIO_FFMPEG,
                      "imageio-ffmpeg مو مثبتة — يجيب ffmpeg جاهز حتى لو مو مثبت بالويندوز"))

    return fixes


def stack_versions_line() -> str:
    """سطر وحد يلخص نسخ الصوت الحالية — للبانر والإبلاغ."""
    d = _ver("discord.py") or "غير مثبتة"
    dv = _ver("davey") or "غير مثبتة"
    na = _ver("PyNaCl") or "غير مثبتة"
    yt = _ver("yt-dlp") or "غير مثبتة"
    im = _ver("imageio-ffmpeg") or "غير مثبتة"
    return (f"discord.py {d} | davey {dv} | PyNaCl {na} | yt-dlp {yt} | imageio-ffmpeg {im}")


def _recent_retry_blocked() -> bool:
    """صحيح إذا جربنا إصلاح قبل أقل من 15 دقيقة وفشل — حتى ما نصير حلقة."""
    try:
        with open(_RETRY_FILE, "r", encoding="utf-8") as fh:
            last = float(fh.read().strip() or 0)
        return (time.time() - last) < _MIN_RETRY_SECONDS
    except Exception:
        return False


def _mark_retry():
    try:
        with open(_RETRY_FILE, "w", encoding="utf-8") as fh:
            fh.write(str(time.time()))
    except OSError:
        pass


def _pip_install(spec: str, extra_args=()) -> tuple:
    """يثبت spec بنفس مفسر البوت — يرجع (نجح؟, خرج_الخطأ_الآخير)."""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install",
             "--disable-pip-version-check", "--no-input", *extra_args, spec],
            capture_output=True, timeout=600)
        err = ""
        if r.returncode != 0:
            err = (r.stderr or b"").decode("utf-8", errors="replace").strip()[-500:]
        return (r.returncode == 0, err)
    except Exception as exc:
        return (False, str(exc)[:500])


def _restart_process():
    """يعيد تشغيل العملية نفسها — النسخ السليمة تنحمّل من جديد من القرص.

    - os.execv يستبدل العملية بنفسها بنفس الأوامر — تشتغل مع وبدون keepalive.
    - إذا execv فشل (منادر نادرة): نطلع بكود 0 — keepalive يعيدنا تلقائياً؛
      وإذا شغال يدوياً بلا keepalive يشغل المستخدم البوت مرة ثانية.
    """
    argv0 = os.path.abspath(sys.argv[0]) if sys.argv else os.path.join(ROOT, "app.py")
    argv = [sys.executable, argv0] + list(sys.argv[1:])
    log(f"إعادة تشغيل البوت لتحميل النسخ السليمة: {' '.join(argv[:3])} ...")
    try:
        os.execv(sys.executable, argv)
    except Exception as exc:
        log(f"execv فشل ({exc}) — نطلع والـ keepalive يرجعنا بالنسخ السليمة")
        try:
            sys.exit(0)
        except SystemExit:
            raise


def audit_and_fix(from_command=False):
    """النقطة الرئيسية: فحص + إصلاح + إعادة تشغيل إذا تغير شي.

    لازم تنادى *قبل* استيراد discord في app.py — وإلا davey الغلط
    تنحمّل بالذاكرة قبل ما نصلحها.
    from_command=True يعني النداء جاي من أمر /fixvoice بالديسكورد —
    نسمح بالإصلاح حتى لو صار إصلاح فاشل قريب (المستخدم طلبه بنفسه).
    """
    fixes = needs_fix()
    log(f"حالة مكتبات الصوت: {stack_versions_line()}")

    if not fixes:
        return False  # كلشي سليم — كمل الإقلاع عادي

    for _spec, reason in fixes:
        log(f"⛔ مشكلة: {reason}")

    if not from_command and _recent_retry_blocked():
        log("نكمل الإقلاع بدون إصلاح — جربنا قبل أقل من 15 دقيقة ويفضل الفشل "
            "(نت مقطوع؟). جرب /fixvoice من الديسكورد أو ثبّت يدوياً: "
            f"{sys.executable} -m pip install \"{PIN_DISCORD}\" \"{PIN_DAVEY}\"")
        return False

    _mark_retry()
    log("جاري تثبيت النسخ الصحيحة تلقائياً بنفس مفسر البوت...")

    failed = []
    for spec, _reason in fixes:
        if PY315_WIN and "davey" in spec:
            # بايثون 3.15 ويندوز 64bit: بناء Rust بيفشل أكيد — نطلب wheel جاهز بس
            # فالفشل يجي بثواني بدل دقائق، وإذا نزلت wheel رسمية مستقبلاً تشتغل لحالها.
            log("⚠️ بايثون 3.15 ويندوز 64bit + davey: نطلب wheel جاهز بس (بدون بناء Rust)")
            ok, err = _pip_install(spec, extra_args=("--only-binary=:all:",))
            if not ok:
                log("⛔ ما لقينا wheel جاهز لبايثون 3.15 ويندوز 64bit — الحل المضمون: "
                    "نصّب Python 3.13 من https://www.python.org/downloads/release/python-3139/ "
                    "وشغّل START_24_7.bat مرة ثانية — البوت يختار 3.13 لحاله والصوت يرجع.")
        else:
            ok, err = _pip_install(spec)
        if ok:
            log(f"✅ انثبت: {spec}")
        else:
            failed.append((spec, err))
            log(f"❌ فشل تثبيت {spec}")

    for spec, err in failed:
        log(f"stderr الأخير لـ {spec}: {err}")

    still = needs_fix()
    if still:
        for spec, reason in still:
            log(f"⛔ بعد الإصلاح ما زالت: {reason}")
            log(f"   الإصلاح اليدوي: {sys.executable} -m pip install \"{spec}\"")
        if PY315_WIN and any("davey" in s for s, _r in still):
            log("   ⚠️ تذكير: بايثون 3.15 ويندوز 64bit ما عنده wheel لـ davey — "
                "نصّب Python 3.13: https://www.python.org/downloads/release/python-3139/")
        log("نكمل تشغيل البوت بالنسخ الموجودة — الأوامر داخل الديسكورد "
            "بتشخّص المشكلة كل ما تكتب /play أو /audiocheck.")
        return False

    log(f"✅ كل مكتبات الصوت انصلحت — الحالة الجديدة: {stack_versions_line()}")
    # ضروري: إعادة التشغيل حتى discord.py/davey السليمة تنحمّل بالذاكرة
    # (النسخ القديمة محمّلة بهاي العملية وما تصير سليمة بالفشل الوحيد).
    _restart_process()
    return True  # نظرياً ما نوصل هون (execv يستبدل العملية)


if __name__ == "__main__":
    audit_and_fix()
