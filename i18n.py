"""UI strings in English and Persian. Persian strings are wrapped in RLE ... PDF so that Windows
draws mixed Persian / English labels (e.g. "کلید Gemini API") in the right order."""

from bidi_layout import normalize

RLE, PDF = "‫", "‬"

S = {
    # tabs / frames
    "app_title": ("Persian Live Dubber", "دوبلهٔ زندهٔ فارسی"),
    "live": ("Live translation", "ترجمهٔ زنده"),
    "card_io": ("Input & output", "ورودی و خروجی"),
    "card_voice": ("Language & voice", "زبان و صدا"),
    "card_mix": ("Audio balance", "تعادل صدا"),
    "card_overlay": ("Floating subtitles", "زیرنویس شناور"),
    "card_save": ("Auto-save", "ذخیرهٔ خودکار"),
    "card_gloss": ("Glossary", "واژه‌نامه"),
    "card_file": ("Dub a file", "دوبلهٔ فایل"),
    "card_iface": ("Interface", "رابط کاربری"),
    "card_auto": ("Automation", "خودکار"),
    "tab_dub": ("Dub", "دوبله"),
    "tab_subs": ("Subtitles", "زیرنویس"),
    "tab_gloss": ("Glossary", "واژه‌نامه"),
    "tab_file": ("Dub a file", "دوبلهٔ فایل"),
    "tab_opts": ("Options", "تنظیمات"),
    "profile": ("Profile", "پروفایل"),
    "save": ("Save", "ذخیره"),
    "save_as": ("Save as…", "ذخیره با نام…"),
    "delete": ("Delete", "حذف"),
    "new_profile": ("New profile name:", "نام پروفایل جدید:"),
    "del_profile_q": ("Delete profile '{}'?", "پروفایل «{}» حذف شود؟"),
    # dub tab
    "api_key": ("Gemini API key(s)", "کلید(های) Gemini API"),
    "keys_hint": ("Tip: add one box per key, or paste several separated by commas (from different Google accounts/projects). Their free limits add up: sessions are spread over the keys, and a key that hits its limit is rested while the others carry on.",
                  "نکته: برای هر کلید یک کادر اضافه کن، یا چند کلید را با کاما از هم جدا کن (از حساب‌ها یا پروژه‌های مختلف گوگل). سهمیهٔ رایگان همه با هم جمع می‌شود: نشست‌ها بین کلیدها پخش می‌شوند و کلیدی که به محدودیت برسد استراحت می‌کند و بقیه ادامه می‌دهند."),
    "remember": ("Remember", "به خاطر بسپار"),
    "test": ("Test", "تست"),
    "add_key": ("+ Add key", "+ افزودن کلید"),
    "key_n": ("key {}/{}", "کلید {}/{}"),
    "key_active": ("● in use", "● در حال استفاده"),
    "key_ready": ("✓ ready", "✓ آماده"),
    "key_burst": ("⏸ rate limit, until {}", "⏸ محدودیت، تا {}"),
    "key_daily": ("⏸ daily quota, until {}", "⏸ سهمیهٔ روزانه، تا {}"),
    "key_bad": ("✗ rejected", "✗ رد شد"),
    "get_key": ("Get a key", "دریافت کلید"),
    "source": ("Audio source", "منبع صدا"),
    "refresh": ("Refresh", "تازه‌سازی"),
    "source_hint": ("Pick an app (e.g. chrome) to dub only its sound, or the whole system.",
                    "یک برنامه (مثلاً chrome) را انتخاب کن تا فقط صدای آن دوبله شود، یا کل سیستم را."),
    "play_on": ("Play dub on", "پخش دوبله روی"),
    "lang": ("Dub language", "زبان دوبله"),
    "voice": ("Voice", "صدا"),
    "preview": ("▶ Preview", "▶ پیش‌نمایش"),
    "voice_default": ("(Original speaker's voice)", "(صدای خود گوینده)"),
    "style": ("Speaking style", "لحن گفتار"),
    "keep_en": ("Keep app / product names and tech terms in English", "نام برنامه‌ها، محصولات و اصطلاحات فنی انگلیسی بماند"),
    "extra": ("Extra instructions", "دستور اضافه"),
    "duck": ("Original volume while dub speaks", "صدای اصلی هنگام دوبله"),
    "dub_vol": ("Dub volume", "بلندی دوبله"),
    "mute": ("Mute", "بی‌صدا"),
    "unmute": ("Unmute", "صدادار"),
    "skip_silence": ("Don't send silence (saves cost)", "سکوت ارسال نشود (کاهش هزینه)"),
    "catchup": ("Catch up if the dub falls behind (up to 1.3x faster)", "جبران عقب‌افتادگی دوبله (تا ۱٫۳ برابر سریع‌تر)"),
    "subs_only": ("Subtitles only (don't play the dub; API cost is the same)", "فقط زیرنویس (دوبله پخش نشود؛ هزینهٔ API تغییری نمی‌کند)"),
    "off": ("off", "خاموش"),
    # controls / log
    "start": ("▶  Start dubbing", "▶  شروع دوبله"),
    "stop": ("■  Stop", "■  توقف"),
    "idle": ("Idle", "آماده"),
    "starting": ("Starting…", "در حال شروع…"),
    "stopping": ("Stopping…", "در حال توقف…"),
    "dubbing": ("Dubbing", "در حال دوبله"),
    "subtitling": ("Subtitling", "در حال زیرنویس"),
    "reconnecting": ("Reconnecting…", "اتصال دوباره…"),
    "copy": ("Copy", "کپی"),
    "clear": ("Clear", "پاک کردن"),
    "lag": ("first-word lag {:.1f}s", "تأخیر {:.1f} ثانیه"),
    "queue": ("queue {:.1f}s", "صف {:.1f} ثانیه"),
    "need_key": ("Enter your Gemini API key first.", "اول کلید Gemini API را وارد کن."),
    "playing_now": ("Playing now: ", "در حال پخش: "),
    # subtitles tab
    "overlay_on": ("Show floating subtitles over the screen", "نمایش زیرنویس شناور روی صفحه"),
    "overlay_lock": ("Lock (clicks go through to the video)", "قفل (کلیک‌ها به ویدیو برسد)"),
    "overlay_size": ("Subtitle size", "اندازهٔ زیرنویس"),
    "overlay_color": ("Colour…", "رنگ…"),
    "overlay_box": ("Dark background box", "کادر پس‌زمینهٔ تیره"),
    "overlay_src": ("Also show the original text", "نمایش متن اصلی هم"),
    "overlay_hide": ("Hide after (seconds, 0 = never)", "پنهان شدن بعد از (ثانیه، ۰ = هرگز)"),
    "overlay_reset": ("Reset position", "بازنشانی مکان"),
    "overlay_hint": ("Unlocked: drag to move, mouse wheel = size, right-click = menu.",
                     "وقتی قفل نیست: با موس جابه‌جا کن، چرخ موس = اندازه، کلیک راست = منو."),
    "save_subs": ("Save subtitles of every session (SRT + TXT)", "ذخیرهٔ زیرنویس هر جلسه (SRT و TXT)"),
    "subs_dir": ("Folder", "پوشه"),
    "browse": ("Browse…", "انتخاب…"),
    "open": ("Open", "باز کردن"),
    "subs_bi": ("Bilingual SRT (translation + original)", "SRT دوزبانه (ترجمه + متن اصلی)"),
    # glossary tab
    "gloss_on": ("Use the glossary", "واژه‌نامه فعال باشد"),
    "gloss_term": ("Word / term", "واژه / اصطلاح"),
    "gloss_as": ("Say it as (empty = never translate, ~ = pronunciation)", "معادل (خالی = ترجمه نشود، ~ = تلفظ)"),
    "add": ("Add / update", "افزودن / ویرایش"),
    "gloss_hint": ("Terms with an empty equivalent are kept exactly as spoken (e.g. GitHub). "
                   "Terms with an equivalent are always translated that way (e.g. deploy → استقرار). "
                   "An equivalent starting with ~ only sets the pronunciation (e.g. Nginx → ~انجین ایکس). "
                   "Changes apply to the next start.",
                   "واژه‌های بدون معادل همان‌طور که گفته می‌شوند می‌مانند (مثل GitHub). "
                   "واژه‌های دارای معادل همیشه همان‌طور ترجمه می‌شوند (مثل deploy ← استقرار). "
                   "معادلی که با ~ شروع شود فقط تلفظ را تعیین می‌کند (مثل Nginx ← ~انجین ایکس). "
                   "تغییرها از شروع بعدی اعمال می‌شوند."),
    # file tab
    "file": ("Video / audio file", "فایل ویدیو / صوت"),
    "out_dir": ("Output folder", "پوشهٔ خروجی"),
    "same_dir": ("(next to the file)", "(کنار فایل)"),
    "speed": ("Feed speed", "سرعت ارسال"),
    "orig_mix": ("Original volume in the mix", "صدای اصلی در میکس"),
    "file_start": ("▶  Dub file", "▶  دوبلهٔ فایل"),
    "file_cancel": ("■  Cancel", "■  لغو"),
    "file_hint": ("Uses the language, voice, style and glossary from the Dub tab. Takes about as long as the "
                  "file at 1x (faster speeds may lower quality) and the API is billed for all the speech in it. "
                  "Output: dub WAV, SRT subtitles and a .mkv with the dubbed + original audio tracks.",
                  "زبان، صدا، لحن و واژه‌نامهٔ زبانهٔ دوبله استفاده می‌شود. در سرعت ۱ تقریباً هم‌اندازهٔ طول فایل زمان "
                  "می‌برد (سرعت بیشتر ممکن است کیفیت را کم کند) و هزینهٔ API برای همهٔ گفتار فایل حساب می‌شود. "
                  "خروجی: فایل WAV دوبله، زیرنویس SRT و فایل mkv با صدای دوبله و صدای اصلی."),
    "file_none": ("Choose a file first.", "اول یک فایل انتخاب کن."),
    "file_busy": ("Stop live dubbing first.", "اول دوبلهٔ زنده را متوقف کن."),
    "file_done": ("Done. Files written:", "تمام شد. فایل‌های ساخته‌شده:"),
    # options tab
    "ui_lang": ("Interface language", "زبان رابط"),
    "theme": ("Theme", "تم"),
    "light": ("Light", "روشن"),
    "dark": ("Dark", "تیره"),
    "font_size": ("Transcript font size", "اندازهٔ متن ترجمه"),
    "tray": ("Show an icon in the system tray", "نمایش آیکون در System Tray"),
    "close_tray": ("Closing the window keeps it running in the tray", "بستن پنجره، برنامه را در Tray نگه دارد"),
    "hotkeys": ("Global hotkeys", "کلیدهای میانبر سراسری"),
    "hk_toggle": ("Start / stop", "شروع / توقف"),
    "hk_mute": ("Mute dub", "بی‌صدا کردن دوبله"),
    "hk_overlay": ("Show / hide subtitles", "نمایش / پنهان کردن زیرنویس"),
    "hk_apply": ("Apply", "اعمال"),
    "hk_hint": ("e.g. ctrl+alt+d, ctrl+shift+f9 (empty = none)", "مثلاً ctrl+alt+d یا ctrl+shift+f9 (خالی = هیچ)"),
    "auto": ("Start automatically when the source plays, stop after a silence of", "شروع خودکار وقتی منبع صدا پخش می‌کند، توقف بعد از سکوت"),
    "minutes": ("minutes", "دقیقه"),
    "usage": ("Usage", "مصرف"),
    "rate_in": ("Price per minute sent ($)", "قیمت هر دقیقهٔ ارسالی ($)"),
    "rate_out": ("Price per minute received ($)", "قیمت هر دقیقهٔ دریافتی ($)"),
    "rate_hint": ("Enter the prices from Google's pricing page; the cost shown is only an estimate.",
                  "قیمت‌ها را از صفحهٔ قیمت‌گذاری گوگل وارد کن؛ هزینهٔ نمایش‌داده‌شده فقط تخمینی است."),
    "usage_total": ("Total: {:.1f} min sent · {:.1f} min received", "مجموع: {:.1f} دقیقه ارسال · {:.1f} دقیقه دریافت"),
    "reset": ("Reset", "صفر کردن"),
    "usage_live": ("API {:.1f}/{:.1f} min", "API {:.1f}/{:.1f} دقیقه"),
    "cost": ("≈ ${:.2f}", "≈ {:.2f}$"),
    # tray
    "tray_show": ("Show window", "نمایش پنجره"),
    "tray_exit": ("Exit", "خروج"),
    # messages
    "testing": ("Testing the API key…", "در حال تست کلید API…"),
    "previewing": ("Making a voice preview (uses a few seconds of API)…", "در حال ساخت پیش‌نمایش صدا (چند ثانیه مصرف API)…"),
    "restored": ("Restored the volume of {} app(s) left lowered by a previous run.",
                 "صدای {} برنامه که در اجرای قبلی پایین مانده بود برگردانده شد."),
    "auto_started": ("[auto] source is playing - starting", "[خودکار] منبع در حال پخش است - شروع"),
    "auto_stopped": ("[auto] silent for a while - stopping", "[خودکار] مدتی سکوت بود - توقف"),
    # ---- v2: tabs / cards
    "tab_mic": ("Mic", "میکروفون"),
    "tab_hist": ("History", "تاریخچه"),
    "card_mic": ("Microphone translation (calls)", "ترجمهٔ میکروفون (تماس‌ها)"),
    "card_mic_log": ("What you said", "آنچه گفتی"),
    "card_queue": ("Files and links", "فایل‌ها و لینک‌ها"),
    "card_file_opts": ("Output", "خروجی"),
    "card_srt": ("Translate a subtitle file", "ترجمهٔ فایل زیرنویس"),
    "card_hist": ("Session history", "تاریخچهٔ جلسه‌ها"),
    "card_limits": ("Cost limits", "سقف هزینه"),
    "card_ai": ("AI text features", "قابلیت‌های متنی هوش مصنوعی"),
    "card_startup": ("Startup", "راه‌اندازی"),
    "card_diag": ("Diagnostics", "عیب‌یابی"),
    # ---- v2: dub tab / dock
    "vad": ("Smart speech detection (don't send music or noise)", "تشخیص هوشمند گفتار (موسیقی و نویز ارسال نشود)"),
    "vad_na": ("Smart speech detection is not available (onnxruntime / model missing): using the volume level only.",
               "تشخیص هوشمند گفتار در دسترس نیست (onnxruntime یا فایل مدل نیست): فقط سطح صدا بررسی می‌شود."),
    "triggers": ("Switch to this profile when these apps play", "وقتی این برنامه‌ها پخش می‌کنند به این پروفایل برو"),
    "triggers_hint": ("App names separated by commas, e.g. zoom, teams. Turn it on in Options → Automation.",
                      "نام برنامه‌ها با ویرگول، مثلاً zoom, teams. روشن کردن در تنظیمات ← خودکار."),
    "replay": ("⟲ Replay", "⟲ تکرار"),
    "mini": ("Mini window", "پنجرهٔ کوچک"),
    "replay_none": ("Nothing to replay yet.", "هنوز چیزی برای تکرار نیست."),
    "summary": ("Summary", "خلاصه"),
    "auto_profile_switched": ("[auto] profile → {}", "[خودکار] پروفایل ← {}"),
    # ---- v2: mic
    "mic_dev": ("Microphone", "میکروفون"),
    "mic_out": ("Send the translation to", "ارسال ترجمه به"),
    "mic_out_hint": ("Choose 'CABLE Input' (VB-Audio Virtual Cable), then pick 'CABLE Output' as the microphone in Zoom / Meet / Teams.",
                     "«CABLE Input» (VB-Audio Virtual Cable) را انتخاب کن و در Zoom / Meet / Teams «CABLE Output» را میکروفون بگذار."),
    "mic_lang": ("Translate into", "ترجمه به"),
    "mic_with": ("Start and stop together with the main dub", "همراه با دوبلهٔ اصلی شروع و متوقف شود"),
    "mic_start": ("▶  Start mic translation", "▶  شروع ترجمهٔ میکروفون"),
    "mic_stop": ("■  Stop mic", "■  توقف میکروفون"),
    "mic_hint": ("Two-way calls: the main dub translates the other side (pick the call app as the source and listen "
                 "on headphones); this translates what you say. Use headphones, or the dub of the other side reaches "
                 "your microphone. The free VB-Audio Virtual Cable gives the call app a virtual microphone.",
                 "تماس دوطرفه: دوبلهٔ اصلی صدای طرف مقابل را ترجمه می‌کند (برنامهٔ تماس را منبع بگذار و با هدفون گوش کن) "
                 "و این بخش حرف‌های تو را. حتماً از هدفون استفاده کن تا دوبلهٔ طرف مقابل به میکروفون نرسد. "
                 "VB-Audio Virtual Cable (رایگان) یک میکروفون مجازی برای برنامهٔ تماس می‌سازد."),
    "mic_no_cable": ("No virtual cable was found: the translation plays on a normal device, so the call will not hear it. "
                     "Install VB-Audio Virtual Cable to send it into calls.",
                     "کابل صوتی مجازی پیدا نشد: ترجمه روی یک دستگاه معمولی پخش می‌شود و در تماس شنیده نمی‌شود. "
                     "برای ارسال به تماس، VB-Audio Virtual Cable را نصب کن."),
    "mic_none": ("No microphone was found.", "میکروفونی پیدا نشد."),
    "mic_on": ("mic on", "میکروفون روشن"),
    # ---- v2: file queue
    "add_item": ("Add", "افزودن"),
    "add_files": ("Files…", "فایل‌ها…"),
    "add_folder": ("Folder…", "پوشه…"),
    "add_hint": ("Paste a file path or a link (YouTube, …) and press Add, or pick files / a folder.",
                 "مسیر فایل یا لینک (یوتیوب و…) را وارد کن و «افزودن» را بزن، یا فایل یا پوشه انتخاب کن."),
    "q_name": ("Item", "مورد"),
    "q_status": ("Status", "وضعیت"),
    "remove": ("Remove", "حذف"),
    "parallel": ("Parallel sessions", "اتصال هم‌زمان"),
    "fmt": ("Format", "قالب خروجی"),
    "sync": ("Better sync (speed a sentence up slightly when it would run late)", "هماهنگی بهتر (جمله‌ای که دیر تمام می‌شود کمی سریع‌تر شود)"),
    "hardsub": ("Burn the subtitles into the picture (re-encodes, slower)", "زیرنویس روی تصویر چسبانده شود (رمزگذاری دوباره، کندتر)"),
    "cookies": ("Cookies from browser (YouTube)", "کوکی از مرورگر (یوتیوب)"),
    "cookies_file": ("or a cookies.txt file", "یا فایل cookies.txt"),
    "cookies_hint": ("Usually leave this empty: links are tried without cookies first, then with the cookies of "
                     "every browser installed here (Firefox works best). Only if YouTube still says 'confirm you're "
                     "not a bot', sign in to YouTube in a browser, or pick one here / give a cookies.txt.",
                     "معمولاً این بخش را خالی بگذار: لینک اول بدون کوکی امتحان می‌شود و اگر لازم بود خودکار با کوکی "
                     "مرورگرهای نصب‌شده (Firefox بهتر است). فقط اگر یوتیوب باز هم «confirm you're not a bot» گفت، "
                     "در یک مرورگر وارد یوتیوب شو، یا اینجا مرورگر / فایل cookies.txt را انتخاب کن."),
    "none_opt": ("(none)", "(هیچ)"),
    "q_waiting": ("waiting", "در صف"),
    "q_down": ("downloading {}%", "دانلود {}٪"),
    "q_dub": ("dubbing {}%", "دوبله {}٪"),
    "q_done": ("✓ done", "✓ انجام شد"),
    "q_err": ("✗ {}", "✗ {}"),
    "q_cancelled": ("cancelled", "لغو شد"),
    "q_empty": ("Add a file or a link first.", "اول یک فایل یا لینک اضافه کن."),
    "q_start": ("▶  Dub all", "▶  دوبلهٔ همه"),
    "q_summary": ("Queue finished: {} done, {} failed.", "صف تمام شد: {} موفق، {} ناموفق."),
    "ytdl_missing": ("yt-dlp is not installed, so links cannot be downloaded.", "yt-dlp نصب نیست و لینک‌ها دانلود نمی‌شوند."),
    "file_hint2": ("Uses the language, voice, tone and glossary of the Dub tab. With 3 parallel sessions at 1x a file takes "
                   "about a third of its length; the API is billed for all the speech in it. Output: dub WAV, SRT and "
                   "an .mkv / .mp4 with the dubbed + original audio and subtitles.",
                   "زبان، صدا، لحن و واژه‌نامهٔ زبانهٔ دوبله استفاده می‌شود. با ۳ اتصال هم‌زمان در سرعت ۱، دوبله حدود یک‌سوم "
                   "طول فایل زمان می‌برد و هزینهٔ API برای همهٔ گفتار فایل حساب می‌شود. خروجی: WAV دوبله، SRT و "
                   "فایل mkv یا mp4 با صدای دوبله، صدای اصلی و زیرنویس."),
    # ---- v2: subtitle translation
    "srt_file": ("Subtitle file (.srt / .vtt)", "فایل زیرنویس (.srt / .vtt)"),
    "srt_start": ("Translate", "ترجمه"),
    "srt_hint": ("Uses the language, tone and glossary of the Dub tab and the text model in Options. Fast and cheap; "
                 "the timing stays the same. Output: <name>.<lang>.srt next to the file.",
                 "زبان، لحن و واژه‌نامهٔ زبانهٔ دوبله و مدل متنی تنظیمات استفاده می‌شود. سریع و کم‌هزینه است و "
                 "زمان‌بندی تغییر نمی‌کند. خروجی: <نام>.<زبان>.srt کنار فایل."),
    "srt_done": ("Subtitle translated:", "زیرنویس ترجمه شد:"),
    "srt_none": ("Choose a subtitle file first.", "اول یک فایل زیرنویس انتخاب کن."),
    # ---- v2: history
    "hist_on": ("Keep the transcript of every session", "متن هر جلسه نگه داشته شود"),
    "search": ("Search", "جست‌وجو"),
    "h_date": ("Date", "تاریخ"),
    "h_title": ("Beginning", "آغاز متن"),
    "h_len": ("Length", "طول"),
    "h_open": ("Open", "باز کردن"),
    "h_export": ("Export…", "خروجی…"),
    "h_del_q": ("Delete this session?", "این جلسه حذف شود؟"),
    "h_hits": ("{} result(s) for “{}”", "{} نتیجه برای «{}»"),
    "h_min": ("{:.0f} min", "{:.0f} دقیقه"),
    "h_all": ("All sessions", "همهٔ جلسه‌ها"),
    "h_pick": ("Select a session first.", "اول یک جلسه انتخاب کن."),
    "summarizing": ("Making a summary…", "در حال ساخت خلاصه…"),
    "summary_empty": ("There is no transcript to summarize yet.", "هنوز متنی برای خلاصه کردن نیست."),
    "save_file": ("Save…", "ذخیره…"),
    # ---- v2: glossary
    "gloss_scope": ("Glossary for", "واژه‌نامهٔ"),
    "gloss_global": ("All profiles", "همهٔ پروفایل‌ها"),
    "gloss_profile": ("Profile “{}” only", "فقط پروفایل «{}»"),
    "import_csv": ("Import CSV…", "ورود از CSV…"),
    "export_csv": ("Export CSV…", "خروجی CSV…"),
    "gloss_imported": ("{} term(s) imported.", "{} واژه وارد شد."),
    "gloss_hint2": ("Terms with an empty equivalent are kept exactly as spoken (e.g. GitHub); terms with one are always "
                    "translated that way (e.g. deploy → استقرار); an equivalent starting with ~ only sets how it is pronounced "
                    "(e.g. Nginx → ~انجین ایکس: the dub says it so, subtitles keep Nginx). Profile terms are added to the global ones and win on a "
                    "clash. CSV: two columns, term and equivalent. Changes apply to the next start.",
                    "واژه‌های بدون معادل همان‌طور که گفته می‌شوند می‌مانند (مثل GitHub) و واژه‌های دارای معادل همیشه همان‌طور "
                    "ترجمه می‌شوند (مثل deploy ← استقرار)؛ معادلی که با ~ شروع شود فقط تلفظ را تعیین می‌کند (مثل Nginx ← "
                    "~انجین ایکس: دوبله همین‌طور می‌گوید و زیرنویس Nginx می‌ماند). واژه‌های پروفایل به واژه‌های عمومی اضافه می‌شوند و در تداخل، "
                    "آن‌ها اعمال می‌شوند. CSV: دو ستون، واژه و معادل. تغییرها از شروع بعدی اعمال می‌شوند."),
    # ---- v2: options
    "hk_replay": ("Replay the last sentence", "تکرار جملهٔ آخر"),
    "hk_mini": ("Mini window", "پنجرهٔ کوچک"),
    "hk_mic": ("Mic translation on / off", "روشن / خاموش کردن ترجمهٔ میکروفون"),
    "auto_profile": ("Switch profile automatically by the app that is playing", "تعویض خودکار پروفایل بر اساس برنامهٔ در حال پخش"),
    "cap_unit": ("Limit in", "واحد سقف"),
    "unit_min": ("minutes sent", "دقیقهٔ ارسالی"),
    "unit_usd": ("dollars ($)", "دلار ($)"),
    "cap_daily": ("Daily (0 = none)", "روزانه (۰ = بدون سقف)"),
    "cap_session": ("Per session (0 = none)", "هر جلسه (۰ = بدون سقف)"),
    "cap_hint": ("Counts live dubbing, the mic and file dubbing. At 90% you get a warning, at the limit dubbing stops "
                 "and auto-start waits until tomorrow. Dollar limits use the prices under Usage.",
                 "دوبلهٔ زنده، میکروفون و دوبلهٔ فایل حساب می‌شوند. در ۹۰٪ هشدار داده می‌شود و با رسیدن به سقف دوبله "
                 "متوقف می‌شود و شروع خودکار تا فردا صبر می‌کند. سقف دلاری از قیمت‌های بخش مصرف استفاده می‌کند."),
    "cap_today": ("Today: {:.1f} min sent · {:.1f} min received", "امروز: {:.1f} دقیقه ارسال · {:.1f} دقیقه دریافت"),
    "cap_warn": ("Warning: {:.0f}% of the {} cost limit is used.", "هشدار: {:.0f}٪ از سقف هزینهٔ {} مصرف شد."),
    "cap_hit": ("The {} cost limit was reached, so dubbing was stopped.", "به سقف هزینهٔ {} رسیدی و دوبله متوقف شد."),
    "cap_blocked": ("Today's cost limit is reached. Raise it in Options to continue today.",
                    "سقف هزینهٔ امروز پر شده است. برای ادامه، آن را در تنظیمات بالا ببر."),
    "cap_d": ("daily", "روزانه"),
    "cap_s": ("session", "جلسه"),
    "usd_no_rates": ("A dollar limit needs the prices under Usage; until then minutes are used.",
                     "سقف دلاری به قیمت‌های بخش مصرف نیاز دارد؛ تا وارد نشوند، دقیقه حساب می‌شود."),
    "text_model": ("Text model (subtitles, summaries)", "مدل متنی (زیرنویس، خلاصه)"),
    "list_models": ("List", "فهرست"),
    "models_loaded": ("{} text models are available.", "{} مدل متنی در دسترس است."),
    "autostart": ("Start with Windows", "اجرا همراه با ویندوز"),
    "start_min": ("…minimized to the tray", "…کوچک‌شده در Tray"),
    "open_logs": ("Open logs folder", "باز کردن پوشهٔ لاگ"),
    "make_report": ("Create report…", "ساخت گزارش…"),
    "report_done": ("Report saved: {}", "گزارش ذخیره شد: {}"),
    "diag_hint": ("Logs keep status lines and errors (not what was said) for 14 days. The report contains the logs, "
                  "settings and a self-check, never your API key.",
                  "لاگ‌ها خط‌های وضعیت و خطاها را (نه متن گفت‌وگو) تا ۱۴ روز نگه می‌دارند. گزارش شامل لاگ‌ها، تنظیمات و "
                  "نتیجهٔ خودآزمایی است و هرگز کلید API را ندارد."),
    "working": ("Working…", "در حال انجام…"),
}


class Tr:
    def __init__(self, lang="fa"):
        self.lang = lang

    @property
    def rtl(self):
        return self.lang == "fa"

    def __call__(self, key, *fmt):
        en, fa = S[key]
        text = fa if self.lang == "fa" else en
        if fmt:
            text = text.format(*fmt)
        text = normalize(text)
        return RLE + text + PDF if self.lang == "fa" else text
