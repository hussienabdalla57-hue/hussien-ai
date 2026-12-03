# My Private AI

ارفع ملفاتك (PDF / Word / TXT) واسأل عنها بدلًا من نسخ محتواها إلى أدوات الذكاء الاصطناعي.

RAG حقيقي: رفع الملف ← تقطيع ← Embeddings ← قاعدة متجهات (ChromaDB) ← استرجاع الأجزاء الأقرب للسؤال ← Claude ← إجابة مع المصادر.

> **مهم:** كل شخص يشغّل هذا المشروع يحتاج **مفتاح Claude API خاص به** من https://console.anthropic.com
> المشروع مصمم للتشغيل **على جهازك الشخصي** لمستخدم واحد. لا تنشره على سيرفر عام كما هو، لأنه بلا تسجيل دخول وأي زائر سيرى الملفات.

## الخصوصية

- الملفات وقاعدة المتجهات تُحفظ في مجلد `data/` على جهازك فقط.
- لا تُستخدم الملفات لتدريب أي نموذج.
- عند طرح سؤال، **الأجزاء المرتبطة به فقط** تُرسل إلى Claude لتكوين الإجابة. باقي الملفات لا تغادر جهازك.
- زر "حذف كل الملفات والمحادثة" يمسح الملفات وقاعدة المتجهات نهائيًا.

## التشغيل

المتطلبات: Python 3.10 أو أحدث.

**Mac / Linux**
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
```

**Windows (PowerShell)**
```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
copy .env.example .env
```

ثم افتح ملف `.env` وضع مفتاحك في `ANTHROPIC_API_KEY`، وشغّل:

```bash
uvicorn backend.main:app --port 8000
```

وافتح http://localhost:8000

أول تشغيل ينزّل نموذج الـEmbeddings (حوالي 470MB) مرة واحدة فقط.

## الإعدادات (`.env`)

| المتغير | الوظيفة |
|---|---|
| `ANTHROPIC_API_KEY` | مفتاحك (لا ترفعه على GitHub أبدًا) |
| `CLAUDE_MODEL` | نموذج Claude المستخدم |
| `MIN_SCORE` | أقل درجة تشابه لقبول جزء كمصدر. لو الإجابات تقول "لم أجد" كثيرًا خفّضها (0.75)، ولو تجلب أجزاء بعيدة عن السؤال ارفعها (0.83) |

## حدود معروفة

- ملفات PDF الممسوحة كصور (بدون نص) غير مدعومة.
- الحد الأقصى 20 ميجابايت للملف.
- مستخدم واحد ومحادثة واحدة، بدون حسابات.

## هيكل المشروع

```
backend/main.py        # FastAPI: الرفع، التقطيع، البحث، Claude
backend/requirements.txt
frontend/index.html    # الواجهة (صفحة واحدة)
.env.example
```
