import os, re, json, uuid
from pathlib import Path
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / ".env")

import chromadb, fitz, docx
from anthropic import Anthropic
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

DATA = BASE / "data"
UPLOADS = DATA / "uploads"
INDEX = DATA / "files.json"
UPLOADS.mkdir(parents=True, exist_ok=True)

MAX_MB, TOP_K = 20, 5
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.80"))
MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
EXTS = {".pdf", ".docx", ".txt"}
NOT_FOUND = "لم أجد هذه المعلومة في الملفات التي رفعتها."

SYSTEM = f"""أنت مساعد يجيب عن أسئلة المستخدم اعتمادًا على المقاطع المرفقة من ملفاته فقط.
- لا تستخدم أي معرفة خارجية ولا تخمّن.
- إذا لم تكفِ المقاطع للإجابة، أجب بهذه العبارة حرفيًا وبدون أي إضافة: {NOT_FOUND}
- أجب بلغة السؤال وبإيجاز.
- في آخر سطر منفصل اكتب أرقام المقاطع التي اعتمدت عليها بهذا الشكل: المصادر: 1,3
  (لا تكتب هذا السطر إذا كانت الإجابة هي العبارة أعلاه)."""

embedder = SentenceTransformer("intfloat/multilingual-e5-small")
db = chromadb.PersistentClient(path=str(DATA / "chroma"))
collection = lambda: db.get_or_create_collection("docs", metadata={"hnsw:space": "cosine"})


def embed(texts, kind):
    return embedder.encode([f"{kind}: {t}" for t in texts], normalize_embeddings=True).tolist()


def load_index():
    return json.loads(INDEX.read_text("utf-8")) if INDEX.exists() else {}


def save_index(d):
    INDEX.write_text(json.dumps(d, ensure_ascii=False), "utf-8")


def extract(path: Path, ext: str):
    """يرجع قائمة (رقم_الصفحة, النص). رقم الصفحة 0 يعني غير متاح."""
    if ext == ".pdf":
        with fitz.open(path) as pdf:
            return [(i + 1, p.get_text()) for i, p in enumerate(pdf)]
    if ext == ".docx":
        d = docx.Document(path)
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            parts += [" | ".join(c.text for c in r.cells) for r in t.rows]
        return [(0, "\n".join(parts))]
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return [(0, raw.decode(enc))]
        except UnicodeDecodeError:
            pass


def chunk(text, size=700, overlap=100):
    sents = [s.strip() for s in re.split(r"(?<=[.!?؟])\s+|\n+", text) if s.strip()]
    out, cur = [], ""
    for s in sents:
        while len(s) > size:
            if cur:
                out.append(cur); cur = ""
            out.append(s[:size]); s = s[size - overlap:]
        if cur and len(cur) + len(s) + 1 > size:
            out.append(cur); cur = (cur[-overlap:] + " " + s).strip()
        else:
            cur = (cur + " " + s).strip()
    if cur:
        out.append(cur)
    return out


app = FastAPI(title="My Private AI")


@app.get("/api/files")
def list_files():
    return {"files": list(load_index().values())}


@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    index, added = load_index(), []
    for f in files:
        ext = Path(f.filename).suffix.lower()
        if ext not in EXTS:
            raise HTTPException(400, f"{f.filename}: نوع غير مدعوم. المسموح PDF وDOCX وTXT.")
        data = await f.read()
        if len(data) > MAX_MB * 1024 * 1024:
            raise HTTPException(413, f"{f.filename}: الحجم أكبر من {MAX_MB} ميجابايت.")
        fid = uuid.uuid4().hex
        path = UPLOADS / f"{fid}{ext}"
        path.write_bytes(data)
        try:
            ids, docs, metas = [], [], []
            for page, text in extract(path, ext):
                for c in chunk(text):
                    ids.append(f"{fid}-{len(ids)}"); docs.append(c)
                    metas.append({"file_id": fid, "file": f.filename, "page": page})
            if not docs:
                raise ValueError("لم أجد نصًا قابلًا للقراءة (قد يكون الملف صورًا ممسوحة).")
            collection().add(ids=ids, documents=docs, metadatas=metas, embeddings=embed(docs, "passage"))
        except Exception as e:
            path.unlink(missing_ok=True)
            raise HTTPException(422, f"{f.filename}: {e}")
        rec = {"id": fid, "name": f.filename, "size": len(data), "chunks": len(docs)}
        index[fid] = rec; added.append(rec)
    save_index(index)
    return {"files": added}


@app.delete("/api/files/{fid}")
def delete_file(fid: str):
    index = load_index()
    if fid not in index:
        raise HTTPException(404, "الملف غير موجود.")
    collection().delete(where={"file_id": fid})
    for p in UPLOADS.glob(f"{fid}.*"):
        p.unlink(missing_ok=True)
    del index[fid]; save_index(index)
    return {"ok": True}


@app.delete("/api/all")
def delete_all():
    try:
        db.delete_collection("docs")
    except Exception:
        pass
    for p in UPLOADS.glob("*"):
        p.unlink(missing_ok=True)
    save_index({})
    return {"ok": True}


class Ask(BaseModel):
    question: str


@app.post("/api/chat")
def chat(q: Ask):
    empty = {"answer": NOT_FOUND, "sources": []}
    col = collection()
    if col.count() == 0 or not q.question.strip():
        return empty
    r = col.query(query_embeddings=embed([q.question], "query"), n_results=min(TOP_K, col.count()))
    hits = [
        {"file": m["file"], "page": m["page"], "text": d, "score": round(1 - dist, 3)}
        for d, m, dist in zip(r["documents"][0], r["metadatas"][0], r["distances"][0])
        if 1 - dist >= MIN_SCORE
    ]
    if not hits:  # لا استدعاء للـLLM: لا يوجد سياق كافٍ
        return empty
    context = "\n\n".join(
        f"[{i}] (الملف: {h['file']}{'، صفحة ' + str(h['page']) if h['page'] else ''})\n{h['text']}"
        for i, h in enumerate(hits, 1)
    )
    try:
        msg = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY")).messages.create(
            model=MODEL, max_tokens=1000, system=SYSTEM,
            messages=[{"role": "user", "content": f"المقاطع:\n{context}\n\nالسؤال: {q.question}"}],
        )
    except Exception as e:
        raise HTTPException(502, f"تعذر الاتصال بـ Claude: تأكد من ANTHROPIC_API_KEY. ({type(e).__name__})")
    answer = msg.content[0].text.strip()
    if NOT_FOUND in answer:
        return empty
    m = re.search(r"المصادر:\s*([\d,\s]+)\s*$", answer)
    used = hits
    if m:
        nums = {int(n) for n in re.findall(r"\d+", m.group(1))}
        used = [h for i, h in enumerate(hits, 1) if i in nums] or hits
        answer = answer[: m.start()].strip()
    return {"answer": answer, "sources": used}


@app.get("/")
def home():
    return FileResponse(BASE / "frontend" / "index.html")


app.mount("/static", StaticFiles(directory=BASE / "frontend"), name="static")
