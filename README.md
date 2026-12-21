# Telegram Session Manager

نظام إدارة جلسات تيليجرام مبني على **FastAPI** و**Telethon**، مع واجهة إدارة عربية، API للمشترين، وبث لحظي للطلبات والأكواد عبر WebSocket.

**النسخة المنشورة:** https://telegram-session-manager-il6w.onrender.com  
**فحص الحالة:** https://telegram-session-manager-il6w.onrender.com/health

## المزايا

- رفع جلسات الحسابات كحزم ZIP وتحويلها إلى `StringSession`.
- تشفير الجلسات ورموز التحقق باستخدام AES-256-GCM.
- مخزون من 5 وحدات، مع تخصيص ذري للطلبات باستخدام `FOR UPDATE SKIP LOCKED`.
- التقاط رموز الدخول وإشعارات تسجيل الدخول الجديدة من نظام تيليجرام.
- مهلة طلبات مدتها 15 دقيقة مع استعادة الوحدة عند انتهاء المهلة.
- لوحة إدارة RTL، مصادقة مدير بكوكي موقّع، ومفتاح API للمشترين.
- نشر جاهز على Render عبر `render.yaml`، مع CI على GitHub Actions.

## المتطلبات

- Python 3.12
- PostgreSQL 16 أو أحدث
- بيانات Telegram API من [my.telegram.org](https://my.telegram.org/apps)

## التشغيل محليًا

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
uvicorn app.main:app --reload --port 8000
```

> على Unix/Linux استخدم `cp .env.example .env` بدلًا من `copy`.

المسارات الأساسية:

| المسار | الوصف |
|---|---|
| `/health` | فحص حالة الخدمة |
| `/login` | دخول المدير |
| `/admin` | لوحة إدارة الجلسات والطلبات |
| `/api/v1/orders` | إنشاء طلب للمشتري |
| `WS /ws` | بث لحظي للوحة الإدارة |

## متغيرات البيئة

| المتغير | الوصف |
|---|---|
| `DATABASE_URL` | رابط PostgreSQL، مثل `postgresql+psycopg://...` |
| `API_ID` | رقم Telegram API |
| `API_HASH` | مفتاح Telegram API |
| `ENCRYPTION_KEY` | مفتاح base64 encodes لـ 32 بايت |
| `ADMIN_PASSWORD` | كلمة مرور لوحة الإدارة |
| `SESSION_SECRET` | سر توقيع كوكي الجلسة |
| `PURCHASE_API_KEY` | مفتاح API للمشترين |
| `STOCK_SIZE` | عدد وحدات المخزون؛ الافتراضي `5` |
| `COOKIE_SECURE` | `true` عند التشغيل خلف HTTPS |

## الاختبارات والجودة

```bash
ruff check .
ruff format --check .
pytest -v
```

يضم المشروع 63 اختبارًا تغطي الوحدات وواجهات API ومسارات التكامل.

## النشر على Render

1. اربط المستودع كـ Blueprint من ملف `render.yaml`.
2. اضبط الأسرار المطلوبة عند النشر.
3. استخدم رابط PostgreSQL بصيغة `postgresql+psycopg://...`.
4. سيُنشئ التطبيق الجداول تلقائيًا عند أول تشغيل.

للنشر اليدوي:

```bash
render services create \
  --name telegram-session-manager \
  --type web_service \
  --repo https://github.com/abdo4syria/telegram-session-manager \
  --branch main \
  --runtime python \
  --plan free \
  --build-command "pip install -r requirements.txt" \
  --start-command "uvicorn app.main:app --host 0.0.0.0 --port \$PORT" \
  --health-check-path /health
```

## تنبيهات الأمان

- لا ترفع ملفات `.session` أو ملفات `.env` إلى Git.
- استخدم أسرارًا عشوائية وفريدة لكل بيئة.
- تدوير `ENCRYPTION_KEY` يجعل الجلسات والرموز المشفرة الحالية غير قابلة للقراءة.
- خدمة Render المجانية وقاعدة البيانات المجانية لها حدود استخدام ومدة انتهاء؛ راجع خطة النشر قبل الاستخدام الإنتاجي.
